"""The accounts and funds that a society starts with. It can rename them and add its own.

NOT ACCOUNTING ADVICE. A chartered accountant has to confirm the accounts, and how money for a fund
and spending from it are shown (FINANCIAL_ARCHITECTURE.md section 3).
"""

import enum
from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.accounting.domain.ledger import AccountType, MoneyKind, SubLedgerKind, Treatment

ASSET, LIABILITY, EQUITY, INCOME, EXPENSE = AccountType
RECEIVABLE, PARTY, INVESTMENT = SubLedgerKind


class SystemKey(enum.StrEnum):
    """Accounts that the program itself posts to. They can be renamed but never retired."""

    CHEQUES_IN_HAND = "cheques_in_hand"
    GATEWAY_CLEARING = "gateway_clearing"
    GATEWAY_DISPUTES = "gateway_disputes"
    MEMBER_RECEIVABLES = "member_receivables"
    OTHER_RECEIVABLES = "other_receivables"
    VENDOR_ADVANCES = "vendor_advances"
    STAFF_ADVANCES = "staff_advances"
    GST_INPUT = "gst_input"
    FIXED_DEPOSITS = "fixed_deposits"
    INTER_FUND = "inter_fund"
    ADVANCES_RECEIVED = "advances_received"
    VENDOR_PAYABLES = "vendor_payables"
    RETENTION_PAYABLE = "retention_payable"
    SECURITY_DEPOSITS = "security_deposits"
    REFUNDS_PAYABLE = "refunds_payable"
    UNIDENTIFIED_RECEIPTS = "unidentified_receipts"
    GST_PAYABLE = "gst_payable"
    GST_REVERSE_CHARGE = "gst_reverse_charge"
    TDS_PAYABLE = "tds_payable"
    INTEREST_ON_ARREARS = "interest_on_arrears"
    OTHER_INCOME = "other_income"
    GATEWAY_CHARGES = "gateway_charges"
    BAD_DEBTS = "bad_debts"
    ROUNDING = "rounding"


@dataclass(frozen=True)
class NewAccount:
    code: str
    name: str
    control: SubLedgerKind | None = None
    key: SystemKey | None = None
    money: MoneyKind | None = None


@dataclass(frozen=True)
class Heading:
    code: str
    name: str
    type: AccountType
    accounts: Sequence[NewAccount]


@dataclass(frozen=True)
class NewFund:
    name: str
    purpose: str
    balance_code: str
    general: bool = False
    restricted: bool = True
    treatment: Treatment = Treatment.DIRECT


@dataclass(frozen=True)
class Chart:
    headings: Sequence[Heading]
    funds: Sequence[NewFund]


class ChartKey(enum.StrEnum):
    COOPERATIVE = "cooperative"
    ASSOCIATION = "association"


K, A = SystemKey, NewAccount

