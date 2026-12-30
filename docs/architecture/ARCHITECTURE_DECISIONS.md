# Architecture Decisions

All records have status **Proposed** until the product owner approves the blueprint. A decision is changed by adding a new record that replaces the old one.

| ADR | Decision |
|---|---|
| 001 | Modular monolith |
| 002 | FastAPI with synchronous domain and data access |
| 003 | PostgreSQL 18 |
| 004 | Shared database and schema with Row-Level Security |
| 005 | Society in the path as a selector, verified on every request |
| 006 | Party separate from user account |
| 007 | Ownership and occupancy as separate dated records |
| 008 | Synchronous ledger posting, events for the rest |
| 009 | Celery with a PostgreSQL outbox |
| 010 | Decimal money |
| 011 | Ledger immutability enforced by the database |
| 012 | Money settles directly to each society |
| 013 | Permission catalogue, scoped and derived grants |
| 014 | Own identity module with short-lived tokens |
| 015 | Platform console as a separate app in one workspace |
| 016 | One mobile app with modes |
| 017 | Revised monorepo layout |
| 018 | OpenAPI contract with generated clients |
| 019 | Jurisdiction profiles |
| 020 | Push first, WebSockets from Release 2 |
| 021 | AWS Mumbai with managed services |
| 022 | UUIDv7 identifiers |
| 023 | PostgreSQL search |
| 024 | Providers behind module-owned ports |
| 025 | Receivable accounts independent of ownership tenure |
| 026 | Open items with components, and payments separate from receipts |
| 027 | Fund as a mandatory, balancing dimension |
| 028 | One data class per table and narrow database roles |
| 029 | Legal member register separate from ownership |
| 030 | The outbox is the only retry mechanism |
| 031 | One-time codes are sent at once, not through the outbox |
| 032 | Standard roles are code, not rows |
| 033 | An appointment can be limited to one building |

## ADR-001 Modular monolith

- **Context**: small team, one pilot, finance that needs transactions across modules.
- **Options**: microservices; unstructured monolith; modular monolith.
- **Decision**: one codebase and database, strict modules checked in CI, several process types.
- **Trade-offs**: modules share a release and a database. Discipline must be enforced by tools.
- **Reconsider when**: a module needs independent scaling or its own team. Notification delivery and IoT ingestion are the first candidates.

## ADR-002 FastAPI with synchronous domain and data access

- **Context**: the brief fixes FastAPI. Celery workers are synchronous, while FastAPI supports both styles.
- **Options**: async everywhere; both styles; synchronous domain with async only at the edge.
- **Decision**: ordinary (synchronous) handlers, services and SQLAlchemy sessions. Async only in the realtime gateway.
- **Rationale**: the same service code runs in API and workers. No accidental blocking of the event loop, simpler tests, simpler transaction handling. The load is short queries, not many idle connections.
- **Trade-offs**: concurrency is limited by threads and database connections, so more processes are needed at high load. Thread-pool and connection-pool sizes must be set together.
- **Reconsider when**: load tests show threads, not the database, as the limit.
- **Alternative frameworks**: Django would bring an admin and mature authentication, and is the strongest alternative. FastAPI is kept because it is a stated decision and its typed schemas suit contract-first clients.

## ADR-003 PostgreSQL 18

- **Decision**: version 18 on RDS.
- **Rationale**: RLS, exact decimals, constraint triggers, native UUIDv7 and temporal constraints. Version 19 was released on 19 November 2026, but it was not on the RDS release calendar when checked.
- **Reconsider when**: version 19 has been on RDS for a few minor releases.

## ADR-004 Shared database and schema with Row-Level Security

- **Options and comparison**: [MULTI_TENANCY.md](MULTI_TENANCY.md) section 1.
- **Decision**: `society_id` everywhere, forced RLS, composite keys, restricted roles.
- **Trade-offs**: restoring one society needs tooling. Policies add a small query cost. Developers must understand context.
- **Reconsider when**: a customer requires physical separation. The answer is a dedicated cell, not a different model.

## ADR-005 Society in the path as a selector

- **Options**: society in the token; in a header; in the path.
- **Decision**: path, with a live membership check. The value is a request, never proof.
- **Rationale**: links and logs are explicit, several societies can be open at once, and removal is immediate. A token would be stale, and a header is easy to forget.
- **Trade-offs**: one extra lookup per request, cached for a short time with invalidation.

## ADR-006 Party separate from user account

- **Decision**: accounts are platform-wide, parties belong to one society, membership links them.
- **Rationale**: people without phones, companies as owners, and privacy between societies.
- **Trade-offs**: a person in two societies updates details in each. The app can offer to copy them.

## ADR-007 Ownership and occupancy as separate dated records

