"""The register of vendors, and where their money goes."""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError
from app.core.records import apply, created, get_row, touch
from app.modules.accounting.public import ZERO, SecondPersonNeeded
from app.modules.expenses.application.common import (
    APPROVE_BANK,
    MANAGE_VENDORS,
    PREPARE_PAYMENT,
    READ,
    NotOpen,
    audit,
    refuse,
    refuse_if,
    today,
)
from app.modules.expenses.application.items import all_vendors, items_left, names_of_vendors
from app.modules.expenses.application.policy import AlreadyProposed
from app.modules.expenses.domain.vendors import is_ifsc, is_pan, pan_of_gstin, tidy
from app.modules.expenses.domain.withholding import rules_on
from app.modules.expenses.infrastructure.tables import Vendor, VendorBank
from app.modules.identity.public import ContactVault, require_recent_second_factor
from app.modules.people.public import NewParty, PartyKind, insert_parties, known_party_ids


class AlreadyVendor(Conflict):
    code = "expenses.already_vendor"
    title = "This person or organisation is a vendor already"


@dataclass(frozen=True)
class VendorDetails:
    kind: str
    individual: bool
    gstin: str | None
    pan: str | None
    tds_rule: str | None
    payment_days: int
    active: bool = True


@dataclass(frozen=True)
class VendorShown:
    vendor: Vendor
    name: str
    owed: Decimal
    held_back: Decimal
    advance: Decimal


def list_vendors(uow: SocietyUnitOfWork) -> list[VendorShown]:
    """By name."""
    uow.authorise(READ)
    return _show(uow, list(all_vendors(uow).values()), None)


def read_vendor(uow: SocietyUnitOfWork, vendor_id: uuid.UUID) -> VendorShown:
    uow.authorise(READ)
    return _show(uow, [get_row(uow, Vendor, vendor_id)], vendor_id)[0]


def _show(
    uow: SocietyUnitOfWork, rows: Sequence[Vendor], only: uuid.UUID | None
) -> list[VendorShown]:
    names = names_of_vendors(uow, rows)
    sums: dict[tuple[uuid.UUID, str], Decimal] = defaultdict(lambda: ZERO)
    for left in items_left(uow, vendor_id=only):
        sums[left.item.vendor_id, left.item.side] += left.unpaid
    found = [
        VendorShown(
            row,
            names[row.id],
            sums[row.id, "payable"],
            sums[row.id, "retention"],
            sums[row.id, "advance"],
        )
        for row in rows
    ]
    return sorted(found, key=lambda one: one.name.casefold())


def _values(clock: Clock, vault: ContactVault, new: VendorDetails) -> dict[str, object]:
    problems = []
    gstin = tidy(new.gstin) if new.gstin else None
    pan = tidy(new.pan) if new.pan else None
    if pan and not is_pan(pan):
        problems.append(FieldError("body.pan", "not_a_pan", "Check the account number"))
    if gstin:
        inside = pan_of_gstin(gstin)
        if inside is None:
            problems.append(FieldError("body.gstin", "not_a_gstin", "Check the GST number"))
        elif pan and pan != inside:
            problems.append(FieldError("body.pan", "other_pan", "The GST number has another PAN"))
        pan = pan or inside
    if new.tds_rule and new.tds_rule not in rules_on(today(clock)):
        problems.append(FieldError("body.tds_rule", "unknown_rule", "Choose a kind of payment"))
    refuse_if(problems)
    return {
        "kind": new.kind,
        "individual": new.individual,
        "gstin": gstin,
        "pan_encrypted": vault.protect_text(pan) if pan else None,
        "tds_rule": new.tds_rule,
        "payment_days": new.payment_days,
        "active": new.active,
    }


def add_vendor(
    uow: SocietyUnitOfWork,
    clock: Clock,
    vault: ContactVault,
    who: uuid.UUID | str,
    new: VendorDetails,
) -> VendorShown:
    """`who` is somebody of the register, or the name of somebody new."""
    uow.authorise(MANAGE_VENDORS)
    values = _values(clock, vault, new)
    uow.lock("expenses-vendors")
    if isinstance(who, str):
        kind = PartyKind.PERSON if new.kind == "claimant" else PartyKind.ORGANISATION
        party_id = insert_parties(uow, clock, [NewParty(who, kind, ())])[0].id
    else:
        if who not in known_party_ids(uow, [who]):
            raise refuse("body.party_id", "needs_party", "Choose a person or organisation")
        party_id = who
    if any(row.party_id == party_id for row in all_vendors(uow).values()):
        raise AlreadyVendor
    row = Vendor(**created(uow, clock), party_id=party_id, **values)
    uow.session.add(row)
    uow.session.flush()
    _audit(uow, clock, "added", row)
    return _show(uow, [row], row.id)[0]


