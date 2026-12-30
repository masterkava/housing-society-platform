# Implementation Roadmap

Implementation starts only after the product owner approves this blueprint. Sizes are relative (S, M, L, XL). Calendar dates are not given, because the team size is not known and a date without it would be a guess.

## 1. Changes to the proposed phases

The brief's order is sound. Six adjustments are recommended:

1. **Split Release 1 into five steps.** As written, it is by far the largest release and would delay feedback for too long.
2. **Build the ledger before billing.** Billing without a ledger creates data that must be converted later.
3. **Offline receipts before online payments.** It proves the accounting, and gateway onboarding takes time anyway.
4. **Move prerequisites forward**: committee offices, parking allotment, notification delivery, society onboarding (see [PRODUCT_OVERVIEW.md](PRODUCT_OVERVIEW.md) section 6).
5. **Shadow pilot after 1B.** The pilot's accountant runs bills and offline receipts beside the existing books, without residents. Mistakes in the model appear before online payments depend on it.
6. **Gate before community, as planned.** Visitor management creates daily use, which community features depend on.

## 2. Module dependencies

```mermaid
flowchart LR
  F0["F0 Engineering base"] --> F1["F1 Identity, tenancy, access"]
  F1 --> F2["F2 Property, people, residency, committee"]
  F2 --> R1A["1A Accounting core"]
  F2 --> R1E["1E Notices, complaints, documents"]
  R1A --> R1B["1B Billing and offline receipts"]
  R1B --> SHADOW["Shadow pilot"]
  R1B --> R1C["1C Online payments and reconciliation"]
  SHADOW --> PILOT
  R1A --> R1D["1D Expenses and vendors"]
  R1C --> PILOT["Pilot goes live"]
  R1D --> PILOT
  R1E --> PILOT
  PILOT --> SAAS["SaaS readiness, society two"]
  PILOT --> R2["Release 2 Gate, staff"]
  R2 --> R3["Release 3 Community"]
  R2 --> R4["Release 4 Amenities, governance, assets"]
  R4 --> R5["Release 5 IoT and AI"]
```

| Module | Needs first | Why |
|---|---|---|
| Billing | Property, accounting | Bills are calculated from units and posted to the ledger |
| Payments | Billing, accounting | Receipts are allocated to open items |
| Expenses | Accounting, documents, committee | Approval by office, proof attached |
| Visitors | Property, access, push delivery | Approval by current occupants |
| Directory, community | People, consent, moderation | Privacy and safety |
| Amenities | Billing, payments | Charges for bookings |
| Governance voting | Property, committee | Eligibility from the member register |
| Assets | Expenses, vendors, staff | Work orders and costs |

## 3. Start these now

They do not depend on code and have long lead times.

| Item | Needed by |
|---|---|
| Chartered accountant review of [FINANCIAL_ARCHITECTURE.md](FINANCIAL_ARCHITECTURE.md): fund model and worked examples first, then the posting matrix | Before 1A, and before 1B |
| Legal review of the privacy roles, retention, children's data, terms and state rules | Before the pilot uses real data |
| Society lawyer confirms membership classes and voting | F2 |
| Make the GitHub repository private | Before the first push |
| Business entity, domain, and SMS DLT registration | F1, for OTP |
| Apple and Google developer accounts | F1 |
| Payment gateway choice and pilot society's merchant onboarding | 1C |
| WhatsApp business verification and templates | 1C |
| Copy of the pilot society's bye-laws, chart of accounts, last audited statements, a sample bill, flat list, member register and share certificate list | F2 and 1A |

## 4. Phases and acceptance

### Foundation

**F0 Engineering base (M).** Repository, CI, local environment, staging, request context, error format, outbox, job base, audit, logging.
Accepted when:
- a sample endpoint and job run through CI to staging;
- module boundary, isolation catalogue and contract checks fail a deliberately bad change;
- a database restore has been performed;
- every table has a data class, and each database role is refused what it should not see;
- a cross-society event is relayed without any role that bypasses RLS.

