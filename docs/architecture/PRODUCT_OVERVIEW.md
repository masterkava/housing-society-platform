# Product Overview

Status: proposed, awaiting product-owner approval. Facts about law, pricing and versions were checked on 29 December 2026.

## 1. Vision

A multi-tenant SaaS platform that runs the full life of an Indian residential society: who owns and lives in each flat, what they are billed, how the money is accounted for, who enters the gate, what is broken, and what the committee decided. One platform serves many societies, and each society sees only its own data.

The product's centre of gravity is **trustworthy money and trustworthy records**. Visitor apps and notice boards are easy to copy. A ledger that an auditor accepts, tied to an accurate property register, is not. Where priorities compete, financial correctness and data isolation win.

## 2. Business objectives

| Objective | How we will know |
|---|---|
| Replace the pilot society's books | Two consecutive billing cycles run in parallel with the old books and reconcile to the rupee |
| Reduce arrears | Collection percentage within the due date rises against the society's own baseline |
| Reduce treasurer and accountant effort | Month-end close completes without external spreadsheets |
| Serve many societies without per-customer code | The second society is onboarded through configuration alone |
| Become a sustainable SaaS business | Subscription, entitlement and usage records exist before the second paying society |

Numeric targets need the pilot's baseline and are not invented here.

## 3. Target customers

India only at launch. Supported organisation types differ in law, not just in name, so the type and state are first-class configuration (see `JurisdictionProfile` in [DOMAIN_MODEL.md](DOMAIN_MODEL.md)).

| Organisation type | What differs |
|---|---|
| Cooperative housing society | State cooperative law, share certificates, nominations, statutory funds, returns to a Registrar |
| Apartment association | State apartment ownership law, undivided share in common areas, area-based apportionment is common |
| Gated residential community | Often villas or plots, so "flat" and "floor" may not exist |
| Residential township | Several buildings or phases, possibly several associations with shared facilities |
| Multi-building development | Costs may be ring-fenced per building (for example lifts) |

### Users

Buyers are committees. Daily users are the accountant or manager, residents and guards. Their needs differ enough that the mobile and web experiences are role-specific.

## 4. Product scope: the 18 modules

| # | Module | Domain | Backend package(s) | First release |
|---|---|---|---|---|
| 1 | Society Setup | A | `society` | Foundation |
| 2 | Property Management | A | `property` | Foundation |
| 3 | Resident Management | A | `people`, `residency` | Foundation |
| 4 | Committee Management | A | `committee` | Foundation (offices and roles), Release 4 (full governance) |
| 5 | Maintenance Billing | B | `billing` | Release 1 |
| 6 | Accounting and Ledger | B | `accounting` | Release 1 |
| 7 | Income and Expenses | B | `expenses` | Release 1 |
| 8 | Payments and Reconciliation | B | `payments` | Release 1 |
| 9 | Visitor Management | C | `visitors` | Release 2 |
| 10 | Staff Management | C | `staff` | Release 2 |
| 11 | Complaint Management | C | `complaints` | Release 1 |
| 12 | Assets and Utilities | C | `assets` | Release 4 |
| 13 | Professional Directory | D | `directory` | Release 3 |
| 14 | Community and Marketplace | D | `community` | Release 3 |
| 15 | Notifications and Announcements | E | `notifications`, `announcements` | Foundation (delivery), Release 1 (notices), Release 3 (events, polls) |
| 16 | Amenities and Booking | E | `amenities` | Release 4 |
| 17 | Governance and Documents | F | `documents`, `governance` | Release 1 (documents), Release 4 (meetings, voting) |
| 18 | SaaS Administration | F | `platform` | Foundation (onboarding, activation), before society two (subscriptions) |

Supporting packages with no module of their own: `identity`, `access`, `audit`.

### Capabilities by module

| # | Module | Capabilities |
|---|---|---|
| 1 | Society Setup | Registration, configuration, buildings, towers, wings, floors, flats, society-specific policies |
| 2 | Property Management | Ownership, co-owners, ownership history, member register and share certificates, occupancy records, parking allocation, property documents, nominations |
| 3 | Resident Management | Owners, tenants, family members, applications, verification, approval, move-in and move-out, profiles |
| 4 | Committee Management | Terms, Chairman, Secretary, Treasurer, members, responsibilities, permissions tied to office |
| 5 | Maintenance Billing | Periodic invoices, equal, area-based, fixed-plus-variable and custom charges, penalties, dues, reminders |
| 6 | Accounting and Ledger | Chart of accounts, journals, general ledger, trial balance, balance sheet, income and expenditure, year management |
| 7 | Income and Expenses | Expenses, vendor invoices, approvals, budgets, sinking, repair and other designated funds |
| 8 | Payments and Reconciliation | UPI and gateway payments, offline payments, receipts, partial payments, advances, refunds, bank reconciliation |
| 9 | Visitor Management | Invitations, QR entry, approvals, entry and exit, deliveries, recurring helpers, incidents, history |
| 10 | Staff Management | Guards, housekeeping, profiles, attendance, shifts, leave |
| 11 | Complaint Management | Registration, category, priority, assignment, escalation, resolution, feedback |
| 12 | Assets and Utilities | Lifts, generators, tanks, pumps, electricity, maintenance schedules, meter and utility records |
| 13 | Professional Directory | Opt-in profile, company, designation, industry, skills, services, search, contact preferences |
| 14 | Community and Marketplace | Groups, messaging, buy and sell, referrals, local businesses, service providers |
| 15 | Notifications and Announcements | Notices, water and power alerts, emergencies, events, polls, targeting |
| 16 | Amenities and Booking | Clubhouse, gym, pool, guest rooms, party hall, schedules, booking payments |
| 17 | Governance and Documents | AGM, meetings, resolutions, voting, bye-laws, audit reports, document repository |
| 18 | SaaS Administration | Onboarding, activation, plans, entitlements, usage, subscription billing, platform administration |

