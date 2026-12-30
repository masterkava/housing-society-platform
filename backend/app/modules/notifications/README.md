# notifications

Delivers messages: security messages to one person, and what a society tells its members.

- **Public**: `tell_members`, `withdraw_messages`, `reach_of`, `who_was_reached`,
  `mark_source_read`, `unread_sources` for messages of a society. `AccountMessenger` for codes and
  security alerts. `AlertProvider` and `MessageProvider` are the ports for outside services.
- **Surface**, inside a society: `my-notifications`, also of one category only, and
  `my-alert-choices`.
- **Events**: `notifications.message_due.v1`, which this module also consumes to ring the phones.

## Telling members something

1. Add a text to `domain/templates.py`: its category, its title and body, and the fixed words for a
   locked phone.
2. Decide who is told. That is the caller's job, because only it knows its flats and people.
3. Call `tell_members(uow, clock, NewMessage(template, values, source_type, source_id), user_ids)`
   in the transaction of the fact itself, or in an event consumer when there are many people.
4. Teach the app to open the `source_type`.

The message is in the app when that transaction commits. The phones ring afterwards, from the
`critical` queue for emergencies and the gate, and from `bulk` for more than 25 people. A message that is
one of many, such as a bill of a bill run, sets `one_of_many` and goes through `bulk` too.

## Invariants

- The message in the app is the record. An alert on the phone is a copy, and may be turned off,
  except for emergencies and the gate.
- An alert never carries a name, a number or anything that somebody wrote.
- Phones are silent from 22:00 to 07:00 in India, except for emergencies, the gate and messages
  marked as urgent.
- No transaction is open while a push service is called. An alert that got through is not sent
  again, unless the worker died between sending it and writing that down.
- A code or a phone number is never stored or logged here, only the fact of a delivery.

## Not here yet

- A push service, and the list of each person's phones that its adapter needs. Without one, alerts
  count as failed. Local work uses the pretend one in `devtools/local_messages.py`.
- SMS, WhatsApp and email for messages of a society. An SMS adapter needs the DLT registration of
  the sender and of each text.

Old messages go once the society has switched that on, see `privacy`. Those of a notice stay, because they prove
whom it reached.
