# API and Integrations

## 1. API surfaces

| Surface | Base path | Callers | Authentication |
|---|---|---|---|
| Society API | `/api/v1/societies/{society_id}/...` | Mobile, admin web | User token |
| User API | `/api/v1/me/...`, `/api/v1/auth/...` | Mobile, admin web | User token or none |
| Platform API | `/platform/v1/...` | Console | Staff token, separate issuer |
| Webhooks | `/webhooks/{provider}/{account_key}` | Providers | Provider signature |
| Public | `/public/v1/passes/{token}`, `/public/v1/pay/{token}` | Visitors from Release 2. Owners paying without the app from 1C | Unguessable, expiring token, narrow data |

Only `/api/v1/auth` works without a token. A browser keeps its refresh token in a cookie that scripts cannot read, and the API accepts that cookie only from the configured web addresses. The mobile app sends the token in the body.

A separate API for third parties is not offered in the roadmap. If needed, it will be a new surface with its own scopes.

## 2. Design principles

1. **Resources with explicit commands.** Ordinary data uses `GET`, `POST`, `PATCH`. Business transitions are named commands, for example `POST .../journal-entries/{id}/post` or `.../reverse`. This gives each transition its own permission and audit entry. `DELETE` exists only for drafts.
2. **`society_id` appears only in the path** and is verified (see [MULTI_TENANCY.md](MULTI_TENANCY.md)).
3. **Unknown fields are rejected.**
4. **Money is a decimal string** with a currency code at the document level, for example `"4500.00"`.
5. **Instants are ISO 8601 with an offset. Accounting dates are plain dates.**
6. **Lists use cursors.** Default 25, maximum 100. Totals only where cheap or requested.
7. **Filtering and sorting** use documented parameters. There is no general query language.
8. **Changes to edited records** send the version they were based on. A mismatch gives 409.
9. **Idempotency.** Commands that create money records, bookings or gate entries require an `Idempotency-Key`. The same key and body returns the first result. The same key with a different body gives 422.
10. **Long work returns 202** with a job resource.

### Errors

Responses follow RFC 9457 problem details with a stable `code`, a `request_id` and field errors.

| Status | Use |
|---|---|
| 400 / 422 | Malformed / not valid |
| 401 | Not signed in, or step-up needed (stated in `code`) |
| 403 | Known object, action not allowed |
| 404 | Not found, or not visible to the caller |
| 409 | Version or state conflict, for example a closed period |
| 429 | Rate limit, with a retry time |

## 3. Versioning

- The major version is in the path. Adding optional fields or endpoints is not a breaking change, and clients must ignore fields they do not know. Response schemas are therefore open, while request schemas are closed.
- A breaking change creates a new version of the affected endpoints. The old one is supported for at least six months, because phones update slowly.
- CI compares the committed specification with the previous one and fails on a breaking change without a version change.
- Old app versions are measured before anything is removed.

## 4. OpenAPI and code generation

FastAPI produces the specification from the schemas. A snapshot for each surface is committed under `contracts/openapi/`, so a contract change is visible in review. TypeScript clients are generated from the snapshot, never written by hand. Each operation has a stable id, and enumerations are explicit. The brief's "API-first" is met by agreeing the schema and examples in the pull request before building the client screens.

## 5. Adapters

Each port belongs to the module that needs it and is expressed in that module's language. Provider names and payloads never leave the adapter.

| Port | Owner | First adapter | Alternatives |
|---|---|---|---|
| Payment gateway | `payments` | Razorpay or Cashfree (PO-04) | The other |
| Bank statement parser | `payments` | CSV and spreadsheet. The office app reads the file into cells, and the server finds the columns and proves the balances (ADR-045) | CAMT.053, MT940, account aggregator |
| SMS | `notifications` | A provider registered for DLT | A second provider for OTP failover |
| WhatsApp | `notifications` | WhatsApp Business Platform, directly or by a partner | |
| Email | `notifications` | Amazon SES | Any SMTP provider |
| Push | `notifications` | Firebase Cloud Messaging | Expo push service |
| File storage | `documents` | S3 | Any S3-compatible |
| Malware scan | `documents` | Managed or ClamAV | |
| Masked calling | `visitors` | Chosen in Release 2 | |
| Device telemetry | `assets` | Release 5 | MQTT broker |