def change_vendor(
    uow: SocietyUnitOfWork,
    clock: Clock,
    vault: ContactVault,
    vendor_id: uuid.UUID,
    based_on: int,
    new: VendorDetails,
    *,
    keep_pan: bool,
) -> VendorShown:
    """`keep_pan`: the person was shown only the end of it, and did not type it again."""
    uow.authorise(MANAGE_VENDORS)
    row = get_row(uow, Vendor, vendor_id, lock=True)
    values = _values(clock, vault, new)
    if keep_pan and not new.pan:
        if row.pan_encrypted and new.gstin:
            known = vault.reveal(row.pan_encrypted)
            if pan_of_gstin(tidy(new.gstin)) != known:
                raise refuse("body.gstin", "other_pan", "The GST number has another PAN")
        values["pan_encrypted"] = row.pan_encrypted or values["pan_encrypted"]
    touch(uow, clock, row, based_on)
    apply(row, values)
    uow.session.flush()
    _audit(uow, clock, "changed", row)
    return _show(uow, [row], row.id)[0]


def _audit(uow: SocietyUnitOfWork, clock: Clock, what: str, row: Vendor) -> None:
    values = {
        "kind": row.kind,
        "individual": row.individual,
        "tds_rule": row.tds_rule,
        "payment_days": row.payment_days,
        "active": row.active,
        "has_pan": row.pan_encrypted is not None,
    }
    audit(uow, clock, f"vendor.{what}", "vendor", row.id, {k: str(v) for k, v in values.items()})


# Bank details


@dataclass(frozen=True)
class BankShown:
    approved: VendorBank | None
    proposed: VendorBank | None
    # Whether this person may see the whole number.
    whole: bool


def read_bank(uow: SocietyUnitOfWork, vendor_id: uuid.UUID) -> BankShown:
    uow.authorise(READ)
    whole = uow.may(MANAGE_VENDORS) or uow.may(APPROVE_BANK) or uow.may(PREPARE_PAYMENT)
    return BankShown(_bank(uow, vendor_id, "approved"), _bank(uow, vendor_id, "proposed"), whole)


def _bank(uow: SocietyUnitOfWork, vendor_id: uuid.UUID, status: str) -> VendorBank | None:
    return uow.session.scalar(
        select(VendorBank)
        .where(
            VendorBank.society_id == uow.society_id,
            VendorBank.vendor_id == vendor_id,
            VendorBank.status == status,
        )
        .order_by(VendorBank.decided_at.desc(), VendorBank.id.desc())
        .limit(1)
    )


def propose_bank(
    uow: SocietyUnitOfWork,
    clock: Clock,
    vault: ContactVault,
    vendor_id: uuid.UUID,
    holder: str,
    account: str,
    ifsc: str,
) -> VendorBank:
    uow.authorise(MANAGE_VENDORS)
    get_row(uow, Vendor, vendor_id, lock=True)
    problems = []
    account, ifsc = tidy(account), tidy(ifsc)
    if not (account.isalnum() and account.isascii() and 6 <= len(account) <= 20):
        problems.append(FieldError("body.account", "not_an_account", "Check the account number"))
    if not is_ifsc(ifsc):
        problems.append(FieldError("body.ifsc", "not_an_ifsc", "Check the code of the branch"))
    refuse_if(problems)
    if _bank(uow, vendor_id, "proposed"):
        raise AlreadyProposed
    row = VendorBank(
        **created(uow, clock),
        vendor_id=vendor_id,
        holder=holder,
        account_encrypted=vault.protect_text(account),
        ifsc=ifsc,
        status="proposed",
    )
    uow.session.add(row)
    uow.session.flush()
    audit(uow, clock, "bank.proposed", "vendor_bank", row.id)
    return row


def decide_bank(
    uow: SocietyUnitOfWork,
    clock: Clock,
    bank_id: uuid.UUID,
    *,
    approve: bool,
    how: str,
) -> VendorBank:
    """`how` says how the vendor confirmed it, or why it was refused. A letter or message that asks
    for a change is not enough, because that is how money is stolen."""
    uow.authorise(APPROVE_BANK)
    if approve:
        require_recent_second_factor(uow, clock)
    row = get_row(uow, VendorBank, bank_id, lock=True)
    if row.status != "proposed":
        raise NotOpen
    if row.created_by == uow.context.actor.user_id:
        raise SecondPersonNeeded
    row.status = "approved" if approve else "refused"
    row.confirmed_how = how
    row.decided_at, row.decided_by = clock.now(), uow.context.actor.user_id
    uow.session.flush()
    audit(uow, clock, f"bank.{row.status}", "vendor_bank", row.id, reason=how)
    return row
