# Platform console

The web app for the platform's own staff. It registers societies, invites their first administrator,
starts and suspends them, and shows what the team did. It uses only `/platform/v1` and never shows a
society's own data.

```sh
make stack     # the backend, with a pretend company sign-in
make console   # http://localhost:5174
```

Choose Meera (super admin) or Nikhil (operations). Both are invented.

- Staff sign in with OpenID Connect and PKCE. The token stays in memory, so a reload signs in again.
- What a person sees follows the permissions from `/platform/v1/me`. The server decides every time.
- Every text is in `src/i18n/en.ts`. The server's error codes are mapped to wording there.
- `public/config.json` names the identity provider. **Each deployment replaces this file.** One build
  serves every environment.
- The console and the API must share one origin. Serve `/platform/` from the API and `index.html` for
  every other unknown path. Send `frame-ancestors 'none'` as a header, because a page cannot set it.
