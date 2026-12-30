# property

Who owns each flat, who lives there, who is a member of the society, and who parks where.

- **Public**: `RegisterRoles`, the source from which `access` learns who is an owner, a tenant or a
  family member, and what a representative may do for them.
- **Surface**, inside a society: `register`, `register-confirmations`, `register-imports`,
  `party-flats`, `units/{id}/register` with `ownership`, `occupancies`, `members` and `share-certificates`,
  `member-register` and `member-list` for printing (Forms I and J), `parking-slots`, and for residents `homes`, `occupancies/{id}/occupants|children|vehicles|delegations`.

## Invariants

- Ownership and occupancy are separate. A sale leaves the tenant, and a letting leaves the owner.
- An entry holds from its first day until, not including, its last. Two never overlap where only one
  can hold. The database refuses it too.
- Shares are fractions. They are stated for all owners and make one whole, or for none. A database
  trigger checks this when the transaction commits.
- A wrong entry is marked superseded and replaced. It is never changed or deleted.
- Moving out ends the household's permissions and vehicles with it. Access stops on that day, because
  roles are read from the register on every request.
- Residents read `homes`, which holds nothing from before their own time. An owner who has let a
  flat sees the tenant and the agreement, and not the family, vehicles or children.
- Children are counted and never named.
- Once a society is running, nobody records a right of their own.
- An import brings flats, areas, people and old dues. It passes the dues to a function that
  `billing` supplies (`PropertyHttp`), and keeps nothing of them.
- An import saves every row or none. It fills empty flats and never overwrites. A dry run does all
  of the work and takes it back, so it finds what the real run would find.

## Permissions of a household

| Who | May do | May allow |
|---|---|---|
| Owner who lives there | Household, vehicles | Both, to others in the household |
| Owner who has let it | Nothing in the household | Vehicles, to the tenant |
| Tenant | Household | Household, to others in the household |
| Others at home | What they were allowed | Nothing |

## Not here yet

Nominations, moved flats after a merge or split, and events, which start with their first reader.
