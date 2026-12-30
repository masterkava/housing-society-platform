# Domain Model

## 1. Ubiquitous language

These words mean one thing in code, API, documents and conversation.

| Term | Meaning |
|---|---|
| **Society** | The SaaS customer and the isolation boundary, whatever its legal form |
| **Tenant** | A person renting a unit. Never the SaaS customer |
| **Unit** | A flat, villa, row house, shop or office. Shown as "Flat" where that suits |
| **User account** | A login. Belongs to the platform, not to a society |
| **Party** | A person or organisation known to one society, with or without a login |
| **Membership** | The link that lets a user account act inside a society |
| **Ownership tenure** | A period in which a set of parties owns a unit |
| **Occupancy** | A period in which a household or organisation uses a unit |
| **Resident** | A party in a current occupancy. Owners who live elsewhere are not residents |
| **Member** | A person admitted to legal membership of the society and entered in its member register. An owner may not yet be a member. Classes are member, joint, associate and provisional |
| **Receivable account** | One continuing relationship with someone who owes the society money. A *member account* is the type held by the owners of a unit |
| **Open item** | Anything owed: an invoice, debit note, opening due or transferred arrear, split into components |
| **Incoming payment** | One movement of money into the society's accounts. It may lead to several receipts |
| **Advance** | Money received and not yet applied to an open item |
| **Structure node** | A phase, tower, building or wing |
| **Representation** | A dated authority for one party to act for another |
| **Office** | A committee position such as Treasurer, held for a term |
| **Post** | To make a financial document final in the ledger |
| **Jurisdiction profile** | A versioned set of legal defaults and limits for a state and organisation type |

"Member" is used only in its legal sense. A user inside a society has a "membership", which is a technical link and carries no legal meaning.

## 2. Bounded contexts

```mermaid
flowchart TB
  subgraph Platform["Platform contexts"]
    ID["Identity"]
    PL["SaaS Administration"]
  end
  subgraph Admin["A: Society administration"]
    SO["Society structure"]
    PE["People"]
    PR["Property"]
    RE["Residency"]
    CO["Committee"]
  end
  subgraph Fin["B: Finance"]
    BI["Billing"]
    PY["Payments"]
    EX["Expenses"]
    AC["Accounting"]
  end
  subgraph Ops["C: Operations"]
    VI["Visitors"]
    ST["Staff"]
    CM["Complaints"]
    AS["Assets"]
  end
  subgraph Comm["D and E: Community and services"]
    DI["Directory"]
    CY["Community"]
    AN["Announcements"]
    AM["Amenities"]
  end
  GO["F: Governance and documents"]
  ID --> PE
  PL --> SO
  SO --> PR
  PE --> PR
  PR --> RE
  PE --> CO
  PR --> BI
  BI --> AC
  PY --> BI
  PY --> AC
  EX --> AC
  AM --> BI
  PR --> VI
  PE --> DI
  CO --> GO
```

Arrows point from supplier to consumer in the administration, operations and community contexts, and from caller to callee in finance.

### Classification

| Kind | Contexts | Consequence |
|---|---|---|
| Core | Accounting, Billing, Payments, Property | Rich domain model, strongest review and tests |
| Supporting | Residency, Expenses, Visitors, Complaints, Governance, Committee, Staff, Assets, Amenities, Directory, Community, Announcements | Straightforward services |
| Generic | Identity, Notifications, Documents, Audit, SaaS Administration | Use proven libraries and providers where possible |

## 3. Core model: people, property and access

```mermaid
erDiagram
  USER_ACCOUNT ||--o{ SOCIETY_MEMBERSHIP : "acts through"
  SOCIETY ||--o{ SOCIETY_MEMBERSHIP : "admits"
  SOCIETY_MEMBERSHIP |o--o| PARTY : "represents"
  SOCIETY ||--o{ PARTY : "knows"
  SOCIETY ||--o{ STRUCTURE_NODE : "contains"
  STRUCTURE_NODE ||--o{ STRUCTURE_NODE : "is parent of"
  STRUCTURE_NODE ||--o{ UNIT : "contains"
  UNIT ||--|{ UNIT_MEASUREMENT : "is measured by"
  SOCIETY ||--o{ UNIT : "contains"
  UNIT ||--o{ OWNERSHIP_TENURE : "history of"
  OWNERSHIP_TENURE ||--|{ OWNERSHIP_SHARE : "split into"
  PARTY ||--o{ OWNERSHIP_SHARE : "holds"
  PARTY ||--o{ MEMBER_RECORD : "is admitted by"
  UNIT ||--o{ MEMBER_RECORD : "carries"
  PARTY ||--o{ REPRESENTATION : "acts through"
  UNIT ||--o{ OCCUPANCY : "history of"
  OCCUPANCY ||--|{ OCCUPANT : "includes"
  PARTY ||--o{ OCCUPANT : "is"
  OCCUPANCY |o--o| LEASE : "may be under"
  UNIT ||--o{ PARKING_ALLOTMENT : "is allotted"
  PARKING_SLOT ||--o{ PARKING_ALLOTMENT : "history of"
  SOCIETY_MEMBERSHIP ||--o{ ROLE_ASSIGNMENT : "is given"
  UNIT ||--o{ UNIT_DELEGATION : "is subject of"
```

