# Application Architecture

## 1. Applications

| Application | Technology | Users | Delivery |
|---|---|---|---|
| Mobile | React Native, Expo, TypeScript | Residents, committee, guards, staff | App stores, one app |
| Admin web | React, Vite, TypeScript | Administrators, committee, accountant, manager | Browser |
| Platform console | React, Vite, TypeScript | Our own staff | Browser, separate origin |

All three live in one JavaScript workspace and use one generated API client per API surface.

### Admin and super-admin: separate or shared?

| Option | For | Against |
|---|---|---|
| One app, two areas | One build | Platform code and routes ship to every society user. One cross-site scripting flaw or cookie serves both. Shared release timing |
| Two repositories | Full separation | Duplicated components, drift |
| **Two apps in one workspace** | Separate origin, cookies, sign-in, network limits and releases, with shared packages | A second build and deployment |

**Recommendation: two apps in one workspace** (ADR-015). Super-admin compromise would affect every society, so it deserves its own security boundary. The console starts very small: onboarding, activation and support access.

## 2. Mobile application

### 2.1 One app with modes

A person can be an owner, a committee member and a tenant elsewhere. The app therefore asks "which society, and in what capacity?" and builds its navigation from the server's answer.

After sign-in the app loads the user's memberships and, for the selected society, a **capabilities** response: units, permissions, entitlements and available modes. Navigation is drawn from it. Role names are never compared in client code.

| Mode | Shown to | Home screen focus |
|---|---|---|
| Resident | Owners, tenants, family | Dues, visitors, complaints, notices |
| Committee | Office holders | Approvals waiting, collections, open complaints |
| Gate | Guards | Scan, expected visitors, inside now |
| Staff | Society staff | Today's shift, tasks, leave |

A user with several modes can switch. Gate mode on a shared device is locked to that device and cannot switch.

### 2.2 Navigation

```text
app/
  (auth)/        phone, code, email sign-in
  (select)/      society and mode
  (resident)/    tabs: Home, Gate, Bills, Society
  (committee)/   tabs: Overview, Approvals, Complaints, Notices, More
  (gate)/        Now, Helpers, Expected, Inside, More (incidents, my attendance)
  (staff)/       Today, Tasks, Leave
```

The resident mode has these four tabs and gets no more (MVP before the pilot). What needs a place of its own goes behind one of them: notices, complaints, documents and one's own page are behind Society, new notices and bills also stand on Home, and regular helpers belong to Gate. Community (release 3) goes behind Society.

This is the target. Each address names its society, as in the web app: `/s/<society>/home`. The committee and staff modes arrive with their modules. Gate mode is there at `/s/<society>/gate` with the tabs Now, Helpers, Expected, Inside and More. Parcels are part of Now. Whoever has gate work but no home goes there at once.

Deep links from notifications name a society and an object. The app checks the current context, offers to switch if needed, and lets the server decide access.

### 2.3 Structure

```text
apps/mobile/src/
  app/                  routes only
  features/<feature>/   screens, components, hooks, queries
  components/           shared native components
  services/             session, push, storage, offline queue
```

Expo Router's `src/app/` folder holds thin route files, and logic stays in `src/features`. The separate `navigation/` folder in the brief is not needed, because file routes define navigation.

### 2.4 Client rules

- Server state lives in TanStack Query. Global client state is limited to session, selected society and preferences.
- Switching society clears cached data.
- Tokens are in secure storage, and personal data is not written to plain storage.
- Money is received as a decimal string, formatted for display, and never added up on the client.
- Releases: native builds through EAS, and over-the-air updates for JavaScript fixes. The API announces a minimum supported version so that old apps can be told to update.

## 3. Security guard experience

Guards work standing, at night, in the rain, under time pressure, and may prefer Hindi or a regional language.

| Principle | Consequence |
|---|---|
| Two taps for the common case | Scan or pick the flat, then choose the category |
| Large targets, icons with words, strong contrast | Readable outdoors |
| Works without a network | Entries are recorded locally and sent later |
| Sees little | See the restrictions in [RBAC_SECURITY.md](RBAC_SECURITY.md) |

### Visitor flow

```mermaid
sequenceDiagram
  participant V as Visitor
  participant G as Gate app
  participant B as Backend
  participant R as Resident
  alt Has a QR pass
    V->>G: shows QR
    G->>G: check signature and validity
    G->>B: record entry, or queue it when offline
  else Unexpected
    G->>B: request approval for the unit
    B->>R: push with approve and reject
    R->>B: decision
    B-->>G: decision in real time
    G->>B: record entry
  end
```

