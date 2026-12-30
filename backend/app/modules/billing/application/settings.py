"""How the society bills: its billing policy, its charges, and what each of them costs from when."""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError
from app.core.records import apply, created, get_row, touch
from app.modules.accounting.public import AccountType, Books, Treatment, add_months
from app.modules.audit.public import record_audit, text_changes
from app.modules.billing.application.common import (
    MANAGE_CHARGES,
    READ_ACCOUNTS,
    audit,
    last_bill_date,
    refuse,
    refuse_if,
)
from app.modules.billing.domain.charges import (
    AppliesTo,
    ByQuantity,
    Charge,
    Fixed,
    Listed,
    Per,
    Percentage,
    Purpose,
    Rule,
    Shared,
    UnitFacts,
    bands_fit,
    calculate,
    pays,
    read_rule,
)
from app.modules.billing.domain.settling import Order
from app.modules.billing.domain.tax import GstMethod
from app.modules.billing.infrastructure.tables import (
    BilledPeriod,
    ChargeHead,
    ChargePolicy,
    Policy,
    Reading,
)
from app.modules.platform.public import JurisdictionProfile
from app.modules.property.public import UseOnDay, use_on
from app.modules.society.public import (
    current_jurisdiction,
    known_units,
    present_nodes,
    units_on,
)
from app.shared.identifiers import new_id


class NotSetUp(Conflict):
    code = "billing.not_set_up"
    title = "The society has not decided how it bills yet"


class DepartsFromStateRules(Conflict):
    code = "billing.departs_from_state_rules"
    title = "State rules may not allow this charge"


# The billing policy


@dataclass(frozen=True)
class PolicyDetails:
    starts_on: date
    months: int
    due_days: int
    grace_days: int
    interest_percent: Decimal
    settling_order: Order
    round_to_rupee: bool
    gst_method: GstMethod | None
    bounce_charge: Decimal
    payment_note: str | None
    decision: str


def list_policies(uow: SocietyUnitOfWork) -> list[Policy]:
    """The latest first."""
    uow.authorise(READ_ACCOUNTS)
    return _policies(uow)


def _policies(uow: SocietyUnitOfWork) -> list[Policy]:
    return list(
        uow.session.scalars(
            select(Policy)
            .where(Policy.society_id == uow.society_id)
            .order_by(Policy.starts_on.desc(), Policy.number.desc())
        )
    )


class Policies:
    """The billing policy of every day. Before the first one began, that one counts too."""

    def __init__(self, uow: SocietyUnitOfWork) -> None:
        self.all = _policies(uow)
        if not self.all:
            raise NotSetUp

    def on(self, day: date) -> Policy:
        return next((one for one in self.all if one.starts_on <= day), self.all[-1])


def interest_cap(uow: SocietyUnitOfWork) -> Decimal | None:
    return current_jurisdiction(uow).interest_cap_percent


def save_policy(uow: SocietyUnitOfWork, clock: Clock, new: PolicyDetails) -> Policy:
    """A new version. Bills that exist keep the one they were made with."""
    uow.authorise(MANAGE_CHARGES)
    uow.lock("billing-policy")
    cap, billed = interest_cap(uow), last_bill_date(uow)
    if cap is not None and new.interest_percent > cap:
        raise refuse("body.interest_percent", "above_state_limit", f"At most {cap:f}")
    if billed is not None and new.starts_on <= billed:
        raise refuse("body.starts_on", "already_billed", "Choose a day after the last bill")
    number = uow.session.scalar(
        select(func.max(Policy.number)).where(Policy.society_id == uow.society_id)
    )
    row = Policy(
        id=new_id(),
        society_id=uow.society_id,
        number=(number or 0) + 1,
        created_at=clock.now(),
        created_by=uow.context.actor.user_id,
        **asdict(new),
    )
    uow.session.add(row)
    uow.session.flush()
    audit(uow, clock, "policy.saved", "policy", row.id, asdict(new))
    return row


# Charges


@dataclass(frozen=True)
class HeadDetails:
    name: str
    purpose: Purpose
    fund_id: uuid.UUID
    income_account_id: uuid.UUID | None
    bears_interest: bool
    counts_for_gst: bool
    position: int
    active: bool


@dataclass(frozen=True)
class HeadShown:
    head: ChargeHead
    # The latest first.
    policies: Sequence[ChargePolicy]


def list_heads(uow: SocietyUnitOfWork) -> list[HeadShown]:
    uow.authorise(READ_ACCOUNTS)
    policies = _charge_policies(uow)
    return [HeadShown(head, policies.get(head.id, ())) for head in _heads(uow)]


def _heads(uow: SocietyUnitOfWork) -> list[ChargeHead]:
    return list(
        uow.session.scalars(
            select(ChargeHead)
            .where(ChargeHead.society_id == uow.society_id)
            .order_by(ChargeHead.position, ChargeHead.name)
        )
    )


