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
- Some steps need a fresh second factor. The server says so, `src/app/second-factor.tsx` asks for it,
  and the request that needed it is sent again. Nobody has to fill in a form twice.
- A dialog with a form is a `FormDialog` (`src/app/form.tsx`). It shows what the server refused beside
  the field, and reads everything on screen again after a change.
- Contact details arrive masked. Showing one is a request of its own, which the server records.
- The import reads the CSV in the browser (`src/features/csv.ts`) and sends rows. The server checks
  them all, and saves only after a check without errors. Its errors name a row, which the page turns
  into the line of the spreadsheet.
- Every text is in `src/i18n/en.ts`. The server's error codes are mapped to wording there.
- The app and the API must share one origin. Serve `/api/` from the API and `index.html` for every
  other unknown path. Send `frame-ancestors 'none'` as a header, because a page cannot set it.
