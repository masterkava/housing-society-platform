"""Who owns a flat, and since when."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid, NotFound
from app.core.records import dated, end_row, get_row
from app.modules.property.application.common import (
    UPDATE_REGISTER,
    LaterRecord,
    audit,
    check_parties,
    refuse_own,
)
from app.modules.property.domain.register import LegalBasis, Share, SharesWrong, check_shares
from app.modules.property.infrastructure.tables import OwnershipShare, OwnershipTenure
from app.modules.society.public import current_unit
from app.shared.identifiers import new_id


@dataclass(frozen=True)
class NewOwnership:
    owners: Sequence[Share]
    primary_party_id: uuid.UUID
    # Unknown only for the first entry of a flat.
    since: date | None
    basis: LegalBasis
    document: str | None = None


def transfer_ownership(
    uow: SocietyUnitOfWork, clock: Clock, unit_id: uuid.UUID, new: NewOwnership
) -> OwnershipTenure:
    """Closes the present ownership on that day and opens the new one. Whoever lives there stays."""
    uow.authorise(UPDATE_REGISTER)
    current_unit(uow, unit_id, lock=True)
    check_parties(uow, {share.party_id for share in new.owners})
    earlier = _rows(uow, unit_id)
    if earlier and new.since is None:
        raise Invalid(fields=[FieldError("body.since", "date_needed", "Since when?")])
    if any(
        row.period.lower is not None and new.since is not None and row.period.lower >= new.since
        for row in earlier
    ):
        raise LaterRecord
    for row in earlier:
        if row.period.upper is None and new.since is not None:
            refuse_own(uow, owner_ids(uow, row.id))
            end_row(clock, row, new.since, "body.since")
    uow.session.flush()
    row = insert_ownership(uow, clock, unit_id, new)
    audit(
        uow,
        clock,
        "ownership.transferred" if earlier else "ownership.recorded",
        unit_id,
        {"since": str(new.since) if new.since else None, "basis": new.basis},
    )
    return row


def correct_ownership(
    uow: SocietyUnitOfWork, clock: Clock, tenure_id: uuid.UUID, new: NewOwnership, reason: str
) -> OwnershipTenure:
    """Replaces a wrong entry. The wrong one is kept and marked."""
    uow.authorise(UPDATE_REGISTER)
    wrong = get_row(uow, OwnershipTenure, tenure_id, lock=True)
    if wrong.superseded_at is not None:
        raise NotFound
    current_unit(uow, wrong.unit_id, lock=True)
    check_parties(uow, {share.party_id for share in new.owners})
    refuse_own(uow, owner_ids(uow, wrong.id))
    until = wrong.period.upper
    if new.since is not None and until is not None and new.since >= until:
        raise Invalid(fields=[FieldError("body.since", "after_end", "Choose an earlier day")])
    if uow.session.scalar(
        select(OwnershipTenure.id)
        .where(
            OwnershipTenure.society_id == uow.society_id,
            OwnershipTenure.unit_id == wrong.unit_id,
            OwnershipTenure.id != wrong.id,
            OwnershipTenure.superseded_at.is_(None),
            OwnershipTenure.period.overlaps(Range(new.since, until)),
        )
        .limit(1)
    ):
        raise Invalid(fields=[FieldError("body.since", "overlaps", "Somebody else owned it then")])
    wrong.superseded_at = clock.now()
    uow.session.flush()
    row = insert_ownership(uow, clock, wrong.unit_id, new, until)
    audit(uow, clock, "ownership.corrected", wrong.unit_id, {"basis": new.basis}, reason)
    return row


def insert_ownership(
    uow: SocietyUnitOfWork,
    clock: Clock,
    unit_id: uuid.UUID,
    new: NewOwnership,
    until: date | None = None,
) -> OwnershipTenure:
    """Without a check of its own, for the register import."""
    try:
        stated = check_shares(new.owners)
    except SharesWrong as error:
        raise Invalid(fields=[FieldError("body.owners", "shares_total", str(error))]) from error
    people = [share.party_id for share in new.owners]
    if len(set(people)) < len(people):
        raise Invalid(fields=[FieldError("body.owners", "person_twice", "Name everybody once")])
    if new.primary_party_id not in people:
        raise Invalid(
            fields=[FieldError("body.primary_party_id", "not_an_owner", "Choose an owner")]
        )
    row = OwnershipTenure(
        **dated(uow, clock, new.since, until),
        unit_id=unit_id,
        basis=new.basis,
        document=new.document,
        shares_stated=stated,
        primary_party_id=new.primary_party_id,
    )
    uow.session.add(row)
    uow.session.flush()
    uow.session.add_all(
        OwnershipShare(
            id=new_id(),
            society_id=uow.society_id,
            tenure_id=row.id,
            party_id=share.party_id,
            position=position,
            numerator=share.numerator,
            denominator=share.denominator,
        )
        for position, share in enumerate(new.owners, 1)
    )
    uow.session.flush()
    return row


def _rows(uow: SocietyUnitOfWork, unit_id: uuid.UUID) -> Sequence[OwnershipTenure]:
    return uow.session.scalars(
        select(OwnershipTenure).where(
            OwnershipTenure.society_id == uow.society_id,
            OwnershipTenure.unit_id == unit_id,
            OwnershipTenure.superseded_at.is_(None),
        )
    ).all()


def owner_ids(uow: SocietyUnitOfWork, tenure_id: uuid.UUID) -> Sequence[uuid.UUID]:
    return uow.session.scalars(
        select(OwnershipShare.party_id)
        .where(OwnershipShare.society_id == uow.society_id, OwnershipShare.tenure_id == tenure_id)
        .order_by(OwnershipShare.position)
    ).all()
