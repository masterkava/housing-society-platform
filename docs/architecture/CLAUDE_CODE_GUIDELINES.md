# Guidelines for Claude Code and Contributors

These rules apply to every future implementation prompt. "Must" is not optional. If a prompt conflicts with a rule, say so and ask before writing code.

## 1. Before writing code

1. Read this file, the document that owns the topic, and the module's existing public interface.
2. Confirm the work belongs to the approved phase in [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md).
3. Check the open decisions in [RISKS_AND_ASSUMPTIONS.md](RISKS_AND_ASSUMPTIONS.md). If the work depends on one, use its stated default and mention it, or ask if the choice is hard to undo.
4. State the plan: modules touched, tables, permissions, events, tests.

## 2. Rules that are never broken

1. Never trust a society id from a client. Use the verified context.
2. Every table has exactly one data class. Every society-owned table has `society_id`, forced RLS, a policy and composite keys.
3. Only the posting service in `accounting` writes journals, and it does so in the source document's transaction.
4. Posted records are never updated or deleted. Corrections are reversals or credit notes.
5. Money is never a float, in any language.
6. Every use case calls the authorisation service. A route without a declared permission fails the build.
7. No external call inside a database transaction.
8. Webhooks, jobs and event handlers are idempotent.
9. No secrets or personal data in code, logs, tests or commit messages.
10. Do not weaken a constraint, policy or test to make something pass.
11. The run-time database role never gains ownership or bypass rights.
12. Do not store Aadhaar numbers.
13. Never give any role a bypass of RLS. Work across societies runs once per society.
14. Allocate money to open-item components, never to a whole invoice.
15. "Own" access means the person's account or occupancy, never the whole history of a unit.

## 3. Module boundaries

- Import another module only through its `public` package.
- Follow the layers in [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md). If a lower layer needs a higher one, use an event or an interface it defines.
- Never query another module's tables.
- `shared` holds only concepts with no business owner. If in doubt, it does not belong there.
- Do not create empty modules or "for later" abstractions. Write an interface when there is a second implementation or a real boundary, such as an external provider.

## 4. Backend standards

- Full type hints, strict type checking, Ruff for lint and format.
- Thin routers: parse, call one use case, return. No business rules in routers, models or tasks.
- Domain code has no FastAPI, SQLAlchemy or Celery imports.
- Synchronous code for domain and data access (ADR-002).
- Pydantic schemas for input and output are separate from persistence models and forbid unknown fields.
- Raise typed domain errors with stable codes. The API layer maps them.
- Get time from the injected clock, and accounting dates from the shared date helper.
- List queries are paginated. Avoid repeated queries in loops.
- Lock rows in a fixed order: receivable accounts by id, incoming payment or adjustment, period, number series. The number series comes last, because every document of the society waits for it.

## 5. Client standards

- TypeScript strict, no `any` without a comment that explains it.
- Use the generated API client only. Never edit generated files.
- Decide what to show from capabilities, never from role names.
- All visible text comes from message catalogues.
- No arithmetic on money. Format with the shared helper.
- Handle loading, empty, error and offline states.
- Accessible names and focus order are part of done.

## 6. Naming

| Item | Rule | Example |
|---|---|---|
| Python modules, tables, columns | `snake_case`, singular tables | `billing.receivable_account` |
| Python classes, React components | `PascalCase` | `BillRun`, `InvoiceTable` |
| Use cases | Verb and noun | `issue_invoice` |
| Permissions | `module.resource.action` | `billing.invoice.read` |
| Events | `module.fact_in_past.vN` | `billing.invoice_issued.v1` |
| URLs | Plural, `kebab-case` | `/bill-runs/{id}/issue` |
| JSON fields | `snake_case` | `due_date` |
| Folders for clients | `kebab-case` | `platform-console` |
| Branches | `type/short-topic` | `feat/bill-run` |

Use the words in [DOMAIN_MODEL.md](DOMAIN_MODEL.md). In particular: **society**, not tenant, organisation or company. **Tenant** is a renter. **Unit** in code, "flat" on screen. **Member** is a legal member, not a user and not every owner. An **incoming payment** is money, and a **receipt** is a document.

## 7. Database changes

- One Alembic history. Migrations are reviewed and tested on PostgreSQL.
- A new table comes with its data class, policy, keys, indexes, privileges and isolation test in the same change.
- Use expand, migrate, contract. Never drop or rename in the release that stops using something.
- Never repair posted finance with a migration.
- Backfills loop over societies with context set, and fail if row counts differ from the stated expectation.

## 8. Tests

- Follow [TESTING_STRATEGY.md](TESTING_STRATEGY.md). Tier 1 work starts with tests.
- Test what is refused as well as what is allowed.
- Use real PostgreSQL through the `app` role.
- A defect fix includes a test that failed before.
- Report results truthfully, including anything skipped.

## 9. Documentation

- A change in behaviour described in these documents updates them in the same pull request.
- A significant or hard-to-reverse decision adds an ADR.
- Each module has a short README: purpose, public interface, events, invariants.
- Comments explain why, not what.

## 10. Pull requests

- One topic, small enough to review.
- The description covers the purpose, risk, migrations, permissions, tests and screenshots for interface changes.
- CI must pass. Finance, access and isolation changes need a named human reviewer.
- Commit messages follow Conventional Commits.

## 11. Dependencies

Add one only when it saves real work. Check maintenance, licence, size and security history. Pin through the lock file. Copyleft licences need approval.

## 12. Shape of a good implementation prompt

```text
Phase and scope:      e.g. F1, society membership
Documents to follow:  e.g. MULTI_TENANCY sections 3 and 4
In scope / not in scope:
Acceptance criteria:  from the roadmap
Decisions to assume:  e.g. PO-10 default
Stop and ask if:      e.g. a new table seems platform-owned
```

Finish each task with: what was built, how it was tested, what differs from the documents, and what remains.