*Outstanding: staging.* It needs the cloud account and budget (PO-12). Until then the same sample endpoint, job and restore run against the container image in CI. Items that wait for their first use: the scheduler and its role, retention of old events and keys, and the platform audit table (F1), object storage and the mail catcher (when `documents` and `notifications` arrive), per-society job limits (first bulk job), and traces and metrics (staging).

**F1 Identity, tenancy, access (L).** OTP and email sign-in, sessions, second factor, society registry, minimal console, membership, roles, delegation, notification delivery.
Accepted when:
- one user works in two societies with different roles;
- removing a role takes effect on the next request;
- the isolation suite passes for every endpoint;
- reuse of an old refresh token ends the session family;
- a Society Admin can appoint an accountant with second approval, and cannot use finance permissions;
- a representative can act for a company owner;
- a suspended society still accepts the commands listed in [MULTI_TENANCY.md](MULTI_TENANCY.md) section 9.

*Moved to F2*, because they need units, parties or the committee: the records of delegation and representation, node and unit scopes on appointments, and offices that follow from the committee register. The decision engine already takes all of them through `RoleSource`, and a test shows a representative with stated powers. Until F2, an office is an appointment. *Outstanding*: messages for invitations and for new privileged roles, until `notifications` serves societies, real SMS and email (DLT registration, provider), and a company identity provider that requires a passkey. Local work uses a pretend one.

**F2 Property, people, residency, committee (L).** Structure, unit import, tenures, occupancies, leases, parking allotments, applications, offices. First mobile and web screens.
Accepted when:
- the pilot's register is imported, with errors reported by row, and confirmed by the society;
- co-ownership, letting, sale while let, and move-out behave as in [DOMAIN_MODEL.md](DOMAIN_MODEL.md);
- contact details are private until shared;
- the member register, with joint-holder order and share certificates, is confirmed by the society;
- successive owners and tenants cannot see each other's records;
- three equal owners are stored as exact thirds.

*Built and tested with invented data*: all six points, on the server and on screen.

*Outstanding, because they need the real society*: its register imported and confirmed, its member register with share certificates confirmed, and the lawyer's check of the Maharashtra membership rules (PO-01, RISKS_AND_ASSUMPTIONS). The app compiles for iOS and Android and was used in a browser at phone size. It has not run on a phone, and the store accounts are missing.

*Moved, each to the phase that first needs it*: consent records and a directory of residents (release 3), document uploads (1E), invitation messages (`notifications`), `property.*` events (their first consumer), nominations, merging and splitting of units, society policies, applications filled in by the tenant, committee mode in the app, an administrator appointed by an authority (platform console), and deletion of what a refused applicant told us (with the retention jobs).

### MVP before the pilot

Chosen by the product owner on 30 December 2026. The MVP is what is built up to 1E, the bank comparison of 1C and the visitors part of release 2, plus seven additions. This section decides the order where it differs from the releases below.

| # | Addition | Comes from |
|---|---|---|
| 1 | Bills and receipts as PDF, and a message in the app for each new one | 1B, 1E |
| 2 | A read-only role for the auditor, export of the books as CSV, a summary of GST charged to members, printed I and J registers | 1A, 1B |
| 3 | Import of a society from Excel as well as CSV, with the areas of flats | F2 |
| 4 | Marathi, Hindi, larger text, and four tabs for residents: Home, Gate, Bills, Society | PO-16 |
| 5 | Daily help: regular helpers linked to flats, check-in, check-out and a monthly calendar | Release 2 |
| 6 | Register of maintenance contracts with a reminder 30 days before the end, and a warning when a meeting notice is too late | Release 4, 1E |
| 7 | Consent records and the retention jobs | F2, 1E |

