"""People and organisations of one society, how to reach them, and who acts for whom."""

import uuid
from collections.abc import Sequence
from typing import Annotated

from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.core.fields import Cursor, Limit, Search
from app.core.http import ClockDep, in_society, problem_responses, society_router
from app.modules.access.public import INVITE, VaultDep
from app.modules.identity.public import Contact, ContactVault, NotAContact
from app.modules.people.api.schemas import (
    ContactInput,
    ContactView,
    DocumentInput,
    DocumentView,
    MergeInput,
    OwnRecordView,
    PartyChange,
    PartyInput,
    PartyPage,
    PartySummary,
    PartyView,
    ReasonInput,
    RepresentationInput,
    RepresentationPage,
    RepresentationView,
    RevealedContact,
    ShareInput,
)
from app.modules.people.application.parties import (
    OWN_RECORD,
    READ_CONTACT,
    READ_NAMES,
    READ_PARTY,
    RECORD_DOCUMENT,
    UPDATE_PARTY,
    NewParty,
    PartyDetail,
    add_contact,
    add_party,
    change_party,
    invite_party,
    known_parties,
    list_parties,
    merge_parties,
    read_own_record,
    read_party,
    record_document,
    remove_contact,
    reveal_contact,
    share_contact,
)
from app.modules.people.application.representations import (
    DECIDE_REPRESENTATION,
    PROPOSE_REPRESENTATION,
    READ_REPRESENTATIONS,
    NewRepresentation,
    decide_representation,
    end_representation,
    list_representations,
    propose_representation,
)
from app.modules.people.domain.people import Visibility
from app.modules.people.infrastructure.tables import ContactPoint, Representation
from app.shared.pagination import DEFAULT_PAGE_SIZE

router = society_router("people")
CONFLICT = problem_responses(409)


def _contact(contact: ContactPoint, vault: ContactVault, *, own: bool = False) -> ContactView:
    shared = own or contact.visibility != Visibility.PRIVATE
    return ContactView(
        id=contact.id,
        kind=contact.kind,
        hint=vault.hint(contact.kind, contact.value_encrypted),
        value=vault.reveal(contact.value_encrypted) if shared else None,
        visibility=contact.visibility,
    )


def _party(uow: SocietyUnitOfWork, detail: PartyDetail, vault: ContactVault) -> PartyView:
    documents = detail.documents if uow.may(READ_CONTACT) else []
    return PartyView(
        **PartySummary.model_validate(detail.party).model_dump(),
        version=detail.party.version,
        merged_into=detail.party.merged_into,
        signs_in=detail.signs_in,
        contacts=[_contact(contact, vault) for contact in detail.contacts],
        documents=[DocumentView.model_validate(document) for document in documents],
    )


def _parse(contact: ContactInput, field: str) -> Contact:
    try:
        return Contact.parse(contact.kind, contact.value)
    except NotAContact as error:
        raise Invalid(fields=[FieldError(field, f"{contact.kind}_invalid", str(error))]) from error


@router.get("/parties", operation_id="listParties", summary="Names in the society's register")
def get_parties(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_NAMES)],
    q: Search = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> PartyPage:
    page = list_parties(uow, search=q, limit=limit, cursor=cursor)
    return PartyPage(
        items=[PartySummary.model_validate(row) for row in page.items],
        next_cursor=page.next_cursor,
    )


@router.post(
    "/parties",
    status_code=201,
    operation_id="createParty",
    summary="Add a person or an organisation",
    responses=CONFLICT,
)
def post_party(
    uow: Annotated[SocietyUnitOfWork, in_society(UPDATE_PARTY)],
    vault: VaultDep,
    clock: ClockDep,
    body: PartyInput,
) -> PartyView:
    contacts = [
        vault.protect(_parse(contact, f"body.contacts.{position}.value"))
        for position, contact in enumerate(body.contacts)
    ]
    return _party(
        uow, add_party(uow, clock, NewParty(body.display_name, body.kind, contacts)), vault
    )


