# Financial Architecture

This document owns accounting rules. A chartered accountant (CA) familiar with housing societies must review it before accounting is built. Points that need their decision are marked **CA**.

## 1. Principles

1. **The general ledger is the only source of financial truth.** Every report is derived from it.
2. **Accrual basis.** Income is recorded when billed and expenses when incurred.
3. **Posted means permanent.** Corrections are new entries.
4. **Every rupee has an explanation.** Excess, unidentified and rounded amounts go to named accounts and are never dropped.
5. **Policy is data.** No society's rules are in code.
6. **Whoever prepares does not approve**, above a configurable amount.

## 2. Module responsibilities

| Module | Owns | Does not own |
|---|---|---|
| `accounting` | Accounts, periods, journals, funds, investments, statements | Who owes what for which bill |
| `billing` | Charges, invoices, debit and credit notes, receivable accounts, open items, advances, allocations | Cash movement |
| `payments` | Intents, gateway events, incoming payments, receipts, refunds, bank accounts, reconciliation | Open-item balances |
| `expenses` | Vendors, vendor invoices, approvals, budgets, payment vouchers | Ledger balances |

The other three call one posting service in `accounting`, inside their own database transaction. If posting fails, the invoice or receipt does not exist either. No other code path can write to the journal.

## 3. Chart of accounts

Accounts have a type (asset, liability, equity and funds, income, expense), a code, and a parent. The platform ships templates by jurisdiction and organisation type. A society can add accounts and rename them, but system-linked accounts cannot be removed.

| Range | Type | Examples |
|---|---|---|
| 1000 | Assets | Bank accounts, cash, cheques in hand, gateway clearing, gateway disputes, member receivables (control), other receivables (control), vendor advances (control), staff advances (control), fixed deposits (control), prepaid expenses, GST input credit, fixed assets, inter-fund balances |
| 2000 | Liabilities | Advances received (control), vendor payables (control), retention payable (control), security deposits (control), refunds payable, unidentified receipts, GST and TDS payable |
| 3000 | Equity and funds | Share capital, reserve fund, sinking fund, repair and maintenance fund, major repair fund, accumulated surplus |
| 4000 | Income | Service charges, water, parking, non-occupancy, interest on arrears, hall hire, bank interest |
| 5000 | Expenses | Security, housekeeping, electricity, water, lift maintenance, repairs, professional fees, gateway charges, bad debts, rounding |

### Dimensions

Journal lines carry dimensions instead of multiplying accounts:

- **Sub-ledger**: receivable account, party (a vendor, a staff member, or who gave a deposit), or investment. Required on control accounts and forbidden elsewhere.
- **Fund**: which fund the line belongs to. Mandatory on every line, with "General" as the default.
- **Cost centre**: a structure node (phase, tower or wing) for ring-fenced costs. Optional.

There is one Member Receivables account, not one per flat. The total of the sub-ledger always equals the control account, because they are the same journal lines.

### Designated funds

A fund has a purpose, a balance and usually earmarked investments. **The fund dimension is the single source of truth** (ADR-027). Each fund is linked to exactly one fund-balance account in the 3000 range, and only that fund may post to it.

- **Every entry balances within each fund**, not only in total. The database checks this at posting.
- When an entry moves value between funds, the posting service adds matching lines to the inter-fund balances account. That account always totals zero for the society, and shows what one fund owes another.
- Contributions are credited to the fund-balance account and not to income, unless the society's auditor instructs otherwise (**CA**).
- **Treatment**: each fund is either *direct*, which is the default above, or *through the statement*, where contributions and spending are income and expenses of the fund and the closing entry carries the difference to its balance. The fund statement is the same either way. The accountant can switch it per fund (ADR-039).
- Receivables, clearing and bank lines carry the fund of the component they settle. The accountant does not type this. It comes from the allocation.
- Spending from a fund needs an approval that names it.

| Position | How it is derived |
|---|---|
| Billed | Credits to the fund-balance account from bills |
| Uncollected | Receivable balance carrying the fund |
| Collected | Bank, cash and clearing balances carrying the fund |
| Invested | Entries in the investment register for the fund |
| Spent | Debits to the fund for approved spending |

