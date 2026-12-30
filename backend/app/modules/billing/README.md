# billing

What members owe, and why: charges, bills, interest, GST, corrections, and what settles them. How
the money arrives belongs to `payments`.

- **Public**: the names of accounts and the comparisons with the ledger, which `accounting` uses,
  `BillIssuer`, the worker's half of a bill run, and `logins_of_accounts`, who may open an account.
- **Surface**, inside a society: `billing-policies`, `charge-heads` with prices, readings and a
  preview, `bill-runs`, `invoices`, `billing-notes`, `adjustments`, `receivable-accounts` with
  statements, `dues-ageing`, `gst-charged`, `opening-balance`. For a member: `my-dues` and the documents behind it.
- **Event**: `billing.bill_batch_due`, which the module sends to itself for each batch of bills.

## How it is arranged

| File in `application` | What it does |
|---|---|
| `settings`, `members` | The society's rules and prices. Which account a flat is billed to on a day |
| `owed` | What is unpaid now, or was on a past date |
| `credits` | What reduces dues, in the society's order, and how it is taken back |
| `interest_due` | Interest, always recounted from the first day |
| `documents` | Bills, debit notes and credit notes: number, entry, open item and tax together |
| `runs`, `adjustments` | The steps that two or three people take |
| `statements`, `own` | Reading, for the office and for a member |
| `gst`, `exports` | GST charged, for the returns. The files that billing adds to the export of the books |
| `papers` | What a bill says as PDF. `core/paper` draws it (ADR-046) |
| `brought` | Old dues from the society's list, a note for the accountant and not in the books |
| `opening`, `accounts` | What came from the old books. The checks before a month closes |

The rules without a database are in `domain`: prices, sharing, interest, tax and the order of
settling.

## Bills

A draft works out every flat and names what is missing, such as a meter reading. The accountant
hands it in and somebody else approves it. If anything changed since, approval is refused and the
draft is worked out again. The worker then issues 25 bills in each transaction and remembers how
far it came, so a run that was interrupted goes on without repeating or leaving out a number.

Each owner who can sign in gets a message in the app in the same transaction. If the bill is cancelled,
the message is taken back.

## Invariants

- One account for each member and flat accepts new bills. It follows the sale of the flat when the
  next bills are worked out.
- A flat pays a charge once for a month. No component pays interest twice for a day. The database
  refuses both.
- Issued documents, open items and allocations never change. A correction is another document, and
  a reversal is another credit, below zero.
- What is unpaid equals the receivables in the ledger, for each account and fund, and so do
  advances. No month closes while they differ, or while a run is half issued.
- Nobody approves their own. Write-offs and transfers also need the chairman or the secretary.

## Not here yet

- Refunds, and a payer who chooses which bill to settle (1C).
- Accounts for tenants and outsiders, such as a hall hirer.
- Dues certificates, and the record of who else is liable after a sale.
- Credit notes, debit notes and statements as PDF.
- An accountant's word on the PDF of a bill with GST, such as whether it must be called a tax invoice.
- Interest on what a former owner owes, and a limit on the amount of interest. No state profile
  that we have asks for the second.
