# committee

Which committee is in office, and who is chairman, secretary, treasurer or committee member.

- **Public**: `OfficeRoles`, the source from which `access` learns who holds an office.
- **Surface**, inside a society: `committee` for every member, `committee-terms` and
  `office-holdings` for those who look after it.

## Invariants

- One person proposes an office holder and another agrees. The chairman agrees to everybody else,
  and any of the three single offices agrees to a new chairman. The database refuses a decision by
  the proposer. Nobody decides about themselves.
- While a society is being set up, an office that nobody could agree to starts at once.
- Chairman, secretary and treasurer have one holder at a time. A successor's first day ends the
  predecessor's time. Somebody acting has a last day and never replaces a regular holder.
- The role begins and ends with the office, on every request. An office of somebody without a login
  gives no access.
- A running society always keeps an office holder who could agree to a new committee.
- The planned end of a term is a reminder. A committee stays in office until the next one starts.

## Not here yet

An administrator whom an authority appoints in place of the committee. The platform records that
person after checking the order, so it belongs to the platform console.