### Why this shape

- **User account and party are different things.** A 78-year-old owner with no smartphone is a party without an account. One person with flats in two societies has one account and two party records, so neither society can see the other's data about them.
- **Ownership and occupancy are independent timelines.** Letting a flat opens an occupancy and leaves ownership untouched. Selling a let flat closes one tenure and opens another while the occupancy continues.
- **A tenure groups co-owners.** When any co-owner changes, the tenure closes and a new one opens. Stated shares must total exactly 100% and are stored as fractions such as 1/3. If the deed states no shares, the tenure says so. One owner is marked as the primary contact. The receivable account continues across the change, so dues and ageing are not split.
- **Legal membership is its own register.** Owning a flat and being a member are different facts. The member register holds the class, admission and cessation dates, the order of joint holders and the share certificate. Voting and committee eligibility come from it. In Maharashtra, bill text shows that the first person named on the share certificate votes for joint holders. A society lawyer must confirm the current Act.
- **Someone may act for someone else.** A representation lets a company signatory, an attorney or a guardian act, with stated powers and dates. The audit shows both people.
- **A shared phone is not a shared identity.** A number may be contact data for several parties, but only one account signs in with it. Others in the household use email, or are represented.
- **Roles are not attributes of a person.** Being an owner or occupant is a fact from the property register. Being Treasurer is a fact from the committee register. Access is derived from those facts and is never typed into a user record.

### Linking an account to a party

An administrator who enters a phone number creates an invitation. The membership starts only when the account holder accepts it. The administrator is not told whether the number already has an account. Duplicate parties can be merged. Both ids stay valid, and the merge is audited.

### Unit location and measurements

A unit belongs to a society and optionally to a structure node. Nodes have a type (phase, tower, building or wing) and a parent, so a phased township and a single block use the same model. Villas and plots may have no node.

Areas and water inlets are dated measurements with a source, because laws and policies use different ones: carpet, built-up, super built-up, private area or undivided share. When flats are merged or split, the old units end, new ones start, and a lineage record links them.

 The floor is a value on the unit, not an entity, because nothing is managed per floor beyond its label.

## 4. Aggregates and owned entities

| Package | Aggregate roots | Key rules |
|---|---|---|
| `identity` | UserAccount, Session, OtpChallenge | One account per verified phone number. Credentials never leave this package |
| `platform` | Customer, SocietyRegistration, Plan, PlanVersion, Subscription, Entitlement, UsageRecord, SupportAccessGrant | Society status decides which commands work |
| `society` | Society, StructureNode, Unit, UnitMeasurement, UnitLineage, SocietyPolicy, JurisdictionProfile (platform-owned reference data) | Unit labels are unique among current units |
| `access` | SocietyMembership, Role, RoleAssignment, UnitDelegation | System roles cannot be edited, only copied |
| `people` | Party, Representation, ContactPoint, IdentityDocumentReference, ConsentRecord | Contact points are private by default |
| `property` | OwnershipTenure, MemberRecord, ShareCertificate, Occupancy, Lease, ParkingSlot, ParkingAllotment, Vehicle, Nomination | No overlapping tenures for a unit |
| `residency` | ResidentApplication, VerificationCheck, MoveRecord | Approval changes the registers, the application does not |
| `committee` | CommitteeTerm, OfficeHolding | Office roles start and end with the holding. Acting holders and administrators are holdings too |
| `accounting` | ChartOfAccounts, FinancialYear, AccountingPeriod, JournalEntry, Fund, Investment | See [FINANCIAL_ARCHITECTURE.md](FINANCIAL_ARCHITECTURE.md) |
| `billing` | ChargePolicy, BillRun, ReceivableAccount, Invoice, DebitNote, CreditNote, OpenItem, Advance, Allocation, DuesCertificate | An issued invoice never changes |
| `expenses` | Vendor, VendorInvoice (also credit notes and claims), PaymentVoucher (also advances and tax), VendorItem, Withholding, Budget, ExpensePolicy | Approval before payment |
| `payments` | GatewayAccount, PaymentIntent, IncomingPayment, Receipt, Refund, Dispute, BankAccount, BankStatement, Reconciliation | One incoming payment per captured payment |
| `visitors` | VisitorPass, Helper, HelperFlat, HelperStay, GateEntry, Incident, DeliveryPreference, GateDevice | An exit needs an entry |
| `staff` | StaffMember, Shift, AttendanceRecord, LeaveRequest | Corrections to attendance keep the original |
| `complaints` | Complaint, CategoryRule | Status changes are a timeline |
| `assets` | MaintenanceContract. Later Asset, MaintenanceSchedule, WorkOrder, MeterReading | People are reminded once for each last day. A reading cannot fall without a meter-change record |
| `directory` | ProfessionalProfile | Exists only while consent is active |
| `community` | Group, Conversation, Listing, ModerationCase | Every item can be reported and removed |
| `privacy` | DeletionRule, DeletionRun | Nothing is deleted without a rule that two people decided. Consents belong to `people` |
| `announcements` | Notice, Event, Poll | A poll is informal. A formal vote belongs to governance |
| `amenities` | Amenity, BookingRule, Booking | No overlapping confirmed bookings beyond capacity |
| `governance` | Meeting, AgendaItem, Resolution, Ballot, ComplianceItem | Eligibility is frozen when a ballot opens |
| `documents` | StoredFile, Document, DocumentVersion | Versions are immutable. A file is used once, and only after its check |
| `notifications` | MessageTemplate, Delivery, ChannelPreference | Emergency notices ignore non-legal opt-outs |
| `audit` | AuditRecord | Append only |

