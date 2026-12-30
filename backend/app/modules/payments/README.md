# payments

Money that members pay, and the receipts for it. So far this is what the office takes itself: cash,
cheques and bank transfers, and the comparison with the bank's statement. Payments in the app are on hold.

- **Public**: nothing yet.
- **Surface**, inside a society: `payments` with their steps, `payments-waiting`, `receipts`, and
  for a member `my-receipts`. For the bank: `bank-accounts` with their statements, lines, matches,
  start and reconciliations, `statement-lines`, `bank-matches` and `reconciliations`.

`billing` decides what a payment settles. This module never reads or writes dues itself.

## A payment and its receipts

A payment is one movement of money, and a receipt is what one member gets for their part of it. One
cheque for three flats is one payment, one entry and three receipts.

| Method | Begins as | Then |
|---|---|---|
| Cash | received | |
| Bank transfer | received, or unidentified while nobody knows whose it is | matched, so received |
| Cheque | in hand | cleared, or bounced. Also bounced after it had cleared |

Everything except a returned cheque can be cancelled, if it was recorded by mistake. The accountant
asks and the treasurer agrees. Receipts keep their numbers, and show what became of the payment.

Every new receipt sends the member a message in the app, in the same transaction, and can be had as
PDF (`application/papers.py`, ADR-046). The message for a cheque says that it still has to clear.

## The bank statement

| File | What |
|---|---|
| `domain/statement_files.py` | Finds the table in the cells of a file, and proves its balances |
| `domain/matching.py` | What is certain, what is suggested and what is clear |
| `application/statements.py` | Bringing in a file |
| `application/matching.py` | Matches, suggestions and undoing |
| `application/from_lines.py` | A receipt, a cleared cheque or a voucher from a line |
| `application/reconciling.py` | The start, and the comparison of a day |

The other side is `accounting.public`: one *movement* is what one entry does to the bank account.
Start with FINANCIAL_ARCHITECTURE.md section 12 and ADR-045.

## Invariants

- The receipts of a payment add up to it, unless it is unidentified. The database compares.
- A receipt never changes.
- Whoever took a cheque does not confirm that it has cleared.
- Interest stops on the day of the transfer, or when the cash or the cheque was handed over. The
  entry has a later date if that month is closed.
- A cheque or transfer number that was used before must be confirmed to be another one.
- Both sides of a match have the same sum, and nothing is in two live matches. The database compares.
- A file is taken only if its balances follow from its lines, and no day between two files is missing.
- A match up to a completed day cannot be undone. Reopen the latest comparison first.
- Whoever hands in a comparison does not complete it.

## Not here yet

- Refunds and payments in the app, with the settlements of the gateway. They are on hold.
- Statements as PDF or in the old Excel format, and feeds from a bank.
- Cheques in hand from the old books. They are a balance only, until the start of a bank account names them.
- A message that a cheque came back. The message about its receipt is only taken back.
- Cheques for a later day. They are recorded on the day that is written on them.