Each adapter must have: a timeout, a retry rule stating which errors are retryable, a circuit breaker, metrics, a fake for tests, and a contract test against the provider's sandbox. We do not build a port until its first use, and we do not design for features only one provider has.

### Payment gateway port

Capabilities: create an order, fetch a payment, fetch payments for an order, refund, fetch a refund, fetch settlements, fetch disputes, verify and translate a webhook. Credentials are held per society in the secret store. UPI is a payment method inside the gateway, not a separate integration. A payment link opens our own page, which calculates the current amount and then creates an order. It shows the unit label and amount, and no other personal data. Static UPI QR payments made outside the platform arrive through bank reconciliation.

UPI rules change often. The design uses intent links and dynamic QR codes, and does not depend on collect requests or on any fixed limit or fee.

### File storage

1. The client asks to upload, giving type, size and purpose.
2. The server authorises, creates a pending file, and returns a signed upload for exactly that type and size, valid for 15 minutes.
3. The client uploads directly.
4. The client asks for the check. The server reads the file, decides by its content what it is, has it scanned, and stores it again under a key with its checksum. The upload address can no longer reach it.
5. A module attaches the file to one record. Only the person who uploaded it can do that.
6. Each download is authorised and gets a signed URL valid for five minutes. A restricted file has no URL. The API sends its content to the signed-in reader.

The ports are `FileStore` and `FileScanner` in `documents`. The adapters for S3 and the scan are written when the hosting is chosen. The bucket then needs a rule that deletes what is left under `incoming/`, a CORS rule for uploads from the web app, and the web app needs the storage address in its content security policy.

## 6. Webhooks

1. Find the gateway account by the key in the URL.
2. Verify the signature on the raw body. On failure, return 401 and raise a security metric.
3. Store the event. A duplicate provider event id is acknowledged and ignored.
4. Return 200 quickly.
5. Process in a worker under that society's context. Fetch the current state from the provider and do not rely on event order.
6. After repeated failure, the event goes to a visible failed list, raises an alert, and can be retried from the console.

A scheduled comparison with the provider covers events that never arrive.

## 7. Notifications

```mermaid
flowchart LR
  E["Domain event"] --> P["Resolve audience, template, language"]
  P --> Q["Apply preferences, quiet hours, cost rules"]
  Q --> C{"Channel"}
  C --> A["In-app inbox"]
  C --> B["Push"]
  C --> D["WhatsApp"]
  C --> F["SMS"]
  C --> G["Email"]
  B --> S["Delivery status"]
  D --> S
  F --> S
  G --> S
```

| Class | Channels | Can be turned off | Quiet hours |
|---|---|---|---|
| Security (OTP, new device) | SMS, push | No | Ignored |
| Emergency | All, in parallel | No | Ignored |
| Gate approval | Push, then call | No, but delegates can be set | Ignored |
| Finance (invoice, receipt) | In-app, push, email, WhatsApp | Channels yes, in-app no | Respected |
| Service (water, power) | In-app, push, SMS as an option | Partly | By urgency |
| Community | In-app, push | Yes | Respected |

- The in-app inbox is the record. Other channels are copies.
- Emergency sending needs a specific permission and a confirmation that shows the number of recipients.
- The audience is resolved at sending time and recorded.
- Costs are recorded per society for usage limits.

### Indian messaging rules that affect the schedule

- **SMS**: senders, headers and templates must be registered on the operators' DLT platform, with variables in templates tagged by type. Registration comes **before** the first OTP can be sent, so it belongs in the first weeks of Foundation.
- **WhatsApp**: template approval and user opt-in are needed. From 1 October 2026, utility messages sent inside an open customer conversation are also charged in India, reported at ₹0.115 each. Use it for invoices and receipts, not for chatter.

## 8. Future IoT

Meters and pumps will connect through a separate ingestion service that authenticates devices, limits rates and stores raw readings away from the main tables. `assets` receives summarised readings through its public interface, the same one used for manual entry. Billing takes approved readings only. Nothing is built for this before Release 5.
