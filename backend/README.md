# Backend

One codebase, several processes. Each process gets the credential of its own database role.

| Process | Command | Role |
|---|---|---|
| API | `uvicorn app.entrypoints.api:build --factory` | `app`, and `identity` for sign-in |
| Platform API | `uvicorn app.entrypoints.platform_api:build --factory` | `platform` |
| Society worker | `python -m app.entrypoints.worker society` | `app`, and `retention` to delete old data |
| Platform worker | `python -m app.entrypoints.worker platform` | `platform` |
| Relay | `python -m app.entrypoints.relay` | `relay` |
| Migrations | `alembic upgrade head` | `migrator` |
| Database set-up | `python -m app.entrypoints.provision_database` | an administrator |

A process refuses to start with another role, or with one that can bypass row-level security.

## Where things are

- `app/core` is the kernel: transactions, errors, events, jobs, logging and HTTP behaviour.
  `app/core/paper` draws papers of a society as PDF (ADR-046).
- `app/shared` holds ideas without a business owner, such as identifiers and paging.
- `app/modules/<name>` holds one module. Others may import only its `public` package.
- `app/entrypoints` starts processes and puts the modules together.
- `devtools` and `scripts` are for development and never reach the image.

## How a request stays inside its society

1. `in_society("module.resource.action")` on a route checks the token and its session, then the
   membership, then opens a transaction limited to that society. It hands the use case a
   `SocietyUnitOfWork`.
2. The use case calls `uow.authorise(...)`. If it forgets, the transaction is rolled back.
3. PostgreSQL applies the same limit again. A query without a society returns nothing.

`uow.authorise` asks the `access` module for the person's roles in this society at that moment, and
whether the society is suspended or closed.

## How work reaches a worker

`publish` or `request_job` writes an event and a dispatch row in the caller's transaction. The relay
sends the dispatch row's ids to the queue. The worker loads the event as that society, runs each
consumer once, and acknowledges. Anything not acknowledged is sent again, with growing pauses. After
ten attempts it is marked abandoned and logged as `event_abandoned`, which should raise an alert.

A consumer runs inside a database transaction, so it must not call an outside service. For that, use
`EventCatalogue.add_task`, whose work opens its own short transactions. `publish(..., not_before=...)`
holds an event back until that moment.

## Adding a table

1. Add the model with its data class, and import it in `app/entrypoints/composition.py`.
2. Write the migration with `create_society_table` from `migrations/support.py`. It adds the key and
   the protection. The model takes the same columns from `SocietyRow` or `EditedRow`.
3. Add a sample row in `tests/test_database_isolation.py`. The tests fail until you do.

A table about one person uses `protect_user_table`, and one that a society shares with the person it
names uses `protect_bridge_table`.

## Calling an outside service from a route

No transaction may wait for another system. `in_society_steps` in place of `in_society` checks the
person and gives the route a way to open short transactions, before and after the call. The check of an
uploaded file in `documents` is an example. In a worker, use `add_task` of the event catalogue.

## Adding an endpoint

1. Use `society_router` and `in_society`. Commands that must not act twice use `IdempotentCommand`.
2. Add a new permission to `access/domain/catalogue.py`, say whether it works during a suspension,
   and give it to roles. Extend the matrix in `tests/test_access.py`.
3. If the path has an object's id, add a factory to `OBJECT_FACTORIES` in `tests/test_api.py`,
   and if it takes a body, an example to `BODIES`.
4. Run `make contracts` and review the difference.

## Adding a module

Add it to `Layers` and give it a `protected` contract in `pyproject.toml`. A test fails otherwise.
