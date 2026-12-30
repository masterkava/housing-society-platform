# Access Control, Security and Privacy

## 1. Model

A decision combines five questions. All must pass, and the default is deny.

1. **Who** is this? An authenticated session.
2. **Where**? A verified society context (see [MULTI_TENANCY.md](MULTI_TENANCY.md)).
3. **May they** do this? A permission from any active grant.
4. **On this** object? The grant's scope covers it.
5. **Now**? The object's state, the plan's entitlements and segregation of duties allow it.

One authorisation service answers this for the API, jobs and exports. The interface may hide buttons, but that is a convenience and not a control.

## 2. Permissions

Permissions are fixed in code and named `module.resource.action`. Societies compose roles from them and cannot invent new ones.

| Action | Meaning |
|---|---|
| `read` | View |
| `create`, `update` | Draft or change |
| `submit` | Send for approval |
| `approve`, `reject` | Decide on another person's work |
| `post` | Make final in the ledger |
| `reverse` | Correct a posted record with a counter-entry |
| `cancel` | End a non-financial record |
| `delete` | Remove a draft only |
| `export` | Take data out, logged separately from `read` |
| `manage` | Configure |

No permission exists to delete posted finance, audit records or issued invoices.

## 3. Where grants come from

| Source | Examples | How it starts and ends |
|---|---|---|
| **Relationship** | Owner, member, occupant, family member, former owner or tenant | Derived live from the property register |
| **Representation** | Company signatory, attorney, guardian | From a dated record approved by the Secretary. Limited to its stated powers |
| **Office** | Chairman, Secretary, Treasurer, committee member, acting holder, administrator | Derived from the office holding |
| **Assignment** | Accountant, Auditor, Facility Manager, guard, staff, vendor, Society Admin | Given by a role that may grant it, with dates |
| **Delegation** | Owner lets the tenant view maintenance dues | Given by the owner or the primary occupant, ends with the occupancy |

Deriving relationship and office grants means that selling a flat or leaving office removes access without anyone remembering to do it.

### Scopes

| Scope | Covers |
|---|---|
| `society` | Everything of that type in the society |
| `node` | One phase, tower, building or wing, and what is below it |
| `unit` | Current facts about one unit, such as its structure and parking |
| `account` | One receivable account: its bills, receipts and statements |
| `occupancy` | One household's stay: its visitors, complaints, occupants and vehicles |
| `assigned` | Items assigned to the person, such as complaints |
| `own` | Records the person created or that are about them |

**Time is part of the scope.** Holding a unit today gives no right to records from before.

| Person | May read |
|---|---|
| Current owner | Their own account. Arrears they became liable for, but not the previous owner's bills or contact details |
| Owner who has let the unit | Occupancy type, lease and the tenants' names. Not the tenants' visitors, complaints or vehicle movements |
| Current tenant | Records of their own occupancy only |
| Former owner or tenant | Their own bills, receipts and statements for their own period, including later payments on them. They can still pay what they owe |

A complaint about the structure of a unit can be shared with its owner by the person who raised it.

## 4. Roles

| Role | Purpose | Typical source |
|---|---|---|
| Platform Super Admin | Runs the SaaS. No standing access to society data | Platform console |
| Society Admin | Structure, people, access, settings. No finance approval by default | Assignment |
| Chairman | Oversight, second approval, governance | Office |
| Secretary | Applications, notices, meetings, complaints | Office |
| Treasurer | Finance approval and posting | Office |
| Committee Member | Reads committee information, comments, votes | Office |
| Accountant | Prepares finance. No approval | Assignment |
| Auditor | Reads the books and the member register, and exports the books. Changes nothing | Assignment, usually with an end date |
| Owner | Own units, dues, documents, voting where eligible | Relationship |
| Tenant | Living in the unit: visitors, complaints, notices | Relationship |
| Family Member | A subset chosen by the primary occupant, stored as delegations | Relationship |
| Security Guard | Gate operations only | Assignment |
| Facility Manager | Complaints, assets, staff, vendors' work | Assignment |
| Society Staff | Own attendance and tasks | Assignment |
| Vendor | Own work orders and invoices, from Release 4 | Assignment |

