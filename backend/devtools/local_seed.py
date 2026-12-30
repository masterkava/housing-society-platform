"""Synthetic people and societies for local work.

Sign-in and access are real. Only the way these rows get here is short: nobody had to be invited.
This package is not copied into the container image, so it cannot reach staging or production.
"""

import uuid
from datetime import date, datetime

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range

from app.core.access import DenyAll
from app.core.clock import SystemClock
from app.core.config import ApiSettings
from app.core.context import SYSTEM, SocietyContext
from app.core.database import Database, SocietyUnitOfWork
from app.entrypoints.api import build_identity
from app.entrypoints.composition import build_vault
from app.modules.access.domain.catalogue import OFFICES
from app.modules.access.infrastructure.tables import RoleAssignment, SocietyMembership
from app.modules.access.public import RoleKey
from app.modules.committee.infrastructure.tables import OfficeHolding, Term
from app.modules.identity.application.sign_in import set_contact
from app.modules.identity.domain.contact import Contact, ContactKind
from app.modules.identity.infrastructure.tables import UserAccount
from app.modules.people.infrastructure.tables import Party
from app.modules.platform.application.staff import add_staff
from app.modules.platform.application.staff_access import find_staff
from app.modules.platform.infrastructure.tables import SocietyRegistration
from devtools.local_books import keep_example_books
from devtools.local_complaints import keep_example_complaints
from devtools.local_contracts import keep_example_contracts
from devtools.local_documents import keep_example_documents
from devtools.local_files import LocalFiles
from devtools.local_gate import keep_example_gate
from devtools.local_members import keep_example_members
from devtools.local_notices import put_up_example_notices
from devtools.local_staff_issuer import STAFF

GREEN_PARK = uuid.UUID("01900000-0000-7000-8000-00000000000a")
LAKE_VIEW = uuid.UUID("01900000-0000-7000-8000-00000000000b")
ASHA = uuid.UUID("01900000-0000-7000-8000-000000000001")
BIMAL = uuid.UUID("01900000-0000-7000-8000-000000000002")
CHITRA = uuid.UUID("01900000-0000-7000-8000-000000000003")
DEVAN = uuid.UUID("01900000-0000-7000-8000-000000000004")
ESHA = uuid.UUID("01900000-0000-7000-8000-000000000005")
FARAH = uuid.UUID("01900000-0000-7000-8000-000000000006")
GOPAL = uuid.UUID("01900000-0000-7000-8000-000000000007")
GANESH = uuid.UUID("01900000-0000-7000-8000-000000000008")
HEMA = uuid.UUID("01900000-0000-7000-8000-000000000009")

SOCIETIES = {GREEN_PARK: "Green Park", LAKE_VIEW: "Lake View"}
# Invented addresses in a domain that is reserved for examples.
PEOPLE = {
    ASHA: ("Asha", "asha@example.com"),
    BIMAL: ("Bimal", "bimal@example.com"),
    CHITRA: ("Chitra", "chitra@example.com"),
    DEVAN: ("Devan", "devan@example.com"),
    ESHA: ("Esha", "esha@example.com"),
    FARAH: ("Farah Khan", "farah@example.com"),
    GOPAL: ("Gopal", "gopal@example.com"),
    GANESH: ("Ganesh", "ganesh@example.com"),
    HEMA: ("Hema", "hema@example.com"),
}
ROLES = {
    GREEN_PARK: {
        ASHA: RoleKey.SOCIETY_ADMIN,
        CHITRA: RoleKey.TREASURER,
        DEVAN: RoleKey.CHAIRMAN,
        ESHA: RoleKey.ACCOUNTANT,
        HEMA: RoleKey.AUDITOR,
        GOPAL: RoleKey.SECURITY_GUARD,
        GANESH: RoleKey.SOCIETY_STAFF,
    },
    LAKE_VIEW: {
        ASHA: RoleKey.SOCIETY_ADMIN,
        BIMAL: RoleKey.SECRETARY,
        CHITRA: RoleKey.COMMITTEE_MEMBER,
    },
}