Money can carry a fund while it still sits in the general bank account. The fund report therefore shows how much should be moved to earmarked accounts, and any shortfall.

**Investment register**: each fixed deposit records its fund, bank, certificate reference, principal, rate, start and maturity dates, interest treatment and ledger account. The register total must equal the ledger.

## 4. Journal entries

```mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> Submitted
  Submitted --> Draft : rejected or taken back
  Submitted --> Posted : approved
  Draft --> [*] : withdrawn
  Posted --> [*]
```

Manual entries follow this path as **vouchers**, and approving one posts it. The journal holds only what is posted (ADR-038). System entries from invoices, receipts and vouchers are created directly as posted, because the source document was approved.

A posted entry has a voucher number, an entry date, a posting date and time, a period, a narration, a source, a posting key and at least two lines.

- **Balance**: total debits equal total credits, in the entry and within each fund. The database checks this at commit.
- **Posting key**: society + source type + source id + purpose, for example `receipt / <id> / capture`. A repeated request returns the existing entry. The same key with different amounts is refused and raises an alert.
- **What a voucher may not touch**: inter-fund balances, which the program adds, and what members owe, which only bills and receipts change.
- **Reversal**: a new entry with the sides swapped, linked to the original and dated in an open period. An entry can be reversed once. "Reversed" is worked out from that link, so the original row is never changed.
- **Entry type**: ordinary, opening, audit adjustment, closing, appropriation or reversal. Income statements exclude closing entries by type.
- **Sealing**: once an entry is posted, no line can be added, changed or removed. Adding a balanced pair of lines to an old entry is refused like any other change.
- **Period digest**: closing a period stores a digest of its entries, and a copy goes to write-once storage. The nightly check recomputes it, so tampering by a privileged user is visible.

## 5. Periods and years

| State | Who may post |
|---|---|
| Future | Nobody |
| Open | Normal posting |
| Soft closed | Only holders of the adjustment permission, with a reason |
| Closed | Nobody. A period may return to soft closed only before the year is closed, with two approvals |
| Year closed | Nobody, ever |

The financial year defaults to April to March. Each year has twelve monthly periods and one **adjustment period** for audit entries, so that audit corrections are visible separately. Entries in the adjustment period are dated on the last day of the year.

**Month-end checklist**: no unfinished bill run, no unprocessed gateway events, bank reconciliation complete or explained, suspense accounts reviewed, control accounts agree. The system blocks closure on the first two and warns on the rest.

**Closing a year has three steps**, because audited accounts arrive months after 31 March:

1. *Provisional close.* Monthly periods close. The new year opens and works normally, using provisional opening balances derived from the ledger.
2. *Audit adjustments.* Approved entries of that type post to the adjustment period only.
3. *Final close.* The closing entry is generated once, after the last adjustment, and the year is then closed for good.

**The closing entry** is system-generated and transfers income and expense balances to the balance account of the fund they belong to. For the general fund that is accumulated surplus. Appropriations to statutory funds are separate entries that reference the general body resolution (**CA**). Errors found after closure are corrected in the current year as prior-period adjustments.

Posting takes a shared lock on the period and closing takes an exclusive lock, so an entry cannot slip into a period while it closes.

## 6. Opening balances

Onboarding (PO-05) imports, as of a cut-over date:

1. trial balance by account;
2. member dues by flat, with invoice-level age where known, and principal separated from interest;
3. member advances, vendor payables, fund balances, deposits;
4. uncleared cheques and unreconciled bank items.

The import is a draft that must balance. Sub-ledger totals must equal the control accounts. The accountant prepares it, the treasurer approves it, and it is posted as one opening entry in the first period. Each unpaid due also becomes an **opening open item** with its original due date and its principal, interest, tax and fund components, all pointing at that entry. Payments can then settle opening dues like any other. Where the old books cannot split an amount, it is imported as principal and flagged. Loading several years of old transactions is not recommended. Old books are attached as documents.

The society's list of flats and people may already say what each flat owes. It then waits beside the draft, outside the books, until the accountant takes it over with a fund and, where the list has no date, a due date (ADR-048). The old trial balance is still typed, so the comparison below stays a real check.