- **Options**: columns on the unit; one "resident" table with a type; two timelines.
- **Decision**: two timelines, with no overwriting.
- **Trade-offs**: more joins, and "current" must be defined carefully. Views provide it.

## ADR-008 Synchronous ledger posting, events for the rest

- **Options**: post from events; post in the same transaction.
- **Decision**: the source document and journal entry commit together. Everything else uses the outbox.
- **Rationale**: eventual consistency would allow an invoice without an entry, and every report would need a warning.
- **Trade-offs**: finance modules depend directly on `accounting`. This is intended.

## ADR-009 Celery with a PostgreSQL outbox

- **Context**: writing to a database and a broker is not atomic. A job may run for a change that was rolled back, or be lost.
- **Options**: Celery alone; Celery with an outbox; Procrastinate, a PostgreSQL queue that can add a job in the same transaction; a workflow engine such as Temporal.
- **Decision**: Celery with an outbox.
- **Rationale**: Celery is in the brief, widely known, and has mature monitoring. Procrastinate is attractive because it would remove Redis as a broker, but its own documentation describes use in small production systems and tooling that is not yet built. Temporal is more than we need.
- **Trade-offs**: we own a small relay, and handlers must be idempotent, which is needed anyway.
- **Reconsider when**: long workflows with many human steps become common.

## ADR-010 Decimal money

- **Options**: floating point (not acceptable); integer paise; exact decimal.
- **Decision**: `NUMERIC(18,2)`, Python `Decimal`, strings in JSON. One rounding function.
- **Rationale**: rates and shares need decimals, and accountants can read the values directly.
- **Trade-offs**: clients must not convert to numbers for arithmetic.

## ADR-011 Ledger immutability enforced by the database

- **Decision**: triggers, privileges and constraints protect posted data, in addition to application rules.
- **Also covered**: no line can be added to a posted entry, and each closed period has a digest in write-once storage.
- **Trade-offs**: logic in the database needs its own tests and documentation. Lawful purges need a controlled procedure. Corrections always need a visible entry, which is the purpose.
- **Not chosen**: a blockchain or ledger database. Write-once audit exports are enough.

## ADR-012 Money settles directly to each society

- **Options**: the platform collects and pays out; split settlement through a marketplace product; each society is its own merchant.
- **Decision**: each society is its own merchant at a licensed aggregator.
- **Rationale**: the RBI's 2025 directions require authorisation, with a minimum net worth of ₹15 crore, for a non-bank that aggregates and settles funds for merchants. It also keeps society money away from our insolvency or fraud risk.
- **Trade-offs**: onboarding is slower, credentials are held per society, and platform fees are invoiced separately instead of deducted.
- **To confirm**: which partner programme allows assisted onboarding, and legal confirmation of our position.

## ADR-013 Permission catalogue, scoped and derived grants

- **Options**: fixed roles in code; a policy language or engine; a catalogue with data-driven roles.
- **Decision**: permissions in code, roles as data, scopes on assignments, and owner, occupant and office grants derived from registers.
- **Rationale**: flexible enough for committees, and simple to test exhaustively.
- **Trade-offs**: unusual conditions need code. This is preferred to rules that nobody can review.

## ADR-014 Own identity module with short-lived tokens

- **Options**: Keycloak; a hosted service such as Cognito or Firebase Authentication; own module using established libraries.
- **Decision**: own module, narrowly scoped, behind an interface that would allow replacement.
- **Rationale**: Indian OTP needs our registered templates, provider failover and fraud controls. Shared gate devices with PINs and people in many societies fit poorly in general products. Keycloak is another critical service for a small team to run.
- **Trade-offs**: we carry the security responsibility. Mitigated by standard libraries, no home-made cryptography, focused tests and an external review.
- **Platform staff** use the company identity provider, not this module.

## ADR-015 Platform console as a separate app

- **Decision and rationale**: [APPLICATION_ARCHITECTURE.md](APPLICATION_ARCHITECTURE.md) section 1.

## ADR-016 One mobile app with modes

- **Options**: separate resident and guard apps; one app.
- **Decision**: one app, with gate mode on enrolled devices.
- **Rationale**: matches the brief, one release process, shared code.
- **Trade-offs**: guards download a larger app. If gate devices need kiosk management or a separate release rhythm, the same project can produce a second build.

## ADR-017 Revised monorepo layout

- **Decision and rationale**: [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md) section 8.

## ADR-018 OpenAPI contract with generated clients

- **Options**: hand-written clients; GraphQL; tRPC; generated from OpenAPI.
- **Decision**: generated, with snapshots committed.
- **Rationale**: works across Python and TypeScript, and makes breaking changes visible.