def seed(settings: ApiSettings, platform_database_url: str, files: LocalFiles) -> None:
    """May be run again. It adds what is missing."""
    now = SystemClock().now()
    platform, society_side, identity_side = (
        Database(url.get_secret_value(), process="seed", pool_size=1)
        for url in (
            SecretStr(platform_database_url),
            settings.database_url,
            settings.identity_database_url,
        )
    )
    identity = build_identity(settings, identity_side, SystemClock(), {}, _NoBreaches())
    with identity_side.transaction() as session:
        for user_id, (_, email) in PEOPLE.items():
            if session.get(UserAccount, user_id) is None:
                account = UserAccount(id=user_id, status="active", created_at=now, updated_at=now)
                set_contact(identity.services, account, Contact(ContactKind.EMAIL, email))
                session.add(account)
    with platform.transaction() as session:
        for subject, display_name, role in STAFF:
            if find_staff(session, subject) is None:
                add_staff(
                    session, SystemClock(), subject=subject, display_name=display_name, role=role
                )
        for society_id, name in SOCIETIES.items():
            if session.get(SocietyRegistration, society_id) is None:
                session.add(
                    SocietyRegistration(
                        society_id=society_id,
                        name=name,
                        organisation_type="cooperative_housing_society",
                        state_code="MH",
                        status="active",
                        creation_key=f"local-{name}",
                        version=1,
                        created_at=now,
                        updated_at=now,
                        activated_at=now,
                    )
                )
    for society_id, roles in ROLES.items():
        context = SocietyContext(society_id, SYSTEM, "local-seed")
        with society_side.society_transaction(context, DenyAll()) as uow:
            present = set(
                uow.session.scalars(
                    select(SocietyMembership.user_account_id).where(
                        SocietyMembership.society_id == society_id
                    )
                )
            )
            for user_id, role in roles.items():
                if user_id in present:
                    continue
                membership = SocietyMembership(
                    id=uuid.uuid7(),
                    society_id=society_id,
                    user_account_id=user_id,
                    display_name=PEOPLE[user_id][0],
                    started_at=now,
                )
                uow.session.add(membership)
                uow.session.flush()
                if role in OFFICES:
                    _put_in_office(uow, membership, role, now)
                    continue
                uow.session.add(
                    RoleAssignment(
                        id=uuid.uuid7(),
                        society_id=society_id,
                        membership_id=membership.id,
                        role=role,
                        status="active",
                        reason="local seed",
                        proposed_at=now,
                    )
                )
    keep_example_books(
        society_side,
        identity_side,
        SystemClock(),
        GREEN_PARK,
        {"accountant": ESHA, "treasurer": CHITRA, "chairman": DEVAN},
        build_vault(settings),
        lambda uow: _let_owner_in(uow, FARAH, now),
    )
    with society_side.society_transaction(
        SocietyContext(GREEN_PARK, SYSTEM, "local-seed"), DenyAll()
    ) as uow:
        keep_example_members(uow, SystemClock())
    put_up_example_notices(society_side, SystemClock(), GREEN_PARK, writer=ASHA, publisher=DEVAN)
    keep_example_contracts(society_side, SystemClock(), GREEN_PARK, ASHA)
    keep_example_documents(society_side, SystemClock(), files, GREEN_PARK, ASHA)
    keep_example_gate(
        society_side, SystemClock(), GREEN_PARK, guard=GOPAL, resident=PEOPLE[FARAH][0]
    )
    keep_example_complaints(
        society_side,
        SystemClock(),
        files,
        GREEN_PARK,
        {"office": ASHA, "resident": FARAH, "staff": GANESH},
    )
    for database in (platform, society_side, identity_side):
        database.close()


def _put_in_office(
    uow: SocietyUnitOfWork, membership: SocietyMembership, role: RoleKey, now: datetime
) -> None:
    edited = {"society_id": uow.society_id, "version": 1, "created_at": now, "updated_at": now}
    starts = date(2026, 4, 1)
    term_id = uow.session.scalar(select(Term.id).where(Term.society_id == uow.society_id))
    if term_id is None:
        term_id = uuid.uuid7()
        uow.session.add(Term(id=term_id, starts_on=starts, basis="election", **edited))
        uow.session.flush()
    party = Party(
        id=uuid.uuid7(),
        kind="person",
        display_name=membership.display_name,
        sort_key=membership.display_name.lower(),
        membership_id=membership.id,
        **edited,
    )
    uow.session.add(party)
    uow.session.flush()
    uow.session.add(
        OfficeHolding(
            id=uuid.uuid7(),
            society_id=uow.society_id,
            term_id=term_id,
            party_id=party.id,
            office=role,
            kind="elected",
            status="approved",
            reason="local seed",
            period=Range(starts, None),
            created_at=now,
        )
    )


def _let_owner_in(uow: SocietyUnitOfWork, user_id: uuid.UUID, now: datetime) -> None:
    """An owner of the example books signs in to the residents' app."""
    name = PEOPLE[user_id][0]
    party = uow.session.scalar(
        select(Party).where(
            Party.society_id == uow.society_id,
            Party.display_name == name,
            Party.membership_id.is_(None),
        )
    )
    if party is None:
        return
    membership = SocietyMembership(
        id=uuid.uuid7(),
        society_id=uow.society_id,
        user_account_id=user_id,
        display_name=name,
        started_at=now,
    )
    uow.session.add(membership)
    uow.session.flush()
    party.membership_id = membership.id


class _NoBreaches:
    def contains(self, password: str) -> bool:
        return False
