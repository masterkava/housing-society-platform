"""Says which line of the statement is which movement in the books. Only the same number with the
same amount is matched without a person. Nothing here changes the books."""

import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import exists, func, or_, select, true, tuple_, update

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict
from app.core.fields import contains
from app.core.paging import key_from_cursor
from app.core.records import get_row
from app.modules.accounting.public import (
    ZERO,
    MoneyItem,
    money_items,
    voucher_states,
)
from app.modules.payments.application.bank_accounts import (
    PREPARE,
    READ_BANK,
    AlreadyMatched,
    Item,
    Reconciled,
    audit,
    everything_open,
    hold,
    lines_of_account,
    open_items,
    open_lines,
    refuse,
    start_of,
    statements_of,
    unmatched_lines,
)
from app.modules.payments.domain.matching import (
    BankLine,
    BookItem,
    Candidate,
    candidates,
    exact_pairs,
    mentions,
)
from app.modules.payments.infrastructure.bank_tables import (
    BankAccount,
    CarriedItem,
    LineVoucher,
    MatchLine,
    ReconciliationMatch,
    StatementLine,
)
from app.modules.payments.infrastructure.tables import IncomingPayment, Receipt
from app.shared.identifiers import new_id
from app.shared.pagination import Page, encode_key_cursor

PAYMENT = "payments.incoming_payment"
VOUCHER = "accounting.voucher"


class SidesDiffer(Conflict):
    code = "payments.sides_differ"
    title = "What you chose at the bank and in the books is not the same amount"


class NothingToMatch(Conflict):
    code = "payments.nothing_to_match"
    title = "Choose at least two movements that belong together"


type How = Literal["reference", "voucher", "recorded", "person", "start"]


# Writing a match


def write_match(
    uow: SocietyUnitOfWork,
    clock: Clock,
    account: BankAccount,
    how: How,
    lines: Sequence[StatementLine],
    items: Sequence[Item],
    opening: Decimal | None = None,
) -> ReconciliationMatch:
    """The caller holds the account. The database compares both sides once more."""
    bank = sum((one.amount for one in lines), opening or ZERO)
    if bank != sum((one.amount for one in items), ZERO):
        raise SidesDiffer
    now = clock.now()
    match = ReconciliationMatch(
        id=new_id(),
        society_id=uow.society_id,
        bank_account_id=account.id,
        how=how,
        opening=opening,
        created_at=now,
        created_by=uow.context.actor.user_id,
    )
    uow.session.add(match)
    uow.session.flush()

    def member(amount: Decimal, dated_on: date, **which: uuid.UUID | None) -> MatchLine:
        return MatchLine(
            id=new_id(),
            society_id=uow.society_id,
            match_id=match.id,
            amount=amount,
            dated_on=dated_on,
            **which,
        )

    uow.session.add_all(
        member(one.amount, one.booked_on, statement_line_id=one.id) for one in lines
    )
    for item in items:
        if isinstance(item, CarriedItem):
            uow.session.add(member(item.amount, item.dated_on, carried_item_id=item.id))
            continue
        payment = item.source_id if item.source_type == PAYMENT else None
        uow.session.add_all(
            member(amount, item.on, journal_line_id=line_id, payment_id=payment)
            for line_id, amount in item.lines
        )
    uow.session.flush()
    return match


def match_exact(uow: SocietyUnitOfWork, clock: Clock, account: BankAccount) -> int:
    """What is certain: vouchers that were prepared from a line, and numbers that fit only once."""
    lines = {one.id: one for one in open_lines(uow, account.id)}
    items: dict[uuid.UUID, Item] = {one.id: one for one in everything_open(uow, account)}
    if not lines or not items:
        return 0
    pairs: list[tuple[How, uuid.UUID, uuid.UUID]] = []
    of_voucher = {
        one.source_id: one
        for one in items.values()
        if isinstance(one, MoneyItem) and one.source_type == VOUCHER
    }
    for proposed in uow.session.scalars(
        select(LineVoucher).where(
            LineVoucher.society_id == uow.society_id,
            LineVoucher.statement_line_id.in_(lines),
            LineVoucher.voucher_id.in_(of_voucher),
        )
    ):
        line, item = lines[proposed.statement_line_id], of_voucher[proposed.voucher_id]
        if line.amount == item.amount:
            pairs.append(("voucher", line.id, item.id))
    used = {one for _, *both in pairs for one in both}
    pairs += [
        ("reference", line.id, item.id)
        for line, item in exact_pairs(
            [_bank_line(one) for one in lines.values() if one.id not in used],
            [_book_item(one) for one in items.values() if one.id not in used and not _opens(one)],
        )
    ]
    for how, line_id, item_id in pairs:
        write_match(uow, clock, account, how, [lines[line_id]], [items[item_id]])
    if pairs:
        audit(uow, clock, "bank_match.found", account, {"matches": len(pairs)})
    return len(pairs)