What the program asks for:

- What all flats owe is typed once for each fund, as in the old trial balance, and listed once more flat by flat. It cannot be handed in while the two differ.
- A due belongs to the present owner of the flat. The dues of a former owner need an agreement first, because nobody else can be billed for them (1B).
- Income and expenses come along only if the books start in the middle of a year.
- Money that is on its way, such as an uncleared cheque, is brought as a balance of *cheques in hand* or the bank. Single bank items are named when the first statement is brought in (section 12).

## 7. Billing engine

### 7.1 Charge policies

A charge policy belongs to a charge head and states a method, its parameters, which units it applies to, and when it is effective. A new decision creates a new version. Old invoices keep pointing at the old one.

| Method | Calculation | Typical use |
|---|---|---|
| Equal per unit | Fixed amount, or a total divided by units | Service charges |
| Area based | Rate × chosen area measure | Major repairs, area-based associations |
| Fixed plus variable | Fixed amount + rate × quantity | Water with a meter |
| Slab | Rate depends on the band | Metered water, vehicle count |
| Percentage of a base | Percent of another head or of construction cost | Sinking fund, non-occupancy charge |
| Weighted share | Total × unit's weight ÷ sum of weights | Number and size of water inlets, undivided share, carpet area |
| Custom | Amount per unit from an uploaded, approved list | One-off levies |

There is no formula language. Free-form formulas are hard to validate, audit and explain. A new method is added in code with tests when a real society needs it.

Area methods name a measurement type, and the engine uses the measurement in force for the billing period. Applicability filters use structure node, unit type, occupancy status and tags. Lift charges can therefore apply only to buildings with a lift.

Before activation, the policy is checked against the jurisdiction profile, and the user sees a preview for every unit.

### 7.2 Bill run

```mermaid
flowchart LR
  A["Choose period"] --> B["Freeze policies, units, occupancy"]
  B --> C["Compute drafts"]
  C --> D["Exceptions and comparison with last bill"]
  D --> E["Approve"]
  E --> F["Issue: number and post each invoice"]
  F --> G["Message in the app to each owner"]
```

- A unit cannot be billed twice for the same head and period. The database enforces this for active regular bills. A fully credited bill can be replaced by one that links to it, and a supplementary bill needs a reason.
- **Sale during a period**: the whole bill goes to the account that owns the unit on the first day of the period, unless the society's policy apportions by day (PO-22).
- Each line stores its inputs (method, rate, quantity, policy version), so an invoice can be explained years later.
- Issuing works in batches. Each invoice and its journal entry commit together, and an interrupted run resumes where it stopped.
- The message to the owner commits with the bill, so nobody hears of a bill that does not exist. A cancelled bill takes its message back. The PDF is drawn when somebody asks for it (ADR-046).
- Each line is rounded half up to the paisa. When a fixed total is shared among units, leftover paise go to the units with the largest rounding remainders, then by unit label, so the lines always add up to the total. Optional rounding of the total to the rupee is posted to the rounding account.

### 7.3 Penalties and interest

Interest is calculated on overdue principal, by day, simple by default, after a configurable grace period. Interest is never charged on interest. Neither the rate nor the total may exceed the profile's caps, because some states limit the rate and others also limit the amount. It appears as its own line in the next bill or as a separate debit note, with the calculation shown.

Example: ₹4,500 overdue by 31 days at 12% a year is 4,500 × 0.12 × 31 ÷ 365 = **₹45.86**.

**No day is charged twice.** Each charge records the open-item component, the days covered, the rate and the principal. Periods for one component cannot overlap.

**Late information.** Four dates are kept for every payment:

| Date | Use |
|---|---|
| Paid on | Stops interest for bank transfers and online payments |
| Received on | Stops interest for cheques, provided the cheque clears |
| Cleared on | When the bank confirms the money |
| Accounting date | The ledger date. It must fall in an open period, so it may be later than the others |

When a payment is recorded late, interest already billed for days after it stopped is corrected by an automatic credit note, shown on the member statement. Which date stops interest is a society policy, and the table shows the default, which is the only choice so far.