## ADR-019 Jurisdiction profiles

- **Context**: Maharashtra and Karnataka both changed their rules in 2026, in different directions on how to share costs.
- **Options**: ignore the law and let societies configure anything; code per state; versioned data.
- **Decision**: versioned profiles with defaults and limits, reviewed by professionals.
- **Trade-offs**: content must be maintained. Only states with customers are covered.
- **Since F2**: the profiles are versioned constants in `platform/domain/jurisdictions.py`, for the reasons of ADR-032. A society's row stores the key and version it adopted. They become rows when somebody other than a developer has to edit them.

## ADR-020 Push first, WebSockets from Release 2

- **Rationale**: Release 1 has no need for sub-second updates. Connections add operational work.
- **Decision**: messages are hints, and data is always fetched through the API.

## ADR-021 AWS Mumbai with managed services

- **Options**: Kubernetes; a single server; other clouds; managed containers.
- **Decision**: ECS Fargate and RDS.
- **Trade-offs**: higher unit cost than servers we manage. Some dependence on AWS, limited by standard interfaces.
- **Reconsider when**: the number of services or cost justifies Kubernetes.

## ADR-022 UUIDv7 identifiers

- **Options**: sequences; UUIDv4; UUIDv7.
- **Decision**: UUIDv7. Unique across cells and kind to indexes.
- **Trade-offs**: creation time can be read from the id. Public tokens, such as visitor passes, therefore use separate random values.

## ADR-023 PostgreSQL search

- **Decision**: full-text and trigram search inside PostgreSQL, under the same RLS.
- **Reconsider when**: relevance or language needs exceed it. A separate engine would need its own isolation design.

## ADR-024 Providers behind module-owned ports

- **Decision**: see [API_AND_INTEGRATIONS.md](API_AND_INTEGRATIONS.md) section 5.
- **Trade-offs**: a little more code per provider. We avoid a general "integration framework".

## ADR-025 Receivable accounts independent of ownership tenure

- **Context**: billing only an ownership tenure excludes tenants and outside customers, and splits dues whenever a co-owner changes.
- **Options**: one account per tenure; one account per unit for ever; a general account with dated links to tenures.
- **Decision**: the general account, typed as member, occupant or customer.
- **Rationale**: an account for ever would mix the debts and privacy of buyer and seller. A dated link keeps one account while any owner continues.
- **Trade-offs**: opening and closing rules must be explicit (FINANCIAL_ARCHITECTURE section 8.1).

## ADR-026 Open items with components, and payments separate from receipts

- **Context**: rules on principal, interest, tax and funds need finer detail than "this receipt paid this invoice". One payment often covers several flats.
- **Options**: allocate to invoices and derive the rest by rule; allocate to invoice lines; one open-item record with components.
- **Decision**: open items with components for everything owed. One incoming payment can lead to several receipts.
- **Rationale**: deriving the split later fails once a policy changes or a payer directs a payment. Invoice lines alone cannot hold opening dues or transferred arrears.
- **Trade-offs**: more allocation rows, perhaps five to ten per bill. Users see totals, and the detail on request.

## ADR-027 Fund as a mandatory, balancing dimension

- **Options**: fund accounts only; an optional dimension; a mandatory dimension that balances within each fund.
- **Decision**: the last, with one fund-balance account per fund and an inter-fund account.
- **Rationale**: it answers how much was billed, collected, invested and spent for each fund, from the ledger alone.
- **Trade-offs**: entries have more lines. The system creates them, so accountants work with ordinary vouchers. **The chartered accountant must approve the worked examples before 1A.**
- **Reconsider when**: the accountant shows that a simpler presentation meets the audit need. Removing detail later is easy, and adding it is not.

## ADR-028 One data class per table and narrow database roles

- **Context**: event relay, scheduling, sign-in audit and OTP delivery either span societies or have none. Without a defined path, a bypass role is the likely shortcut.
- **Options**: a worker role that bypasses RLS; an empty society id in shared tables; separate tables and narrow roles.
- **Decision**: separate tables, a payload-free dispatch table for the relay, and separate `webhook`, `relay`, `scheduler`, `support` and `maintenance` roles.
- **Trade-offs**: a few twin tables and more credentials.

## ADR-029 Legal member register separate from ownership

- **Context**: votes, committee eligibility and statutory registers depend on legal membership, not only on title.
- **Decision**: a member register with class, holder order, dates and share certificates.
- **Trade-offs**: more onboarding data. It must be collected at import, because gathering it later means asking every owner again. Associations without share certificates leave those fields unused.

## ADR-030 The outbox is the only retry mechanism