def start_if_equal(uow: SocietyUnitOfWork, clock: Clock, account: BankAccount) -> None:
    """If both sides were equal when the statements began, nobody has to explain anything."""
    statements = statements_of(uow, account.id)
    if start_of(uow, account.id) or not statements:
        return
    before = items_before(uow, account, statements[0].from_on)
    if sum((one.amount for one in before), ZERO) == statements[0].opening:
        write_match(uow, clock, account, "start", [], before, statements[0].opening)


def items_before(uow: SocietyUnitOfWork, account: BankAccount, start: date) -> list[MoneyItem]:
    """What the books had when the statements began. The old balance counts even if it was brought
    on that very day."""
    return [
        one
        for one in open_items(uow, account, start)
        if one.on < start or (one.opening and one.on == start)
    ]


def match_again(uow: SocietyUnitOfWork, clock: Clock, account_id: uuid.UUID) -> int:
    """After payments or vouchers were entered."""
    uow.authorise(PREPARE)
    account = hold(uow, account_id)
    found = match_exact(uow, clock, account)
    start_if_equal(uow, clock, account)
    return found


# By a person


@dataclass(frozen=True)
class Together:
    """What somebody says is the same money: lines of the statement and movements in the books.
    Two movements in the books may also cancel each other."""

    line_ids: Collection[uuid.UUID]
    item_ids: Collection[uuid.UUID]


def match_by_hand(
    uow: SocietyUnitOfWork, clock: Clock, account_id: uuid.UUID, wanted: Sequence[Together]
) -> list[ReconciliationMatch]:
    uow.authorise(PREPARE)
    account = hold(uow, account_id)
    lines = {one.id: one for one in open_lines(uow, account.id)}
    items: dict[uuid.UUID, Item] = {one.id: one for one in everything_open(uow, account)}
    done = []
    for one in wanted:
        line_ids, item_ids = set(one.line_ids), set(one.item_ids)
        if len(line_ids) + len(item_ids) < 2:
            raise NothingToMatch
        if not (line_ids <= lines.keys() and item_ids <= items.keys()):
            raise AlreadyMatched
        chosen = [items.pop(item) for item in item_ids]
        if any(_opens(item) for item in chosen):
            raise refuse("body.matches", "opening_balance", "The old balance belongs to the start")
        match = write_match(
            uow, clock, account, "person", [lines.pop(line) for line in line_ids], chosen
        )
        audit(
            uow, clock, "bank_match.made", match,
            {"lines": len(line_ids), "items": len(item_ids)},
        )  # fmt: skip
        done.append(match)
    return done


def undo_match(uow: SocietyUnitOfWork, clock: Clock, match_id: uuid.UUID) -> None:
    uow.authorise(PREPARE)
    match = get_row(uow, ReconciliationMatch, match_id)
    hold(uow, match.bank_account_id)
    match = get_row(uow, ReconciliationMatch, match_id, lock=True)
    if match.undone_at is not None or match.how == "start":
        raise AlreadyMatched
    take_match_back(uow, clock, match)


def take_match_back(uow: SocietyUnitOfWork, clock: Clock, match: ReconciliationMatch) -> None:
    if match.reconciliation_id is not None:
        raise Reconciled
    now = clock.now()
    uow.session.execute(
        update(MatchLine)
        .where(MatchLine.society_id == uow.society_id, MatchLine.match_id == match.id)
        .values(undone_at=now)
    )
    match.undone_at, match.undone_by = now, uow.context.actor.user_id
    uow.session.flush()
    audit(uow, clock, "bank_match.undone", match, {"how": match.how})


def _opens(item: Item) -> bool:
    return isinstance(item, MoneyItem) and item.opening


def _bank_line(row: StatementLine) -> BankLine:
    return BankLine(row.id, row.booked_on, row.amount, row.description, row.reference)