Waivers are credit notes with a reason and approval. They never edit an invoice.

How the program does it (ADR-040):

- A bill charges interest up to the day before the bill date. Nothing is charged between bills.
- Interest is always recounted from the first overdue day. If it comes to less than was billed, a credit note is issued at once. If it comes to more, the next bill adds the rest.
- A leap year does not cost more than the yearly rate: each day of it is a 366th part.
- Dues of a closed account stop bearing interest, because no further bill is sent. No profile limits the amount of interest yet, so only the rate is checked (**CA**, legal).

### 7.4 GST

Tax treatment is a dated configuration, because the rules are disputed and may change:

- Maintenance charged by a residents' body to members is exempt up to ₹7,500 per member per month. It becomes taxable at 18% above that if the society's annual turnover is above ₹20 lakh. The limit is tested per flat.
- **Disputed**: CBIC Circular 109/28/2019 taxes the whole amount once the limit is crossed. A Madras High Court ruling taxes only the excess. On an ₹8,000 charge the tax is ₹1,440 or ₹90. The society chooses the method on its CA's advice (PO-06, **CA**).
- Which heads count towards the limit is set per charge head (**CA**).
- Quarterly bills are tested by monthly equivalent.
- The test covers every bill for the same unit and month. If a supplementary bill crosses the limit, earlier exempt bills for that month are corrected by a debit note for the tax. The running total is stored per unit and month.
- A registered society may owe tax itself on some purchases, such as security services from a supplier that is not a body corporate (reverse charge, **CA**).
- Income from outsiders, such as hall hire or tower rent, has its own treatment.

Tax is stored as its own lines on invoices, debit notes, credit notes and vendor invoices: taxable value, service code, rate, central, state or integrated tax, treatment and rule version. These fields exist from 1B even if the pilot is not registered. Document numbers are consecutive, unique in the financial year and at most 16 characters. Taxed and exempt documents can use separate series. The system warns when a credit note is too late to reduce tax, currently after 30 November following the financial year or the annual return if earlier (**CA**).

A registered society's invoices carry the required tax particulars. Tax records are exportable for returns. Filing is outside the product.

## 8. Receivables and allocation

### 8.1 Receivable accounts

A **receivable account** is one continuing relationship with someone who owes the society money (ADR-025). It names the party billed, may point to a unit, and has a type.

| Type | For | Opens and closes |
|---|---|---|
| Member | The owners of one unit | Opens with the first tenure. Continues when a co-owner is added or removed, if at least one owner remains. Closes to new bills when all owners change, and can still be paid |
| Occupant | A tenant or other occupant billed directly, for example for a booking | Follows the occupancy |
| Customer | Outsiders such as a hall hirer or tower lessee | Opened by the accountant |

Dated links connect a member account to its ownership tenures, so the register keeps its full history while the account, statement and ageing stay in one piece.

### 8.2 Open items

An **open item** is anything owed. It has a source, a due date and one or more components (ADR-026).

| Source | Example |
|---|---|
| Invoice | Monthly maintenance |
| Debit note | Interest, bounce charge, tax correction |
| Opening due | Imported arrears |
| Transferred arrear | Dues accepted by a buyer. The interest that was already billed moves as interest |

Each **component** has a charge head, a kind (principal, interest or tax), a fund and an amount. Components never change. Their unpaid amount is derived from allocations.

### 8.3 Allocation

Credits come from a receipt, an advance, a credit note, a write-off or an arrears transfer. An **allocation** links one credit to one component, with an amount, an effective date and the policy version that chose it. A mistake is corrected by a counter-row.

**Order** is a society policy (PO-07). The default is the oldest due item first and, within an item, principal before interest. Tax is settled in proportion to its principal. A part payment is spread across principal components in proportion to their unpaid amounts (**CA**). A payer may direct a payment to chosen items if the society allows it.

- **Partial payment**: allocates what was received. The rest stays due and interest continues on unpaid principal.
- **Excess payment**: becomes an **advance**, which is a liability with its own record and source. The next bill run applies it automatically unless the member opts out.
- **Unidentified payment**: goes to unidentified receipts until someone matches it.

