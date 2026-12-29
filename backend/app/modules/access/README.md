# access

Who belongs to a society, and what each person may do there.

- **Public**: `AccessControl`, `RoleSource`, `AppointedRoles`, `HeldRole`, `RoleKey`.
- **Surface**: `/api/v1/me/societies`, `/api/v1/me/invitations`, and inside a society
  `capabilities`, `memberships`, `invitations`, `roles` and `role-assignments`.
- **Events**: consumes `platform.administrator_invited.v1`.

## Invariants

- A membership starts only when the holder of the invited phone number or address accepts.
- Nothing is allowed unless a role allows it now. Nothing is cached, so a change counts on the next
  request.
- Nobody changes their own roles, and nobody approves their own proposal.
- A society always has an administrator without an end date. Three offices have one holder each.
- All changes of roles in a society happen one after another, under one lock.

## How a decision is made

`AccessControl` collects `HeldRole`s from its `RoleSource`s. Today the only source is appointments. F2
adds owners, tenants, representatives, delegations and office holders, each as a source that reads
its own register. A role can be limited to one flat or to some of its permissions. The use case says
what it is about: `uow.authorise("module.resource.action", Scope("unit", unit_id))`.

## Not here yet

Custom roles, delegation records, access reviews, and messages about invitations and new roles.
