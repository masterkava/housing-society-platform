"""Puts an invented member register into one local society: each owner is a member and holds ten
shares, and one flat had another member before."""

import uuid
from datetime import date

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.records import created, end_row
from app.modules.people.infrastructure.tables import Party
from app.modules.platform.public import MemberClass
from app.modules.property.application.members import (
    NewCertificate,
    NewMember,
    insert_certificate,
    insert_member,
)
from app.modules.property.domain.register import CertificateEnd
from app.modules.property.infrastructure.tables import (
    MemberRecord,
    OwnershipTenure,
    ShareCertificate,
)
from app.modules.society.infrastructure.tables import Unit

FOUNDED = date(2008, 7, 1)
SOLD = date(2015, 4, 1)
FORMER = "Kiran Solanki"
SHARES = 10


def keep_example_members(uow: SocietyUnitOfWork, clock: Clock) -> None:
    """Does nothing if there are members already."""
    if uow.session.scalar(
        select(MemberRecord.id).where(MemberRecord.society_id == uow.society_id).limit(1)
    ):
        return
    former = Party(
        **created(uow, clock), kind="person", display_name=FORMER, sort_key=FORMER.lower()
    )
    uow.session.add(former)
    uow.session.flush()
    owners = uow.session.execute(
        select(Unit.id, OwnershipTenure.primary_party_id)
        .join(OwnershipTenure, OwnershipTenure.unit_id == Unit.id)
        .where(
            Unit.society_id == uow.society_id,
            OwnershipTenure.superseded_at.is_(None),
            OwnershipTenure.period.contains(SOLD),
        )
        .order_by(Unit.sort_key)
    ).all()

    def enter(
        number: int, unit: uuid.UUID, party: uuid.UUID, since: date, first: int
    ) -> tuple[MemberRecord, ShareCertificate]:
        member = NewMember(party, MemberClass.MEMBER, str(number), 1, since)
        last = first + SHARES - 1
        shares = NewCertificate(str(number), SHARES, [party], since, first, last)
        return (
            insert_member(uow, clock, unit, member),
            insert_certificate(uow, clock, unit, shares),
        )

    for place, (unit, party) in enumerate(owners):
        first = place * SHARES + 1
        if place:
            enter(place + 1, unit, party, FOUNDED, first)
            continue
        for row in enter(1, unit, former.id, FOUNDED, first):
            end_row(clock, row, SOLD)
            row.end_reason = "Flat sold"
            if isinstance(row, ShareCertificate):
                row.ended_as = CertificateEnd.TRANSFERRED
        enter(len(owners) + 1, unit, party, SOLD, first)
    uow.session.flush()
