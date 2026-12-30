# System Architecture

## 1. Shape of the system

One backend codebase, deployed as a modular monolith, serves three client applications. PostgreSQL is the system of record. Everything else (cache, queue, push, object storage) can fail or be rebuilt without losing business facts, except uploaded files, which are versioned and backed up.

```mermaid
flowchart TB
  subgraph Clients
    M["Mobile app<br/>React Native + Expo"]
    W["Admin web<br/>React"]
    P["Platform console<br/>React, separate origin"]
  end
  E["CDN / WAF / load balancer"]
  subgraph Backend["Backend image, one codebase"]
    A["API process<br/>/api/v1"]
    PA["Platform API process<br/>/platform/v1"]
    H["Webhook process<br/>/webhooks"]
    K["Workers<br/>Celery"]
    S["Scheduler<br/>single instance"]
    RT["Realtime gateway<br/>from Release 2"]
  end
  DB[("PostgreSQL 18<br/>RLS enforced")]
  R[("Redis-compatible<br/>queue, cache, pub/sub")]
  O[("Object storage")]
  X["External providers<br/>gateway, SMS, WhatsApp,<br/>email, FCM"]
  M --> E
  W --> E
  P --> E
  E --> A
  E --> PA
  E --> H
  E --> RT
  A --> DB
  PA --> DB
  H --> DB
  K --> DB
  A --> R
  S --> R
  K --> R
  RT --> R
  A --> O
  K --> O
  K --> X
  X --> H
```

The processes run the same image with different start commands and different database credentials. They are separated because their risk and scaling differ: a flood of webhooks must not slow the guard's screen, and only the platform API may use the platform and support database roles. During the pilot, the API and webhook processes may share one service.

## 2. Architectural principles

1. **The database defends the critical invariants.** Tenant isolation, balanced journals and immutability hold even when application code has a bug.
2. **A module owns its data.** Other modules use its public interface, never its tables.
3. **Money moves synchronously, everything else moves by event.** A source document and its journal entry commit in one transaction. Notifications, projections and integrations follow through the outbox.
4. **External providers are adapters.** Business code depends on a port the module defines.
5. **Configuration over forks.** Society differences are data: policies, profiles, templates and entitlements.
6. **Build a module only when its release arrives.** Package names are reserved, empty scaffolding is not created.

## 3. Backend architecture

### 3.1 Module layout

Each module has the same internal shape, using only the parts it needs.

| Part | Responsibility | May be imported by other modules |
|---|---|---|
| `public` | Interface: service functions, data-transfer types, event definitions | Yes, and it is the only part that may |
| `domain` | Entities, value objects, policies. No framework imports | No |
| `application` | Use cases, transaction boundaries, authorisation calls | No |
| `infrastructure` | Persistence, provider adapters | No |
| `api` | HTTP routers and request/response schemas | No |

A simple module such as announcements may collapse `domain` and `application`. The accounting module may not.

### 3.2 Dependency layers

A module may depend only on lower layers, or on a module of the same layer where the table says so. An import checker (`import-linter`) enforces this in CI.

| Layer | Packages |
|---|---|
| 0 Kernel | `core` (configuration, database session, request context, errors, events), `shared` (money, dates, identifiers, pagination) |
| 1 Technical | `audit`, `system` (job status and self-check, uses `audit`), `notifications`, `identity` (uses `notifications`) |
| 2 Tenancy | `platform`, `society` (uses `platform`) |
| 3 Access and people | `access`, `people` (uses `access`) |
| 4 Registers | `property`, `committee` (both use `people`) |
| 4a Papers and files | `documents` |
| 5 Workflows and ledger | `residency`, `accounting` |
| 6 Finance operations | `billing`, `expenses`, `payments` (uses `billing`) |
| 7 Operations and community | `visitors`, `staff`, `complaints`, `assets`, `amenities`, `announcements`, `directory`, `community`, `governance` |
| 8 Personal data | `privacy`. The modules that own old records hand it what may go, put together at start-up |

Four places where a lower layer needs knowledge from a higher one are solved by inversion:

- `access` must know whether someone owns or occupies a unit. It defines a *relationship provider* interface, and `property` registers an implementation at start-up.
- `access` must know who holds an office. `committee` registers an *office provider* in the same way.
- `documents` stands above `property`, because the papers of a flat belong to its owners and household (ADR-042). Modules above it attach files through its public package. A module below it that needs a file asks for a port.
- `notifications` must not know who lives where. The module that has something to tell resolves the audience and passes the accounts.
- `notifications` must deliver messages about invoices without knowing invoices. Callers pass a template key and data.

`accounting` never imports `billing`, `expenses` or `payments`. It accepts posting requests and knows nothing about flats or vendors beyond opaque sub-ledger references.

### 3.3 Request lifecycle