Unpaid principal on any past date can be recalculated from components and dated allocations, without knowing today's policy.

### 8.4 Dues after a sale

The jurisdiction profile supplies the rule (PO-03). It covers three separate facts:

1. **Who is billed**: the account on which the item was raised. This does not change by itself.
2. **Who is liable**: a dated record of the parties liable for an item. Where state law makes a buyer jointly liable, the buyer is added without moving the debt.
3. **What a transfer requires**: for example, that dues are paid, or that a dues certificate is issued.

A **dues certificate** is a numbered, immutable document stating what is unpaid on a date. If the buyer agrees to take over the arrears, an approved transfer closes the old items and opens new ones with the same components and original due dates. Ageing and the split of principal and interest survive.

## 9. Standard postings

Example: an invoice of ₹4,500 made up of service charge 3,000, water 300, parking 500, sinking fund 200 and repair fund 500. The first three belong to the General fund, together 3,800. The member pays ₹5,000 online. The gateway fee of ₹23.60 is illustrative.

| Event | Fund | Debit | Credit |
|---|---|---|---|
| Invoice issued | General | Member receivables 3,800.00 | Service charges 3,000.00; Water 300.00; Parking 500.00 |
| | Sinking | Member receivables 200.00 | Sinking fund 200.00 |
| | Repair | Member receivables 500.00 | Repair fund 500.00 |
| Payment captured | General | Gateway clearing 4,300.00 | Member receivables 3,800.00; Advances received 500.00 |
| | Sinking | Gateway clearing 200.00 | Member receivables 200.00 |
| | Repair | Gateway clearing 500.00 | Member receivables 500.00 |
| Gateway settles | General | Bank 4,276.40; Gateway charges 23.60 | Gateway clearing 4,300.00 |
| | Sinking | Bank 200.00 | Gateway clearing 200.00 |
| | Repair | Bank 500.00 | Gateway clearing 500.00 |

The bank receives 4,976.40, of which 700.00 belongs to the two funds.

If ₹200 of the advance later settles a sinking-fund component, value moves between funds:

| Fund | Debit | Credit |
|---|---|---|
| General | Advances received 200.00 | Inter-fund balances 200.00 |
| Sinking | Inter-fund balances 200.00 | Member receivables 200.00 |

### 9.1 Posting matrix

"Receivables" means the control account for the account's type. Every row is a test case (see [TESTING_STRATEGY.md](TESTING_STRATEGY.md)). The accountant approves the matrix before 1B (**CA**).

| Event and starting state | Debit | Credit | Effect on allocations |
|---|---|---|---|
| Cheque received | Cheques in hand | Receivables; Advances received for any excess | Created |
| Cheque cleared | Bank | Cheques in hand | None |
| Cheque bounced, not yet cleared | Receivables; Advances received for the excess | Cheques in hand | Reversed, so the dues are open again |
| Cheque bounced after clearing | As above | Bank | Reversed |
| Bounced, and the advance was already applied | First: Receivables. Then as above | First: Advances received | The later use is reversed first, then the payment |
| Bounced, and the advance was already refunded | Receivables, through a debit note for the refunded part | Cheques in hand or Bank | New open item for the money to recover |
| Bounce charge | Receivables | Other income | New open item by debit note |
| Credit note, item unpaid | Original income, fund and tax accounts | Receivables | Settles the components credited |
| Credit note, item already paid | Original income, fund and tax accounts | Advances received | None. The member now has an advance |
| Credit note, item part paid | Original income, fund and tax accounts | Receivables up to the unpaid amount; Advances received for the rest | Settles the unpaid part |
| Write-off, approved | Bad debts, or the fund for fund components | Receivables | Settles the components |
| Arrears transferred | Receivables, new account | Receivables, old account | Old items closed, new items opened |
| Refund approved | Advances received | Refunds payable | None |
| Refund of a payment already allocated | Receivables, then Advances received | Advances received, then Refunds payable | Reversed first |
| Refund completed | Refunds payable | Gateway clearing or Bank | None |
| Refund failed at the provider | Gateway clearing or Bank | Refunds payable | None. The society still owes the money |
| Card or UPI dispute, money held | Gateway disputes | Gateway clearing or Bank | None yet. The member is told |
| Dispute won | Gateway clearing or Bank | Gateway disputes | None |
| Dispute lost | Receivables; Advances received for any excess | Gateway disputes | Reversed, as for a bounced cheque |
| Unidentified money received | Bank | Unidentified receipts | None |
| Unidentified money matched | Unidentified receipts | Receivables; Advances received | Created |
| Security deposit received | Bank | Security deposits, by party | None |
| Vendor invoice approved | Expense or asset; GST input if eligible | Vendor payables; TDS payable; Retention payable if agreed | None |
| Vendor advance paid | Vendor advances | Bank; TDS payable | None |
| Vendor advance used | Vendor payables | Vendor advances | Settles the vendor invoice |
| Vendor credit note | Vendor payables or Vendor advances | Expense or asset; GST input | Settles or adds to the advance |
| Reverse-charge tax | GST input if eligible, otherwise the expense | GST payable, reverse charge | None |
| Vendor paid | Vendor payables | Bank | Settles the vendor invoice |
| TDS deposited | TDS payable | Bank | None |
| Fund spent on a repair | Fund account | Vendor payables | None |
| Deposit placed for a fund | Fixed deposits | Bank | Investment register updated |
| Bank interest | Bank | Interest income, or the fund if earmarked | None |