- **Context**: Celery can retry a failed task, and the relay re-sends unacknowledged events. Two mechanisms multiply attempts and are hard to reason about.
- **Options**: Celery retries; relay redelivery; both.
- **Decision**: relay redelivery only, with growing pauses from two minutes to one hour and ten attempts. A worker records its result in PostgreSQL and never asks Celery to retry.
- **Rationale**: a crash, a lost queue and a failed handler all follow one path. The state is visible in one table.
- **Trade-offs**: the first retry comes after two minutes. Anything that needs a faster retry, such as an OTP, needs its own short retry around the provider call.

## ADR-031 One-time codes are sent at once, not through the outbox

- **Context**: a person waits for the code. The outbox retries after two minutes, keeps its payload, and has no queue for work that belongs to a user and not to a society.
- **Options**: the outbox with an encrypted payload; a separate queue for users; a call inside the request.
- **Decision**: the request commits the challenge, then calls the provider outside any transaction, at most twice for each provider, and then records the result. If every provider fails, the person is told and can ask again. Security alerts to one person use the same path.
- **Rationale**: a readable code is never stored or queued. A failure is visible at once, instead of a code that arrives after it has expired.
- **Trade-offs**: a slow provider holds a request thread, so each adapter must have a timeout of a few seconds. A crash between commit and call loses the message, and the person asks again. An alert that fails is logged and not repeated.

## ADR-032 Standard roles are code, not rows

- **Context**: every module brings permissions. The first design copied standard roles into rows of each society.
- **Options**: rows copied for each society; shared rows of the platform; constants in code.
- **Decision**: permissions, standard roles and grant rules are constants in `access/domain/catalogue.py`. A society's rows hold only who has which role. Custom roles, when they come, are rows that combine the same permissions.
- **Rationale**: a new permission works in every society with the release that brings it, without a data migration for each. A change to a role is reviewed like any code, and one test shows the whole matrix.
- **Trade-offs**: a society cannot change a standard role. It will copy it into a custom role. Nothing is cached, so each request reads the person's roles, which is one indexed query.

## ADR-033 An appointment can be limited to one building

- **Context**: a township has a manager, guards and staff for each tower. A role for the whole society gives them too much.
- **Options**: a list of flats on each appointment; one structure node; a rule language.
- **Decision**: an appointment as facility manager or staff may name one structure node. It covers that node and everything inside it, as the structure is at the time of the request.
- **Amended with the gate**: guards are always appointed for the whole society. A gate serves every building, and a guard limited to one tower could not take in the visitor of the next.
- **Trade-offs**: somebody who works in two towers has two appointments. Lists must be asked for by building, because a role for one building does not answer a question about the whole society.

## ADR-034 Rights at home are read from the register on every request

- **Context**: owners, tenants, families and representatives have rights that begin and end with facts in the property register. DATABASE_DESIGN first placed delegations in `access`.
- **Options**: copy the facts into role rows through events; read the register directly.
- **Decision**: `property` implements `access.RoleSource`. For each request it reads the person's ownership, occupancies, delegations and representations that hold today. Delegations are stored in `property`, beside the occupancy that ends them. A right belongs to one unit (owner) or one occupancy (household), so the next tenant of the same flat has another scope.
- **Rationale**: a move-out ends access on its day, without a job or an event that could be late. There is no second copy that could differ.
- **Trade-offs**: four to six short indexed queries for each request of a resident. If they become too slow, they can be cached for the request, but not longer.

## ADR-035 The register import saves everything or nothing

- **Context**: a society brings its lists once. Half an import is hard to understand and hard to undo.
- **Options**: save the good rows and list the others; a staging area with its own screens; one transaction.
- **Decision**: one transaction of at most 2,000 rows, one row for each person in each flat. A dry run does all the work and rolls back. Every problem names its row. Only flats without records can be filled, so running a file twice cannot change anything. The society then confirms owners, residents, members and parking separately, and the count at that moment is kept.
- **Trade-offs**: one bad row stops the file, which is why the dry run comes first. A larger society brings one building at a time.

## ADR-036 Offices come only from the committee register

- **Context**: in F1 an office was an appointment to a role. A society also keeps its committee as a register with terms, elections and people who may not use the app.
- **Options**: keep both and copy from one to the other; one register from which access follows.
- **Decision**: `committee` records terms and office holders with their own proposal and approval, and implements `access.RoleSource`. `access` no longer appoints to offices and ignores such rows. A successor's first day ends the predecessor's time. The planned end of a term takes no rights away, because committees stay until the next one starts.
- **Trade-offs**: an office holder needs an entry in the people register first. An administrator appointed by an authority is recorded by the platform, which is not built yet.

## ADR-037 The office and the app share their session, and test the same way