Platform staff have further roles inside the console, so that Super Admin is rarely used. Operations can register societies, and only Super Admin can activate or suspend them. Support and billing follow with their features.

### Default permissions

R read, W create and update, A approve, P post, V reverse, X export, – none. "Own" means the person's own account, occupancy or records, as defined under Scopes. It never means everything ever recorded about a unit.

| Area | Society Admin | Chairman | Secretary | Treasurer | Committee | Accountant | Auditor | Facility Mgr | Owner | Tenant | Family | Guard | Staff |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Structure and settings | RW | R | R | R | R | R | R | R | – | – | – | – | – |
| Property register | RW | R | RWA | R | R | R | – | – | Own R | – | – | – | – |
| Resident register | RW | R | RWA | R | R | names | names | names | Own RW | Own RW | Own R | – | – |
| Identity documents | R | – | RA | – | – | – | – | – | Own | Own | Own | – | – |
| Roles and access | RW | RA | RWA | RA | – | – | – | – | delegate | – | – | – | – |
| Member invoices | – | R | R | RAX | – | RWX | RX | – | Own R | if delegated | – | – | – |
| What members owe | – | R | R | R | – | R | RX | – | later | later | – | – | – |
| Opening balances | – | R | – | RA | – | RW | R | – | – | – | – | – | – |
| Journals, accounts and statements | – | R | – | RAPX | – | RWX, prepares V | RX | – | – | – | – | – | – |
| Accounting periods | – | R, A reopening | R, A reopening | RA | – | RW | R | – | – | – | – | – | – |
| Published statements | R | R | R | R | R | R | R | – | R | – | – | – | – |
| Vendor invoices | – | RA | R | RAPX | – | RWX | RX | RW | – | – | – | – | – |
| Vendors, their payments and the budget | – | RA | R | RAP | – | RW, records payments | RX | vendors R | – | – | – | – | – |
| Rules for approval of spending | – | RA | R | R | – | RW | R | R | – | – | – | – | – |
| Bank statements and their comparison | – | R | – | R, completes | – | RW, prepares | R | – | – | – | – | – | – |
| Refunds and waivers | – | RA | – | RAP | – | RW | – | – | – | – | – | – | – |
| Complaints | RW | R | RWA | R | R | – | – | RWA | Own RW | Own RW | Own RW | – | assigned |
| Maintenance contracts | RW | R | RW | R | R | R | R | RW | – | – | – | – | – |
| Visitors | R | – | R | – | – | – | – | R | Own RW, when living there | Own RW | Own RW | gate | – |
| List of daily help | RW | – | RW | – | – | – | – | RW | Own RW, when living there | Own RW | Own RW | gate | – |
| Incidents | R | R | RA | – | R | – | – | RWA | – | – | – | create, own shift R | – |
| Member register | R | R | RWA | R | R | – | R | – | Own R | – | – | – | – |
| Representation | R | R | RA | – | – | – | – | – | Own W | – | – | – | – |
| Notices | RW | RWA | RWA | R | R | – | R | RW | R | R | R | R | R |
| Documents of the society | RW | R | RW | R | R | as a member | as a member | as a member | R, not the committee's | R, for everyone | R, for everyone | R, for everyone | R, for everyone |
| Papers of flats | RW | – | RW | – | – | – | – | – | Own R | Own R, if meant for the home | – | – | – |
| Meetings and votes | R | RWA | RW | R | R | – | – | – | R, vote | – | – | – | – |
| Consents, and deletion of old data | RW, stop | RA, stop | RW, stop | – | – | – | – | – | Own | Own | Own | Own | Own |
| Audit log | R | R | R | finance | – | – | – | – | – | – | – | – | – |

Notes:

