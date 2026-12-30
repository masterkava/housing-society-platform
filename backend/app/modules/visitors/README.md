# visitors

Who comes through the gate, who said yes, and who is still inside.

- **Public**: `ANSWER_DUE`, `AnswerClock`, `OLD_VISITORS`, `OLD_HELPERS` and
  `OLD_INCIDENTS`, for the worker. No other module reads this one.
- **Surface**, inside a society: `gate/...` for guards, `my-visitors`, `my-visits`, `visits/{id}/answer`,
  `visitor-passes` and `delivery-choice` for homes, `visits`, `gate-settings`, `gates` and
  `incidents` for the office. For daily help: `gate/helpers`, `my-helpers`, `helper-links/{id}/...`
  for homes, and `helpers` for the office.
- **Events**: `visitors.answer_due.v1`, which this module also consumes. It turns "waiting" into "no
  answer" when the time is over.
- **Reads** the present households from `property`, names from `people`, and tells people through
  `notifications`.

## How somebody comes in

| Ground | When |
|---|---|
| `resident` | Somebody of the household answered in the app |
| `pass` | The household expected them |
| `choice` | The household decided once for all deliveries |
| `called`, `supervisor` | The guard's word for what somebody told them, with a reason. The office can list these |
| `society` | For the society itself and not for a flat |
| `emergency` | Never kept waiting |

`domain/visits.py` holds the states and which one may follow another.

## Daily help

Maids, cooks, drivers and others who come most days. One `helper` is one person for the whole society,
with a five-digit number that they say at the gate (a visitor's code has six). A `helper_flat` is the
link to one household, and a `helper_stay` is one time inside.

- A home adds somebody new, or somebody known by their number. The office can also add a flat. That is
  only proposed if somebody of the home has the app, and otherwise counts at once.
- The guard taps once for in and once for out. Each home with an active link that wants messages gets
  one when the helper comes.
- An exit that nobody recorded is marked `exit_missed` and gets no time. A new day never adds hours
  to the day before.
- A stay names no flat, because a gate sees people and not where they go. A home sees the stays between
  the start and the end of its own link, and is never told for whom else the person works.
- A move-out ends the link. Whoever moves in begins with nothing.
- The office can take somebody off the list, with a reason that only the office reads. The homes are
  told that it happened. It cannot be undone, and the number is not used again. The number of a helper who simply stopped is free once
  their record was deleted (`privacy`).

## Invariants

- Silence is never an approval. An explicit refusal cannot be overridden.
- The office sees who came, but never answers for a household.
- A visitor belongs to one household (`occupancy_id`), not to the flat. The next tenant, the owner who
  let the flat and a second household in it do not see them. A move-out ends all passes at once,
  because a pass counts only while its household lives there.
- What a guard receives is built in `api/gate_routes.py` only, from a fixed list of fields that a test
  compares. No phone number, owner or earlier shift is in it.
- Nobody comes in without a ground, and nobody leaves who did not come in. The database checks both.
- No phone number of a visitor is asked for. Audit records never name one.
- The office sees the last 90 days (PO-14). Each look is recorded.
- A tap that is sent twice records one visitor.

## Not here yet

- Entry without a network. The guard's screen says when it is out of date, and the paper book is used
  until it is back. This needs enrolled gate devices and signed codes, so the code of a pass is six
  plain digits that are checked on the server.
- A page or a QR code for the visitor. The household passes the digits on.
- A ringing phone. That needs a push service, see `notifications`. Until then the app asks again every
  few seconds while it is open.
- Calls that hide the number. Guards use the intercom.
- The attendance of the society's own staff. It comes with the staff module.
- Photos of helpers, the days and hours on which they may come, and any check of their identity.
- Photos of visitors, parcels and incidents.

Old entries, passes, closed incidents, and the stays and names of helpers go once the society has switched that on, see
`privacy`.
