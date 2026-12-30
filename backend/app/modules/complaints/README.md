# complaints

What is broken or not as it should be: residents say so, the office gives it to somebody, and the
resident confirms that it is put right.

- **Public**: `Clockwork` with the two events below, for the worker.
- **Surface**, inside a society: `my-complaints` for residents and owners, `my-complaint-work` for
  whoever repairs, `complaints`, `complaint-counts`, `complaint-assignees` and `complaint-rules` for
  the office. One complaint has the same address for everybody.
- **Events**: `complaints.deadline_passed.v1` and `complaints.confirmation_lapsed.v1`. Both are held
  back until their moment, and this module also consumes them.

## The life of a complaint

`open`, `assigned`, `in_progress`, `on_hold`, `resolved`, `closed`, and `reopened`. What may follow
what is in `POSSIBLE` (`domain/complaints.py`). Every step is a line of the timeline, which is never
changed. A closed complaint also says how it ended: `done`, `declined` or `withdrawn`.

- Whoever is given a complaint has a login and answers for it. Somebody without one, such as a
  plumber from outside, is named as the `helper`.
- Each kind has a time allowed, normal and urgent. A society may change it, and may name who gets
  new ones of that kind. When the time passes, the office, the chairman and the person who has it are told, once.
- Putting it on hold needs a reason and a last day, which the resident reads. That day becomes the
  new limit.
- A complaint that was put right closes after seven days without an answer. It can be opened again
  for 14 days after it was put right. A rating can also be given later.

## Who sees it

| Who | What |
|---|---|
| Whoever raised it | Always. They can act on it as long as they live there or own the flat |
| The household | What is wrong in the home, and what the office wrote down for the flat |
| The owner of a flat that is let | Only what the person who raised it shared, or what they raised themselves |
| Whoever works on it | While it is theirs, and while they have a role for it |
| Office and committee | All. A role for one building sees that building only |

Nobody else learns that a complaint exists. Later residents and owners see nothing of those before
them. Notes of the office are left out of the answer to residents, with their photos.

The answer lists what this person may do now (`may`). The apps show only that, and every step checks
it again.

## Invariants

- The number counts up within a year of India and has no gaps. It is given under a lock.
- A late event does nothing when the complaint has moved on: it carries the time it was meant for.
- Photos are files of `documents`. The complaint is read without the storage. The addresses of its photos
  are a request of their own, and end after five minutes.
- One person raises at most 20 complaints a day.
- Repairs go on while a society is suspended. New photos and changed rules do not.

## Not here yet

- More than one level of escalation, and work that repeats, which comes with `assets`.
- Costs, vendors and work orders.
- A facility manager of one building gives and closes complaints there. Writing down one for
  somebody needs the list of buildings, so the page offers it only to roles for the whole society.
- Removal of old complaints and their photos, with the other retention jobs.