- Areas from later modules (staff, the rest of assets, directory, community, amenities) get their rows when the module is designed. The Vendor role starts in Release 4. Platform Super Admin has no column, because it has no standing access here.
- A reversal is prepared by the accountant and approved by the Treasurer. No role can do both for the same entry.
- The accountant opens months and asks to close them, and the Treasurer closes. The Treasurer asks to reopen, and the Chairman or the Secretary agrees. The Secretary sees the periods for this, but not the books.
- Vendor bills and payments: the treasurer approves, and the Chairman agrees above the society's limit and for restricted funds. New bank details of a vendor are entered by the accountant and confirmed by the treasurer. Full account numbers are shown only to these two.
- The auditor reads what the accountant and the treasurer do, and the member register with its share certificates. They have no contact details, papers of flats, audit log or complaints. Their access ends by itself on the day given with the appointment.
- Old data: the Society Admin or the Secretary proposes how long one kind stays, and the Chairman approves with a fresh second factor. Each of the three can stop it at once, also during a suspension.
- Exporting the books is for the accountant, the treasurer and the auditor. It needs a fresh second factor, works during a suspension, and leaves an audit record with the files and days. Vendors' PAN and bank details are not in it.
- Bank statements: the accountant brings them in, matches them and hands in the comparison of a day. The Treasurer completes it or sends it back, with a fresh second factor, and may reopen the latest one. Completing needs another person than handing in.
- The Society Admin does not see member dues by default. The list that they bring in may contain old dues. These go to the accountant and cannot be read back (ADR-048). Many societies will combine roles, which is allowed and visible in the audit report.
- Notices: whoever may publish may also publish their own. An emergency notice needs no second person, because it cannot wait. The Society Admin, Chairman, Secretary and Facility Manager may send one, and each is audited. "R" for the committee includes who got and read a notice. For everybody else it means the notices meant for them.
- Complaints: whoever works on them needs a role for it (Society Admin, Secretary, Facility Manager or Staff) and sees only what they were given. A facility manager of one building has these rights there only. The office can close a complaint without work on it, but it has to say why, and the resident can object for 14 days.
- Tenant applications: owners ask and confirm, the office checks, and the Secretary approves. The Chairman may approve too, because nobody decides about their own flat.
- The tenant sees dues only when the owner delegates it (PO-11).
- A financial defaulter's restrictions, if bye-laws impose any, are policy and never remove gate or safety functions.

### Delegation

Delegation serves owners to tenants, and primary occupants to family members. An owner may delegate only from a fixed list: view dues, pay dues, book amenities, manage vehicles, view unit documents. Voting is not on the list because proxies follow bye-laws. The tenant can see what is delegated. Delegation cannot be passed on. Today the list holds managing vehicles, and at home also managing the household. The others arrive with the modules they are about.

### Privilege safeguards

- **Appointing is a separate right from holding.** Grant rules list which role may appoint which other role. Nobody can appoint outside that list, change their own assignments, or add permissions to a role above the limits set by the platform.

| Appointed role | Proposed by | Second approval |
|---|---|---|
| Guard, Society Staff, Vendor | Society Admin or Facility Manager | None |
| Facility Manager | Society Admin | Secretary |
| Office holder, recorded from an election or resolution in the committee register | Society Admin or Secretary | Chairman, or another office holder if the Chairman is changing |
| Accountant | Society Admin | Treasurer |
| Auditor | Society Admin | Chairman or Secretary. Not the Treasurer, whose work is audited |
| Society Admin | Existing Society Admin | Chairman or Secretary |
| Custom role | Society Admin | Chairman or Secretary, and the Treasurer if it has finance permissions |

- The approver must be another person than the proposer, and neither may be the person appointed. The database refuses the first case too.
- A society must always have at least one active administrator without an end date.
- **The first people.** The platform names the first administrator, who joins by accepting an invitation. The platform has no such power once the society has an administrator. While a society is being set up, an office starts at once when nobody with a login could approve it. An administrator who proposes themselves always needs another person. The platform activates a society only after its offices are filled.
- Granting finance or administrator roles needs a second approval and notifies the committee.
- **Vacant offices.** The committee can name an acting holder for a limited time, recorded with its resolution. Where an authority appoints an administrator in place of the committee, the platform records that person and the order, after checking the document with two staff members. The person whose documents await approval cannot be the acting approver for them.
- An access review is prompted every six months and at each committee change.

## 5. Authentication

