"""The register of members and the list of members, as a cooperative society has to keep them."""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select

from app.core.database import SocietyUnitOfWork
from app.core.records import holds_on
from app.modules.people.public import KnownParty, known_parties
from app.modules.property.application.members import READ_MEMBERS
from app.modules.property.infrastructure.tables import (
    MemberRecord,
    ShareCertificate,
    ShareCertificateHolder,
)
from app.modules.society.public import KnownUnit, known_units


@dataclass(frozen=True)
class Members:
    members: Sequence[MemberRecord]
    people: Mapping[uuid.UUID, KnownParty]
    units: Mapping[uuid.UUID, KnownUnit]


@dataclass(frozen=True)
class MemberRegister(Members):
    certificates: Mapping[uuid.UUID, Sequence[tuple[ShareCertificate, Sequence[uuid.UUID]]]]

    def held_by(self, row: MemberRecord) -> list[tuple[ShareCertificate, Sequence[uuid.UUID]]]:
        """Of this flat, that name this person. Two records of one person may have been joined, so
        the id in use now decides."""
        holder = self.people[row.party_id].id
        return [
            (one, holders)
            for one, holders in self.certificates.get(row.unit_id, ())
            if holder in {self.people[each].id for each in holders}
        ]


def member_register(uow: SocietyUnitOfWork) -> MemberRegister:
    """Everybody who ever was a member, in the order of the register. Mistakes are left out."""
    uow.authorise(READ_MEMBERS)
    rows = uow.session.scalars(
        select(MemberRecord)
        .where(MemberRecord.society_id == uow.society_id, MemberRecord.superseded_at.is_(None))
        .order_by(MemberRecord.sort_key, MemberRecord.id)
    ).all()
    holders: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for row in uow.session.scalars(
        select(ShareCertificateHolder)
        .where(ShareCertificateHolder.society_id == uow.society_id)
        .order_by(ShareCertificateHolder.position)
    ):
        holders[row.certificate_id].append(row.party_id)
    certificates: dict[uuid.UUID, list[tuple[ShareCertificate, Sequence[uuid.UUID]]]] = defaultdict(
        list
    )
    for one in uow.session.scalars(
        select(ShareCertificate)
        .where(
            ShareCertificate.society_id == uow.society_id,
            ShareCertificate.superseded_at.is_(None),
        )
        .order_by(ShareCertificate.period, ShareCertificate.id)
    ):
        certificates[one.unit_id].append((one, holders[one.id]))
    party_ids = {row.party_id for row in rows}.union(*holders.values())
    return MemberRegister(
        rows,
        known_parties(uow, party_ids),
        known_units(uow, {row.unit_id for row in rows}),
        certificates,
    )


def member_list(uow: SocietyUnitOfWork, as_of: date) -> Members:
    """The members of one day."""
    uow.authorise(READ_MEMBERS)
    rows = uow.session.scalars(
        select(MemberRecord)
        .where(holds_on(MemberRecord, uow.society_id, as_of))
        .order_by(MemberRecord.sort_key, MemberRecord.id)
    ).all()
    return Members(
        rows,
        known_parties(uow, {row.party_id for row in rows}),
        known_units(uow, {row.unit_id for row in rows}),
    )