- **Context**: the web office and the app need the same sign-in, token renewal, permissions and error handling. They store the refresh token differently and draw different screens.
- **Options**: a copy in each app; one shared component library for web and native; share everything below the screens.
- **Decision**: `packages/society-client` holds the session and the typed reads and changes. Each app passes in where its refresh token lives: a cookie on the web, the keychain on a phone. Screens stay separate. Component tests of the app render through `react-native-web`, so both apps use one test tool and the same accessibility check.
- **Trade-offs**: React Native fixes its own React version, so the app's bundler must resolve one copy for the shared code. The tests do not show how a phone draws a screen. Journeys on real devices need Maestro and developer accounts, as in TESTING_STRATEGY.

## ADR-038 Drafts are vouchers, and the journal holds only what is posted

- **Context**: a manual entry passes through draft and approval, and a posted entry must never change. One table for both needs a status column that decides which rows are protected.
- **Options**: one table with a status; separate tables.
- **Decision**: people write in `accounting.voucher`. Posting copies its lines to `journal_entry` and `journal_line`, where the application may only insert. Each entry states how many lines it has and their total, and a trigger at commit compares, so that a balanced pair added later is refused as well. Approval and posting are one step.
- **Rationale**: a rule without exceptions is easy to check. No report can count a draft by mistake.
- **Trade-offs**: the lines of a posted voucher exist twice. The journal is the one that counts, and the voucher shows its lines from there.

## ADR-039 Every sub-ledger is one of three kinds, and a fund says how it is shown

- **Context**: control accounts need to say whom or what a line is about. FINANCIAL_ARCHITECTURE kept fixed deposits in a register beside the ledger, with a check that both agree. Auditors differ on whether contributions to a fund are income.
- **Decision**: a sub-ledger is a receivable account, a party, or an investment. Fixed deposits are a control account, so what is in a deposit is worked out from its lines and cannot differ. `accounting` stores ids only, and other modules hand in the names and their own checks. Each fund is *direct* or *through the statement*, and a voucher that does not follow this is refused.
- **Trade-offs**: a deposit has to be recorded before money can move to it. After a change of treatment within a year, the income statement shows both ways. The change belongs at the start of a year.

## ADR-040 Interest is recounted, and what settles dues is one kind of record

- **Context**: payments are reported late, cheques bounce after weeks, and bills are corrected. Each of these changes how much was owed on past days, and so the interest that was already billed.
- **Options**: correct each case by its own formula; keep a running balance for each day; recount from dated facts.
- **Decision**: whatever reduces dues (a receipt, an advance, a credit note, a write-off, a transfer) is a `credit` with an effective date and its allocations. Taking one back adds a second one below zero with the same effective date. Interest is worked out from components and credits from the first day on, and compared with the days that were charged. Wrong charges are released and replaced, and the difference becomes a credit note or part of the next bill.
- **Rationale**: one calculation covers every case, and its result does not depend on the order in which things became known.
- **Trade-offs**: a recount reads the whole history of an account. That is some hundred rows for ten years of monthly bills. Rounding follows the stretches that were billed, so they are kept as cuts.

## ADR-041 A member's account follows the register when it is needed

- **Context**: a sale closes one account and opens another. DOMAIN_MODEL planned an event from `property`. A sale can also be recorded late, or corrected.
- **Options**: react to `property.ownership_transferred`; read the register when bills are worked out.
- **Decision**: `billing` reads the owners of the day in question through the public interface of `property`, and closes, opens or continues accounts then. Documents that were issued stay where they are.
- **Rationale**: no event can be missed or arrive in the wrong order, and a corrected register is right without a second step.
- **Trade-offs**: between a sale and the next bill or receipt, the list of accounts still shows the seller. Two people who work at the same time wait for each other for a moment.

## ADR-042 Files are checked before use, and a paper of a flat belongs to people

- **Context**: documents, complaints and vouchers need files. The hosting is chosen last. A signed URL works for whoever has it, but a restricted document must not open with a copied link. A flat outlives its owners.
- **Options for restricted files**: signed URLs with a short life; links that work once; the content through the API with the reader's own token.
- **Decision**: one kind of stored file for all modules, behind the ports `FileStore` and `FileScanner`. It is checked when the client asks, outside any transaction, and what passed is stored again under its checksum. Ordinary documents get a signed URL for five minutes. Those of the committee and of a flat are sent by the API. A paper of a flat names the ownership, and if wanted the household, of the day it was added. `documents` therefore stands above `property`. Who may read a document is one column, not a table of rules.
- **Trade-offs**: the API carries the bytes of restricted files, at most 20 MB each. After a sale the office has to add a paper again for the buyer. A document with several groups of readers would need the table after all.