@router.get("/parties/{party_id}", operation_id="getParty", summary="One person or organisation")
def get_party(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_PARTY)], vault: VaultDep, party_id: uuid.UUID
) -> PartyView:
    return _party(uow, read_party(uow, party_id), vault)


@router.put(
    "/parties/{party_id}",
    operation_id="updateParty",
    summary="Correct the name",
    responses=CONFLICT,
)
def put_party(
    uow: Annotated[SocietyUnitOfWork, in_society(UPDATE_PARTY)],
    vault: VaultDep,
    clock: ClockDep,
    party_id: uuid.UUID,
    body: PartyChange,
) -> PartyView:
    values = body.model_dump(exclude={"version"})
    return _party(uow, change_party(uow, clock, party_id, body.version, values), vault)


@router.post(
    "/parties/{party_id}/merge",
    operation_id="mergeParty",
    summary="Join this record to another one of the same person",
    responses=CONFLICT,
)
def post_merge(
    uow: Annotated[SocietyUnitOfWork, in_society(UPDATE_PARTY)],
    vault: VaultDep,
    clock: ClockDep,
    party_id: uuid.UUID,
    body: MergeInput,
) -> PartyView:
    return _party(uow, merge_parties(uow, clock, party_id, body.into, body.reason), vault)


@router.post(
    "/parties/{party_id}/contact-points",
    status_code=201,
    operation_id="addContactPoint",
    summary="Add a phone number or email address",
    responses=CONFLICT,
)
def post_contact(
    uow: Annotated[SocietyUnitOfWork, in_society(UPDATE_PARTY)],
    vault: VaultDep,
    clock: ClockDep,
    party_id: uuid.UUID,
    body: ContactInput,
) -> PartyView:
    contact = _parse(body, "body.value")
    return _party(uow, add_contact(uow, clock, vault, party_id, contact), vault)


@router.post(
    "/parties/{party_id}/identity-documents",
    status_code=201,
    operation_id="recordIdentityDocument",
    summary="Record that you have seen a document. The number is not kept",
    responses=CONFLICT,
)
def post_document(
    uow: Annotated[SocietyUnitOfWork, in_society(RECORD_DOCUMENT)],
    vault: VaultDep,
    clock: ClockDep,
    party_id: uuid.UUID,
    body: DocumentInput,
) -> PartyView:
    return _party(uow, record_document(uow, clock, party_id, body.kind, body.last_four), vault)


@router.post(
    "/contact-points/{contact_id}/remove",
    status_code=204,
    operation_id="removeContactPoint",
    summary="Remove a phone number or email address",
)
def post_remove_contact(
    uow: Annotated[SocietyUnitOfWork, in_society(UPDATE_PARTY)],
    clock: ClockDep,
    contact_id: uuid.UUID,
) -> None:
    remove_contact(uow, clock, contact_id)


@router.post(
    "/contact-points/{contact_id}/reveal",
    operation_id="revealContactPoint",
    summary="See a private number or address. This is recorded",
)
def post_reveal_contact(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_CONTACT)],
    vault: VaultDep,
    clock: ClockDep,
    contact_id: uuid.UUID,
) -> RevealedContact:
    return RevealedContact(value=reveal_contact(uow, clock, vault, contact_id))


@router.post(
    "/contact-points/{contact_id}/invite",
    status_code=204,
    operation_id="inviteParty",
    summary="Offer this person access to the app",
    responses=CONFLICT,
)
def post_invite_party(
    uow: Annotated[SocietyUnitOfWork, in_society(INVITE)], clock: ClockDep, contact_id: uuid.UUID
) -> None:
    invite_party(uow, clock, contact_id)