- If nobody answers within a set time, the app follows the society's rule: call the resident, ask the supervisor, or refuse. Silence is never approval.
- A guard may override with a reason, which is reported to the committee.
- The pass is a short signed code holding only an opaque id, the unit label and a validity window. The gate can verify it offline with a public key. One-time use can be fully enforced only online. Offline, the device enforces it locally and duplicates between gates are flagged after sync.
- Emergency services are always let in, and are recorded afterwards.
- **Regular helpers**, such as domestic staff and drivers, have one number for all the flats they serve. Each home approves its own link, can end it, and sees only its own calendar of attendance (ADR-052).
- **Incidents** are recorded with a category, description and optional photo. A guard sees only those from the current shift.

**Built so far**: all of the above that works with a network. The pass is a six-digit code that the server checks, the decision reaches the guard within a few seconds by asking again, and the resident's question waits in the app until a push service exists. Regular helpers are let in and out with one tap, without a photo. Offline entry, signed codes, enrolled devices and photos are still to come. Without a network the guard's screen says so and points to the paper book.

### Offline behaviour

The device holds today's passes and unit labels, encrypted and refreshed regularly. Each action gets an id on the device, so a repeated upload creates one record. The server keeps both the device time and the received time. **When offline, an unexpected visitor** follows a rule the society chooses: call the resident by intercom or masked call and record the answer, or ask the supervisor. The default is to call. A revoked pass can still look valid offline, so passes last at most one day unless renewed, and the screen shows when the device last synced. Entries made on a pass that was already revoked are flagged after sync.

Nothing outside gate mode writes offline. In particular, no financial action does.

## 4. Admin web

```text
Society switcher
  Overview
  People and property   Units, Owners, Occupancy, Applications, Parking
  Finance               Billing, Receipts, Expenses, Vendors, Bank, Accounting, Reports
  Operations            Complaints, Notices, Visitors, Staff, Assets
  Governance            Documents, Meetings, Compliance
  Settings              Structure, Policies, Roles, Templates, Audit log
```

- The society is in the URL, so links can be shared and two tabs can show two societies.
- The accountant's screens are designed for keyboards and large tables: server-side paging, saved filters, and bulk entry with row-by-row errors.
- Every approval shows what will be posted before it is confirmed.
- Long jobs show progress from the job record and can be left and returned to.
- Reports open on screen and export to PDF and spreadsheet. The server produces both, so they match.

Residents use the mobile app. In Release 1, owners without the app receive invoices by email or message with our own expiring payment link. It shows the current amount and leads to the provider's checkout. A resident web portal is not in the brief and can be added later as another mode in the workspace.

## 5. Platform console

Society onboarding and activation, plans and entitlements, usage, support access requests, jurisdiction profiles, message templates, job and integration health. It uses only `/platform/v1`, needs company sign-in with a passkey, and never shows a society's personal or financial records without an active grant.

The console exists since F1 with onboarding, activation, suspension and the staff activity log. It and its API share one origin. Its identity token stays in memory, so a reload goes through the company sign-in again. Shared packages for text, tokens and components are split out of it when the admin web needs them.

## 6. Shared packages

| Package | Holds | Used by |
|---|---|---|
| `api-client` | Generated types, functions and query hooks | All |
| `domain` | Formatting for money, dates and unit labels, permission keys, error messages, status wording | All |
| `validation` | Form schemas for immediate feedback | All |
| `design-tokens` | Colours, type, spacing | All |
| `ui-web` | Accessible web components | Admin web, console |
| `config` | Lint, TypeScript, test presets | All |

**What is not shared**: screens, navigation and native components. A finance table and a phone list are not the same component with different styling.

**Validation** exists twice by nature. The server is the authority. Client schemas start from the generated types and add only what improves the form. Business rules such as "is this period open?" are asked of the server.

## 7. Cross-cutting

| Concern | Approach |
|---|---|
| Languages | All text in message catalogues from the first screen. The app speaks English, Marathi and Hindi, and the phone keeps the choice (ADR-049). Papers for members come in the language that the app asks for. The office is in English. Alerts and SMS get templates per language with their providers |
| Numbers and dates | Indian digit grouping (₹1,00,000), day-month-year, Asia/Kolkata |
| Accessibility | WCAG 2.2 AA on the web, screen reader labels and font scaling on mobile. Larger text in the app makes letters about a third bigger and quiet colours dark, on top of what the phone is set to |
| Errors | The server returns a stable code, and the client maps it to wording. A reference id is shown for support |
| Slow networks | Small payloads, retry with idempotency keys, clear pending states |
| Feature control | Entitlements come from the server. They are commercial switches, not security |
| Monitoring | Crash and error reports with personal data removed |

## 8. Realtime

Release 1 needs none. Push messages and refetching when the screen regains focus are enough. From Release 2, WebSockets serve the gate-approval screen and the "inside now" list. A message says only that something changed, and the client then fetches it. If the socket is down, the screen polls. Chat in Release 3 uses the same gateway.
