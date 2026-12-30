# Risks and Assumptions

## 1. Decisions needed from the product owner

Each has a default, so work can be planned. "Blocks" says what cannot start without the answer.

| # | Question | Default used | Blocks |
|---|---|---|---|
| PO-01 | In which state is the pilot society, and what type is it? | Maharashtra cooperative housing society | F2 profile, 1A chart |
| PO-02 | When a society's policy breaks a state rule, do we block or warn? | Block the interest cap. Warn on others and record who accepted | 1B |
| PO-03 | Who owes dues after a sale? | The account billed keeps the debt. The jurisdiction profile adds liable parties and transfer conditions. Moving arrears needs an approved step | 1B |
| PO-04 | Razorpay or Cashfree? Who bears the gateway fee? | Choose after comparing assisted onboarding. The society bears the fee as an expense | 1C |
| PO-05 | Import opening balances only, or old transactions too? | Opening balances and open dues | 1A |
| PO-06 | Which GST method applies above ₹7,500? | The society's CA chooses. The setup screen explains the dispute | 1B |
| PO-07 | In what order do payments settle dues? | Oldest first, principal before interest | 1B |
| PO-08 | Below what amount can one person both prepare and approve? | None: always two people | 1A |
| PO-09 | Is the five-step split of Release 1 accepted, and what is the smallest pilot? | Yes. The pilot goes live when 1A to 1E are all accepted. A shadow pilot starts after 1B | Planning |
| PO-10 | Must a society approve support access to its data? | Yes, with a logged emergency path | F1 |
| PO-11 | May tenants see maintenance dues? | Only when the owner allows it | F1 |
| PO-12 | Is AWS Mumbai accepted, and what is the monthly budget? | AWS Mumbai | F0 staging |
| PO-13 | What will the subscription be based on? | Per unit per month, by plan | SaaS readiness |
| PO-14 | How long can staff see visitor details? | 90 days, then restricted until deletion (PO-23) | Release 2 |
| PO-15 | Is it accepted that no Aadhaar numbers or copies are stored? | Yes | F2 |
| PO-16 | Which languages come after English? | Hindi and Marathi | Decided: both are in the app since 4 of the MVP. The translations wait for a native speaker |
| PO-17 | Who supplies gate phones? Shared or personal? | Society supplies one shared Android phone per gate | Release 2 |
| PO-18 | Should the GitHub repository be private? | Yes. **It was public on 29 December 2026**, which makes this blueprint and any code visible to anyone | Before F0 |
| PO-19 | Product name, domain and legal entity? | None | DLT, app stores, gateway |
| PO-20 | Team size, skills and target date? | 3 to 4 engineers | Any schedule |
| PO-21 | Should one account continue when a co-owner is added or removed? | Yes, if at least one owner remains | 1A |
| PO-22 | Who is billed when a flat is sold during a billing period? | The owner on the first day of the period. Apportioning by day is an option | 1B |
| PO-23 | What does the law require for keeping personal data one year, and for children's data? | Nothing personal is deleted before one year, and automatic deletion is off until two people of the society switch it on. No named records of children in the pilot | Real pilot data |

## 2. Risks

L likelihood, I impact: H high, M medium, S small.

### Technical

| Risk | L | I | Mitigation |
|---|---|---|---|
| Scope is very large for a small team | H | H | Split releases, shadow pilot after 1B, pilot gate, package only when its release arrives |
| Module boundaries erode | M | H | Import checks, one public interface, review rules |
| RLS bypassed through a wrong role or view | M | H | Restricted roles, catalogue test, tests run as `app` |
| Mobile platform upgrades take time | H | M | Upgrade on a schedule, few native modules |
| Bill day peaks | M | M | Queues, limits per society, load tests |
| A migration silently changes nothing, or misses bad rows, under forced RLS | M | H | Backfills per society with expected counts, orphan checks |
| Someone adds an RLS bypass for convenience | M | H | Narrow roles, payload-free relay, catalogue test (ADR-028) |
| Offline gate conflicts | M | M | Device ids, append-only entries, supervisor review |

### Business

| Risk | L | I | Mitigation |
|---|---|---|---|
| Established competitors offer gate and billing apps | H | H | Lead with accounting quality, openness and migration help |
| Committees change every few years | H | M | Records belong to the society, simple handover, roles tied to offices |
| Residents do not adopt | M | H | Payment links without an app, early complaints and notices |
| The pilot's needs shape the product too much | M | H | Everything specific is configuration. Second society differs in type or state |
| Dirty source data | H | M | Import checks, society confirms its register |
| SMS and WhatsApp costs exceed revenue | M | M | Push first, cost per society, limits by plan |

### Security and privacy

