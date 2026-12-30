# residency

Tenants, from the owner's wish to let a flat to the day on which they move in.

- **Public**: `OLD_APPLICATIONS`, for the deletion of old data. No module reads this one.
- **Surface**, inside a society: `units/{id}/tenant-applications`, `tenant-applications` with its
  steps for the office, and `my-tenant-applications` for owners.

## How it goes

An owner hands an application in, which also confirms it. If the office enters it, the owner agrees in
the app, or the office names the owner's letter. The office then checks identity, agreement and
police verification, or notes why one is not needed. The secretary approves, or the chairman when
the flat is the secretary's own.

## Invariants

- No check starts without the owner's word.
- The tenant's details stay in the application, with encrypted contacts, until it is approved. A
  refused tenant never enters the register.
- Approval writes the occupancy and the lease in the same transaction. Access begins on the first
  day, because roles are read from the register.
- An application belongs to the owners who made it. After a sale the new owners do not see it, and
  it cannot be approved.
- If nobody moves in, the occupancy is marked as never having held.

## Not here yet

An application that the tenant fills in, uploaded documents, and reminders before a lease ends. The details of
refused tenants go once the society has switched that on, see `privacy`.
