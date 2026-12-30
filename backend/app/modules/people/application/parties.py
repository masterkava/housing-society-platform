"""The register of people and organisations, and how to reach them."""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, or_, select, tuple_, update
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, NotFound
from app.core.fields import contains
from app.core.paging import key_from_cursor
from app.core.records import apply, created, get_row, touch
from app.modules.access.public import (
    INVITE,
    accounts_of,
    invite_known,
    my_membership_id,
    open_membership_ids,
)
from app.modules.audit.public import Change, record_audit, text_changes
from app.modules.identity.public import Contact, ContactKind, ContactVault, ProtectedContact
from app.modules.people.application.consents import SHARING_WORDING, record_consent
from app.modules.people.domain.people import (
    ConsentDecision,
    ConsentPurpose,
    DocumentKind,
    PartyKind,
    Visibility,
)
from app.modules.people.infrastructure.tables import ContactPoint, IdentityDocumentRef, Party
from app.shared.identifiers import new_id
from app.shared.labels import sort_key
from app.shared.pagination import Page, encode_key_cursor

READ_NAMES = "people.name.read"
READ_PARTY = "people.party.read"
UPDATE_PARTY = "people.party.update"
READ_CONTACT = "people.contact.read"
RECORD_DOCUMENT = "people.document.record"
OWN_RECORD = "people.own.update"


class ContactKnown(Conflict):
    code = "people.contact_known"
    title = "This person already has this number or address"


class BothSignIn(Conflict):
    code = "people.both_sign_in"
    title = "Both records belong to somebody who signs in. End one membership first"


class AlreadyLinked(Conflict):
    code = "people.already_linked"
    title = "The society knows you under another record. Ask the office to join the two"


class AlreadyMerged(Conflict):
    code = "people.merged"
    title = "This record was joined to another one. Use that one"


@dataclass(frozen=True)
class NewParty:
    display_name: str
    kind: PartyKind = PartyKind.PERSON
    contacts: Sequence[ProtectedContact] = ()


@dataclass(frozen=True)
class PartyDetail:
    party: Party
    contacts: Sequence[ContactPoint]
    documents: Sequence[IdentityDocumentRef] = field(default=())
    signs_in: bool = False


def list_parties(
    uow: SocietyUnitOfWork, *, search: str | None, limit: int, cursor: str | None = None
) -> Page[Party]:
    uow.authorise(READ_NAMES)
    query = select(Party).where(Party.society_id == uow.society_id, Party.merged_into.is_(None))
    if search:
        query = query.where(Party.display_name.ilike(contains(search)))
    if cursor is not None:
        query = query.where(tuple_(Party.sort_key, Party.id) > key_from_cursor(cursor))
    rows = uow.session.scalars(query.order_by(Party.sort_key, Party.id).limit(limit + 1)).all()
    page = rows[:limit]
    last = page[-1] if len(rows) > limit else None
    return Page(page, encode_key_cursor(last.sort_key, last.id) if last else None)


def read_party(uow: SocietyUnitOfWork, party_id: uuid.UUID) -> PartyDetail:
    uow.authorise(READ_PARTY)
    return _detail(uow, get_row(uow, Party, party_id))


def _detail(uow: SocietyUnitOfWork, party: Party) -> PartyDetail:
    documents = uow.session.scalars(
        select(IdentityDocumentRef)
        .where(
            IdentityDocumentRef.society_id == uow.society_id,
            IdentityDocumentRef.party_id == party.id,
        )
        .order_by(IdentityDocumentRef.id)
    ).all()
    linked = party.membership_id
    signs_in = linked is not None and bool(open_membership_ids(uow, [linked]))
    return PartyDetail(party, _contacts(uow, party.id), documents, signs_in)


def _contacts(uow: SocietyUnitOfWork, party_id: uuid.UUID) -> Sequence[ContactPoint]:
    return uow.session.scalars(
        select(ContactPoint)
        .where(
            ContactPoint.society_id == uow.society_id,
            ContactPoint.party_id == party_id,
            ContactPoint.removed_at.is_(None),
        )
        .order_by(ContactPoint.id)
    ).all()


def add_party(uow: SocietyUnitOfWork, clock: Clock, new: NewParty) -> PartyDetail:
    uow.authorise(UPDATE_PARTY)
    party = insert_parties(uow, clock, [new])[0]
    _audit(uow, clock, party.id, "party.created")
    return _detail(uow, party)