| Risk | L | I | Mitigation |
|---|---|---|---|
| Data of one society shown to another | S | H | Layers in [MULTI_TENANCY.md](MULTI_TENANCY.md) |
| Privileged account taken over | M | H | Second factor, step-up, alerts |
| Insider fraud | M | H | Two people, audit, bank change checks |
| Gate records misused to track residents | M | H | Short retention, narrow permissions, logged access |
| OTP cost fraud | H | M | Limits, spending alarm |
| User content causes harm or legal duties | M | H | Moderation before Release 3, legal advice |

### Financial

| Risk | L | I | Mitigation |
|---|---|---|---|
| Statements do not match the auditor's | M | H | CA review, golden scenario, parallel run |
| Duplicate or missing receipts | M | H | Four barriers and daily comparison |
| Wrong interest or tax billed to many flats | M | H | Preview, approval, credit notes in bulk through a reviewed run |
| Fund detail is more than the accountant wants | M | M | System-generated lines, accountant review of examples before 1A |
| Card or UPI dispute missed | M | M | Provider feed, deadline alert, posting rules |
| Law changes the calculation mid-year | H | M | Dated policies and profiles |
| Collections are seen as handled by the platform | S | H | Direct settlement and clear wording |

## 3. Assumptions

1. Societies keep accrual books on an April to March year.
2. All amounts are in rupees. Foreign currency receipts are out of scope.
3. A society has one legal entity and one set of books. Phases under one association are structure nodes of one society. Townships with several associations are several societies, and shared facilities are billed between them through customer accounts.
4. Most units have one primary payer, even with co-owners.
5. Internet at gates is unreliable.
6. The team is small, so managed services are worth their price.
7. The pilot society will share past bills and audited statements.
8. The average society has a few hundred units.

## 4. Regulatory register

Checked on 29 December 2026. **Most entries rest on professional commentary and not on the official text, so none is legal advice.** Each must be validated before the feature that depends on it is built.

