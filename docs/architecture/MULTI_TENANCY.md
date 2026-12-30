# Multi-Tenancy

"Society" is the isolation boundary. "Tenant" in this product means a renter, so this document says "society" for the SaaS sense.

## 1. Strategy options

| Criterion | Shared database, shared schema | Schema per society | Database per society |
|---|---|---|---|
| Isolation if application code has a bug | Weak alone, strong with Row-Level Security (RLS) | Good, but a wrong search path leaks | Strongest |
| Cost for many small societies | Lowest | Medium | Highest |
| Migrations | One | One per society, with drift risk | One per society, with drift risk |
| Users in several societies | Natural | Awkward joins | Needs a separate identity database |
| Platform reporting | Simple with a dedicated role | Union across schemas | Needs a pipeline |
| Connection pooling | Efficient | Search-path handling complicates pooling | One pool per database |
| Restoring one society | Hard, needs tooling | Moderate | Easy |
| Noisy neighbours | Shared, needs limits | Shared | Isolated |
| Practical ceiling | Thousands and more | Catalogue size hurts in the low thousands | Operations effort |

**Recommendation: one shared database and schema, a `society_id` on every society-owned row, and PostgreSQL RLS as a second, independent barrier** (ADR-004).

Societies are small and numerous, users cross societies, and the team is small. The two real weaknesses are the consequence of a missed filter and single-society restore. RLS addresses the first. Section 9 addresses the second.

## 2. Data classes

| Class | Examples | Key | Protection |
|---|---|---|---|
| Platform | plans, jurisdiction profiles, platform audit and events | none | Written by the platform role only. Reference data is readable by the application |
| Platform about a society | registry entry, subscription, overrides, support grants, gateway routes, event dispatch | `society_id`, may be null only in the dispatch table | Forced RLS. The application reads only the current society's rows, and in the registry also the societies that the signed-in person belongs or is invited to. Named platform roles have their own policies |
| User | account, sessions, devices, sign-in audit, OTP deliveries | `user_account_id` | RLS on the current user, plus the identity role |
| Society | almost everything | `society_id` | RLS on the current society |
| Property | invoices, visitors, delegations of a unit | `society_id`, with the receivable account or occupancy | RLS on society, application authorisation on account, occupancy or unit |
| Bridge | society membership, invitation | both | Visible to the society, or to the user it names. An invitation names a proven phone number or address. Only the society can write |

Property-level access is deliberately **not** an RLS rule. It depends on dates, delegation and role, and belongs in one testable authorisation service. RLS keeps to one simple rule that is easy to prove.

**Every table has exactly one class**, including audit, events, jobs and deliveries. Where such data can exist without a society, it is split into separate tables instead of allowing an empty `society_id` in a society table. An OTP message, for example, is user data.

## 3. Establishing the society context

The client may say which society it wants. It never decides whether it may have it.

1. The society appears once, in the URL path: `/api/v1/societies/{society_id}/...`. It is a *selector*.
2. The backend authenticates the user from the access token, which contains no society and no roles.
3. It looks up an active membership for that user and society. If none exists, the answer is 404, so the existence of a society is not revealed.
4. It reads the society's status, which decides what is allowed (section 9), and builds an immutable context: society, user, membership, party, request id.
5. It opens the transaction's database context from that verified value.

A `society_id` in a body, query or header is rejected as an unknown field. Identifiers of other objects are looked up under RLS, so an identifier from another society is simply not found.

The society is not placed in the token because a user may work in several societies at once, and because removing access must take effect immediately.

### Entry points without a user

| Entry point | Source of society context |
|---|---|
| Payment webhook | An unguessable account key in the URL selects one gateway route, read by the `webhook` role. The signature is verified with that account's secret, and only then is the society taken from the route |
| Background job | The job envelope written by the server, see section 6 |
| Visitor pass link | A random token resolves to one pass and its society, with access to that pass only |
| Gate device | Device enrolment binds it to a society, and the guard's own sign-in is still needed |
| Platform console | A support access grant naming one society, see section 8 |

## 4. Database enforcement

### Row-Level Security

- RLS is enabled **and forced** on every table except pure platform reference data.
- The policy compares the row's society with a transaction-local setting, for reads and for writes.
- A missing or empty setting matches no rows. Failure is closed.
- The setting is transaction-local, so a pooled connection cannot carry one society's context into another's request. This works with transaction-mode pooling.

### Database roles

| Role | Used by | Properties |
|---|---|---|
| `migrator` | Deployment only | Owns tables. Not used at run time |
| `app` | API and worker processes | Not an owner, cannot bypass RLS, no DDL, no update or delete on protected tables |
| `webhook` | Webhook process | Reads one gateway route by key. Inserts gateway events and their dispatch rows for that society. Nothing else |
| `relay` | Outbox relay | Reads and marks `core.outbox_dispatch` for all societies. That table holds ids, type and queue, never a payload |
| `scheduler` | Scheduler | Reads the ids and status of societies, and creates dispatch rows. No society data |
| `identity` | The identity module, inside the API process, on a connection of its own | Class U tables only: accounts, credentials, sessions, account messages and account audit. The `app` role sees only whether the signed-in person's own session is open |
| `platform` | Platform API | Platform tables and platform data about societies. No access to society tables |
| `support` | Support views in the console | Read-only on society tables. Its policy requires an unexpired grant for that society and staff member, checked by the database |
| `retention` | The society worker, on a connection of its own | The only role that may delete. Only from the tables in its migrations, only under RLS, and only rows that an active rule of that society allows by the clock of the database. Reads ids, dates and states, never a name or a text (ADR-053) |
| `maintenance` | Purge jobs, started by hand | Deletes protected data only inside an approved purge authorisation. Credentials are issued per use, with an alert |
| `reporting` | Read replica, future | Read-only, still under RLS |