```mermaid
sequenceDiagram
  participant C as Client
  participant A as API
  participant I as identity
  participant X as access
  participant U as Use case
  participant D as PostgreSQL
  C->>A: request with access token, society in path
  A->>I: verify token and session
  A->>D: begin transaction, set user context
  A->>X: is there an active membership in this society?
  X->>D: read membership as this user
  X-->>A: verified society context, or 404
  A->>D: set society context, transaction-local
  A->>U: call with context
  U->>X: authorise permission and resource scope
  U->>D: read and write under RLS
  U->>D: write audit record and outbox event
  A->>D: commit
  A-->>C: response with correlation id
```

Rules:

- One request uses one transaction. External calls are never made inside it.
- The use case, not the router, calls authorisation. The same rule therefore protects jobs and webhooks.
- Errors use one problem format (see [API_AND_INTEGRATIONS.md](API_AND_INTEGRATIONS.md)).

### 3.4 Synchronous data access

Request handlers and workers use SQLAlchemy's synchronous session, with FastAPI running handlers in its thread pool. The brief implies async throughout. We recommend against it for domain code (ADR-002): the workload is short database transactions, Celery workers are synchronous, and two versions of every service would be a lasting cost. The realtime gateway and outbound streaming are the exceptions, and they contain no business rules.

### 3.5 Events, outbox and jobs

A use case writes an event row in the same transaction as its state change. In the same transaction it writes a dispatch row with only the event id, type, society and queue. A relay with its own narrow database role reads the dispatch rows and publishes them. The worker loads the payload under the society's context (ADR-028). Consumers are idempotent and record the event ids they handled.

- A consumer runs inside a transaction. Work that calls an outside service is registered as a task instead: it opens its own short transactions, and none while it waits.
- An event can be held back until a moment, for example until the night is over.
- Delivery is at least once. Ordering is guaranteed only per aggregate, and consumers must tolerate gaps.
- Redis holds only transport state. If it is lost, unpublished and unacknowledged dispatch rows are re-sent.
- Long jobs (bill runs, imports, exports) have a job record in PostgreSQL holding progress and result, so users can see them and workers can resume them.

| Queue | Use | Isolation reason |
|---|---|---|
| `critical` | OTP, visitor approvals, payment events | Must not wait behind bulk work |
| `default` | Events, reminders, projections | General |
| `bulk` | Bill runs, imports, reports, mass notices | Capped per society so that one society cannot starve others |

### 3.6 Caching

Cache only what is read on almost every request and is cheap to invalidate: verified membership and permission sets, entitlements, jurisdiction profiles, and provider configuration without secrets. Keys always include the society. Financial figures are never served from cache.

## 4. Application boundaries

| Application | Users | Origin | Backend surface |
|---|---|---|---|
| Mobile | Residents, committee, guards, staff | App stores | `/api/v1` |
| Admin web | Committee, accountant, manager | `app.<domain>` | `/api/v1` |
| Platform console | Our own staff | `console.<domain>` | `/platform/v1` only |

The console is a separate application in the same frontend workspace. Reasons are in [APPLICATION_ARCHITECTURE.md](APPLICATION_ARCHITECTURE.md).

## 5. Integration architecture

```mermaid
flowchart LR
  UC["Use case"] --> PORT["Port owned by module"]
  PORT --> AD1["Adapter: Razorpay"]
  PORT --> AD2["Adapter: Cashfree"]
  AD1 --> EXT["Provider"]
  EXT --> WH["Webhook endpoint"]
  WH --> INBOX[("Provider event inbox")]
  INBOX --> W["Worker"]
  W --> UC
```

Outbound calls run in workers with timeouts, bounded retries with jitter, and a circuit breaker. Two user-facing calls are made inline, outside a database transaction: creating a payment order, and signing a file URL. Inbound events are stored before they are processed.

## 6. Deployment overview

Primary region is AWS Mumbai (`ap-south-1`), with encrypted backup copies in Hyderabad (`ap-south-2`). Containers run on ECS Fargate, PostgreSQL on RDS Multi-AZ. Details and alternatives are in [INFRASTRUCTURE_AND_DEVOPS.md](INFRASTRUCTURE_AND_DEVOPS.md).

## 7. Technology stack

"Current" is the latest version on PyPI or npm on 29 December 2026. Exact versions are pinned when Foundation starts.