def _book_item(item: Item, names: Sequence[str] = ()) -> BookItem:
    on = item.dated_on if isinstance(item, CarriedItem) else item.on
    return BookItem(item.id, on, item.amount, item.reference, names)


# Reading


@dataclass(frozen=True)
class ItemShown:
    """A movement in the books, or one carried from the old ones."""

    id: uuid.UUID
    on: date
    amount: Decimal
    text: str
    reference: str | None
    # Who paid, if it is money of a member.
    who: str | None
    number: str | None
    entry_id: uuid.UUID | None
    payment_id: uuid.UUID | None
    # Another open movement that takes this one back.
    cancels_with: uuid.UUID | None = None


@dataclass(frozen=True)
class Suggestion:
    """`entry` can be matched. `cheque` has to clear first, and `returned` was sent back."""

    kind: Literal["entry", "cheque", "returned"]
    on: date
    text: str
    who: str | None
    reference: str | None
    item_id: uuid.UUID | None
    payment_id: uuid.UUID | None
    same_reference: bool
    same_name: bool
    clear: bool
    # Whoever took a cheque does not confirm that it has cleared.
    taken_by_me: bool = False


@dataclass(frozen=True)
class MatchShown:
    match: ReconciliationMatch
    # What else belongs to it, on both sides.
    lines: Sequence[StatementLine]
    items: Sequence[ItemShown]


@dataclass(frozen=True)
class LineShown:
    line: StatementLine
    match: MatchShown | None
    suggestions: Sequence[Suggestion]
    # A voucher from this line waits to be posted.
    voucher_id: uuid.UUID | None


type ShowLines = Literal["open", "matched", "all"]


def list_lines(
    uow: SocietyUnitOfWork,
    account_id: uuid.UUID,
    *,
    show: ShowLines = "open",
    search: str | None = None,
    cursor: str | None = None,
    limit: int = 50,
) -> Page[LineShown]:
    """What is still open comes with the oldest first, everything else with the latest."""
    uow.authorise(READ_BANK)
    account = get_row(uow, BankAccount, account_id)
    order = (StatementLine.booked_on, StatementLine.id)
    if show == "open":
        query = unmatched_lines(uow, account_id)
    else:
        query = lines_of_account(uow, account_id)
    if show == "matched":
        query = query.where(
            exists().where(
                MatchLine.society_id == uow.society_id,
                MatchLine.statement_line_id == StatementLine.id,
                MatchLine.undone_at.is_(None),
            )
        )
    if search:
        text = contains(search)
        query = query.where(
            or_(StatementLine.description.ilike(text), StatementLine.reference.ilike(text))
        )
    if cursor:
        key, last = tuple_(*order), tuple_(*_day_from_cursor(cursor))
        query = query.where(key > last if show == "open" else key < last)
    ordered = order if show == "open" else tuple(one.desc() for one in order)
    rows = uow.session.scalars(query.order_by(*ordered).limit(limit + 1)).all()
    shown = rows[:limit]
    more = encode_key_cursor(str(shown[-1].booked_on), shown[-1].id) if len(rows) > limit else None
    matches = {} if show == "open" else _matches_of(uow, account, [one.id for one in shown])
    suggested = _suggestions(uow, account) if any(one.id not in matches for one in shown) else {}
    waiting = _waiting_vouchers(uow, [one.id for one in shown])
    return Page(
        [
            LineShown(one, matches.get(one.id), suggested.get(one.id, ()), waiting.get(one.id))
            for one in shown
        ],
        more,
    )


def _day_from_cursor(cursor: str) -> tuple[date, uuid.UUID]:
    day, last_id = key_from_cursor(cursor)
    try:
        return date.fromisoformat(day), last_id
    except ValueError as error:
        raise refuse("query.cursor", "cursor_invalid", "Unknown cursor") from error


def list_items(
    uow: SocietyUnitOfWork, account_id: uuid.UUID, *, search: str | None = None, limit: int = 200
) -> tuple[list[ItemShown], int]:
    """What the books have and the bank has not shown, the oldest first, and how many there are."""
    uow.authorise(READ_BANK)
    account = get_row(uow, BankAccount, account_id)
    # The old balance belongs to the start, not to a line.
    items = show_items(uow, [one for one in everything_open(uow, account) if not _opens(one)])
    if search:
        words = search.lower()
        items = [
            one
            for one in items
            if any(words in (text or "").lower() for text in (one.text, one.who, one.reference))
        ]
    return items[:limit], len(items)