## ADR-043 A vendor's account is items and settlements, and approval is part of the document

- **Context**: DATABASE_DESIGN planned separate tables for advances, credit notes, claims, allocations, invoice lines and steps of approval. Ageing has to equal the control accounts on any day, and tax on an advance must not be deducted again.
- **Options**: the planned tables, each with its own rules; one record of what is open and what reduces it, as `billing` has with components and credits (ADR-040).
- **Decision**: whatever a vendor is owed, has held back or received in advance is a `vendor_item`, and whatever reduces it is a `vendor_settlement` with the day it was entered. Both are insert only. An advance remembers whether it was taxed. A claim is a bill of a vendor of kind claimant. Lines are JSON in the document, because the journal has them once it is posted. A document needs at most two decisions, so who decided stands in its own columns. Accounts of vendors accept entries from `expenses` only.
- **Rationale**: ageing, what can be paid and the comparison with the books come from one query, and cancelling adds rows and changes none.
- **Trade-offs**: a route with more than two offices needs a table of steps after all. Reports by line read the journal, not the bills. If one person decides under the rule for small amounts, the journal shows no second name, and the bill shows that one person was enough.

## ADR-044 A complaint is late when its moment comes, and its readers are people, not a flat

- **Context**: a complaint has to reach the committee when nobody dealt with it in time, and has to close when nobody answers. A flat is let and sold, while its complaints remain. The owner of a let flat may not read the tenant's complaints, except those the tenant shares.
- **Options for the time**: a job that looks through all complaints every few minutes; an event that is held back until the moment.
- **Decision**: the outbox can hold an event back, so each complaint carries its own. It names the time it was meant for, and does nothing if that has changed. A complaint names the household and, where it applies, the ownership of the day it was made. That decides who reads it later. The five-minute links of its photos are a separate request, so that a complaint opens when the storage does not.
- **Trade-offs**: every change of the time adds an event, and most of them do nothing. A photo can be opened by whoever gets its link within five minutes. There is one level of escalation.

## ADR-045 A match with the bank is sure or a person's, and the books are compared by movement

- **Context**: every bank has its own file, with other titles, dates and rows above and below the table. A wrong match hides a mistake in the books. Monthly dues are the same amount for many flats, so amount and day alone say little.
- **Options for reading**: a parser for each bank on the server; the browser reads the file into cells, and the server finds the table in them.
- **Options for matching**: a score that accepts what is likely; only what is certain, and suggestions for the rest.
- **Decision**: the browser reads the cells, as with the import of flats. The server finds the titles, keeps the columns per account, and believes a file only if all its balances follow from its lines. A match is automatic if number and amount are the same and unique on both sides, or if the voucher came from the line. The rest is suggested, and accepting is recorded with a name. The books are compared by movement: what one entry does to the account in total, however many funds share it. A match is undone, never deleted. The comparison of a day is kept as it was handed in, and counted again before it is completed.
- **Rationale**: the balances prove the columns, also for a bank that nobody has seen before. No workbook is opened on the server, where a harmful one could do damage. The statement of a day stays readable after later corrections.
- **Trade-offs**: the server trusts that the browser read the cells correctly, which the balances prove for amounts, but not for descriptions. The file itself is not kept. A PDF or an old Excel file has to be saved in another form first. The accountant confirms more by hand than with a score.

## ADR-046 A bill or receipt is drawn as PDF when somebody asks for it

- **Context**: members want a bill and a receipt on paper or to send on, also with names and texts in Marathi and Hindi. A society of 2,000 flats issues 24,000 bills a year, and few of them are ever printed.
- **Options for the tool**: HTML through a browser or WeasyPrint, which need a browser or system libraries in the image; a library that places text by coordinates, which has to be taught to join Devanagari letters; Typst, a typesetting program that comes as one Python package.
- **Options for the file**: draw and store it when the bill is issued; draw it when it is asked for.
- **Decision**: Typst, with one template for all papers in `app/core/paper`. A module fills in what the paper says, and every text reaches the template as a value, never as markup. The font is Noto Sans under the Open Font License, and it is part of the repository. Nothing is stored. The paper is drawn from the bill or receipt after the transaction has ended.
- **Rationale**: a bill and a receipt never change, so what they say does not either. Drawing one took about 3 ms on the developer's machine. There is no second copy to protect, to delete or to keep in step, and no job that can fail after a bill run. Whoever may open the bill may open its PDF, by the same check.
- **Trade-offs**: the top shows the society's name, address and GSTIN of today, not of the day of issue. A later change of the template changes the look of old papers. The font has Latin and Devanagari letters only, so a name in Gujarati or Kannada needs another font. The fixed words come in the languages of the app (ADR-049).

