# accounting

The society's double-entry books. Bills, receipts and expenses will post here, and every statement is
worked out from the posted lines.

- **Public**: `post`, the only way into the journal, with `Posting` and `Line`; `balances`; `Books`
  with the accounts and funds; the protocols `SubLedgerNames` and `LedgerCheck`, and `BookFile`, through
  which a module above adds names, checks and files for the export. They are passed in at `app/entrypoints/composition.py`.
- **Surface**, inside a society: `books`, `financial-years`, `accounting-periods`, `close-requests`,
  `accounts` with their ledgers, `funds`, `deposits`, `vouchers`, `journal-entries`, `ledger-check`,
  `reports` and `book-exports`.

## Where things are

| File | What |
|---|---|
| `domain/ledger.py` | Lines, balancing between funds, the closing entry, digests |
| `domain/charts.py` | The accounts and funds that a society starts with. **To be confirmed by a chartered accountant** |
| `application/posting.py` | `post`. Nothing else writes to the journal |
| `application/vouchers.py` | What people write themselves, and reversals |
| `application/periods.py` | Opening and closing months, and closing a year |
| `application/reports.py` | Statements and ledgers |
| `application/exports.py` | The books as CSV files, with those that other modules add |
| `application/money.py` | Movements of a bank account, for comparing it with the bank |
| `application/checks.py` | Invariants 1, 5, 6, 14 and 16 on live data |

## Invariants

- An entry balances in total and within each fund. The program adds what one fund then owes another.
- A posted entry never changes and never gets another line. The database refuses it, also when
  asked with direct SQL. A mistake is taken back by a second entry.
- One person prepares and another posts, closes or reopens, even if somebody holds both roles.
- Posting shares a lock on the period and closing takes it alone, so no entry slips in.
- Closing stores a digest of every entry. `ledger-check` and each closing compare it again.
- An export needs a fresh second factor and leaves an audit record. Its figures come from the same
  use cases as the screen.
- An approved request that fails a check changes nothing.

## Configured, not coded

The chart, the names and codes of accounts, the funds and how each is shown. The first month of the
year comes from the society's profile.

## Not here yet

A nightly run of the checks with an alert (it needs the scheduler role), a copy of the digests in
write-once storage (cloud account), published statements as documents, and a file for Tally (needs a
sample from an accountant).