def show_items(uow: SocietyUnitOfWork, items: Sequence[Item]) -> list[ItemShown]:
    people = names_of_payments(
        uow, {one.source_id for one in items if isinstance(one, MoneyItem) and _is_payment(one)}
    )
    opposite = _opposites([one for one in items if isinstance(one, MoneyItem)])
    found = []
    for one in items:
        if isinstance(one, CarriedItem):
            found.append(
                ItemShown(
                    one.id, one.dated_on, one.amount, one.description, one.reference,
                    None, None, None, None,
                )
            )  # fmt: skip
            continue
        payment = one.source_id if _is_payment(one) else None
        names = people.get(one.source_id, ())
        found.append(
            ItemShown(
                one.id, one.on, one.amount, one.narration, one.reference, ", ".join(names) or None,
                one.number, one.entry_id, payment, opposite.get(one.id),
            )
        )  # fmt: skip
    return sorted(found, key=lambda one: (one.on, one.id))


def _is_payment(item: MoneyItem) -> bool:
    return item.source_type == PAYMENT


def _opposites(items: Sequence[MoneyItem]) -> dict[uuid.UUID, uuid.UUID]:
    """An entry and the one that took it back, as long as the bank has shown neither."""
    waiting: dict[tuple[uuid.UUID, Decimal], MoneyItem] = {}
    found: dict[uuid.UUID, uuid.UUID] = {}
    for item in items:
        for source in filter(None, (item.source_id, item.reverses_id)):
            other = waiting.pop((source, -item.amount), None)
            if other is not None and other.id not in found:
                found[other.id], found[item.id] = item.id, other.id
                break
        else:
            waiting[item.source_id, item.amount] = item
            waiting[item.entry_id, item.amount] = item
    return found


def names_of_payments(
    uow: SocietyUnitOfWork, payment_ids: Collection[uuid.UUID]
) -> Mapping[uuid.UUID, Sequence[str]]:
    """Flats and members of the receipts, or the payer if nobody knows them yet."""
    found: dict[uuid.UUID, list[str]] = defaultdict(list)
    for row in uow.session.execute(
        select(Receipt.payment_id, Receipt.flat, Receipt.member)
        .where(Receipt.society_id == uow.society_id, Receipt.payment_id.in_(payment_ids))
        .order_by(Receipt.serial)
    ):
        found[row.payment_id] += [one for one in (row.flat, row.member) if one]
    for payer in uow.session.execute(
        select(IncomingPayment.id, IncomingPayment.payer).where(
            IncomingPayment.society_id == uow.society_id,
            IncomingPayment.id.in_(payment_ids),
            IncomingPayment.payer.is_not(None),
        )
    ):
        found[payer.id].append(payer.payer)
    return found


def _suggestions(uow: SocietyUnitOfWork, account: BankAccount) -> dict[uuid.UUID, list[Suggestion]]:
    """Worked out from everything that is open, because a line is clear only if no other fits."""
    lines = [_bank_line(one) for one in open_lines(uow, account.id)]
    items: list[Item] = [one for one in everything_open(uow, account) if not _opens(one)]
    shown = {one.id: one for one in show_items(uow, items)}
    names = names_of_payments(
        uow, {one.source_id for one in items if isinstance(one, MoneyItem) and _is_payment(one)}
    )
    book = [
        _book_item(one, names.get(one.source_id, ()) if isinstance(one, MoneyItem) else ())
        for one in items
        if shown[one.id].cancels_with is None
    ]
    found: dict[uuid.UUID, list[Suggestion]] = defaultdict(list)
    for line_id, fits in candidates(lines, book).items():
        found[line_id] += [_from_entry(one, shown[one.item.id]) for one in fits]
    for line in lines:
        if not any(one.same_reference for one in found.get(line.id, ())):
            cheques = _cheques(uow, account, line)
            named = [one for one in cheques if one.same_reference]
            others = [one for one in cheques if not one.same_reference]
            found[line.id] = [*named, *found.get(line.id, ()), *others]
    return found


def _from_entry(fit: Candidate, item: ItemShown) -> Suggestion:
    return Suggestion(
        "entry", item.on, item.text, item.who, item.reference, item.id, item.payment_id,
        fit.same_reference, fit.same_name, fit.clear,
    )  # fmt: skip