def insert_parties(uow: SocietyUnitOfWork, clock: Clock, new: Sequence[NewParty]) -> list[Party]:
    """Without a check or an audit record of its own, for the register import."""
    parties = [
        Party(
            **created(uow, clock),
            kind=one.kind,
            display_name=one.display_name,
            sort_key=sort_key(one.display_name),
        )
        for one in new
    ]
    uow.session.add_all(parties)
    uow.session.flush()
    for party, one in zip(parties, new, strict=True):
        for contact in {contact.hash: contact for contact in one.contacts}.values():
            uow.session.add(_contact_point(uow, clock, party.id, contact))
    uow.session.flush()
    return parties


def _contact_point(
    uow: SocietyUnitOfWork, clock: Clock, party_id: uuid.UUID, contact: ProtectedContact
) -> ContactPoint:
    return ContactPoint(
        id=new_id(),
        society_id=uow.society_id,
        party_id=party_id,
        kind=contact.kind,
        value_hash=contact.hash,
        value_encrypted=contact.encrypted,
        visibility=Visibility.PRIVATE,
        created_at=clock.now(),
        created_by=uow.context.actor.user_id,
    )


def change_party(
    uow: SocietyUnitOfWork,
    clock: Clock,
    party_id: uuid.UUID,
    based_on: int,
    values: Mapping[str, Any],
) -> PartyDetail:
    uow.authorise(UPDATE_PARTY)
    party = _current(uow, party_id)
    touch(uow, clock, party, based_on)
    changed = apply(party, {**values, "sort_key": sort_key(values["display_name"])})
    changed.pop("sort_key", None)
    _audit(uow, clock, party.id, "party.updated", text_changes(changed))
    return _detail(uow, party)


def _current(uow: SocietyUnitOfWork, party_id: uuid.UUID) -> Party:
    party = get_row(uow, Party, party_id, lock=True)
    if party.merged_into is not None:
        raise AlreadyMerged
    return party


def merge_parties(
    uow: SocietyUnitOfWork, clock: Clock, party_id: uuid.UUID, into: uuid.UUID, reason: str
) -> PartyDetail:
    """For somebody who was entered twice. Registers keep the old id, which leads to the new one."""
    uow.authorise(UPDATE_PARTY)
    uow.lock("people")
    if party_id == into:
        raise AlreadyMerged
    source, target = _current(uow, party_id), _current(uow, into)
    if source.membership_id is not None:
        if target.membership_id is not None:
            raise BothSignIn
        moved = source.membership_id
        source.membership_id = None
        uow.session.flush()
        target.membership_id = moved
    source.merged_into = target.id
    uow.session.execute(
        update(Party)
        .where(Party.society_id == uow.society_id, Party.merged_into == source.id)
        .values(merged_into=target.id)
    )
    known = {contact.value_hash for contact in _contacts(uow, target.id)}
    for contact in _contacts(uow, source.id):
        if contact.value_hash in known:
            contact.removed_at = clock.now()
        else:
            contact.party_id = target.id
    uow.session.flush()
    _audit(uow, clock, source.id, "party.merged", {"merged_into": Change(None, str(into))}, reason)
    return _detail(uow, target)


# Phone numbers and addresses


def add_contact(
    uow: SocietyUnitOfWork, clock: Clock, vault: ContactVault, party_id: uuid.UUID, new: Contact
) -> PartyDetail:
    uow.authorise(UPDATE_PARTY)
    party, protected = _current(uow, party_id), vault.protect(new)
    if any(contact.value_hash == protected.hash for contact in _contacts(uow, party.id)):
        raise ContactKnown
    uow.session.add(_contact_point(uow, clock, party.id, protected))
    uow.session.flush()
    _audit(uow, clock, party.id, "contact.added", {new.kind: Change(None, "", sensitive=True)})
    return _detail(uow, party)


def _contact(uow: SocietyUnitOfWork, contact_id: uuid.UUID) -> ContactPoint:
    contact = get_row(uow, ContactPoint, contact_id, lock=True)
    if contact.removed_at is not None:
        raise NotFound
    return contact


def remove_contact(uow: SocietyUnitOfWork, clock: Clock, contact_id: uuid.UUID) -> None:
    uow.authorise(UPDATE_PARTY)
    contact = _contact(uow, contact_id)
    contact.removed_at = clock.now()
    _audit(
        uow,
        clock,
        contact.party_id,
        "contact.removed",
        {contact.kind: Change("", None, sensitive=True)},
    )


