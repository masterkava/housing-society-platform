# platform

The societies on the platform, and our own staff who run it. It holds no society's own data.

- **Public**: `SocietyStatus`, `read_status`, `read_names`, `first_administrator`.
- **Surface**: `/platform/v1`, a process of its own with the `platform` database role.
- **Events**: `platform.administrator_invited.v1`, to the society concerned.

## Invariants

- Staff sign in with the company identity provider, never with a resident's account. A valid token
  is not enough: the person must also be in `platform.staff_member`.
- Staff roles give no access to any society's data. The database role cannot read it.
- The platform names the first administrator but cannot create the invitation or the role. The society
  does that, and ignores the event once it has an administrator.
- Every change is audited with the person and the reason.
- Suspension and activation are the only status changes for now. Closing comes with export.

The first staff member is added with `python -m app.entrypoints.add_staff`. The identity provider
must require a passkey or another second factor. The API cannot check that.