No role that we create is a superuser or has `BYPASSRLS`. If a task seems to need it, the task is redesigned to run once per society. A new role needs an ADR.

If an approved support session must change data, the change goes through the normal API with a grant that allows it, so that ordinary permissions and audit apply.

### Constraints that RLS does not cover

PostgreSQL's foreign-key and unique checks run without RLS, so a plain foreign key could point at another society's row. Therefore:

- Every society-owned table has a unique key on (`society_id`, `id`).
- Foreign keys between society-owned tables include `society_id`.
- Uniqueness of business values is always per society, which also prevents probing for values that exist elsewhere.
- Views are created to run with the caller's rights. Functions that run with their owner's rights are avoided, and any exception needs security review.

A CI check reads the catalogue and fails if a table in a class that needs it lacks forced RLS, a policy or the composite key, or if a new table is not registered in one of the data classes above.

## 5. Application enforcement

RLS is the safety net, not the plan. Repositories are created from a verified context and always filter by society explicitly, which also helps the query planner. Constructing a repository without a context fails.

## 6. Background jobs

- Every job envelope carries `society_id`, the initiating user or "system", a correlation id, and an idempotency key.
- A use case writes the event and one row in `core.outbox_dispatch` in its own transaction. The relay publishes only the event id, type and society id. The worker then loads the payload under that society's context.
- The worker opens a transaction, sets the context from the envelope and only then runs the handler. The base task does this, not each handler.
- One job handles one society. The scheduler lists societies by status and enqueues one job per society. This includes nightly ledger checks and payment polling. Deletion of old data needs no scheduler: each round is an event held back until its night, and it plans the next one.
- A job started by a user rechecks that user's permission when it runs, because it may have waited.
- Concurrency limits per society stop one large import from delaying everyone.

## 7. Other places data can leak

| Surface | Control |
|---|---|
| Object storage | Keys begin with `societies/{society_id}/`. Clients never supply keys. Downloads use short-lived signed URLs issued after an authorisation check |
| Cache | Keys are built by one helper that requires a context |
| Realtime channels | Channel names include the society, and subscription is authorised by the server |
| Push | Payloads contain no sensitive text. The app fetches content after authentication |
| Search | PostgreSQL full-text search runs under the same RLS |
| Logs and traces | Contain society and user ids, never names, phone numbers or amounts with names |
| Exports | Generated under the requesting user's context, encrypted, expiring |
| Analytics | Aggregates only, from a platform-owned table |
| AI features, Release 5 | Retrieval runs under the user's own context. No shared index or training across societies |

## 8. Platform staff access

Platform administrators manage subscriptions and activation without seeing society data. When support needs to look inside:

1. A staff member requests access to one society with a reason and a duration.
2. The society's administrator approves it. An emergency path needs a second platform approver and notifies the society.
3. Access is read-only by default and expires automatically. The database enforces both through the `support` role. Every grant is visible to the society in its own audit log.

There is no hidden impersonation (PO-10).

## 9. Lifecycle and scale

### Suspension

Suspension follows from an unpaid subscription or a dispute with the platform. It must never lose residents' money or make a gate unsafe, so it works by capability.

| Always works | Stops |
|---|---|
| Sign-in, reading, export and data-rights requests | New bill runs and policy changes |
| Gateway events, incoming payments, receipts, refunds already approved | New vendors, budgets and manual journals |
| Gate entries, passes, incidents, complaints | Amenity bookings, community posts |
| Emergency and safety notices | Other notices, new users and roles, except replacing an administrator |

Each permission says in code whether it works during a suspension, so a new one stops unless somebody decides otherwise. While a society is suspended, an existing member can still be made administrator.

A closed society accepts only late gateway events, which alert the platform team.

### Other concerns

| Concern | Approach |
|---|---|
| Export | Full export of a society's records in open formats, needed for exit and for data rights |
| Offboarding | Read-only period, export, then purge under a purge authorisation, subject to legal retention |
| Restore one society | Restore the backup to a temporary database and extract that society's rows with the export tool. Missing rows are added back. Damaged posted finance is corrected by reviewed entries. If that is not enough, the society is loaded into a clean cell, and the registry points to it. Rehearsed before the second society goes live |
| Indexes | Lead with `society_id` |
| Noisy neighbour | Rate limits and job quotas per society, statement timeouts |
| Growth step 1 | Larger instance, read replica for reports |
| Growth step 2 | Partition the largest tables by time, such as audit, deliveries and gate entries |
| Growth step 3 | **Cells**: several identical deployments, each with many societies. The registry records each society's cell |
| Large or regulated customer | A dedicated cell with the same code |

Globally unique identifiers and the absence of cross-society foreign keys are what keep step 3 possible.

## 10. Proving it

Isolation tests are a release gate. For every endpoint and job, a generated test acts as a user of society A against objects of society B and expects 404. Database tests confirm that each table returns nothing without a context, and rejects writes for another society. Each special role is tested for what it cannot read. See [TESTING_STRATEGY.md](TESTING_STRATEGY.md).