def _charge_policies(uow: SocietyUnitOfWork) -> dict[uuid.UUID, list[ChargePolicy]]:
    found: dict[uuid.UUID, list[ChargePolicy]] = {}
    for row in uow.session.scalars(
        select(ChargePolicy)
        .where(ChargePolicy.society_id == uow.society_id)
        .order_by(ChargePolicy.starts_on.desc(), ChargePolicy.id.desc())
    ):
        found.setdefault(row.head_id, []).append(row)
    return found


def save_head(
    uow: SocietyUnitOfWork,
    clock: Clock,
    new: HeadDetails,
    head_id: uuid.UUID | None = None,
    based_on: int = 0,
) -> ChargeHead:
    uow.authorise(MANAGE_CHARGES)
    uow.lock("billing-charges")
    before = get_row(uow, ChargeHead, head_id, lock=True) if head_id else None
    books = Books(uow)
    values = asdict(new)
    fund = books.funds.get(new.fund_id)
    if fund is None or not fund.active:
        raise refuse("body.fund_id", "unknown_fund", "Choose a fund")
    if fund.treatment == Treatment.DIRECT:
        # The contributions go straight to the balance of the fund.
        values["income_account_id"] = None
    else:
        account = books.accounts.get(new.income_account_id) if new.income_account_id else None
        if (
            account is None
            or account.heading
            or not account.active
            or account.type != AccountType.INCOME
        ):
            raise refuse("body.income_account_id", "needs_income", "Choose an income account")
    same = [one for one in _heads(uow) if one.name.casefold() == new.name.casefold()]
    if any(one.id != head_id for one in same):
        raise refuse("body.name", "name_taken", "Another charge has this name")
    if before is None:
        row = ChargeHead(**created(uow, clock), **values)
        uow.session.add(row)
        changed = {name: (None, value) for name, value in values.items()}
    else:
        row = before
        touch(uow, clock, row, based_on)
        changed = apply(row, values)
    uow.session.flush()
    record_audit(
        uow,
        clock,
        action="billing.charge.saved",
        object_type="billing.charge_head",
        object_id=row.id,
        changes=text_changes(changed),
    )
    return row


def account_of(books: Books, head: ChargeHead) -> uuid.UUID:
    """What a charge is credited to."""
    return head.income_account_id or books.funds[head.fund_id].balance_account_id


@dataclass(frozen=True)
class ChargePolicyDetails:
    starts_on: date
    ends_on: date | None
    per: Per
    rule: Rule
    applies_to: AppliesTo
    decision: str


def add_charge_policy(
    uow: SocietyUnitOfWork,
    clock: Clock,
    head_id: uuid.UUID,
    new: ChargePolicyDetails,
    accepted: Collection[str],
) -> ChargePolicy:
    """What the charge costs from a day on. `accepted` names the state rules that it may depart
    from, because the society has seen the warning."""
    uow.authorise(MANAGE_CHARGES)
    uow.lock("billing-charges")
    head = get_row(uow, ChargeHead, head_id)
    refuse_if(_rule_problems(uow, head, new))
    billed = uow.session.scalar(
        select(func.max(func.upper(BilledPeriod.period))).where(
            BilledPeriod.society_id == uow.society_id,
            BilledPeriod.head_id == head_id,
            BilledPeriod.released_at.is_(None),
        )
    )
    if billed is not None and new.starts_on < billed:
        raise refuse("body.starts_on", "already_billed", "This charge is billed for that month")
    departs = departures(current_jurisdiction(uow), head.purpose, new)
    if missing := [one for one in departs if one not in accepted]:
        raise DepartsFromStateRules(
            fields=[FieldError("body.accepted", code, "Say that this is right") for code in missing]
        )
    row = ChargePolicy(
        id=new_id(),
        society_id=uow.society_id,
        head_id=head_id,
        starts_on=new.starts_on,
        ends_on=new.ends_on,
        per=new.per,
        rule=new.rule.model_dump(mode="json"),
        applies_to=new.applies_to.model_dump(mode="json"),
        decision=new.decision,
        accepted=departs,
        created_at=clock.now(),
        created_by=uow.context.actor.user_id,
    )
    uow.session.add(row)
    uow.session.flush()
    audit(
        uow,
        clock,
        "charge.priced",
        "charge_policy",
        row.id,
        {"charge": head.name, "starts_on": new.starts_on, "method": new.rule.method},
        new.decision,
    )
    return row