Whether a fund is charged directly, or an expense is recorded and then transferred from the fund, is a presentation choice held in configuration (**CA**).

## 10. Online payments

### 10.1 Whose money

Payments settle **directly from the licensed payment aggregator to the society's own bank account**. The platform never receives, pools or forwards them (ADR-012). Under the RBI's 2025 directions, a non-bank business that collects for merchants and settles to them needs authorisation. Staying outside the flow of funds avoids that, and removes the largest financial risk to societies. Each society therefore completes gateway onboarding as a merchant, which takes time and must start early.

### 10.2 Flow

```mermaid
sequenceDiagram
  participant R as Resident app
  participant B as Backend
  participant G as Gateway
  participant W as Worker
  R->>B: pay these open items, for one or more accounts
  B->>B: create intent, compute amount on the server
  B->>G: create order
  B-->>R: checkout details
  R->>G: pay by UPI or card
  R->>B: finished, please check
  B-->>R: confirming
  G->>B: signed webhook
  B->>B: verify signature, store event, reply 200
  B->>W: process event
  W->>G: fetch payment status
  W->>B: payment, receipts, allocations and journal in one transaction
  B-->>R: receipt ready
```

**Incoming payment and receipt are different records** (ADR-026). An incoming payment is one movement of money: one gateway capture, one cheque or one bank credit. It holds the unique reference. A receipt is the document given for the part credited to one receivable account. An owner of three flats who pays once has one incoming payment and three receipts. The receipts and any unidentified part always add up to the payment. One journal entry records the capture for all accounts.

Rules:

1. The app's own success message never marks anything as paid.
2. The amount comes from the server. A captured amount that differs from the intent is still recorded as received, and an alert is raised.
3. A webhook is stored before it is processed and acknowledged quickly.
4. **Four barriers against duplicates**: unique provider event id, row lock on the intent, unique provider payment id on the incoming payment, unique posting key in the journal.
5. A scheduled job asks the gateway about pending intents and compares each day's payments and settlements, so a lost webhook is found.
6. A late capture on an expired intent is accepted. If the open items are already paid, the money becomes an advance.
7. Refunds need approval and return to the original payment method.
8. If the paid date falls in a closed period, the entry takes the first open date. The paid date is kept and used for interest.
9. Disputes and chargebacks are read from the provider, posted as in section 9.1 and shown to the treasurer with the response deadline.
10. Payment links for owners without the app are ours, random and expiring. The amount is calculated when the link is opened, so an old link never asks for the wrong sum.

### 10.3 Cost of collection

From 15 October 2026, certain UPI merchant payments above ₹2,000 carry a merchant fee of 0.4%, capped at ₹300, depending on merchant category. Many maintenance bills exceed ₹2,000. Which category a society falls in must be confirmed with the gateway, and the society must decide how it treats the cost (PO-04). Fees are posted from settlement data, never assumed.

