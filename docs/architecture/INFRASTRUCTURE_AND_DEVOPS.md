# Infrastructure and DevOps

Nothing here has been provisioned. Cloud choice and budget need approval (PO-12).

## 1. Recommended platform

AWS, Mumbai region, using managed services so that a small team runs no servers (ADR-021).

| Need | Service | Why |
|---|---|---|
| Containers | ECS on Fargate | No cluster to operate |
| Database | RDS for PostgreSQL 18, Multi-AZ | Failover and point-in-time recovery |
| Queue and cache | ElastiCache, Redis-compatible | Managed |
| Files | S3 with versioning | Durable, signed URLs |
| Edge | CloudFront, WAF, load balancer | Static apps, rate rules |
| Secrets and keys | Secrets Manager, KMS | Rotation, audit |
| Email | SES | Low cost |
| Infrastructure as code | Terraform or OpenTofu | Reviewed, repeatable |

Azure and Google Cloud also have Indian regions and would work. The application depends on PostgreSQL, a Redis-compatible service, S3-compatible storage and containers, so moving is possible. A single virtual machine would be cheaper for the pilot, but it would hold a society's books without automatic failover, so we advise against it.

## 2. Environments

| Environment | Purpose | Data | Providers |
|---|---|---|---|
| Local | Development | Synthetic seed | Fakes |
| CI | Automated tests | Created per run | Fakes |
| Preview | Optional web preview per pull request | Synthetic | Fakes |
| Staging | Acceptance, load and restore tests | Synthetic, production-like volume | Sandboxes |
| Production | Live | Real | Live |

Production and staging are separate cloud accounts. **Production data is never copied to lower environments**, not even masked, without a written exception. A synthetic generator produces societies with realistic structure and history, and is worth building early because tests, demos and load checks all use it.

## 3. Docker strategy

- One backend image runs every backend process, with a different command.
- Multi-stage build, pinned base by digest, non-root user, read-only file system, no build tools or secrets in the final image.
- The same image is promoted from staging to production. Configuration comes from the environment.
- Docker Compose runs PostgreSQL, Redis, S3-compatible storage and a mail catcher for local work. Applications can run directly on the host for speed.
- Web apps are static files on the CDN and need no container.

## 4. CI/CD

```mermaid
flowchart LR
  PR["Pull request"] --> CH["Lint, types, module boundaries"]
  CH --> UT["Unit tests"]
  UT --> IT["Integration, isolation and ledger tests on PostgreSQL"]
  IT --> CT["Contract diff, generated client check"]
  CT --> SC["Dependency, secret and image scans"]
  SC --> MG["Merge to main"]
  MG --> ST["Deploy to staging"]
  ST --> E2E["End-to-end tests"]
  E2E --> AP["Manual approval"]
  AP --> PD["Production, rolling with health checks"]
```

- Trunk-based development with short branches. `main` is protected.
- Jobs run only for affected parts of the monorepo. Isolation and ledger tests always run when the backend changes.
- Cloud access from CI uses short-lived federated credentials. No stored cloud keys.
- Migrations run as a separate step before the new version, with the `migrator` role, and must work with the version still running. Backfills run per society and compare expected with actual row counts. Foreign keys are checked for orphans before validation (see [DATABASE_DESIGN.md](DATABASE_DESIGN.md) section 8).
- Rollback means deploying the previous image. Databases roll forward.
- No deployment on billing days for a society's main run, without a reason.
- Mobile: a build for each release candidate, internal testing, then a staged store rollout.

## 5. Secrets

