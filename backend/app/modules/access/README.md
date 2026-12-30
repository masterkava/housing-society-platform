# access

Who belongs to a society, and what each person may do there.

- **Public**: `AccessControl`, `RoleSource`, `AppointedRoles`, `HeldRole`, `RoleKey`. `appointed_users` and
  `my_nodes` for modules that choose or tell whoever holds a permission.
- **Surface**: `/api/v1/me/societies`, `/api/v1/me/invitations`, and inside a society
  `capabilities`, `memberships`, `invitations`, `roles` and `role-assignments`.
- **Events**: consumes `platform.administrator_invited.v1`.

## Invariants

- A membership starts only when the holder of the invited phone number or address accepts.
- Nothing is allowed unless a role allows it now. Nothing is cached, so a change counts on the next
  request.
- Nobody changes their own roles, and nobody approves their own proposal.
- A society always has an administrator without an end date.
- Offices, owners, tenants and families are never appointed here. Their registers say who they are.
- All changes of roles in a society happen one after another, under one lock.

## How a decision is made

`AccessControl` collects `HeldRole`s from its `RoleSource`s. One reads
appointments. `property.RegisterRoles` reads who owns or lives in a flat, what they were allowed,
and whom they represent. `committee.OfficeRoles` reads who holds an office. A role can be limited to one flat or to some of its permissions. The use case says
what it is about: `uow.authorise("module.resource.action", Scope("unit", unit_id))`.

`capabilities` lists what somebody may do in the whole society, and in `in_buildings` what they may
do in some buildings only.

## Not here yet

Custom roles, access reviews, and messages about invitations and new roles.
