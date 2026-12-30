# payments

Money that members pay, and the receipts for it. So far this is what the office takes itself: cash,
cheques and bank transfers. Payments in the app follow in phase 1C.

- **Public**: nothing yet.
- **Surface**, inside a society: `payments` with their steps, `payments-waiting`, `receipts`, and
  for a member `my-receipts`.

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

## Invariants

- The receipts of a payment add up to it, unless it is unidentified. The database compares.
- A receipt never changes.
- Whoever took a cheque does not confirm that it has cleared.
- Interest stops on the day of the transfer, or when the cash or the cheque was handed over. The
  entry has a later date if that month is closed.
- A cheque or transfer number that was used before must be confirmed to be another one.

## Not here yet

- Refunds, and payments in the app (1C). The bank statement is compared with these records there.
- Cheques in hand from the old books. They are a balance only.
- Cheques for a later day. They are recorded on the day that is written on them.