| Topic | What we found | Source | Validate with |
|---|---|---|---|
| Data protection | Main duties start 13 May 2027. No notified change found. The notice in the app names this day, so change it there too | [DPDP Rules timeline](https://www.auditdpdp.com/blog/dpdp-rules-2025-timeline/), [second timeline](https://www.dpdpactindia.com/timeline.html) | Privacy lawyer |
| One-year retention and children | Rule 8(3) asks to keep personal data, traffic data and logs at least one year for the purposes of the Seventh Schedule. Commentators disagree whether that covers all data of every fiduciary. Verifiable parental consent for anyone under 18 | [Commentary](https://www.khaitanco.com/sites/default/files/2025-11/ERGO%20-%20Digital%20Personal%20%20Data%20Protection%20Rules%20-%2015%20November%202025.pdf), [retention](https://www.mondaq.com/data-retention-and-deletion-under-the-dpdp-act-how-long-can-businesses-retain-personal-data-in-india/1844062), [DSCI questions and answers](https://www.dsci.in/files/content/documents/2025/faq-on-data-retention-and-data-erasure-v2.pdf) | Privacy lawyer, before real pilot data |
| Maharashtra societies | Amendment Rules, 2026: equal service charges, 12% interest cap, minimum funds, video attendance, quorum. Notified on 18 June 2026 and reported as published on 22 June. A September 2026 order is reported to limit remote attendance and to require 51% of members to be physically present | [Rules text](https://taxguru.in/corporate-law/maharashtra-co-operative-societies-amendment-rules-2026.html), [summary](https://ksandk.com/real-estate/maharashtra-co-operative-societies-amendment-rules-2026/) | Society lawyer |
| Maharashtra notice of general meetings | Model bye-law 99: 14 clear days for the annual meeting and 5 for a special one. The rules of 2026 say 5 for a special meeting and 14 for one about redevelopment. **Two commentators say 14 for every general meeting.** We warn by the first reading, and neither the day of sending nor the day of the meeting counts | [Rules text](https://taxguru.in/corporate-law/maharashtra-co-operative-societies-amendment-rules-2026.html), [commentary](https://puranikassociates.com/blog/how-to-conduct-agm-maharashtra), [second commentary](https://vdsassociates.com/blogposts/housing-society-agm-sgm-quorum-notice-rules-maharashtra) | Society lawyer: the 5 days, the counting, the pilot's own bye-laws, whether a notice in the app counts as served, and a shorter notice in an emergency |
| Maharashtra membership | Joint, associate and provisional members, voting by the first-named holder, transfer only after dues are paid. **Read from a 2019 bill, not the current Act** | [Bill text](https://prsindia.org/files/bills_acts/bills_states/maharashtra/2019/Bill%2017%20of%202019%20MH.pdf) | Society lawyer, before F2 |
| Maharashtra bye-laws | Revised model bye-laws were in draft. Existing registered bye-laws bind until then | [Commentary](https://puranikassociates.com/blog/model-bye-laws-2026-draft-maharashtra-chs) | Society lawyer |
| Karnataka apartments | New Act in force from 5 December 2026. Private-area apportionment, buyer jointly liable for dues, one association per project, penalty cap | [Act](https://prsindia.org/files/bills_acts/acts_states/karnataka/2026/Act45of2026KA.pdf), [commentary](https://www.barandbench.com/law-firms/view-point/new-regime-under-the-karnataka-apartment-ownership-and-management-act-2026) | Lawyer, if entering Karnataka |
| GST on maintenance | ₹7,500 per flat per month and ₹20 lakh turnover. Whole amount or excess is disputed | [CBIC circular](https://cbic-gst.gov.in/pdf/circular-cgst-109n.pdf), [Guide](https://www.taxaj.com/learn/gst-on-rwa-maintenance-charges-7500-limit/) | CA |
| GST documents | Numbers up to 16 characters. Tax credit notes declared by 30 November after the year, or the annual return if earlier. Reverse charge on some security services | [Rule 46](https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/rules/cgst_rules/active/chapter6/rule46_v1.00.html), [Section 34](https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/acts/2017_CGST_act/active/chapter7/section34_v1.00.html), [commentary](https://taxguru.in/goods-and-service-tax/rcm-impact-supply-security-service-personal-rwa-chs.html) | CA |
| Income tax and TDS | Income-tax Act, 2025 applies from 1 April 2026. Section 393 covers non-salary TDS, with new form numbers. Contractor TDS is due at credit or payment, whichever is earlier | [Overview](https://cleartax.in/s/tds-and-tcs-changes-from-april-2026), [timing](https://blog.tdsman.com/2026/12/tds-on-payments-to-contractors-section-3931-section-194c/) | CA |
| TDS of societies | Contract work: 1% for a person or family, 2% for others, above ₹30,000 at once or ₹1,00,000 in a year. Professional fees 10%, rent and others have their own limits. The built-in table is dated and lives in `expenses/domain/withholding.py`. **We assume 20% without a PAN, and deposit by the 7th of the next month, or 30 April for March** | [Rates for societies](https://calcguru.in/tds-for-housing-societies), [table for the tax year 2026-27](https://taxguru.in/income-tax/income-tax-act-2025-tds-rates-thresholds-compliance-ty-2026-27.html) | CA, before the first deposit |
| Payment aggregation | Non-banks need RBI authorisation to collect and settle for merchants | [RBI Master Direction](https://rbi.org.in/Scripts/BS_ViewMasDirections.aspx?Id=12896) | Payments lawyer |
| UPI fee | 0.4% above ₹2,000, capped at ₹300, for specified merchants from 15 October 2026 | [Bank explainer](https://www.kotak.bank.in/en/stories-in-focus/accounts-deposits/current-account/upi-rules-for-consumers-and-merchants.html), [news](https://www.businesstoday.in/latest/economy/story/upi-daily-limit-vs-rs2000-mdr-threshold-what-is-the-difference-557105-2026-09-23) | Gateway |
| Commercial SMS | Registered senders and templates, tagged variables | [TRAI direction](https://trai.gov.in/sites/default/files/2025-11/Directions_18112025_0.PDF) | SMS provider |
| WhatsApp charges | Charges widened from 1 October 2026 | [News](https://www.business-standard.com/world-news/whatsapp-business-pricing-changes-from-today-what-indian-firms-should-know-126100100165_1.html) | Provider |
| Aadhaar | Offline verification is for registered entities, with explicit consent | [UIDAI](https://www.uidai.gov.in/ovse-faq) | Privacy lawyer |
| Cyber incidents | Report within 6 hours, keep logs for 180 days | [Guide](https://amlegals.com/cert-in-compliance-guide-2025/) | Security adviser |

Further matters for professional advice:

- the layout of the register of members (Form I) and the list of members (Form J) in Maharashtra. The rules were [amended in June 2026](https://taxguru.in/corporate-law/maharashtra-co-operative-societies-amendment-rules-2026.html), and we could not read the text of the forms. What we print follows the usual columns;
- whether other states ask for other registers of members;
- validity of electronic voting, notices and minutes in each state;
- how fund contributions and fund spending are presented;
- record retention periods;
- whether defaulters' services or amenities may be restricted. Karnataka's Act is reported to forbid withholding essential services for unpaid dues;
- tenant police-verification duties, which vary by city;
- the platform's duties for user content and the marketplace under intermediary rules;
- employment and guard-agency law for attendance records;
- contracts: data processing terms, service levels, liability, exit.

## 5. Versions checked

Read from PyPI and npm on 29 December 2026. PostgreSQL information comes from the [version 19 announcement](https://postgresql.org/about/news/postgresql-19-released-3449) and the [RDS release calendar](https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-release-calendar.html). Check again when F0 starts.