## 11. Expenses and payables

1. A vendor invoice is entered with its document, expense account, fund, cost centre and tax details. Members who are paid back what they spent are vendors of another kind, and their claim is entered as a bill.
2. Budget availability is shown. Over-budget spending follows the society's rule: warn, or need another approval.
3. Approval routes depend on amount and fund. Some states also limit what a committee can spend without the general body, which the profile supplies.
4. Approval posts the payable, and a separate payment voucher settles it. The platform records payments and does not initiate bank transfers.
5. TDS is due when the vendor is credited or paid, whichever comes first, so an advance can trigger it. A withholding record links each deduction to its vendor invoice or advance. Rates come from a dated table under the Income-tax Act, 2025, which replaced the 1961 Act from 1 April 2026 (**CA**).
6. A bill first uses the advances of the same vendor and fund, those that were taxed already before the others. Tax is worked out on the rest, so nothing is deducted twice.
7. Without a decision of the society, two people decide about every amount, a restricted fund needs the second office and a resolution, and going over the budget is a warning. The society's own rules are proposed by one person and approved by another. They may let one person decide up to an amount.
8. The figures are kept when a bill is handed in and compared when it is approved. If an advance or a tax limit has changed them in between, the bill goes back.
9. An amount held back until work has proved good is a liability of its own with its own day. TDS is deducted on the whole bill.
10. A bill or payment that was wrong is cancelled by an opposite entry, which a second person approves. It has to be free first: nothing paid with it, and its tax not deposited.
11. Vouchers cannot touch the accounts of vendors, so vendor ageing always equals them. Opening balances of vendors are taken over once, with the opening entry.

## 12. Bank reconciliation

**The statement**

1. A statement comes as a file: CSV, an Excel workbook, or the web page that some banks call Excel. Which column is which is found from the titles, or shown once by a person, and kept for that account. More formats and bank feeds can be added as adapters.
2. The opening balance plus the lines must equal the closing balance, and every balance in between must follow from the lines before it. A file without balances needs both from the person. Otherwise the file is refused with the row where it fails.
3. Each line gets a fingerprint from account, date, amount, description, balance and its position among identical lines, so overlapping imports do not duplicate and genuine repeats are kept. Days in between may not be missing. A later file that tells other things about a day is refused.
4. Only the last four characters of the account number are kept.

**Matching**

5. In the books, one *movement* is what one entry does to the bank account. Lines of an entry that only divide it between funds are one movement. A cheque counts from the day it is cleared.
6. Only two matches are automatic: the same reference with the same amount, unique on both sides, and a voucher that was made from the line. The rest are suggestions: the same amount, near in time, with the number or name first. A person accepts them, alone or all clear ones together. One line can be several movements and the other way round, if the sums are equal. Lines that cancel each other, such as a returned payment, are matched without a movement.
7. Settlements of a payment gateway join as a second automatic reference with online payments.
8. Items found only in the bank, such as charges and interest, become proposed vouchers for the treasurer. A cheque in hand can be cleared from its line, by somebody other than who took it. Items only in the books are listed as outstanding.
9. **No double entry of the same money.** A bank reference already used on the same account raises a warning when a payment is typed in. A payment can be created from a statement line only after the system has looked for an existing match, and the line is then linked to it.

**The start.** The first statement rarely begins with the balance of the books. The difference is explained once: movements in the books that the bank had not seen yet, and items from the old books that were on the way. They stay open until a statement shows them.

**Confirming**

10. The reconciliation statement explains the difference between the two balances on a date: money in the books that is not at the bank yet, and money at the bank that is not in the books yet. What cannot be explained this way is an error, and is not accepted.
11. The accountant hands it in, with a note if lines of the bank are not in the books. The treasurer completes it. If a figure has changed since, it goes back. Completing it locks the matches up to that day. Only the latest one can be reopened, with a reason.
12. Closing a month warns if a bank account is not confirmed up to its end. It does not refuse.

Reconciliation never edits ledger entries. The check of the ledger compares every match with the books again.