- Held in the secret store, read at start-up by each service's own identity.
- Separate values per environment. Rotation is documented and practised.
- Gateway credentials per society are secrets referenced by id, and never columns in a table.
- Local development uses fake values. A pre-commit hook and CI scan for leaks.
- The API also needs three kinds of key: for signing access tokens, for encrypting single fields, and for the lookup hash of contacts. The first two rotate by putting a new key in front of the old one. The lookup key cannot be changed without rewriting every hash, so it is backed up separately.
- The API must be told which load balancer to trust for the client's address (`FORWARDED_ALLOW_IPS`). Otherwise the limits per address count everybody as one.
- Emergency access uses a separate account with alerts on use.
- Each database role has its own credential and is given only to the process that needs it. The `maintenance` credential is issued per use and expires.

## 6. Backups

| Data | Method | Retention | Copy elsewhere |
|---|---|---|---|
| Database | Continuous, point-in-time | 35 days | Daily encrypted snapshot to Hyderabad |
| Database, long term | Monthly snapshot | 12 months | Hyderabad |
| Files | Versioning | 90 days for replaced or deleted versions | Replicated to Hyderabad |
| Audit records and period digests | Daily export, write-once | As per audit retention | Separate account |
| Infrastructure and configuration | Git | Permanent | Remote |

Backups contain personal data. Deleted people disappear from them when they expire, and a restored database has pending deletions applied again before use.

**A backup counts only after a restore.** An automated monthly restore checks row counts and the ledger invariants.

## 7. Disaster recovery

| Scenario | Response | Data loss | Time |
|---|---|---|---|
| Process or zone failure | Automatic replacement and failover | None expected | Minutes |
| Bad deployment | Previous image | None | 15 minutes |
| Data damaged by a defect | Point-in-time restore to a side database, targeted repair by reviewed entries | Up to 5 minutes | 4 hours |
| One society's data damaged | Procedure in [MULTI_TENANCY.md](MULTI_TENANCY.md) | Up to 5 minutes | 1 working day |
| Region lost | Rebuild in Hyderabad from code and copied snapshot | Up to 24 hours | 24 hours |
| Cloud account compromised | Restore from the separate account | Up to 24 hours | 2 days |

These are targets to test, not guarantees. A warm second region is not justified for the pilot. Gates keep working offline for a shift.

## 8. Observability

- **Logs**: JSON with time, level, request id, society id, user id, module, event. Names, phone numbers, tokens and message bodies are filtered in one shared place. Kept for at least a year to satisfy the stricter of the rules in [RBAC_SECURITY.md](RBAC_SECURITY.md).
- **Correlation**: a request id is accepted or created at the edge, returned to the client, and carried into jobs, events, provider calls and audit records.
- **Traces and metrics**: OpenTelemetry, so the vendor can change.
- **Errors**: Sentry or similar, with personal data scrubbing on. Confirm the data location.

| Alert | Why |
|---|---|
| Ledger check found a difference | Highest severity |
| Database query refused by RLS, or missing context | Possible isolation defect |
| Payment captured but not recorded after 15 minutes | Money and books differ |
| Webhook failures or signature failures | Integration or attack |
| Outbox age over 5 minutes | Events are stuck |
| OTP success rate drops | Users cannot sign in |
| OTP volume or cost spike | Fraud |
| Error rate, latency, database load, storage | General health |
| Many denied requests by one user | Probing |
| Backup or restore test failed | Recovery at risk |
| `maintenance` role used, or a purge authorised | Protected data can be deleted |
| Dispute response deadline near | Money may be lost |

Alerts that need nobody to act are removed.

## 9. Operations

Runbooks to write before the pilot: restore, failed bill run, payment without receipt, provider outage, security incident with the reporting times, lost gate device, society offboarding, data request. For the pilot, support covers extended business hours, and automated alerts cover the rest. From Release 2, gates need a round-the-clock plan.

## 10. Growth path

| Signal | Step |
|---|---|
| Report load affects users | Read replica |
| Connection count is high | RDS Proxy or PgBouncer in transaction mode |
| Bulk work delays others | Separate worker service and autoscaling by queue age |
| Tables too large to maintain easily | Time partitions |
| One database is not enough, or a customer needs isolation | A second cell |