_BEFORE_FUNDS = (
    Heading(
        "1000",
        "Cash and bank",
        ASSET,
        (
            A("1010", "Cash in hand", money=MoneyKind.CASH),
            A("1020", "Bank account", money=MoneyKind.BANK),
            A("1030", "Cheques in hand", key=K.CHEQUES_IN_HAND),
            A("1040", "Payment gateway, not yet settled", key=K.GATEWAY_CLEARING),
            A("1050", "Payment gateway disputes", key=K.GATEWAY_DISPUTES),
        ),
    ),
    Heading(
        "1100",
        "Owed to the society",
        ASSET,
        (
            A("1110", "Member receivables", RECEIVABLE, K.MEMBER_RECEIVABLES),
            A("1120", "Other receivables", RECEIVABLE, K.OTHER_RECEIVABLES),
            A("1130", "Vendor advances", PARTY, K.VENDOR_ADVANCES),
            A("1140", "Staff advances", PARTY, K.STAFF_ADVANCES),
            A("1150", "Prepaid expenses"),
            A("1160", "Deposits given"),
            A("1170", "GST input credit", key=K.GST_INPUT),
        ),
    ),
    Heading(
        "1200",
        "Investments",
        ASSET,
        (
            A("1210", "Fixed deposits", INVESTMENT, K.FIXED_DEPOSITS),
            A("1220", "Shares held"),
        ),
    ),
    Heading(
        "1300",
        "Fixed assets",
        ASSET,
        (A("1310", "Land and building"), A("1320", "Furniture and equipment")),
    ),
    Heading("1900", "Between funds", ASSET, (A("1910", "Inter-fund balances", key=K.INTER_FUND),)),
    Heading(
        "2000",
        "Owed by the society",
        LIABILITY,
        (
            A("2010", "Advances received", RECEIVABLE, K.ADVANCES_RECEIVED),
            A("2020", "Vendor payables", PARTY, K.VENDOR_PAYABLES),
            A("2030", "Retention payable", PARTY, K.RETENTION_PAYABLE),
            A("2040", "Security deposits", PARTY, K.SECURITY_DEPOSITS),
            A("2050", "Refunds payable", key=K.REFUNDS_PAYABLE),
            A("2060", "Unidentified receipts", key=K.UNIDENTIFIED_RECEIPTS),
            A("2070", "Expenses payable"),
        ),
    ),
    Heading(
        "2100",
        "Taxes payable",
        LIABILITY,
        (
            A("2110", "GST payable", key=K.GST_PAYABLE),
            A("2120", "GST payable, reverse charge", key=K.GST_REVERSE_CHARGE),
            A("2130", "TDS payable", key=K.TDS_PAYABLE),
        ),
    ),
)
_AFTER_FUNDS = (
    Heading(
        "4000",
        "Charges to members",
        INCOME,
        (
            A("4010", "Service charges"),
            A("4020", "Water charges"),
            A("4030", "Parking charges"),
            A("4040", "Non-occupancy charges"),
            A("4050", "Interest on arrears", key=K.INTEREST_ON_ARREARS),
        ),
    ),
    Heading(
        "4100",
        "Other income",
        INCOME,
        (
            A("4110", "Hall hire"),
            A("4120", "Bank interest"),
            A("4130", "Other income", key=K.OTHER_INCOME),
        ),
    ),
    Heading(
        "5000",
        "Running the buildings",
        EXPENSE,
        (
            A("5010", "Security"),
            A("5020", "Housekeeping"),
            A("5030", "Electricity"),
            A("5040", "Water"),
            A("5050", "Lift maintenance"),
            A("5060", "Repairs"),
            A("5070", "Insurance"),
            A("5080", "Property tax"),
        ),
    ),
    Heading(
        "5100",
        "Administration",
        EXPENSE,
        (
            A("5110", "Professional fees"),
            A("5120", "Audit fees"),
            A("5130", "Office expenses"),
            A("5140", "Staff salaries"),
            A("5150", "Bank charges"),
            A("5160", "Payment gateway charges", key=K.GATEWAY_CHARGES),
        ),
    ),
    Heading(
        "5200",
        "Other costs",
        EXPENSE,
        (
            A("5210", "Bad debts", key=K.BAD_DEBTS),
            A("5220", "Rounding", key=K.ROUNDING),
            A("5230", "Depreciation"),
            A("5240", "Corrections to earlier years"),
        ),
    ),
)

GENERAL = NewFund(
    "General",
    "The society's ordinary income and costs",
    "3900",
    general=True,
    restricted=False,
    treatment=Treatment.THROUGH_STATEMENT,
)
_SINKING = NewFund("Sinking fund", "Rebuilding, and large structural work", "3030")
_REPAIR = NewFund("Repair and maintenance fund", "Ordinary repairs of common property", "3040")
_MAJOR = NewFund("Major repair fund", "Repairs that the general body approves", "3050")
_FUND_ACCOUNTS = (
    A("3030", "Sinking fund"),
    A("3040", "Repair and maintenance fund"),
    A("3050", "Major repair fund"),
    A("3900", "Accumulated surplus"),
)

CHARTS = {
    ChartKey.COOPERATIVE: Chart(
        (
            *_BEFORE_FUNDS,
            Heading(
                "3000",
                "Share capital and funds",
                EQUITY,
                (A("3010", "Share capital"), A("3020", "Reserve fund"), *_FUND_ACCOUNTS),
            ),
            *_AFTER_FUNDS,
        ),
        (
            GENERAL,
            NewFund("Reserve fund", "The share of the surplus that the law sets aside", "3020"),
            _SINKING,
            _REPAIR,
            _MAJOR,
        ),
    ),
    ChartKey.ASSOCIATION: Chart(
        (
            *_BEFORE_FUNDS,
            Heading("3000", "Funds", EQUITY, (A("3020", "Corpus fund"), *_FUND_ACCOUNTS)),
            *_AFTER_FUNDS,
        ),
        (
            GENERAL,
            NewFund("Corpus fund", "Money that owners or the builder gave to be kept", "3020"),
            _SINKING,
            _REPAIR,
            _MAJOR,
        ),
    ),
}