| Concern | Brief | Recommendation | Current | Verdict |
|---|---|---|---|---|
| API | FastAPI | FastAPI + Pydantic 2 | 0.170 / 2.14 | Accept |
| Language | Python | 3.14, supported by every dependency in F0 | | Accept |
| ORM | SQLAlchemy 2 | SQLAlchemy 2.1, synchronous | 2.1.10 | Accept, change to sync |
| Migrations | Alembic | Alembic, one linear history | 1.20 | Accept |
| Database | PostgreSQL | PostgreSQL **18** | 18 and 19 | Version 19 was released in November 2026 but is not on the RDS release calendar yet. Version 18 has what we need: native UUIDv7 and temporal constraints |
| Queue | Celery + Redis | Celery with a PostgreSQL outbox | 5.7 | Accept, add outbox |
| Cache | Redis | Any managed Redis-compatible service | | Accept |
| Realtime | WebSockets | Push first, WebSockets from Release 2 | | Defer |
| Push | FCM | FCM behind a port | | Accept |
| Files | S3-compatible | S3 with private buckets and signed URLs | | Accept |
| PDF | not specified | Typst, drawn on request (ADR-046) | 0.15 | Add |
| Client language | TypeScript | TypeScript strict | 7.1 | Accept. Pinned to 5.9 in F0, because the client generator does not support 6 or 7 yet |
| Web | React | React + Vite, TanStack Query and Router | 19.3 / 8.4 | Accept, SPA. No server rendering is needed behind a login |
| Mobile | React Native + Expo | Expo with Expo Router and EAS Build | SDK 58 | Accept. SDK 59 appeared in December 2026 and Expo's own pages disagree on whether it is final, so start on the newest SDK that is stable on npm |
| API client | not specified | Generated from OpenAPI | | Add |
| JS workspace | not specified | pnpm workspaces, Turborepo | | Add |
| CI | GitHub Actions | GitHub Actions | | Accept |

Deliberately not adopted: Kubernetes, Kafka, a separate search engine, GraphQL, microservices, a data warehouse. Each has a trigger for reconsideration in [ARCHITECTURE_DECISIONS.md](ARCHITECTURE_DECISIONS.md).

## 8. Repository architecture

The proposed layout is improved in four ways (ADR-017):

1. **One JavaScript workspace.** With `Frontend/` and `Mobile/` as separate roots, mobile cannot cleanly use `Frontend/packages`. Clients move under `apps/`, and shared code under `packages/`.
2. **`Shared/` is removed.** It duplicated `Frontend/packages/shared-types`. Contracts live in `contracts/` and types are generated from them.
3. **Lower-case names.** `Backend` and `backend` are the same folder on macOS and Windows but different on Linux, which breaks builds.
4. **One `docs/`.** `Shared/documentation` is dropped.

```text
housing-society-platform/
  backend/
    app/
      core/            configuration, session, context, events, errors
      shared/          money, dates, identifiers, pagination
      modules/<name>/  public, domain, application, infrastructure, api
      entrypoints/     api, platform_api, webhooks, worker, scheduler
    migrations/
    tests/
  apps/
    admin-web/
    platform-console/
    mobile/            src/app (routes), src/features, src/components, src/services
  packages/
    api-client/        generated, never edited by hand
    society-client/    session, permissions and reads of /api/v1, for the web office and the app
    domain/            formatting, labels, permission keys, shared rules
    validation/        client-side form schemas
    design-tokens/     colour, type and spacing for web and native
    ui-web/            web components
    config/            lint, TypeScript and test presets
  contracts/
    openapi/           committed API snapshots, one per surface
    events/            event schemas
  infrastructure/
    docker/  deployment/  monitoring/
  docs/
    architecture/  runbooks/
```

Mobile components stay in `apps/mobile` until a second native app exists. Web and native do not share components, because the interactions differ. They share tokens, labels, rules, the session and the API client.

## 9. Capacity assumptions

An order-of-magnitude check that the simple design is enough. Inputs are planning assumptions, not forecasts.

| Quantity | Pilot | 1,000 societies averaging 200 units |
|---|---|---|
| Units | hundreds | 200,000 |
| Invoices per year, monthly billing | thousands | 2.4 million |
| Journal lines per year | tens of thousands | about 50 million, with fund lines |
| Allocations per year | tens of thousands | about 20 million |

A single well-indexed PostgreSQL primary handles this comfortably. The first pressure points will be the first day of the month, when bills and reminders peak, and notification volume. Neither calls for microservices.

## 10. Service targets

Proposed targets, to be confirmed against measurements in staging.

| Attribute | Target |
|---|---|
| Availability | 99.5% monthly in the pilot, 99.9% from Release 2, when gates depend on it. That allows about 43 minutes a month and covers ordinary faults, which fail over automatically. Declared disasters are measured by the recovery rows below |
| Interactive reads | 95th percentile under 300 ms at the server |
| Visitor approval request to push hand-off | 95th percentile under 3 s |
| Bill run | 2,000 units in under 5 minutes |
| Recovery inside the region | Data loss at most 5 minutes, service restored within 4 hours |
| Recovery after loss of the region | Data loss up to 24 hours, service restored within 24 hours |