## ADR-047 The books leave as plain tables, made while the person waits

- **Context**: an accountant or auditor works in Excel, Tally or a program of their own. Each wants another layout, and nobody has given us a sample yet. The figures belong to several modules.
- **Options for the format**: Excel workbooks; Tally XML; CSV. **For making them**: a background job with a stored file; in the request.
- **Decision**: CSV in UTF-8, one table in each file, amounts as plain numbers and days as `2026-04-01`. `accounting` owns the export and its permission. Modules above it add their files at `composition.py`, as they add names and checks, and each checks its own permission to read. The figures come from the use cases that show them on screen. An export stays inside one financial year and is made in the request. It is never stored. Text that a spreadsheet would run as a formula gets an apostrophe in front.
- **Rationale**: every program reads CSV, and the journal alone is enough to rebuild each statement. A file that is not stored cannot leak or need deletion.
- **Trade-offs**: totals in a file are values, not formulas. Text that begins with a sign shows an extra apostrophe. States such as paid or bounced are those of the moment of the export, not of its last day. A society with tens of thousands of entries a year needs the background job after all. Tally import waits for a sample file from an accountant.

## ADR-048 A society's own list is understood in the browser, and its old dues wait for the accountant

- **Context**: a society has one spreadsheet with flats, owners, tenants, areas and what is outstanding. It has its own titles, rows above and between, two names in a cell and a minus for an advance. The person who brings it in is the Society Admin, who has no rights in the books (RBAC_SECURITY section 4).
- **Options for reading**: a fixed template; the server finds the columns, as with bank files; the browser finds them and a person confirms.
- **Options for old dues**: a second file for the accountant; the admin writes the opening balances; the list leaves a note that the accountant takes over.
- **Decision**: the browser reads the file, guesses the columns, shows its guesses and asks about what is open. The server still receives one row for each person (ADR-035) and judges every value, so a wrong guess can bring in wrong words but never a broken register. What a flat owed is kept in `billing.brought_due`, outside the books. The accountant sees it beside the opening balances and copies it into the draft. The treasurer approves as before. `property` hands the dues over through a function that `billing` supplies, because it may not import a higher layer.
- **Rationale**: no balances prove such a list, unlike a bank file, so a person has to look at it, and the guesses belong where they are shown. One file is chosen once, and the separation of duties stays.
- **Trade-offs**: the reading rules are tested in TypeScript and are not available to other clients. The person who has the file knows the dues in it, but gets no right to read them later. After the opening balances are handed in, a list with old dues is refused.

## ADR-049 The app holds its three languages itself, and the server only those of its papers

- **Context**: residents and guards read Marathi or Hindi more easily than English (PO-16). They have to find their language before the sign-in, and also without a network. Most texts are in the app. The server writes messages, papers and codes.
- **Options for the app**: a translation library with files of keys; one typed object of texts per language; texts from the server.
- **Options for a change of language**: every component subscribes to the texts; the texts are replaced, and each screen begins again.
- **Decision**: one typed object per language in `apps/mobile/src/i18n`, with the same shape as the English one. The choice of language and of larger text belongs to the phone, not to the account. `m` is replaced, and the navigation gives each screen a new key, so that it is drawn again and the way back stays. Figures are 0 to 9 in every language. The server gets the language with each request for a paper and stores nothing. The app words the messages about bills and receipts itself, from the bill or receipt.
- **Rationale**: a missing translation fails the type check, and a new text cannot be forgotten. No library is needed for three languages. A phone shared in a family or at the gate keeps the language of whoever holds it. Money is compared across a bill, a bank and an office that all write 0 to 9.
- **Trade-offs**: a new screen needs its texts in three languages at once. A text may be read only while something is drawn, which a test checks. What was typed into a form is lost when the language changes in the middle of it. Refusals that only the office can meet stay in English in all three catalogues. The amount in words on a receipt stays in English until a native speaker has checked the number words.
- **Reconsider when**: a push service arrives, because the alert on a locked phone then has to be in the language of that phone, so each registered phone tells the server its language. A fourth language, or translators who do not work with code, may also justify files and a library.

## ADR-050 A short notice of a general meeting is accepted by name, not blocked

- **Context**: a general meeting needs a number of clear days between the notice and the meeting. The sources disagree about ordinary special meetings, bye-laws may allow a shorter notice in an emergency, and a meeting with a short notice can be challenged.
- **Options**: block a late notice; warn and go on; warn, and publish only when the publisher accepts it by name.
- **Decision**: the notice names the kind of meeting and its day. The days needed belong to the jurisdiction profile: 14 for an annual meeting, 5 for a special one and 14 for one about redevelopment in Maharashtra. Neither the day of sending nor the day of the meeting counts. The server counts again when the notice is published. If there are too few days, it refuses until the publisher says that they accept it, and the audit log keeps who did, with the days needed and given.
- **Rationale**: this is the default of PO-02. A block would be wrong wherever the bye-laws allow less, and a warning that nobody has to answer is overlooked.
- **Trade-offs**: a society cannot yet enter the days of its own bye-laws. Only a notice that is marked as a meeting is checked. The app cannot say whether a notice in the app counts as served.