def reveal_contact(
    uow: SocietyUnitOfWork, clock: Clock, vault: ContactVault, contact_id: uuid.UUID
) -> str:
    """For the office's work. Every look at a private number leaves a record."""
    uow.authorise(READ_CONTACT)
    contact = _contact(uow, contact_id)
    _audit(uow, clock, contact.party_id, "contact.revealed")
    return vault.reveal(contact.value_encrypted)


def invite_party(uow: SocietyUnitOfWork, clock: Clock, contact_id: uuid.UUID) -> None:
    """Offers a login to somebody in the register. Accepting it links the two."""
    uow.authorise(INVITE)
    contact = _contact(uow, contact_id)
    party = _current(uow, contact.party_id)
    invitation = invite_known(
        uow,
        clock,
        party.display_name,
        ProtectedContact(ContactKind(contact.kind), contact.value_hash, contact.value_encrypted),
    )
    uow.session.flush()
    party.invitation_id = invitation.id


def link_joined_person(
    uow: SocietyUnitOfWork, clock: Clock, *, invitation_id: uuid.UUID, membership_id: uuid.UUID
) -> None:
    """Runs when somebody accepts an invitation. See `access.Joined`."""
    party = uow.session.scalar(
        select(Party)
        .where(
            Party.society_id == uow.society_id,
            Party.invitation_id == invitation_id,
            Party.merged_into.is_(None),
        )
        .with_for_update()
    )
    if party is None or party.membership_id == membership_id:
        return
    other = uow.session.scalar(
        select(Party.id).where(
            Party.society_id == uow.society_id, Party.membership_id == membership_id
        )
    )
    if other is not None:
        raise AlreadyLinked
    # A number may have gone to a stranger. Once that membership has ended, the right person can
    # take over.
    if party.membership_id is not None and open_membership_ids(uow, [party.membership_id]):
        raise AlreadyLinked
    party.membership_id = membership_id
    _audit(uow, clock, party.id, "party.linked")


# Documents that somebody has seen


def record_document(
    uow: SocietyUnitOfWork, clock: Clock, party_id: uuid.UUID, kind: DocumentKind, last_four: str
) -> PartyDetail:
    uow.authorise(RECORD_DOCUMENT)
    party = _current(uow, party_id)
    uow.session.add(
        IdentityDocumentRef(
            id=new_id(),
            society_id=uow.society_id,
            party_id=party.id,
            kind=kind,
            last_four=last_four,
            verified_at=clock.now(),
            verified_by=uow.context.actor.user_id,
        )
    )
    uow.session.flush()
    _audit(uow, clock, party.id, "document.verified", {"kind": Change(None, kind)})
    return _detail(uow, party)


# The signed-in person's own record


def read_own_record(uow: SocietyUnitOfWork) -> PartyDetail | None:
    """None when the society has no entry for this person in its register."""
    uow.authorise(OWN_RECORD)
    party = _own(uow)
    return PartyDetail(party, _contacts(uow, party.id), signs_in=True) if party else None


def _own(uow: SocietyUnitOfWork) -> Party | None:
    membership_id = my_membership_id(uow)
    if membership_id is None:
        return None
    return uow.session.scalar(
        select(Party).where(
            Party.society_id == uow.society_id, Party.membership_id == membership_id
        )
    )


def share_contact(
    uow: SocietyUnitOfWork, clock: Clock, contact_id: uuid.UUID, visibility: Visibility
) -> ContactPoint:
    """Only the person decides who sees the number."""
    uow.authorise(OWN_RECORD)
    party, contact = _own(uow), _contact(uow, contact_id)
    if party is None or contact.party_id != party.id:
        raise NotFound
    changed = apply(contact, {"visibility": visibility})
    if changed:
        shared = visibility is not Visibility.PRIVATE
        decision = ConsentDecision.GIVEN if shared else ConsentDecision.WITHDRAWN
        purpose = ConsentPurpose.CONTACT_SHARING
        record_consent(uow, clock, purpose, decision, SHARING_WORDING, contact.id)
    _audit(uow, clock, party.id, "contact.shared", text_changes(changed))
    return contact


# For other modules


