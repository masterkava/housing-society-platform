"""The member register and the share certificates."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select, tuple_

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid, NotFound
from app.core.paging import key_from_cursor
from app.core.records import dated, end_row, get_row, not_over
from app.modules.platform.public import MemberClass
from app.modules.property.application.common import audit, check_parties, refuse_own
from app.modules.property.domain.register import CertificateEnd
from app.modules.property.infrastructure.tables import (
    MemberRecord,
    ShareCertificate,
    ShareCertificateHolder,
)
from app.modules.society.public import current_jurisdiction, current_unit
from app.shared.dates import india_date
from app.shared.identifiers import new_id
from app.shared.labels import sort_key
from app.shared.pagination import Page, encode_key_cursor

READ_MEMBERS = "property.member.read"
MANAGE_MEMBERS = "property.member.manage"


class PlaceTaken(Conflict):
    code = "property.holder_order_taken"
    title = "Another member of this flat has this place"


class CertificateKnown(Conflict):
    code = "property.certificate_known"
    title = "This certificate number is in use"


class NoCertificates(Conflict):
    code = "property.no_certificates"
    title = "This kind of society does not issue share certificates"


@dataclass(frozen=True)
class NewMember:
    party_id: uuid.UUID
    member_class: MemberClass
    register_number: str
    holder_order: int
    since: date | None


@dataclass(frozen=True)
class NewCertificate:
    number: str
    shares: int
    holders: Sequence[uuid.UUID]
    since: date | None
    first_share: int | None = None
    last_share: int | None = None


def list_members(
    uow: SocietyUnitOfWork, clock: Clock, *, limit: int, cursor: str | None = None
) -> Page[MemberRecord]:
    """Present members in the order of the register."""
    uow.authorise(READ_MEMBERS)
    query = select(MemberRecord).where(
        not_over(MemberRecord, uow.society_id, india_date(clock.now()))
    )
    if cursor is not None:
        query = query.where(
            tuple_(MemberRecord.sort_key, MemberRecord.id) > key_from_cursor(cursor)
        )
    rows = uow.session.scalars(
        query.order_by(MemberRecord.sort_key, MemberRecord.id).limit(limit + 1)
    ).all()
    page = rows[:limit]
    last = page[-1] if len(rows) > limit else None
    return Page(page, encode_key_cursor(last.sort_key, last.id) if last else None)


def admit_member(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: NewMember
) -> MemberRecord:
    uow.authorise(MANAGE_MEMBERS)
    current_unit(uow, unit_id, lock=True)
    check_parties(uow, [new.party_id])
    row = insert_member(uow, clock, unit_id, new)
    audit(uow, clock, "member.admitted", unit_id, {"class": new.member_class})
    return row


def insert_member(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: NewMember
) -> MemberRecord:
    """Without a check of its own, for the register import."""
    if new.member_class not in current_jurisdiction(uow).member_classes:
        raise Invalid(
            fields=[FieldError("body.member_class", "class_unknown", "Not used in this society")]
        )
    values = dated(uow, clock, new.since)
    if uow.session.scalar(
        select(MemberRecord.id)
        .where(
            MemberRecord.society_id == uow.society_id,
            MemberRecord.unit_id == unit_id,
            MemberRecord.holder_order == new.holder_order,
            MemberRecord.superseded_at.is_(None),
            MemberRecord.period.overlaps(values["period"]),
        )
        .limit(1)
    ):
        raise PlaceTaken
    row = MemberRecord(
        **values,
        unit_id=unit_id,
        party_id=new.party_id,
        class_=new.member_class,
        register_number=new.register_number,
        # Joint holders share a number, so their order comes next.
        sort_key=f"{sort_key(new.register_number)} {new.holder_order:03}",
        holder_order=new.holder_order,
    )
    uow.session.add(row)
    uow.session.flush()
    return row


def end_member(
    uow: SocietyUnitOfWork, clock: Clock, record_id: uuid.UUID, day: date, reason: str
) -> MemberRecord:
    uow.authorise(MANAGE_MEMBERS)
    row = get_row(uow, MemberRecord, record_id, lock=True)
    if row.superseded_at is not None or row.period.upper is not None:
        raise NotFound
    refuse_own(uow, [row.party_id])
    end_row(clock, row, day)
    row.end_reason = reason
    audit(uow, clock, "member.ceased", row.unit_id, {"on": str(day)}, reason)
    return row


def issue_certificate(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: NewCertificate
) -> ShareCertificate:
    uow.authorise(MANAGE_MEMBERS)
    current_unit(uow, unit_id, lock=True)
    check_parties(uow, set(new.holders))
    row = insert_certificate(uow, clock, unit_id, new)
    audit(uow, clock, "certificate.issued", unit_id, {"number": new.number})
    return row


def insert_certificate(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: NewCertificate
) -> ShareCertificate:
    """Without a check of its own, for the register import."""
    if not current_jurisdiction(uow).issues_share_certificates:
        raise NoCertificates
    if len(set(new.holders)) < len(new.holders):
        raise Invalid(fields=[FieldError("body.holders", "person_twice", "Name everybody once")])
    numbers = (new.first_share, new.last_share)
    if numbers != (None, None) and (
        None in numbers or (new.last_share or 0) - (new.first_share or 0) + 1 != new.shares
    ):
        raise Invalid(
            fields=[
                FieldError("body.last_share", "share_numbers", "The numbers do not fit the count")
            ]
        )
    values = dated(uow, clock, new.since)
    uow.lock("share_certificates")
    if uow.session.scalar(
        select(ShareCertificate.id)
        .where(
            ShareCertificate.society_id == uow.society_id,
            ShareCertificate.number == new.number,
            ShareCertificate.superseded_at.is_(None),
            ShareCertificate.period.overlaps(values["period"]),
        )
        .limit(1)
    ):
        raise CertificateKnown
    row = ShareCertificate(
        **values,
        unit_id=unit_id,
        number=new.number,
        shares=new.shares,
        first_share=new.first_share,
        last_share=new.last_share,
    )
    uow.session.add(row)
    uow.session.flush()
    uow.session.add_all(
        ShareCertificateHolder(
            id=new_id(),
            society_id=uow.society_id,
            certificate_id=row.id,
            position=position,
            party_id=party_id,
        )
        for position, party_id in enumerate(new.holders, 1)
    )
    uow.session.flush()
    return row


def end_certificate(
    uow: SocietyUnitOfWork,
    clock: Clock,
    certificate_id: uuid.UUID,
    day: date,
    ended_as: CertificateEnd,
    reason: str,
) -> ShareCertificate:
    """A transfer ends the certificate. A new one is issued to the new holders."""
    uow.authorise(MANAGE_MEMBERS)
    row = get_row(uow, ShareCertificate, certificate_id, lock=True)
    if row.superseded_at is not None or row.period.upper is not None:
        raise NotFound
    end_row(clock, row, day)
    row.ended_as, row.end_reason = ended_as, reason
    audit(uow, clock, "certificate.ended", row.unit_id, {"as": ended_as}, reason)
    return row