## ADR-051 One row is one term of a maintenance contract, and its reminder is an event held back

- **Context**: contracts for lifts, tanks, pest control and fire extinguishers lapse because nobody looks at the date. The rest of `assets` waits until after the pilot.
- **Options**: change the dates of one row at each renewal, or add a row for each term; a daily job that looks through all contracts, or an event per contract.
- **Decision**: a renewal is a new row that names the one before it. Where a contract stands follows from its dates and is not stored. The reminder is an outbox event for 9:00 in India, 30 days before the last day, as with complaints (ADR-044). It names the last day it was meant for, and does nothing if that has changed. The company is a vendor of `expenses`, or only a name.
- **Trade-offs**: there is one reminder, not a series. After it, the contract stays on the overview of the office until somebody renews or closes it. The amount is a note, and is not compared with the bills.

## ADR-052 Daily help is one person with a number, and a home sees only its own link

- **Context**: a maid often works in several flats. Guards need one list, homes want to know when she came, and few of these people use the app. Attendance shows how a person lives and works.
- **Options**: a pass per flat; one person with links to homes. Attendance per flat, or per gate. Entry by photo, QR card or number.
- **Decision**: one record per person, with a link to each household and not to the flat. The person says a number of five digits, or the guard searches the name, and one tap records in or out. The stay names no flat. A home sees stays only between the start and the end of its own link, and never learns that there are other homes. A home that has the app confirms a link that the office made. An exit that nobody recorded stays without a time.
- **Rationale**: guards see people and not which door they go to, so attendance per flat would be invented. A guessed exit would be worse than none where wages depend on it.
- **Trade-offs**: a home sees that its cook was inside, not that they were in its kitchen. The number is no secret and proves nothing, so the guard still looks at the person. There is no photo until consent of people without the app is settled. Whoever the office took off the list needs a new record to come back.

## ADR-053 Old data is deleted by a role of its own, after two people decided

- **Context**: the DPDP Act asks to erase personal data when its purpose is over, and its Rules to keep some of it for at least one year. A lawyer has not confirmed the periods (PO-23). What is deleted by mistake is gone. Until now no role could delete anything.
- **Options for the right to delete**: give `app` the right on some tables; a function that runs with its owner's rights; a role that can only delete.
- **Options for the periods**: fixed in the program; a setting that one person changes; a decision of two people per kind of data.
- **Options for the nightly start**: a scheduler; an event held back that plans the next one.
- **Decision**: the role `retention` may delete from a short list of tables, and reads only the columns that tell how old a row is. A trigger on each of them wants an active rule of that society and compares the row with the database's own clock. A period has from 365 to 3,650 days. The administrator or the secretary proposes it and writes down who confirmed it. The chairman approves with a fresh second factor. No rule exists at first. The first round waits until the next night, and each round plans the next. Whole rows go, children first, 500 at a time. What proves the delivery of a notice stays, and so do open incidents and tenants who moved in.
- **Rationale**: a mistake in the program, or a stolen credential of the API, still cannot delete anything. The credential of `retention` cannot delete what is young, or what nobody decided about. Deleting rows is simpler to check than emptying their fields, and the number that went is enough for a report.
- **Trade-offs**: the worker holds a second credential. A hold for one dispute stops a whole kind of data. The trigger costs one more read for each deleted row. The names in the audit log and in backups stay until those end.
- **Reconsider when**: a lawyer asks for periods under a year, or for a hold on single records.

## Open decisions

Product-owner decisions are listed in [RISKS_AND_ASSUMPTIONS.md](RISKS_AND_ASSUMPTIONS.md). Technical choices that can wait:

| Topic | Decide by |
|---|---|
| Masked-calling provider | Release 2 |
| Error monitoring vendor and data location. F0 writes structured, scrubbed error logs, which stay in Mumbai. Choose a vendor before real data is used | Shadow pilot |
| OTP provider pair. The port and failover exist, and no provider is connected | Before the pilot uses real phones |
| Gate device model and management | Release 2 |
| Secret ballot method | Release 4 |
| Whether RDS permits every role in ADR-028 as designed. F0 tests set-up with an administrator that is not a superuser, as on RDS. Confirm on RDS itself | Staging |
