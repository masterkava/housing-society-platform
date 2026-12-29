# Restore the database

## Practise locally

```sh
make stack && make smoke && make restore-drill
```

The drill backs up the local database, starts a new empty server, creates the roles, restores, and
then compares every table's row count and content. It also checks that every table still has its
row-level security and that one society cannot see another. CI runs it for every change.

## What to know before a real restore

- **Roles are not in the backup.** Run `provision_database` on the new server first.
- **An ordinary role cannot take a full backup with `pg_dump`.** Forced row-level security applies to
  the table owner as well, so the dump stops with an error. On RDS, use snapshots and point-in-time
  recovery. Use `pg_dump` only as a local superuser.
- Restore to a **new** database and check it before any process points to it.
- Stop the relay first. After the restore, dispatch rows that were already handled may be pending
  again. That is safe, because each consumer records the events it has handled.
- Apply pending deletions of personal data again before use (INFRASTRUCTURE_AND_DEVOPS.md section 6).

## Still to do

A timed restore of an RDS snapshot, once the staging account exists. The local drill proves the
procedure and the checks, not the recovery time in the cloud.
