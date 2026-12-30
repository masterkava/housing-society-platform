"""Tax that the society keeps back from a vendor and pays to the government (TDS).

NOT TAX ADVICE. The rates follow published summaries of section 393 of the Income-tax Act, 2025, see
RISKS_AND_ASSUMPTIONS.md section 4. A chartered accountant has to confirm them. A change of law adds
another entry with its first day, and the old one stays.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

# Without a permanent account number the rate is at least this much.
WITHOUT_PAN = Decimal(20)


@dataclass(frozen=True)
class Rule:
    key: str
    name: str
    # As the Act and its table name it.
    section: str
    individual: Decimal
    others: Decimal
    # No tax up to this much in one bill, and in the financial year.
    one_bill: Decimal | None
    year: Decimal | None
    since: date = date(2026, 4, 1)

    def rate(self, *, individual: bool, has_pan: bool) -> Decimal:
        rate = self.individual if individual else self.others
        return rate if has_pan else max(rate, WITHOUT_PAN)

    def expected(self, amount: Decimal, year_so_far: Decimal) -> bool:
        """Whether tax has to be kept back from a bill of this amount."""
        if self.one_bill is not None and amount > self.one_bill:
            return True
        return self.year is not None and year_so_far + amount > self.year


def _rule(
    key: str, name: str, section: str, rates: tuple[int, int], limits: tuple[int | None, int | None]
) -> Rule:
    one, year = (None if limit is None else Decimal(limit) for limit in limits)
    return Rule(key, name, section, Decimal(rates[0]), Decimal(rates[1]), one, year)


RULES = (
    _rule("contract", "Contract work", "393(1), 6(i)", (1, 2), (30_000, 100_000)),
    _rule("professional", "Professional fees", "393(1), 6(iii)", (10, 10), (None, 50_000)),
    _rule("technical", "Technical services", "393(1), 6(iii)", (2, 2), (None, 50_000)),
    # The limit for rent is for a month, so it is compared with the bill.
    _rule("rent", "Rent of land or building", "393(1), 2(ii)", (10, 10), (50_000, None)),
    _rule("machine_rent", "Rent of machinery", "393(1), 2(ii)", (2, 2), (50_000, None)),
    _rule("commission", "Commission or brokerage", "393(1), 1(ii)", (2, 2), (None, 20_000)),
)


def rules_on(day: date, rules: Sequence[Rule] = RULES) -> dict[str, Rule]:
    """The rules in force, by key. A later entry with the same key replaces an earlier one."""
    return {
        rule.key: rule for rule in sorted(rules, key=lambda one: one.since) if rule.since <= day
    }


def fiscal_year(day: date) -> int:
    """The year in which it starts. For tax it is always April to March."""
    return day.year if day.month >= 4 else day.year - 1


def deposit_due(day: date) -> date:
    """The 7th of the next month. For March, 30 April."""
    if day.month == 3:
        return date(day.year, 4, 30)
    return date(day.year + day.month // 12, day.month % 12 + 1, 7)