## 5. Product boundaries

The platform **does**:

- keep the society's statutory-quality books and produce its financial statements;
- raise payment requests and record payments that settle directly into the society's own bank account;
- keep the property, member and occupancy registers;
- record gate activity and staff attendance.

The platform **does not**:

- hold, pool or route residents' money (see ADR-012);
- file GST or TDS returns, or give tax or legal advice. It produces the data a professional needs;
- run payroll with statutory deductions. Staff attendance and salary expenses are recorded, payroll is not computed;
- decide legal ownership. The register reflects documents the society accepted;
- act as a life-safety system. Emergency notifications are best effort and never replace alarms, sirens or phone calls;
- store Aadhaar numbers (see [RBAC_SECURITY.md](RBAC_SECURITY.md)).

Out of scope until separately approved: brokerage or property sale listings, lending, access-control hardware, tenant screening scores.

## 6. Conflicts and gaps found in the brief

These were resolved with a working assumption so that design could continue. Items marked PO need confirmation and are detailed in [RISKS_AND_ASSUMPTIONS.md](RISKS_AND_ASSUMPTIONS.md).

| # | Finding | Resolution used in these documents |
|---|---|---|
| 1 | "Tenant" means both a SaaS customer and a renter | Code and documents say **society** for the SaaS customer. **Tenant** always means a renter |
| 2 | Parking is in Release 2, but parking charges are part of Release 1 billing | Parking slots and allotments ship in Foundation. Vehicle and gate use of parking stays in Release 2 |
| 3 | Vendors are in Release 4, but vendor invoices are in Release 1 | The vendor master ships with expenses in Release 1. Vendor self-service stays in Release 4 |
| 4 | Governance is in Release 4, but approvals need committee offices | Committee terms and offices ship in Foundation |
| 5 | SaaS administration has no release | Onboarding and activation in Foundation. Subscription billing before society two |
| 6 | Notifications are in Release 1, but OTP needs delivery on day one | The delivery engine ships in Foundation |
| 7 | "Delete" permission conflicts with immutable finance and audit | No delete permission exists for posted financial records or audit records |
| 8 | Occupancy is listed under both property and residents | `property` owns occupancy records. `residency` owns the workflows that change them |
| 9 | "Family Member" is described for tenants only | Applies to owner and tenant households |
| 10 | The brief says "monthly invoices" | Billing frequency is configurable. Quarterly billing is also common |
| 11 | Equal-per-flat and area-based charges are offered as free choices | State law can constrain the choice. Maharashtra's June 2026 rules divide service charges equally, while Karnataka's 2026 Act apportions common expenses by area. Policies are validated against a jurisdiction profile (PO-02) |
| 12 | It is not stated who owes dues after a sale | Dues stay on the account they were billed to. State law decides who else is liable. A transfer of arrears is an explicit, audited step that keeps their age (PO-03) |
| 13 | It is not stated what platform staff can see | No standing access. Time-boxed, logged support access (PO-10) |
| 14 | Data migration from existing books is absent | An opening-balance import is part of Release 1 (PO-05) |
| 15 | Languages are not mentioned | Interfaces are built for translation from the start, with English first (PO-16) |
| 16 | Residents who have no smartphone are not mentioned | Every person can exist without a login. Invoices can be emailed or printed |
| 17 | Only owners are described as payers | Tenants and outside customers can be billed through their own accounts |
| 18 | Legal membership is not described | A member register is kept apart from ownership |
| 19 | Company, overseas and minor owners are not mentioned | A dated representation lets someone act for them |

## 7. Document map

| Document | Question it answers |
|---|---|
| [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md) | What are the parts, and how do they fit? |
| [DOMAIN_MODEL.md](DOMAIN_MODEL.md) | What are the concepts, and who owns them? |
| [MULTI_TENANCY.md](MULTI_TENANCY.md) | How is one society kept apart from another? |
| [DATABASE_DESIGN.md](DATABASE_DESIGN.md) | What is stored, and under what constraints? |
| [FINANCIAL_ARCHITECTURE.md](FINANCIAL_ARCHITECTURE.md) | How does money stay correct? |
| [RBAC_SECURITY.md](RBAC_SECURITY.md) | Who may do what? |
| [APPLICATION_ARCHITECTURE.md](APPLICATION_ARCHITECTURE.md) | What do users see, and how is client code shared? |
| [API_AND_INTEGRATIONS.md](API_AND_INTEGRATIONS.md) | How do clients and providers connect? |
| [INFRASTRUCTURE_AND_DEVOPS.md](INFRASTRUCTURE_AND_DEVOPS.md) | How is it run? |
| [TESTING_STRATEGY.md](TESTING_STRATEGY.md) | How do we prove it works? |
| [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) | In what order is it built? |
| [ARCHITECTURE_DECISIONS.md](ARCHITECTURE_DECISIONS.md) | Why these choices? |
| [RISKS_AND_ASSUMPTIONS.md](RISKS_AND_ASSUMPTIONS.md) | What could go wrong, and what is undecided? |
| [CLAUDE_CODE_GUIDELINES.md](CLAUDE_CODE_GUIDELINES.md) | What rules must future implementation follow? |

If two documents disagree, the one that owns the topic wins and the other is a defect to fix.
