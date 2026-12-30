# expenses

What the society buys and pays: vendors, their bills, payments to them, tax that is kept back, and
the budget. It records payments and never moves money.

- **Public**: the taking over of vendors with the opening entry, and the names of vendors for
  `assets`.
- **Surface**, inside a society: `vendors` with `bank-details`, `vendor-bills`, `payables`,
  `vendor-payments`, `budget`, `expense-policy`, and the reports `vendor-ageing`, `tds-register`,
  `tds-to-pay` and `gst-purchases`.

## The way of a bill

| Step | Who | What happens |
|---|---|---|
| Draft | accountant or facility manager | The preview shows tax, advances and warnings. Nothing is stored |
| Hand in | the same | The figures are kept |
| Approve | treasurer | They are compared and posted. A changed figure sends the bill back |
| Agree | chairman | Only above the society's limit, for a restricted fund, or over the budget if the society says so. The bill is posted then |

A payment goes the same way. After approval it waits until the accountant writes down that it was
paid, and only then it is posted.

`vendor_item` holds what is owed, held back or paid in advance, and `vendor_settlement` what reduced
it. See ADR-043.

## Invariants

- Nobody approves what they prepared, unless the society's rule for small amounts allows it.
- The items of a day equal the accounts of vendors in the books. Vouchers cannot touch those.
- An advance that was taxed is set off before tax is worked out, so tax is kept back once.
- A bill number is used once for each vendor and financial year.
- Two payments cannot ask for the same money.
- New bank details are used only after somebody else has asked the vendor. Accounts and PANs are
  encrypted, and never logged.
- Nothing posted is changed. Cancelling adds an opposite entry and needs a second person.

## Rates of tax

`domain/withholding.py` has a dated table. A change of law adds a row with its first day. A chartered
accountant has to confirm the table before real use.

## Not here yet

- Comparison with the bank statement (1C).
- A sign-in for vendors, purchase orders, quotations and work orders.
- Files for the government's portals, and certificates for vendors.