## 5. Lifecycles

### Resident application

```mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> Submitted
  Submitted --> UnderVerification
  UnderVerification --> InfoRequested
  InfoRequested --> UnderVerification
  UnderVerification --> Approved
  UnderVerification --> Rejected
  Approved --> MovedIn
  Approved --> Lapsed
  Draft --> Withdrawn
  Submitted --> Withdrawn
  MovedIn --> [*]
  Rejected --> [*]
  Withdrawn --> [*]
  Lapsed --> [*]
```

For a tenant, the owner must confirm the application before verification starts. Approval creates the occupancy, and the move-in date activates access.

### Other lifecycles

| Entity | States |
|---|---|
| Society | onboarding, active, suspended (limited, see [MULTI_TENANCY.md](MULTI_TENANCY.md) section 9), offboarding, closed |
| Invoice | draft, issued, cancelled by credit note. "Paid" and "overdue" are computed, not stored states |
| Journal entry | draft, submitted, approved, posted. Rejected drafts return to draft. A reversal is a new entry |
| Payment intent | created, pending, captured, failed, expired. An expired intent can still be captured late |
| Complaint | open, assigned, in progress, on hold, resolved, closed, reopened |
| Visitor pass | issued, used, cancelled. "Expired" is computed from its time |
| Gate entry | waiting, no answer, approved, keep parcel, refused, at gate, inside, left, collected, gone |
| Vendor invoice | draft, submitted, approved, posted, part-paid, paid, cancelled |

## 6. Ownership and lifecycle rules

1. **Transfer of ownership** closes the current tenure and opens a new one on the same date. If at least one owner remains, the member account continues. If all owners change, it closes to new bills and a new account opens. Arrears stay on the old account until paid or transferred by an approved step that keeps their age. Who is liable follows the jurisdiction profile (PO-03).
2. **Move-out** closes the occupancy, ends every delegation tied to it, ends the use of future visitor passes, and removes the tenant's access immediately. History remains for authorised staff.
3. **Death of an owner** is not an automatic transfer. A nomination or legal process leads to a new tenure. Some states recognise provisional membership. The member register records it, and the tenure records the legal basis on which it is held.
4. **Vacant** is the absence of a current occupancy, not a record.
5. **Backdated corrections** are allowed with a reason. The old row is marked superseded and kept, so the register can be shown as it stood on any date. Corrections are audited and never alter invoices already issued.
6. **Suspending a society** stops new business activity, but never payments, receipts, gate operation, safety notices, reading or export.
7. **Leaving does not erase the past.** Former owners and tenants can still read their own bills, receipts and statements for their own period, and nothing after it.

## 7. Domain events

Names are past tense and versioned. Payloads carry identifiers and the minimum needed, never contact details.

