# identity

Who somebody is: accounts, codes, passwords, second factor and signed-in devices. It knows nothing
about societies or roles.

- **Public**: `SessionAuthenticator`, the kernel's `Authenticator`.
- **Surfaces**: `/api/v1/auth` without a token, `/api/v1/me` for the person's own account.
- **Events**: none. Security events go to `audit.account_audit_record`.

## Invariants

- One open account per verified phone number and per verified email address.
- Asking for a code gives the same answer whether or not an account exists.
- Phone numbers, addresses and authenticator secrets are encrypted. Codes, passwords, recovery
  codes and refresh tokens are stored only as hashes.
- An access token names a user and a session. Every request checks that the session is still open,
  so signing out works at once.
- Only one refresh token of a session is current. Using an older one ends the session. The one
  exception is a repeat within 30 seconds whose answer was never used, because it was lost.
- Changing a contact, password or authenticator needs a recent sign-in, or the authenticator if
  there is one. It signs the other devices out and tells the person.
- A phone number whose account was unused for 90 days may belong to somebody else by now. A code
  sent to it then opens a new, empty account, and a society has to invite the person again.
- No use case calls a provider inside a transaction.

Everything here uses the `identity` database role. The `app` role can read only whether the
signed-in person's own session is open.

Limits and lifetimes are in `domain/rules.py`.