def _rule_problems(
    uow: SocietyUnitOfWork, head: ChargeHead, new: ChargePolicyDetails
) -> list[FieldError]:
    problems = []
    rule = new.rule
    if new.ends_on is not None and new.ends_on < new.starts_on:
        problems.append(FieldError("body.ends_on", "before_start", "Choose a later day"))
    if isinstance(rule, ByQuantity) and not bands_fit(rule.bands):
        problems.append(FieldError("body.rule.bands", "bands_unordered", "Each band ends later"))
    if isinstance(rule, Listed):
        ids = [one.unit_id for one in rule.amounts]
        if len(set(ids)) != len(ids) or len(known_units(uow, set(ids))) != len(ids):
            problems.append(FieldError("body.rule.amounts", "unknown_flat", "Name each flat once"))
    if isinstance(rule, Percentage) and rule.of_head_id is not None:
        base = {one.id: one for one in _heads(uow)}.get(rule.of_head_id)
        if base is None or base.id == head.id:
            problems.append(FieldError("body.rule.of_head_id", "unknown_charge", "Choose a charge"))
        elif _depends_on_another(_charge_policies(uow).get(base.id, ())):
            problems.append(
                FieldError("body.rule.of_head_id", "chain", "That one is a percentage itself")
            )
        # The other way round, too.
        elif any(
            read_rule(one.rule).model_dump().get("of_head_id") == head.id
            for policies in _charge_policies(uow).values()
            for one in policies
        ):
            problems.append(
                FieldError("body.rule.of_head_id", "chain", "Another charge depends on this one")
            )
    nodes = {node.id for node in present_nodes(uow)}
    if not nodes.issuperset(new.applies_to.node_ids):
        problems.append(
            FieldError("body.applies_to.node_ids", "unknown_building", "Choose a building")
        )
    return problems


def _depends_on_another(policies: Collection[ChargePolicy]) -> bool:
    rules = [read_rule(one.rule) for one in policies]
    return any(isinstance(rule, Percentage) and rule.of_head_id is not None for rule in rules)


def departures(law: JurisdictionProfile, purpose: str, new: ChargePolicyDetails) -> list[str]:
    """State rules that this price breaks, or that cannot be checked for it."""
    rule = new.rule
    found = []
    if purpose == Purpose.SERVICE and law.service_charges_equal:
        equal = isinstance(rule, Fixed) or (isinstance(rule, Shared) and not rule.weights)
        if not equal:
            found.append("service_equal")
    if purpose == Purpose.NON_OCCUPANCY and (cap := law.non_occupancy_cap_percent) is not None:
        within = isinstance(rule, Percentage) and rule.of_head_id and rule.percent <= cap
        if not within:
            found.append("non_occupancy_cap")
    for of, least, code in (
        (Purpose.SINKING_FUND, law.sinking_fund_least_percent, "sinking_minimum"),
        (Purpose.REPAIR_FUND, law.repair_fund_least_percent, "repair_minimum"),
    ):
        if purpose == of and least is not None:
            yearly = {Per.YEAR: 1, Per.MONTH: 12, Per.BILL: 0}[new.per]
            enough = (
                isinstance(rule, Percentage)
                and rule.of_head_id is None
                and rule.percent * yearly >= least
            )
            if not enough:
                found.append(code)
    return found


# What it comes to


@dataclass(frozen=True)
class Priced:
    """A charge with the price that holds for a period."""

    head: ChargeHead
    policy_id: uuid.UUID | None
    details: ChargePolicyDetails


def prices_on(uow: SocietyUnitOfWork, day: date) -> list[Priced]:
    """Every charge that is in use and has a price on that day."""
    policies = _charge_policies(uow)
    found = []
    for head in _heads(uow):
        row = next((one for one in policies.get(head.id, ()) if one.starts_on <= day), None)
        if head.active and row is not None and (row.ends_on is None or row.ends_on >= day):
            found.append(Priced(head, row.id, details_of(row)))
    return found


def details_of(row: ChargePolicy) -> ChargePolicyDetails:
    return ChargePolicyDetails(
        row.starts_on,
        row.ends_on,
        Per(row.per),
        read_rule(row.rule),
        AppliesTo.model_validate(row.applies_to),
        row.decision,
    )


def facts_on(uow: SocietyUnitOfWork, day: date) -> list[UnitFacts]:
    use = use_on(uow, day)
    empty = UseOnDay("vacant", {})
    return [
        UnitFacts(
            unit.id,
            unit.label,
            unit.sort_key,
            unit.kind,
            unit.nodes,
            unit.has_lift,
            use.get(unit.id, empty).occupancy,
            unit.construction_cost,
            unit.measures,
            use.get(unit.id, empty).counts,
        )
        for unit in units_on(uow, day)
    ]