- **1 is built and tested with invented data**, on the server, in the office and in the residents' app. An accountant has not yet confirmed the wording of a bill with GST.
- **2 is built and tested with invented data**, on the server and in the office: the role Auditor, 16 files with the books of up to one financial year, GST charged by month and by document, and the I and J registers for printing. Outstanding, because it needs people outside the project: a chartered accountant tries the files in their own program and confirms the GST summary. A lawyer or the registrar's office confirms the layout of both registers after the Maharashtra amendment of June 2026. The registers leave dotted lines for what the app does not keep: entrance fee, occupation, age, another address, the nominee and the amount paid for shares.
- **3 is built and tested with invented data**, on the server and in the office: Excel and CSV with the society's own titles, areas, joint owners, tenants and old dues, corrections on the page, and the hand-over of old dues to the accountant. *Outstanding, because it needs the real society*: one real list. The titles that are recognised come from what is generally known, and other titles are shown to the program once per file.
- **4 is built and tested with invented data**, in the app for residents and guards: a choice of English, Marathi and Hindi before and after the sign-in, larger text, four tabs, and bills and receipts as PDF in the language of the app. *Outstanding, because it needs people outside the project*: a native speaker of each language checks the texts, best with a treasurer beside them for the words about money, and somebody older tries the larger text on a real phone. *Still in English*: what the society types itself, such as notices and the names of charges, the amount in words on a receipt, codes by SMS and alerts on a locked phone, and the society office.
- **5 is built and tested with invented data**, on the server, in the office and in the app in three languages. Homes add their maid, cook or driver, or confirm what the office entered. Guards record in and out with one tap, and homes get a message and a calendar for each month. Outstanding: a guard tries the list on a real phone at a busy hour, native speakers check the new texts, and the alert on a locked phone needs a push account. *Not included*: photos of helpers, which need their consent, entry without a network, and a check of identity.
- **6 is built and tested with invented data**, on the server and in the office. Contracts are entered, changed, renewed and closed. Whoever looks after them, the chairman and the treasurer get a message 30 days before the end, which stands on the first screen of the app until they have seen it. The office sees the same contracts on its overview. A notice of a general meeting says how many clear days it gives, and one that is too late goes out only when the publisher accepts it by name. Outstanding: a lawyer confirms the days (see the [regulatory register](RISKS_AND_ASSUMPTIONS.md#4-regulatory-register)), and the alert on a phone needs a push account. Equipment, work orders, meters, and the register for a manager of one building only stay in release 4.
- **7 is built and tested with invented data, and deletion is switched off.** The app shows a notice about personal data in three languages and records who read it. Sharing a number is recorded as a consent, and so is taking it back. On the page "Personal data" the office proposes how long visitors, daily help, closed incidents, tenants who did not move in, messages and technical copies stay, and the chairman approves. *Outstanding, because it needs a lawyer*: every period, and the words of the notice. *Not covered yet*: files and complaints with photos (with the storage of the cloud, PO-12), people who moved out, old notices, a hold on single records, requests for access or erasure inside the app, and a notice at the gate.
- The shadow pilot can start after 1 to 3. Residents and guards join after 4, once phone alerts and SMS codes work on real phones.
- Export for Tally waits for a sample file from an accountant. Nobody should switch on deletion before a lawyer has confirmed the periods (PO-23).
- Unchanged: approval of visitors by the household and codes for them, approval of bill runs by a second person, and the 12% interest cap of Maharashtra.
- After the pilot: the rest of releases 2 to 5, and SaaS readiness before society two. Online payments stay on hold. The pilot does not wait for them, or for the points of 1C that depend on them.

### Release 1: society and finance

**1A Accounting core (L).** Chart templates, periods, journals, funds, opening balances, trial balance, ledgers, statements.
Accepted when:
- the golden scenario matches the accountant's statements to the paisa;
- the pilot's opening balances are loaded and agree with its audited statements;
- direct SQL cannot unbalance, change or add to a posted entry;
- the accountant has approved the fund examples, and the fund report agrees with the ledger;
- opening dues exist as open items with their original dates.

*Built and tested with invented data*: all points, on the server and on screen. An invented society's year, with statements added up by hand, agrees to the paisa (`tests/test_example_year.py`). The figures were worked out by the developer, so this **does not replace** the accountant's.

*Outstanding, because they need people outside the project*: the accountant's approval of the chart of accounts, the fund examples and the example year, and the pilot's audited statements and real opening balances.

*Moved*: single uncleared cheques and bank items (1B, 1C), keeping accounts in step with sales of flats (1B), dues of former owners (1B), a register of vendors (1D, until then a vendor is an entry in the people register), published statements as documents (1E, until then statements are printed or saved as PDF by the browser), the nightly check with an alert and the write-once copy of digests (staging).

**1B Billing and offline receipts (L).** Charge policies, jurisdiction check, bill run, interest, credit notes, cheque, cash and bank transfer receipts, allocation, advances, statements.
Accepted when:
- the system reproduces a past billing cycle of the pilot, and every difference is explained;
- an interrupted bill run resumes without duplicates;
- partial and excess payments behave as documented;
- one cheque settles dues on three flats with three receipts;
- adding a co-owner leaves the account and ageing unchanged;
- every row of the posting matrix that applies to billing and offline receipts passes;
- outstanding principal on any past date can be reproduced.

*Built and tested with invented data on the server, in the office and in the residents' app*: prices, bill runs, interest, GST, advances, corrections, statements, and receipts for cash, cheques and bank transfers. Owners see their own dues, bills, receipts and statement.

*Outstanding, because they need the real society*: a past billing cycle of the pilot, the accountant's approval of the posting matrix, the GST method and the day count, and the lawyer's check of the state profile.

*Moved*: accounts for tenants and outsiders (with amenities, release 4), dues certificates and the record of who else is liable (with transfers of flats), refunds and a payer who chooses what to settle (1C), single uncleared cheques from the old books (1C, with reconciliation).

**Shadow pilot.** One billing cycle run beside the existing books. Differences are explained before 1C is accepted. It uses real data, so the legal review must come first.

**1C Online payments and reconciliation (L).** Gateway adapter, webhooks, refunds, settlements, statement import, matching, reminders.
Accepted when:
- the duplicate-webhook test passes;
- a payment with its webhook suppressed is still recorded by the scheduled check;
- one month's bank statement is fully reconciled;
- disputes, failed refunds and late captures post as in the matrix;
- an old payment link shows the current amount.

*Built and tested with invented data on the server and in the office*: bank statements from CSV and Excel files, matching with the books, receipts, cheques and vouchers from a line of the bank, the start from the old books, and the comparison of a day that the accountant hands in and the treasurer completes. An invented month is fully reconciled.

*Left for later*: everything that belongs to online payments, which the product owner has put on hold: the gateway, its webhooks and settlements, disputes and refunds. Matching gets a settlement's reference then. Also reminders, statements as PDF or in the old Excel format, CAMT.053, MT940 and bank feeds.

*Outstanding, because it needs people outside the project*: one real file from each bank that the pilot uses, with its account details removed. The titles and forms of dates that are recognised come from what is generally known about such files, and none was tried. A file with other titles still works, because a person can show the columns once.

**1D Expenses and vendors (M).** Vendors, invoices, approvals, vouchers, budgets, fund spending, tax registers.
Accepted when:
- nobody can approve their own document, except under the approved low-value rule;
- vendor ageing equals the payables control account;
- TDS is recorded on a vendor advance and not deducted again on the invoice.

*Built and tested with invented data on the server and in the office*: vendors with bank details that a second person confirms, bills with a scan and credit notes, approval by one or two offices, amounts held back, advances, payments for bills, advances and tax, budgets, ageing beside the books, and the registers of TDS and of GST on purchases. The three points above hold.

*Outstanding, because they need people outside the project*: a chartered accountant confirms the TDS rates, limits, the rate without a PAN, the due days and the treatment of claimed GST. The society decides its limits for approval. Until then two people decide about everything.

*Moved*: a sign-in for vendors and work orders (release 4, with assets), TDS and GST returns as files for the government's portal and certificates for vendors (after the accountant's review), and alerts to those who have to approve (with the messages for complaints).

**1E Notices, complaints, documents (M).** Can run in parallel after F2. It gives residents something useful early.
Accepted when:
- a notice reaches exactly its audience, with delivery status;
- a complaint escalates on time;
- a restricted document cannot be opened with an expired or copied link.

*Built and tested with invented data*: the first point, on the server, in the office and in the residents' app. The alert on a phone goes to a pretend service until there is a push account. SMS, WhatsApp and email wait for a provider. Attachments, writing notices in the app and removal of old notices are not built yet.

*Built and tested with invented data on the server, in the office and in the residents' app*: file storage for every module, and documents with their readers, versions, withdrawal and papers of flats. The third point holds: a restricted document has no link at all, and the other links end after five minutes.

*Built and tested with invented data on the server, in the office and in the residents' app*: complaints from the first word to the rating, with assignment, waiting, notes of the office, photos, times per kind, and sharing with the owner. The second point holds: the worker tells the office and the chairman when the time has passed, once, and not when the complaint was put right or has to wait.

*Outstanding for complaints*: taking photos on a real phone, and the alerts, which need a push account.

*Outstanding for documents*: the adapter for the cloud's object storage and a real malware scanner (both with the hosting, PO-12), and opening a paper on a real phone.

*Moved*: meetings, resolutions and voting (release 4), statements and bills kept as documents, and the clean-up of files that nobody used and of withdrawn papers (with the retention jobs).

**Pilot go-live gate**
- Two billing cycles in parallel with existing books, reconciled. The shadow cycle may count as the first.
- Accountant sign-off on statements. Legal sign-off on notices and terms.
- Restore test passed. Incident runbook rehearsed.
- No open tier 1 defect.

**SaaS readiness (M), before society two.** Plan versions, entitlements, overrides, billing customers, usage, subscription invoices, downgrade rules, automatic suspension, purge procedure, self-service setup checklist, support access, single-society restore, external penetration test.
Accepted when a second society of a different type or state goes live without a code change specific to it.

### Release 2: gate and staff (L)

Passes, recurring helpers, approvals, deliveries, incidents, gate mode with offline entry, vehicles, staff, shifts, attendance, realtime gateway.
Accepted when:
- a gate works through a full offline shift and syncs without loss or duplicates;
- the guard field list test passes;
- approval reaches the resident within the target;
- round-the-clock support is in place.

*Built ahead and tested with invented data, on the server, in the office and in the app*: visitors with a network. That is approval by the household, deliveries, passes with a code, overrides with a reason, incidents, gate mode and the guard field list test (the second point).

*Outstanding*: offline entry, enrolled gate devices, signed QR codes, the visitor's page, photos, masked calls and the ringing phone (with a push service). Regular helpers are built, see [MVP before the pilot](#mvp-before-the-pilot). Staff and their attendance are a step of their own. The target for reaching the resident cannot be measured before a push service exists.

### Release 3: community (L)

Directory, groups, messaging, listings, events, polls, moderation.
Accepted when:
- withdrawing consent removes a profile from search at once;
- every item can be reported, and a report is handled in the console;
- legal review of the platform's duties for user content is complete.

### Release 4: amenities, governance, assets, vendor access (XL)

Bookings with payment, meetings, resolutions, ballots, compliance calendar, assets, work orders, meters, vendor sign-in. Governance may be brought forward if the pilot's annual meeting date makes it valuable.
Accepted when:
- two people cannot book the same slot;
- quorum and eligibility follow the jurisdiction profile;
- a secret ballot cannot be linked to a voter by any ordinary role;
- booking income reconciles with the ledger.

### Release 5: IoT and AI (to be scoped)

Meter ingestion, leak and tank alerts, assistant for notices and documents, complaint triage, anomaly hints in expenses. AI suggests and people decide. It never posts to the ledger or grants access. A privacy assessment comes first.

## 5. Priorities if time is short

| Keep | Can wait |
|---|---|
| Ledger, billing, receipts, reconciliation | Budgets, extra bank formats |
| Isolation, access, audit | Custom roles editor (ship standard roles first) |
| Opening balances, member statements | WhatsApp (start with push, SMS and email) |
| Complaints, notices | Escalation rules beyond one level |

Not negotiable for speed: the invariants, isolation tests, restore tests and second factor for finance approvers.

## 6. Definition of done

Code, tests for allowed and refused cases, permissions in the matrix, audit entries, contract snapshot, translations, documentation updated, metrics or alerts where failure matters, and a demonstration on staging.

## 7. Proposed next prompts

1. Approve or change the decisions in [RISKS_AND_ASSUMPTIONS.md](RISKS_AND_ASSUMPTIONS.md) section 1.
2. F0 Engineering base.
3. F1 in three parts: identity, tenancy and membership, access.
4. F2 in three parts: structure and units, people and property, residency and committee.
