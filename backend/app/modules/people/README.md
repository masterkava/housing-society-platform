# people

People and organisations that one society knows, whether or not they use the app.

- **Public**: `known_parties`, `my_party_ids`, `party_ids_of`, `require_parties`, `insert_parties`,
  `find_by_contacts`, `represented_by`, `account_by_party`, and `link_joined_person`, which `access` calls when somebody
  accepts an invitation. `record_consent`, `notice_seen_at`, `count_informed` and `list_consents` for `privacy`.
- **Surface**: `parties`, `contact-points`, `representations`, `my-record` and `my-contact-points`
  inside a society.

## Invariants

- One person with flats in two societies has two records. Neither society can tell.
- A phone number or address is private at first. Only the person can share it with the committee. The
  administrator and the secretary can look at a private one, and each look is recorded.
- A login is linked to a record only when the invited person accepts. Nobody can link it for them.
- Sharing a number is a consent, and taking it back a withdrawal. Each is a row of its own that nobody can change.
- Two records of one person can be joined. Registers keep the old id, which leads to the new one.
- A representation is proposed by one person and confirmed by another, for stated powers and dates.
- Of an identity document only its kind and last four characters are kept. Aadhaar is not even a kind.

## Not here yet

Consents for a directory, and more viewers for a shared number than the committee.
