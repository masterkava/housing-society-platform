# Testing Strategy

## 1. Priorities

Effort follows risk. A wrong ledger or a cross-society leak could end the business. A misaligned button could not.

| Tier | Areas | Standard |
|---|---|---|
| 1 | Accounting, billing, payments, tenancy, access | Test first. Every rule and every refusal is tested. Property-based tests. Changes need two reviewers once the team allows |
| 2 | Property, residency, visitors, expenses workflow, identity | Main paths and important failures |
| 3 | Notices, directory, community, screens | Main paths |

Coverage is measured but is not the goal. For tier 1, branch coverage below 90% needs an explanation, and mutation testing runs weekly on the accounting and billing domain code.

## 2. Levels

| Level | Scope | Tools | Runs |
|---|---|---|---|
| Unit | Domain rules, calculations | pytest, Hypothesis; Vitest | Every change |
| Integration | Use cases with real PostgreSQL and Redis | pytest with containers | Every change |
| API | Endpoints, errors, permissions, contract | FastAPI test client, schema-based fuzzing | Every change |
| Contract | OpenAPI compatibility, provider sandboxes | Specification diff, scheduled sandbox tests | Every change, nightly |
| Component | Web and mobile components | Testing Library | Every change |
| End-to-end | Key journeys | Playwright for web, Maestro for mobile | On staging |
| Load | Peak behaviour | k6 or Locust | Before each release |

**SQLite or a mocked database is never used in place of PostgreSQL.** Isolation, locks, constraints and numeric behaviour are what we need to test. Tests connect with the restricted `app` role. If they used an owner role, RLS tests would pass without proving anything.

## 3. Financial tests

### Invariants

Property-based tests generate random sequences of actions (issue, pay, overpay, pay for several accounts, bounce, refund, dispute, waive, write off, transfer arrears, change co-owner, reverse, close) and after each check the sixteen invariants in [FINANCIAL_ARCHITECTURE.md](FINANCIAL_ARCHITECTURE.md).

### Golden scenarios

A fixed society with a full year of activity has expected statements prepared by a chartered accountant. The system must match to the paisa. This is the main acceptance test for accounting, and the expected figures must come from a person, not from the system's own output.

### Specific cases

| Area | Cases |
|---|---|
| Posting | Unbalanced entry refused by the application and by direct SQL, in total and within a fund. Update and delete refused for posted rows. Adding a balanced pair of lines to a posted entry refused |
| Posting matrix | Every row of section 9.1 in [FINANCIAL_ARCHITECTURE.md](FINANCIAL_ARCHITECTURE.md), from every starting state |
| Periods | Posting while another transaction closes the period |
| Billing | Each method, rounding of shares so that they add up to the total, mid-period policy change, run interrupted and resumed, same period run twice |
| Interest | Leap year, grace day boundary, partial payment in the middle, both kinds of cap, payment found weeks later, no day charged twice |
| GST | Just under, at and above the limit, both calculation methods, quarterly bills, a second bill that crosses the limit, late credit note |
| Allocation | Partial, exact, excess, two receipts at the same moment for one item, policy change between payments, outstanding principal on a past date |
| Payments | One payment for three flats, unidentified part, payment against opening dues |
| Accounts | Co-owner added keeps the account, full sale opens a new one, tenant and outside customer billed |
| Funds | Billed, collected, invested and spent agree with the ledger. Advance crossing funds |
| Webhooks | Same event 100 times in parallel gives one incoming payment. Events out of order. Late capture. Wrong amount. Bad signature. Capture while the society is suspended |
| Reversal | Reverse twice refused. Bounce restores dues |
| Year end | Provisional close, audit adjustment, one closing entry, opening position, posting refused afterwards, income statement unaffected by closing |
| Reconciliation | Overlapping statements, two identical genuine lines, one line for many payments, a day that a later file tells differently, a figure that changes between handing in and completing. One settlement to many payments, with online payments |

## 4. Isolation tests

1. **Catalogue test**: every table is in the data class register and has the protection its class requires. No role has a bypass right, and no run-time role owns anything.
2. **Role test**: the `relay`, `webhook`, `scheduler` and `support` roles are refused everything outside their purpose. `support` sees nothing with an expired grant.
3. **Migration test**: a backfill without context fails its row count, and a deliberately orphaned row is found.
4. **Database test**: for each table, no context returns nothing, society A's context does not see B's rows, and inserting or moving a row to B fails.
5. **API test**: generated from the OpenAPI file. For every operation with an id, a user of A uses B's id and gets 404. A new endpoint without an isolation case fails the build.
6. **Job test**: each job type runs with A's envelope pointing at B's object and does nothing.
7. **Pool test**: interleaved requests for A and B on one connection never mix.
8. **Other surfaces**: storage keys, cache keys, realtime channels, exports.

## 5. Access tests

- The role and permission matrix is a data file, and tests check every role against every permission, both allowed and refused.
- Time tests: access ends when the occupancy, office or delegation ends.
- Unit tests of scope: an owner of A-101 cannot read A-102.
- **Successive people**: a buyer cannot read the seller's bills, a new tenant cannot read the last tenant's visitors, a landlord cannot read a tenant's visitors, and a former owner can still read their own statements.
- Appointments outside the grant rules are refused, and a vacant Treasurer's work passes to the acting holder.
- A representative can do only what the record allows.
- Preparer cannot approve their own document, including through two roles.
- Guard responses are checked against an exact list of allowed fields.

## 6. Security tests

Static analysis, dependency, image and secret scans on each change. Automated dynamic scan on staging weekly. Tests for OTP limits, token reuse, cookie flags, upload types and signed URL expiry. External penetration test as scheduled in [RBAC_SECURITY.md](RBAC_SECURITY.md).

## 7. End-to-end journeys

Few and stable:

1. Set up a society, import units and owners, issue the first bills.
2. Owner signs in with OTP, pays, and sees the receipt.
3. Accountant records a cheque, it bounces, dues return.
4. Vendor invoice from entry to payment to reconciliation.
5. Tenant application, owner confirmation, approval, move-in, move-out, access gone.
6. Complaint from opening to feedback.
7. Month close and statements.
8. Release 2: visitor approval, and offline entry with later sync.

## 8. Load and resilience

- First of the month: many societies run bills and thousands of residents open the app.
- Webhook burst, notification burst, worker killed during a bill run, Redis lost and restored, provider timing out, database failover.
- Data volume in staging matches the next expected growth step.

## 9. Test data

Factories build valid objects through public interfaces. A generator creates whole synthetic societies from a seed number, so failures can be repeated. No real person's data is used.

## 10. Rules

- A defect fix starts with a failing test.
- A flaky test is fixed or removed within a week, and never retried into passing. Tier 1 tests may not be skipped.
- Time is injected, so tests control the clock.
- Acceptance criteria in [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) map to named tests.