def work_out(
    uow: SocietyUnitOfWork, prices: Sequence[Priced], starts_on: date, months: int
) -> tuple[list[UnitFacts], dict[uuid.UUID, dict[uuid.UUID, Charge]]]:
    """By charge and flat. A percentage of another charge comes after that charge."""
    facts = facts_on(uow, starts_on)
    readings = _readings(uow, starts_on)
    found: dict[uuid.UUID, dict[uuid.UUID, Charge]] = {}

    def base_of(priced: Priced) -> uuid.UUID | None:
        rule = priced.details.rule
        return rule.of_head_id if isinstance(rule, Percentage) else None

    for priced in sorted(prices, key=lambda one: base_of(one) is not None):
        base = found.get(base_of(priced) or priced.head.id, {})
        details = priced.details
        found[priced.head.id] = calculate(
            details.rule,
            details.per,
            months,
            [unit for unit in facts if pays(details.applies_to, unit)],
            readings=readings.get(priced.head.id, {}),
            base={unit_id: one.amount for unit_id, one in base.items() if one.amount is not None},
        )
    return facts, found


@dataclass(frozen=True)
class PreviewLine:
    unit: UnitFacts
    charge: Charge


@dataclass(frozen=True)
class Preview:
    lines: Sequence[PreviewLine]
    total: Decimal
    departures: Sequence[str]


def preview(
    uow: SocietyUnitOfWork, head_id: uuid.UUID, new: ChargePolicyDetails, months: int
) -> Preview:
    """What each flat would pay for a bill that begins on the first day of this price."""
    uow.authorise(READ_ACCOUNTS)
    head = get_row(uow, ChargeHead, head_id)
    refuse_if(_rule_problems(uow, head, new))
    prices = [one for one in prices_on(uow, new.starts_on) if one.head.id != head_id]
    facts, found = work_out(uow, [*prices, Priced(head, None, new)], new.starts_on, months)
    lines = [
        PreviewLine(unit, found[head_id][unit.id]) for unit in facts if unit.id in found[head_id]
    ]
    return Preview(
        lines,
        sum((one.charge.amount or Decimal(0) for one in lines), Decimal("0.00")),
        departures(current_jurisdiction(uow), head.purpose, new),
    )


# Readings


def _readings(uow: SocietyUnitOfWork, starts_on: date) -> dict[uuid.UUID, dict[uuid.UUID, Decimal]]:
    found: dict[uuid.UUID, dict[uuid.UUID, Decimal]] = {}
    for row in uow.session.scalars(
        select(Reading).where(
            Reading.society_id == uow.society_id,
            Reading.starts_on == starts_on,
            Reading.superseded_at.is_(None),
        )
    ):
        found.setdefault(row.head_id, {})[row.unit_id] = row.quantity
    return found


@dataclass(frozen=True)
class ReadingShown:
    unit_id: uuid.UUID
    flat: str
    quantity: Decimal | None


def list_readings(
    uow: SocietyUnitOfWork, head_id: uuid.UUID, starts_on: date
) -> list[ReadingShown]:
    """Every flat, with what was typed for it."""
    uow.authorise(READ_ACCOUNTS)
    get_row(uow, ChargeHead, head_id)
    known = _readings(uow, starts_on).get(head_id, {})
    return [
        ReadingShown(unit.id, unit.label, known.get(unit.id)) for unit in units_on(uow, starts_on)
    ]


def save_readings(
    uow: SocietyUnitOfWork,
    clock: Clock,
    head_id: uuid.UUID,
    starts_on: date,
    quantities: Mapping[uuid.UUID, Decimal],
) -> None:
    """Replaces what was typed before for these flats."""
    uow.authorise(MANAGE_CHARGES)
    head = get_row(uow, ChargeHead, head_id, lock=True)
    if starts_on != add_months(starts_on, 0):
        raise refuse("body.starts_on", "first_of_month", "Choose the first day of a month")
    if len(known_units(uow, quantities.keys())) != len(quantities):
        raise refuse("body.readings", "unknown_flat", "Choose a flat")
    uow.session.execute(
        update(Reading)
        .where(
            Reading.society_id == uow.society_id,
            Reading.head_id == head_id,
            Reading.starts_on == starts_on,
            Reading.unit_id.in_(quantities.keys()),
            Reading.superseded_at.is_(None),
        )
        .values(superseded_at=clock.now())
    )
    uow.session.add_all(
        Reading(
            id=new_id(),
            society_id=uow.society_id,
            head_id=head_id,
            unit_id=unit_id,
            starts_on=starts_on,
            quantity=quantity,
            created_at=clock.now(),
            created_by=uow.context.actor.user_id,
        )
        for unit_id, quantity in quantities.items()
    )
    uow.session.flush()
    values: dict[str, Any] = {
        "charge": head.name,
        "starts_on": starts_on,
        "flats": len(quantities),
    }
    audit(uow, clock, "readings.saved", "charge_head", head_id, values)