def party_ids_of(
    session: Session, society_id: uuid.UUID, membership_id: uuid.UUID
) -> list[uuid.UUID]:
    """The person's record, and the records that were joined to it."""
    party_id = session.scalar(
        select(Party.id).where(Party.society_id == society_id, Party.membership_id == membership_id)
    )
    return sorted(all_ids_of(session, society_id, [party_id])) if party_id else []


def all_ids_of(
    session: Session, society_id: uuid.UUID, ids: Collection[uuid.UUID]
) -> set[uuid.UUID]:
    """Every id under which the registers may know these parties."""
    in_use = func.coalesce(Party.merged_into, Party.id)
    asked = select(in_use).where(Party.society_id == society_id, Party.id.in_(ids))
    return set(
        session.scalars(select(Party.id).where(Party.society_id == society_id, in_use.in_(asked)))
    )


def my_party_ids(uow: SocietyUnitOfWork) -> list[uuid.UUID]:
    membership_id = my_membership_id(uow)
    return party_ids_of(uow.session, uow.society_id, membership_id) if membership_id else []


def require_parties(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> None:
    """Refuses unknown records, and those that were joined to another."""
    found = uow.session.execute(
        select(Party.id, Party.merged_into).where(
            Party.society_id == uow.society_id, Party.id.in_(ids)
        )
    ).all()
    if len(found) < len(set(ids)):
        raise NotFound
    if any(row.merged_into for row in found):
        raise AlreadyMerged


def known_party_ids(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Those among them that are in the register and in use."""
    return set(
        uow.session.scalars(
            select(Party.id).where(
                Party.society_id == uow.society_id, Party.id.in_(ids), Party.merged_into.is_(None)
            )
        )
    )


@dataclass(frozen=True)
class KnownParty:
    """`id` is the record in use now, which differs from the one asked for after a merge."""

    id: uuid.UUID
    display_name: str
    kind: str
    membership_id: uuid.UUID | None


def known_parties(
    uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, KnownParty]:
    """An id that nobody has is left out."""
    if not ids:
        return {}
    rows = {
        row.id: row
        for row in uow.session.scalars(
            select(Party).where(
                Party.society_id == uow.society_id,
                or_(
                    Party.id.in_(ids),
                    Party.id.in_(
                        select(Party.merged_into).where(
                            Party.society_id == uow.society_id, Party.id.in_(ids)
                        )
                    ),
                ),
            )
        )
    }
    found = {}
    for party_id in rows.keys() & set(ids):
        row = rows[rows[party_id].merged_into or party_id]
        found[party_id] = KnownParty(row.id, row.display_name, row.kind, row.membership_id)
    return found


def who_sign_in(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Those among them who are members of the society today, under the ids asked for."""
    people = known_parties(uow, ids)
    linked = {one.membership_id for one in people.values() if one.membership_id}
    present = open_membership_ids(uow, linked)
    return {party_id for party_id, one in people.items() if one.membership_id in present}


def accounts_of_parties(uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """The user accounts of those among them who sign in, for telling them something."""
    return set(account_by_party(uow, ids).values())


def account_by_party(
    uow: SocietyUnitOfWork, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """The same for each of them. Without whoever acts for them."""
    linked = {
        party_id: one.membership_id
        for party_id, one in known_parties(uow, ids).items()
        if one.membership_id
    }
    accounts = accounts_of(uow, set(linked.values()))
    return {
        party_id: accounts[membership_id]
        for party_id, membership_id in linked.items()
        if membership_id in accounts
    }


def find_by_contacts(
    uow: SocietyUnitOfWork, hashes: Collection[str]
) -> dict[tuple[str, str], uuid.UUID]:
    """Records in use, by contact and name. The import uses it to recognise a person."""
    rows = uow.session.execute(
        select(ContactPoint.value_hash, Party.sort_key, Party.id)
        .join(
            Party,
            (Party.society_id == ContactPoint.society_id) & (Party.id == ContactPoint.party_id),
        )
        .where(
            ContactPoint.society_id == uow.society_id,
            ContactPoint.value_hash.in_(hashes),
            ContactPoint.removed_at.is_(None),
        )
    )
    return {(row.value_hash, row.sort_key): row.id for row in rows}


def _audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    party_id: uuid.UUID,
    what: str,
    changes: Mapping[str, Change] | None = None,
    reason: str | None = None,
) -> None:
    record_audit(
        uow,
        clock,
        action=f"people.{what}",
        object_type="people.party",
        object_id=party_id,
        changes=changes,
        reason=reason,
    )