| Users | First factor | Second factor |
|---|---|---|
| Residents | Mobile OTP, or email and password | Optional |
| Committee, accountant, administrators | Same | Passkey or authenticator app. Required for finance approval and access changes |
| Guards | Enrolled gate device plus personal PIN, or OTP on an own phone | The device itself |
| Platform staff | Company identity with passkey | Always required |

### OTP

Six digits, stored hashed, valid for 5 minutes, five attempts, single use. Limits apply per phone and per network address, with an alarm and then a stop for the whole platform by the hour, because SMS pumping fraud is a direct cost. Responses do not reveal whether a number is registered. Messages use a registered template that includes the app's autofill hash.

Indian mobile numbers are reassigned to new people. If an account was not used for 90 days, a code sent to its number opens a new, empty account. A society then has to invite the person again. The old account can still be reached through its email, if it has one. An operator may reissue a surrendered number after [90 days](https://livelaw.in/top-stories/once-a-mobile-number-is-deactivated-it-is-not-assigned-to-a-new-user-for-90-days-trai-to-supreme-court-241506).

### Sessions

| Token | Form | Life | Storage |
|---|---|---|---|
| Access | Signed JWT with user and session id only | 10 minutes | Memory |
| Refresh | Opaque and rotating | 30 days idle for mobile, 12 hours for admin web, 1 hour for console | Mobile secure storage. Web: `HttpOnly`, `Secure`, `SameSite` cookie |

Reuse of a rotated refresh token revokes the whole family and alerts the user. A short grace window tolerates lost responses on poor networks. The use of a refresh token within 30 seconds, whose successor was never used, counts as a lost response. Users see and end their sessions, and every request checks that the session is still open. Roles are not in the token, so a permission change applies on the next request.

Changing a phone number, email, password or authenticator needs a sign-in from the last 10 minutes, or the authenticator if the person has one. Other sessions end and the person is told.

Step-up authentication, within the last 10 minutes, is needed to approve refunds, change bank details, grant privileged roles, close periods, or export personal data in bulk.

## 6. Guard restrictions

| Guard sees | Guard never sees |
|---|---|
| Unit label and host's display name | Phone numbers, email, ownership, dues, documents |
| Whether a visitor is expected and approved | Visitor history beyond the current shift, except those still inside |
| Name, kind, number and flats of daily help, and whether they are inside | Their attendance on earlier days |
| Vehicle number and unit | Professional profiles, community content |

Calls to residents use a masked-calling provider, or a "ring resident" notification that does not reveal the number. These limits are enforced by separate gate endpoints returning minimal data, not by hiding fields on the screen.

The appointment of a guard is always for the whole society. The office reads visitors of the last 90 days and each look is recorded, but it cannot answer for a household.

## 7. Security controls

| Area | Control |
|---|---|
| Transport | TLS 1.2 or higher everywhere, HSTS |
| At rest | Encrypted volumes, backups and objects. Contact values, vendor bank details and MFA secrets are also encrypted in the application, with a keyed hash for lookup |
| Secrets | A managed secret store, short-lived cloud credentials, rotation. Never in the repository, images or logs |
| Passwords | Argon2id, checked against known breached passwords |
| Input | Strict schemas that reject unknown fields. Parameterised queries only |
| Browser | Strict content security policy, CSRF protection on cookie endpoints, no tokens in local storage |
| Uploads | Type by content and size limits, malware scan before anything can use the file, a daily limit per person, separate origin, forced download for types that a browser should not show |
| Rate limits | Per address, user and society, stricter on authentication and export |
| Webhooks | Signature, replay protection, inbox |
| Dependencies | Lock files, automated updates, vulnerability and secret scanning, software bill of materials |
| Assurance | Threat modelling per release. An external penetration test before the second society and yearly |

### Main threats

| Threat | Response |
|---|---|
| Reading another society's data by changing an id | RLS, composite keys, generated isolation tests |
| A resident reading a neighbour's dues | Unit scope in the authorisation service, negative tests |
| Account takeover by SIM swap | Step-up with a second factor for privileged actions, alerts on new devices |
| Insider changes vendor bank details | Dual approval, out-of-band check, notification |
| Forged payment callback | Signature and server-side status check |
| Lost gate device | Remote revocation, small encrypted offline data set |
| Tampering with the ledger by a privileged user | Sealed entries, period digests in write-once storage, nightly comparison |
| Curious platform staff | No standing access, visible grants |

## 8. Audit

Audited in the same transaction as the change: sign-in and session events, access and role changes, delegation, ownership and occupancy changes, application decisions, all financial approvals and postings, policy and bank changes, exports, viewing identity documents, support access, and consent changes.

Events of one society, one user account, or the platform itself go to separate audit tables. Records are append-only, carry actor, reason, request id and a masked difference, and are copied daily to write-once storage in a separate cloud account, together with the digests of closed periods. A society can read its own log.

## 9. Privacy

### Legal frame

The Digital Personal Data Protection Act, 2023 and Rules, 2025 commence in stages. The Rules were notified on 13 November 2025, consent-manager provisions started on 13 November 2026, and most duties, including notice, security, breach reporting and individuals' rights, start on **13 May 2027**. A shorter period has been discussed publicly, but no notification was found. The platform is built to the full duties from the start.

Working position, for legal confirmation: the **society is the data fiduciary** for its registers, finance and gate records, and the **platform is its processor** under contract. The platform is itself a fiduciary for user accounts, its own billing, and possibly for the directory and marketplace.

### What is built

- **Notice.** The residents' app says in three languages what is kept, why, who sees it, how long, and what one can ask for. How long comes from the rules that are active in that society. The server records who read which version. The app calls this reading and not consent, because registers and bills do not rest on consent.
- **Consent.** Sharing a phone number or address with the committee is recorded when it is given and when it is withdrawn.
- **Deletion.** See ADR-053 and [DATABASE_DESIGN.md](DATABASE_DESIGN.md) section 7. It is off until two people switch it on.
- **Not built**: requests for access, correction, erasure, grievance and nomination inside the app, the notice at the gate, and a hold on single records.

### Design rules

| Topic | Design |
|---|---|
| Notice and purpose | Every collected field has a recorded purpose. Notices are versioned and translated |
| Consent | Separate and withdrawable for the professional directory, community, marketing, and optional photos. Not used as a pretext where another lawful ground applies |
| Contact details | Private by default. A resident chooses to share with nobody, committee, or residents. The committee's operational need is limited to named permissions |
| Professional profile | Created only on opt-in. Field-level visibility. Withdrawal hides it at once. Deletion follows the retention rules |
| Rights | In-app access, correction, erasure request, grievance and nomination, routed to the society or the platform |
| Erasure | Removes or anonymises data that has no legal reason to stay. Data in the restricted stage is hidden at once and deleted when its period ends. The ledger keeps the flat and amounts, and explains why |
| Children | A child's name and age are already personal data. **In the pilot, no record is made for anyone under 18**: a household only states how many children live there. Named records wait for legal advice on verifiable parental consent (PO-23) |
| Visitors | A notice at the gate, minimal fields, short everyday use, photo optional |
| Identity documents | Restricted, watermarked viewing, logged. Hidden after verification, then deleted under the retention rules in [DATABASE_DESIGN.md](DATABASE_DESIGN.md) section 7 |
| Processors | Listed, contracted, and located. Primary data is stored in India |

**Aadhaar**: the platform does not ask for, store or display Aadhaar numbers or copies. Uploads are checked by the reviewer, who must reject them. If verification is wanted later, it uses UIDAI's offline verification through a registered entity, after legal advice (PO-15).

### Incidents

| Duty | Time | Source |
|---|---|---|
| Report specified cyber incidents to CERT-In | Within 6 hours of noticing | CERT-In directions, 2022 |
| Keep system logs | 180 days, in India | CERT-In directions |
| Inform affected people and the Data Protection Board | Without delay | DPDP Rules, from 13 May 2027 |
| Detailed report to the Board | Within 72 hours | DPDP Rules |
| Keep personal data processing logs | At least 1 year | DPDP Rules |

Because societies are likely the fiduciaries, the platform must also alert each affected society quickly enough for it to meet its own duties. The runbook, contacts and message templates are ready before the pilot goes live.