def _representations(
    uow: SocietyUnitOfWork, rows: Sequence[Representation]
) -> list[RepresentationView]:
    names = known_parties(
        uow, {party for row in rows for party in (row.representative_id, row.represented_id)}
    )
    return [
        RepresentationView(
            id=row.id,
            representative=PartySummary.model_validate(names[row.representative_id]),
            represented=PartySummary.model_validate(names[row.represented_id]),
            basis=row.basis,
            powers=row.powers,
            document=row.document,
            valid_from=row.period.lower,
            valid_until=row.period.upper,
            status=row.status,
            proposed_at=row.proposed_at,
        )
        for row in rows
    ]


@router.get("/representations", operation_id="listRepresentations", summary="Who may act for whom")
def get_representations(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_REPRESENTATIONS)],
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> RepresentationPage:
    page = list_representations(uow, limit=limit, cursor=cursor)
    return RepresentationPage(items=_representations(uow, page.items), next_cursor=page.next_cursor)


@router.post(
    "/representations",
    status_code=201,
    operation_id="proposeRepresentation",
    summary="Record that somebody may act for somebody else. The Secretary confirms it",
    responses=CONFLICT,
)
def post_representation(
    uow: Annotated[SocietyUnitOfWork, in_society(PROPOSE_REPRESENTATION)],
    clock: ClockDep,
    body: RepresentationInput,
) -> RepresentationView:
    row = propose_representation(uow, clock, NewRepresentation(**body.model_dump()))
    return _representations(uow, [row])[0]


@router.post(
    "/representations/{representation_id}/approve",
    operation_id="approveRepresentation",
    summary="Confirm it after checking the document",
    responses=CONFLICT,
)
def post_approve_representation(
    uow: Annotated[SocietyUnitOfWork, in_society(DECIDE_REPRESENTATION)],
    clock: ClockDep,
    representation_id: uuid.UUID,
    body: ReasonInput,
) -> RepresentationView:
    row = decide_representation(uow, clock, representation_id, approve=True, reason=body.reason)
    return _representations(uow, [row])[0]


@router.post(
    "/representations/{representation_id}/reject",
    operation_id="rejectRepresentation",
    summary="Refuse it",
    responses=CONFLICT,
)
def post_reject_representation(
    uow: Annotated[SocietyUnitOfWork, in_society(DECIDE_REPRESENTATION)],
    clock: ClockDep,
    representation_id: uuid.UUID,
    body: ReasonInput,
) -> RepresentationView:
    row = decide_representation(uow, clock, representation_id, approve=False, reason=body.reason)
    return _representations(uow, [row])[0]


@router.post(
    "/representations/{representation_id}/end",
    operation_id="endRepresentation",
    summary="End it, or withdraw it before it is confirmed",
    responses=CONFLICT,
)
def post_end_representation(
    uow: Annotated[SocietyUnitOfWork, in_society(PROPOSE_REPRESENTATION)],
    clock: ClockDep,
    representation_id: uuid.UUID,
    body: ReasonInput,
) -> RepresentationView:
    row = end_representation(uow, clock, representation_id, body.reason)
    return _representations(uow, [row])[0]


@router.get(
    "/my-record", operation_id="getOwnRecord", summary="What this society has recorded about you"
)
def get_own_record(
    uow: Annotated[SocietyUnitOfWork, in_society(OWN_RECORD)], vault: VaultDep
) -> OwnRecordView:
    own = read_own_record(uow)
    return OwnRecordView(
        party=PartySummary.model_validate(own.party) if own else None,
        contacts=[_contact(row, vault, own=True) for row in own.contacts] if own else [],
    )


@router.put(
    "/my-contact-points/{contact_id}",
    operation_id="shareContactPoint",
    summary="Decide who may see your number or address",
)
def put_share(
    uow: Annotated[SocietyUnitOfWork, in_society(OWN_RECORD)],
    vault: VaultDep,
    clock: ClockDep,
    contact_id: uuid.UUID,
    body: ShareInput,
) -> ContactView:
    return _contact(share_contact(uow, clock, contact_id, body.visibility), vault, own=True)
