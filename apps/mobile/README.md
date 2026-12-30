# Society app

The app for residents and for guards. It uses only `/api/v1`, through the same session and calls as the society
office. Committee and staff modes are added by the phases that need them.

```sh
make stack   # the backend, with invented people
make app     # http://localhost:8081. Scan the QR code to open it on a phone in Expo Go
```

Sign in as `farah@example.com`, who owns a flat and has bills, or as `asha@example.com` from the
committee. `gopal@example.com` is the guard: open the app a second time in a private window to see both
sides of a visit. The code appears at http://127.0.0.1:8000/local/messages. On a phone,
set `EXPO_PUBLIC_API_URL` to the address of your computer, for example `http://192.168.1.10:8000`.

- `src/app/` holds the routes and nothing else. Screens are in `src/features/`.
- The refresh token is in the keychain or keystore. The web preview has nowhere safe to keep it, so
  a reload there signs out. The access token stays in memory.
- Without a network the person stays signed in. Only the server's refusal ends a session.
- The society is part of the address, and the cache is emptied at sign-out.
- What a person may do at home comes from the server with each home. A button that is missing is a courtesy. The
  server decides.
- The Bills tab shows an owner their own accounts only: what is to be paid, and each bill, receipt and
  note behind it. All amounts and states come from the server. The app adds nothing up.
  Each bill and receipt can be downloaded as PDF, which the server draws. New ones are announced on the Home
  tab until they are opened or the Bills tab is.
- Documents are behind the Society tab. An ordinary one opens by a link that ends after five minutes. A
  restricted one, such as a paper of a flat, is fetched with the access token, kept in the app's own cache
  until the next one is opened, and handed to the phone's share sheet (`src/services/open-paper.ts`).
- Whoever lives in a flat answers the gate on the Home and Gate tabs. Both ask the server again every
  few seconds, because no push service rings the phone yet.
- Daily help is in `src/features/helpers.tsx` for homes, inside the Gate tab, and in `gate-helpers.tsx` for guards.
- Gate mode (`src/features/gate.tsx`) has tabs of its own and shows only what the server sends to guards.
  A tap that is repeated after a lost connection carries the same key, so it counts once.
- Complaints start on the Home tab. Staff who were given one find it there first: sign in as `ganesh@example.com`.
  Photos come from the phone's own picker, which shows the app only what was chosen (`src/services/pick-photos.ts`).
  They are made smaller before they are sent.
- Four tabs for residents: Home, Gate, Bills and Society. Notices, complaints, documents and one's own page are
  behind Society. The person at the top right of every tab opens one's own page.
- The notice about personal data is `src/features/privacy.tsx`, behind one's own page, and on the Home tab until it was read.
  How long things stay comes from the server. The other sentences are in the texts, so when their meaning changes,
  raise `NOTICE_VERSION` in `backend/app/modules/privacy/domain/notice.py`.
- Every text is in `src/i18n`: `en.ts`, `mr.ts` and `hi.ts` have the same shape, and a missing text fails the type
  check. Labels shared with the office are in `packages/domain`, in English. **No native speaker has checked the
  Marathi and Hindi yet.** Read `m` while something is drawn, never at the top of a file.
- Language and larger text are kept on the phone (`src/services/view.ts`). Texts use `Text` and `TextInput` of
  `src/components/text.tsx`, which choose the font for Devanagari and the size.
- Tests render the screens with `react-native-web`. They check wording, requests and accessibility,
  not how a real phone draws them. `pnpm build` compiles the bundles for iOS, Android and web.
- The preview is not deployed. Residents get the app from the stores.
