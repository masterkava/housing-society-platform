# Society office

The web app for a society's administrators, committee and accountant. It uses only `/api/v1`.

```sh
make stack    # the backend, with invented people
make office   # http://localhost:5173
```

Sign in as `asha@example.com`, who administers both invented societies. The code appears at
http://127.0.0.1:8000/local/messages.

- The access token stays in memory. The refresh token is in a cookie that no script can read, so a
  reload continues the session. Only one tab at a time renews it, because each refresh token works once.
- The society is part of the address. Everything on screen is loaded anew when it changes, and the
  cache is emptied at sign-out.
- What a person sees follows the permissions from `/capabilities`. The server decides every time.
- Every text is in `src/i18n/en.ts`. The server's error codes are mapped to wording there.
- The app and the API must share one origin. Serve `/api/` from the API and `index.html` for every
  other unknown path. Send `frame-ancestors 'none'` as a header, because a page cannot set it.
