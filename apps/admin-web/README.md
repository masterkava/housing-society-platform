# Society office

The web app for a society's administrators, committee and accountant. It uses only `/api/v1`.

```sh
make stack    # the backend, with invented people
make office   # http://localhost:5173
```

Sign in as `asha@example.com`, who administers both invented societies. The code appears at
http://127.0.0.1:8000/local/messages. In Green Park, `esha@example.com` is the accountant,
`chitra@example.com` the treasurer and `devan@example.com` the chairman. `hema@example.com` is the auditor, who
only reads. Its books hold an invented
year up to today, with a voucher and the closing of a month waiting for the treasurer. The last three
months are billed. The next bills, a correction, a cheque and an unexplained transfer wait for somebody.
A bank statement is brought in, with some lines matched and others open.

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
- The society's list is in `src/features/society-list`. `columns.ts` guesses what a title means, and `read.ts` turns the
  table into one row for each person. The page shows every guess. The server checks all rows after each change, and its
  errors name a row, which the page turns into the line of the spreadsheet and a field to correct it in.
- `public/society-list-example.xlsx` is written by `scripts/society_list_example.py`.
- The pages about accounts are in `src/features/books`. They never add or subtract: every total,
  difference and balance comes from the server, also while a voucher is being typed. Amounts are text
  from end to end.
- A statement prints without the rest of the page. The browser can save it as a PDF.
- `books/export.tsx` saves the books as CSV files, `billing/gst.tsx` shows the GST charged, and `member-registers.tsx`
  prints the I and J registers, with dotted lines for what the app does not keep.
- The pages about bills and receipts are in `src/features/billing`. A price is shown flat by flat before
  it is saved, and a bill flat by flat before it is issued. What both apps say about them is in `@hsp/domain`.
- The pages about vendors, their bills and the budget are in `src/features/expenses`. While a bill is typed,
  the server works out tax, advances and warnings. Approve appears only for somebody who may do it.
- The pages about the bank are in `src/features/bank`. `src/features/cells.ts` turns a CSV, an Excel workbook or a web page into rows
  of text, without a library, and the server makes sense of them. The file itself stays on the computer.
- A file goes from the browser straight to the storage, with `uploadFile` from `@hsp/society-client`. Any page
  that takes a file uses it. The storage is another site, so name it when you build:
  `FILE_STORAGE_ORIGIN=https://files.example.com pnpm build`. Without it the browser refuses uploads. The
  storage must allow `PUT` and the header `Content-Type` from the office's address (CORS).
- A paper opens in a new tab. A restricted one has no address of its own and is fetched with the access token.
- Complaints are in `src/features/complaints`. The server says with each one what this person may do now (`may`), and
  the page shows nothing else. The view of the list is part of the address.
- Photos of a complaint come from the storage, too, so `FILE_STORAGE_ORIGIN` also allows its pictures.
- Every text is in `src/i18n/en.ts` and the files `en-*.ts` beside it. The server's error codes are mapped to wording there.
- The list of daily help is in `src/features/helpers.tsx`. Attendance is loaded only when somebody asks for it,
  because each look is recorded.
- Visitors, gates and incidents are in `src/features/gate.tsx`, their texts in `en-gate.ts`. Each look at the list of
  visitors is recorded, so the page does not load it before somebody opens it.
- Personal data is in `src/features/privacy.tsx`: how long old records stay, who read the notice, and what was deleted.
  Nothing is deleted until somebody proposes a period there and the chairman approves it.
- The app and the API must share one origin. Serve `/api/` from the API and `index.html` for every
  other unknown path. Send `frame-ancestors 'none'` as a header, because a page cannot set it.
