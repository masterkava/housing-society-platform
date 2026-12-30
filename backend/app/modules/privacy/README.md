# privacy

What people were told about their data, and the deletion of what has grown old.

- **Public**: `DELETION_DUE`, `Deleter` and `offers`, for the worker. No module reads this one.
- **Surface**, inside a society: `privacy-notice` for everybody, `consent-records`, `deletion-rules` and
  `deletion-runs` for the office.
- **Events**: `privacy.deletion_due.v1`, which this module also consumes. It is held back until the
  night it is meant for, and each round plans the next one.
- **Reads** consents from `people`, which stores them. What is old comes from the module that owns it,
  as `OldRecords` (`app/core/retention.py`), put together in `app/entrypoints/composition.py`.

## How data is deleted

1. The administrator or the secretary proposes a number of days for one kind of data, and writes down who
   confirmed it and when. That is meant to be a lawyer.
2. The chairman approves, with a fresh second factor. The page shows how many records would go.
3. The first round runs the next night at 2:30 in India, and then one each night.
4. The administrator, the chairman or the secretary can stop it at any moment, with a reason.

| Kind | What | Counted from | Suggested |
|---|---|---|---|
| `visitors` | Entries at the gate, and passes | Last change | 365 days |
| `helpers` | Stays and ended links of daily help, then the person. Not whom the office took off the list | Last change | 365 days |
| `incidents` | What guards reported, once it is closed | Last change | 1,095 days |
| `applications` | Tenants who were refused, withdrew or never handed in | Last change | 365 days |
| `messages` | Messages of the app, but not those that prove who got a notice | Day of the message | 365 days |
| `technical` | Answers kept for a repeated tap | Their expiry | 365 days |

## Invariants

- **Nothing is deleted without an active rule.** No rule comes with the program. The suggested days are only
  what the form shows first.
- No period is shorter than 365 days (PO-23). The code, the table and a trigger each refuse it.
- The proposer never approves. The table refuses that, too.
- Only the role `retention` can delete, and only from the tables in its migration. It cannot read a name, a
  number or a text. A trigger looks at the rule and at the database's own clock for each row (ADR-053).
- A period is never changed. Another one is a new rule that takes the place of the old one.
- Each round leaves one row with the kind and the number, and no trace of whose records went.
- Reading the notice is not a consent, and the app does not call it one.

## Adding a kind

1. Offer the rows as `OldRecords` in the module that owns them, with `count` and `delete` on the same condition.
2. Add the kind to `OldKind`, with suggested days, and to the check of `privacy.deletion_rule`.
3. In a migration, grant `retention` the `DELETE` and the columns that tell the age, and add the trigger
   `require_old`. Rows that must stay get the trigger `keep`.
4. Add it to `OLD_RECORDS`, to the labels in `packages/domain` with both translations, and to the tests.

A new meaning of the notice needs a higher `NOTICE_VERSION`. Everybody is then asked to read it again.

## Not here yet

- Files: unused uploads, withdrawn papers, complaints and their photos. They need deletion in the storage (PO-12).
- Links of daily help to a household that moved out without ending them. `retention` does not read the registers.
- People who moved out, old notices, and events in the outbox.
- A hold on single records. Until then the office stops the whole kind.
- Asking for access, correction or deletion inside the app. The notice sends people to the secretary.
- Purging finance and audit records. That needs its own authorisation, see `DATABASE_DESIGN.md` section 7.