## 13. Financial reports

| Report | Basis |
|---|---|
| Trial balance | Sum of posted lines to a date |
| General ledger, day book, cash and bank book | Posted lines |
| Income and expenditure statement | Income and expense accounts for a period |
| Balance sheet | Asset, liability and fund accounts at a date |
| Receipts and payments account | Bank and cash movement by category |
| Account statement and dues ageing | Receivable sub-ledger and open items |
| Vendor ageing | Vendor sub-ledger |
| Fund statement: billed, collected, invested, spent, shortfall | Lines by fund and the investment register |
| Budget against actual | Budget lines and ledger |
| GST and TDS registers | Tax lines |

- Reports read the ledger directly. At the expected volumes (see [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md)), indexed queries are fast enough. Closed periods use stored snapshots that a nightly job re-verifies.
- Each report states its as-of date, generation time and whether the period is closed.
- Layouts are templates, because statutory formats differ by state.
- The books can be exported as CSV files for up to one financial year: the journal, each statement, bills, notes, receipts, dues, vendor bills and payments, TDS and GST (ADR-047). The files and the screen use the same calculation.
- The summary of GST charged goes by the date of the bill or note, and credit notes are taken off. It shows the taxable and the exempt value, CGST, SGST and IGST. Exempt is what counted for the monthly limit and was not taxed. Charges that never count are not in it. The society's accountant decides what goes into a return (**CA**).
- Published year-end statements are stored as documents with a checksum.

## 14. Invariants

Each has a database guard, an automated test, or both. A nightly job, run once per society, checks 1, 5, 6, 7, 8, 13, 14 and 16 on live data and alerts on any difference.

| # | Invariant |
|---|---|
| 1 | Debits equal credits in every posted entry, and within each fund of the entry |
| 2 | Posted entries, lines, open-item components, issued invoices and receipts never change, and nothing can be added to them |
| 3 | Every entry belongs to one society and one period, and its date is in that period |
| 4 | Nothing posts to a closed period |
| 5 | Trial balance totals to zero |
| 6 | Sub-ledger totals equal control accounts, and unpaid components equal the receivables ledger |
| 7 | Allocations never exceed a component or the credit they use. A receipt equals its allocations plus the advance it created |
| 8 | Assets equal liabilities plus funds plus current surplus |
| 9 | One provider payment produces at most one incoming payment and one capture entry |
| 10 | Every invoice, debit note, receipt, credit note, refund and vendor invoice in final state has its entry |
| 11 | Document numbers are consecutive within a series and year |
| 12 | Interest is within the jurisdiction caps, and no component is charged twice for a day |
| 13 | Receipts plus any unidentified part equal the incoming payment |
| 14 | Inter-fund balances total zero, and the investment register equals its ledger accounts |
| 15 | A unit has at most one active regular bill for a head and period |
| 16 | The stored digest of each closed period matches its entries |

## 15. Segregation of duties

| Action | Prepares | Approves |
|---|---|---|
| Manual journal | Accountant | Treasurer |
| Bill run | Accountant | Treasurer |
| Vendor invoice | Accountant or manager | Treasurer, plus a second office above the limit |
| Refund, waiver, credit note | Accountant | Treasurer |
| Reversal of a posted entry | Accountant | Treasurer |
| Write-off, arrears transfer | Accountant | Treasurer and a second office |
| Opening balances | Accountant | Treasurer |
| Manual change of allocation | Accountant | Treasurer |
| Cash or cheque receipt | Collector records it and issues a numbered receipt | Someone else confirms the bank deposit |
| Vendor payment voucher | Accountant | Treasurer, plus a second office above the limit |
| Period close | Accountant | Treasurer |
| Period reopening | Treasurer | Chairman or Secretary |
| Vendor bank detail change | Accountant | Treasurer, after out-of-band confirmation |

Nobody approves their own document, even with both roles. The Treasurer cannot prepare and post, or reverse, alone. When the office is vacant, an acting holder or administrator approves (see [RBAC_SECURITY.md](RBAC_SECURITY.md)). Small societies may set a lower limit under which one person is enough (PO-08). Such approvals are flagged in the audit report.