def _cheques(uow: SocietyUnitOfWork, account: BankAccount, line: BankLine) -> list[Suggestion]:
    """Money that came in for a cheque in hand, or went out for one that had cleared."""
    came = line.amount > 0
    rows = uow.session.scalars(
        select(IncomingPayment)
        .where(
            IncomingPayment.society_id == uow.society_id,
            IncomingPayment.method == "cheque",
            IncomingPayment.amount == abs(line.amount),
            IncomingPayment.received_on <= line.on,
            IncomingPayment.cancel_asked_at.is_(None),
            IncomingPayment.status == ("in_hand" if came else "cleared"),
            true() if came else IncomingPayment.money_account_id == account.ledger_account_id,
        )
        .order_by(IncomingPayment.received_on.desc(), IncomingPayment.id)
        .limit(20)
    ).all()
    named = [one for one in rows if mentions(line, one.reference)]
    # Without its number, money that went out says nothing about a cheque.
    fits = named or (rows[:3] if came else [])
    names = names_of_payments(uow, {one.id for one in fits})
    return [
        Suggestion(
            "cheque" if came else "returned",
            one.received_on,
            one.bank_name or "",
            ", ".join(names.get(one.id, ())) or None,
            one.reference,
            None,
            one.id,
            one in named,
            same_name=False,
            clear=len(named) == 1,
            taken_by_me=one.created_by == uow.context.actor.user_id,
        )
        for one in fits
    ]


def suggestions_for(
    uow: SocietyUnitOfWork, account: BankAccount, line_id: uuid.UUID
) -> list[Suggestion]:
    return _suggestions(uow, account).get(line_id, [])


def _waiting_vouchers(
    uow: SocietyUnitOfWork, line_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    rows = uow.session.scalars(
        select(LineVoucher)
        .where(
            LineVoucher.society_id == uow.society_id, LineVoucher.statement_line_id.in_(line_ids)
        )
        .order_by(LineVoucher.id)
    ).all()
    states = voucher_states(uow, [one.voucher_id for one in rows])
    return {
        one.statement_line_id: one.voucher_id
        for one in rows
        if states.get(one.voucher_id) != "withdrawn"
    }


def _matches_of(
    uow: SocietyUnitOfWork, account: BankAccount, line_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, MatchShown]:
    """By line of the statement."""
    mine = select(MatchLine.match_id).where(
        MatchLine.society_id == uow.society_id,
        MatchLine.statement_line_id.in_(line_ids),
        MatchLine.undone_at.is_(None),
    )
    matches = {
        one.id: one
        for one in uow.session.scalars(
            select(ReconciliationMatch).where(
                ReconciliationMatch.society_id == uow.society_id, ReconciliationMatch.id.in_(mine)
            )
        )
    }
    members = uow.session.scalars(
        select(MatchLine).where(
            MatchLine.society_id == uow.society_id,
            MatchLine.match_id.in_(matches),
            MatchLine.undone_at.is_(None),
        )
    ).all()
    of_journal = select(func.coalesce(MatchLine.journal_line_id)).where(
        MatchLine.society_id == uow.society_id,
        MatchLine.match_id.in_(matches),
        MatchLine.journal_line_id.is_not(None),
        MatchLine.undone_at.is_(None),
    )
    items: list[Item] = list(money_items(uow, account.ledger_account_id, among=of_journal))
    items += uow.session.scalars(
        select(CarriedItem).where(
            CarriedItem.society_id == uow.society_id,
            CarriedItem.id.in_({one.carried_item_id for one in members if one.carried_item_id}),
        )
    )
    shown = {one.id: one for one in show_items(uow, items)}
    at_bank = {
        one.id: one
        for one in uow.session.scalars(
            select(StatementLine).where(
                StatementLine.society_id == uow.society_id,
                StatementLine.id.in_(
                    {one.statement_line_id for one in members if one.statement_line_id}
                ),
            )
        )
    }
    of_match: dict[uuid.UUID, list[MatchLine]] = defaultdict(list)
    for member in members:
        of_match[member.match_id].append(member)
    found = {}
    for match_id, group in of_match.items():
        lines = [at_bank[one.statement_line_id] for one in group if one.statement_line_id]
        own = {one.journal_line_id or one.carried_item_id for one in group}
        one_match = MatchShown(
            matches[match_id], lines, [item for key, item in shown.items() if key in own]
        )
        found.update({line.id: one_match for line in lines})
    return found
