# billing

What members owe. So far this is only what a society brings from its old books. Charges, bills,
interest, receipts and allocation follow in phase 1B.

- **Public**: `ReceivableNames` and `open_items_agree`, which the ledger uses to name an account and
  to compare what is unpaid with its own total.
- **Surface**, inside a society: `opening-balance` with its steps, and `receivable-accounts`.

## Opening balances

The accountant types the old trial balance, and lists what each flat owes with the original due
date. A draft may be wrong, and says how. Once both agree it can be handed in. The treasurer posts
it as one entry on the first day of the books, and every due becomes an open item of its own.

## Invariants

- One account for each member and flat accepts new bills.
- An open item and its components never change, and the components add up to its total. The
  database refuses anything else.
- What is unpaid equals the receivables in the ledger, for each account and fund. No month closes
  while they differ.
- The entry is posted once. Nobody posts their own.

## Not here yet

Everything after the first day: see phase 1B in `docs/architecture/IMPLEMENTATION_ROADMAP.md`. An
account does not follow the sale of a flat yet.
