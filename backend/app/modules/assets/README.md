# assets

Maintenance contracts of the society: lifts, water tanks, pest control, fire extinguishers and the
rest, with a reminder before each one ends. Equipment, work orders and meters come in release 4.

- **Public**: `ContractReminder` with the event below, for the worker.
- **Surface**, inside a society: `maintenance-contracts` and `maintenance-contract-vendors`.
- **Events**: `assets.contract_ending.v1`. It is held back until 9:00 in India, 30 days before the
  last day, and this module also consumes it.

## How it works

One row is one term. A renewal is a new row that names the one before it, so prices and companies of
earlier years stay readable. Where a contract stands (`upcoming`, `running`, `ending`, `lapsed`,
`renewed`, `closed`) follows from the dates and is never stored.

The company is a vendor of `expenses`, or only a name until the accountant adds the vendor.

Whoever manages contracts is told, and the chairman and the treasurer. If less than 30 days are left
when a contract is entered, they are told at once.

## Invariants

- People are reminded once for each last day. An event for another last day, or for a contract that
  was renewed or closed, does nothing.
- One contract has at most one open renewal. If that one is closed, the reminder counts again.
- A lapsed contract stays in the current list until somebody renews or closes it.
- The amount is a note. Bills and payments are in `expenses`.

## Not here yet

- Contracts limited to one building. A facility manager of one building does not see the register.
- Visits of the company, work orders and costs, which come with the rest of `assets`.