| Event | Producer | Typical consumers |
|---|---|---|
| `society.activated.v1` | platform | society, accounting (seed chart of accounts) |
| `property.ownership_transferred.v1` | property | access, directory. `billing` reads the register instead (ADR-041) |
| `property.occupancy_started.v1` / `occupancy_ended.v1` | property | access, visitors, community, billing (occupancy-based charges) |
| `residency.application_decided.v1` | residency | notifications |
| `committee.office_started.v1` / `office_ended.v1` | committee | access, audit |
| `billing.invoice_issued.v1` | billing | None yet. The message to the member goes out with `tell_members` in the same transaction, and the PDF is drawn on request (ADR-046) |
| `billing.invoice_overdue.v1` | billing | notifications |
| `payments.receipt_posted.v1` | payments | None yet, as for bills |
| `payments.dispute_opened.v1` | payments | notifications |
| `payments.gateway_event_received.v1` | payments | payments (worker) |
| `accounting.period_closed.v1` | accounting | documents, governance |
| `visitors.answer_due.v1` | visitors | visitors (critical queue), when a flat has not answered in time. The question itself goes out with `tell_members` in the same transaction |
| `complaints.deadline_passed.v1` | complaints, held back until the time allowed has passed | complaints (tells the office and the chairman) |
| `complaints.confirmation_lapsed.v1` | complaints, held back for seven days | complaints (closes it) |
| `assets.contract_ending.v1` | assets, held back until 30 days before the last day | assets (tells whoever looks after contracts, the chairman and the treasurer) |
| `privacy.deletion_due.v1` | privacy, held back until the next night | privacy (deletes what is old, and plans the next round) |
| `people.consent_withdrawn.v1`, not built yet | people | directory, community, notifications |

Access removal does not wait for an event. Permission checks read current property and committee facts, and events only clear caches.

## 8. Jurisdiction profiles

State law differs in ways that change calculations. The examples below were current when checked and are the reason this concept exists.

| Topic | Maharashtra cooperative society | Karnataka apartment association |
|---|---|---|
| Source | Maharashtra Co-operative Societies (Amendment) Rules, 2026, notified 18 June 2026 | Karnataka Apartment (Ownership and Management) Act, 2026, in force 5 December 2026 |
| Common charges | Service charges divided equally by number of units. Other heads differ, for example water by number and size of inlets | In proportion to private area (section 9), with bye-law provisions based on super built-up area (section 25) |
| Interest on arrears | Set by the general body, at most 12% a year simple | Set by bye-laws within a prescribed limit. Penalty may not exceed the monthly maintenance charge |
| Arrears on sale | Bill text makes a transfer effective only once dues are paid | Buyer jointly liable. The certificate of unpaid dues binds the association (section 20) |
| Association per project | Not checked | One per project, covering its phases (section 21) |
| Funds | Sinking fund at least 0.25% and repair fund at least 0.75% a year of construction cost | Corpus and deposits handed over by the promoter |
| Non-occupancy charge | 10% of service charges | Not stated in the summary reviewed |
| General body quorum | Two-thirds of members or 20, whichever is less | Left to bye-laws in the summary reviewed |
| Clear days before a general meeting | 14 for the annual one, 5 for a special one, 14 for one about redevelopment. Sources disagree about the 5 | Not checked |

A profile holds defaults, limits on rates and amounts, required funds, arrears liability, transfer conditions, member classes, register formats, quorum rules and days of notice for meetings. It is effective-dated, reviewed by a professional, and maintained by the platform. A society adopts a profile version and adds its own policies. A policy outside a limit is blocked or flagged according to the profile (PO-02).

## 9. How the critical rules are met

| # | Rule | Where it is met |
|---|---|---|
| 1 | A user can belong to many societies | UserAccount to SocietyMembership, one to many |
| 2 | Different roles in different societies | RoleAssignment hangs from membership, not user |
| 3 | A user can own many properties | OwnershipShare per party and tenure |
| 4 | Co-owners | Several shares in one tenure |
| 5 | Ownership separate from occupancy | Two independent timelines |
| 6 | Historical tenants | Occupancies are closed, never overwritten |
| 7 | Tenant's family members | Occupants of an occupancy, with a relationship and the permissions the primary occupant gives them |
| 8 | Owner remains owner when renting | A lease affects occupancy only |
| 9 | Tenants get explicit permissions only | Baseline occupant grants plus UnitDelegation. Nothing is inherited from the owner |
| 10 | Financial records belong to a society and period | Mandatory references on every journal entry |
| 11 | Professional information is opt-in | ProfessionalProfile exists only with an active ConsentRecord |
| 12 | Contact details private by default | ContactPoint visibility defaults to private |
| 13 | Strict financial access | Separate finance permissions and segregation of duties |
| 14 | Tenant isolation | Row-Level Security and composite keys |
| 15 | Auditable sensitive actions | Audit record in the same transaction |
