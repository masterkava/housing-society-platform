# announcements

Notices: written and published by the office, read by exactly the people they are meant for.

- **Public**: `NoticeSender`, which sends a notice when its time has come.
- **Surface**, inside a society: `notices`, `notice-audiences` and `emergency-notices` for the
  office, `my-notices` for everybody.
- **Events**: `announcements.notice_due.v1`, which this module also consumes.

## From draft to member

Whoever may manage notices writes a draft and submits it. Somebody who may publish sends it, now or
up to 90 days ahead, or returns it with a reason. They may also publish what they wrote themselves.
The version in the request makes sure that the text is the one that was read.

An emergency has no second person and no queue. It is sent inside the request, also while the
society is suspended. The sender names the number of people they saw, and it has to be right still.

## General meetings

A notice may name a general meeting: its kind and its day. The days of notice that it needs come from
the jurisdiction profile, and neither the day of sending nor the day of the meeting counts. The
office sees the last day to send it while writing. The server counts again on publishing. A notice
with too few days is refused until the publisher accepts that by name, and the audit log keeps it
(ADR-050). Without a profile for the state, nothing is checked.

## Who gets it

An audience is a union of groups: everyone, owners, residents, tenants, committee, staff. The first
three after "everyone" can be limited to buildings or flats. It is worked out from the registers when
the notice is sent, and each person is written down in `recipient`:

- a login gets it once, however many flats it has;
- whoever acts for an owner or resident is told in their place, or as well if both have a login;
- a person without a login is listed too, because somebody has to tell them another way.

A member sees what they were sent. While a notice is current, somebody who joins its audience later
sees it as well.

## Invariants

- The text and the audience of a published notice never change. A trigger guards the text of a sent
  one. A mistake is taken back, and the office keeps the notice with the reason.
- If the publisher has lost the right to publish by the time a notice is due, or the society is
  suspended, nobody gets it. It becomes `failed` and can be published again.

## Not here yet

- Attachments, events with replies, and polls.
- Facility managers who look after one building only: they may write to the whole society.
- Removal of old notices, with the other retention jobs.
