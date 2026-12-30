import type { SocietyApi } from "@hsp/api-client";
import { ApiError } from "@hsp/domain";
import { Button, Failure, Loading, UiWording } from "@hsp/ui-web";
import { type QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createRootRoute,
  createRoute,
  createRouter,
  Link,
  Outlet,
  type RouterHistory,
  RouterProvider,
  useNavigate,
  useParams,
} from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { AccessPage } from "../features/access";
import { AccountPage, AccountsPage } from "../features/books/accounts";
import { BankAccountPage, BankPage, bankSearch } from "../features/bank/bank";
import { ComparePage, ComparisonPage } from "../features/bank/compare";
import { ImportStatementPage } from "../features/bank/import";
import { BankStartPage } from "../features/bank/start";
import { InvoicePage, NotePage } from "../features/billing/bill";
import { ChargesPage } from "../features/billing/charges";
import { CorrectionsPage } from "../features/billing/corrections";
import { DuesPage, FlatDuesPage } from "../features/billing/dues";
import { GstPage } from "../features/billing/gst";
import { PaymentPage, ReceiptPage, receiptSearch, ReceiptsPage } from "../features/billing/receipts";
import { RecordPage } from "../features/billing/record";
import { BillsPage, RunPage } from "../features/billing/runs";
import { BooksPage } from "../features/books/books";
import { ExportPage } from "../features/books/export";
import { FundsPage } from "../features/books/funds";
import { OpeningPage } from "../features/books/opening";
import { ReportsPage, reportSearch } from "../features/books/reports";
import { EditVoucherPage, EntryPage, VoucherPage, VouchersPage } from "../features/books/vouchers";
import { EditBillPage } from "../features/expenses/bill-form";
import { VendorBillPage, vendorBillSearch, VendorBillsPage } from "../features/expenses/bills";
import { BudgetPage } from "../features/expenses/budget";
import { NewPaymentPage, VendorPaymentPage, vendorPaymentSearch, VendorPaymentsPage } from "../features/expenses/payments";
import { SpendingReportsPage, spendingSearch } from "../features/expenses/reports";
import { SpendingRulesPage } from "../features/expenses/rules";
import { VendorPage, VendorsPage } from "../features/expenses/vendors";
import { BuildingsPage } from "../features/buildings";
import { CommitteePage } from "../features/committee";
import { ComplaintPage, ComplaintsPage, complaintSearch } from "../features/complaints/complaints";
import { RulesPage } from "../features/complaints/rules";
import { ContractPage, contractSearch, ContractsPage } from "../features/contracts";
import { DocumentPage, DocumentsPage } from "../features/documents";
import { FlatPage } from "../features/flat";
import { GatePage, VisitorsPage, visitorSearch } from "../features/gate";
import { HelpersPage, helperSearch } from "../features/helpers";
import { formSearch, MemberRegistersPage } from "../features/member-registers";
import { ImportPage } from "../features/society-list/import";
import { EditNoticePage, noticeSearch, NoticePage, NoticesPage } from "../features/notices/notices";
import { OverviewPage } from "../features/overview";
import { ParkingPage } from "../features/parking";
import { PeoplePage, PersonPage } from "../features/people";
import { PrivacyPage } from "../features/privacy";
import { RegistersPage } from "../features/registers";
import { SettingsPage } from "../features/settings";
import { SocietiesPage } from "../features/societies";
import { TenantPage, TenantsPage } from "../features/tenants";
import { m, words } from "../i18n";
import { AppContext, SocietyScope, type SocietySession, useCapabilities, useMay, useMayAnywhere, useMySocieties, useSession, useSessionState, useSocietyId } from "./api";
import { SecondFactor } from "./second-factor";
import { SignInPage } from "./sign-in";

function Frame() {
  const session = useSession();
  return (
    <>
      <a href="#content" className="skip">
        {m.nav.skip}
      </a>
      <header>
        <Link to="/" className="brand">
          <img src="/icon.svg" alt="" width="28" height="28" />
          {m.product}
        </Link>
        <SocietySwitcher />
        <div className="who">
          <Button onClick={() => void session.signOut()}>{m.signIn.out}</Button>
        </div>
      </header>
      <Outlet />
      <SecondFactor />
    </>
  );
}

function SocietySwitcher() {
  const societies = useMySocieties().data?.items ?? [];
  const navigate = useNavigate();
  const current = useParams({ strict: false }).societyId;
  if (!current || !societies.some((society) => society.society_id === current)) return null;
  return (
    <select
      className="switcher"
      aria-label={m.nav.switch}
      value={current}
      onChange={(event) => {
        const societyId = event.target.value;
        void (societyId ? navigate({ to: "/s/$societyId", params: { societyId } }) : navigate({ to: "/" }));
      }}
    >
      {societies.map((society) => (
        <option key={society.society_id} value={society.society_id}>
          {society.name}
        </option>
      ))}
      <option value="">{m.nav.all}</option>
    </select>
  );
}

function SocietyFrame() {
  const societyId = useSocietyId();
  const capabilities = useCapabilities();
  const seesNotices = useMay("announcements.notice.read");
  const seesStructure = useMay("society.structure.read");
  const seesPeople = useMay("people.party.read");
  const seesRegister = useMay("property.register.read");
  const seesMembers = useMay("property.member.read");
  const seesTenants = useMay("residency.application.read");
  const seesCommittee = useMay("committee.holding.read");
  const seesComplaints = useMayAnywhere("complaints.complaint.read");
  const seesContracts = useMay("assets.contract.read");
  const seesDocuments = useMay("documents.document.read");
  const seesAccess = useMay("access.membership.read");
  const decidesDeletion = useMay("privacy.deletion.read");
  const seesConsents = useMay("privacy.consent.read");
  const seesProfile = useMay("society.profile.read");
  const seesPeriods = useMay("accounting.period.read");
  const seesJournal = useMay("accounting.journal.read");
  const mayExport = useMay("accounting.journal.export");
  const seesBank = useMay("payments.statement.read");
  const seesDues = useMay("billing.account.read");
  const seesReceipts = useMay("payments.receipt.read");
  const seesVendorBills = useMay("expenses.invoice.read");
  const seesVendorPayments = useMay("expenses.payment.read");
  const seesVisitors = useMay("visitors.entry.read");
  const seesHelpers = useMay("visitors.helper.manage");
  const seesIncidents = useMay("visitors.incident.read");
  const params = { societyId };
  const refused = capabilities.error instanceof ApiError && capabilities.error.code === "resource.not_found";
  return (
    <div className="workspace">
      <nav aria-label={m.nav.label}>
        <Link to="/s/$societyId" params={params} activeOptions={{ exact: true }}>
          {m.nav.overview}
        </Link>
        {seesNotices && (
          <Link to="/s/$societyId/notices" params={params}>
            {m.notices.title}
          </Link>
        )}
        {seesStructure && (
          <Link to="/s/$societyId/buildings" params={params}>
            {m.nav.buildings}
          </Link>
        )}
        {seesPeople && (
          <Link to="/s/$societyId/people" params={params}>
            {m.nav.people}
          </Link>
        )}
        {seesRegister && (
          <Link to="/s/$societyId/registers" params={params}>
            {m.nav.registers}
          </Link>
        )}
        {seesMembers && (
          <Link to="/s/$societyId/member-registers" params={params}>
            {m.forms.title}
          </Link>
        )}
        {seesRegister && (
          <Link to="/s/$societyId/parking" params={params}>
            {m.nav.parking}
          </Link>
        )}
        {seesTenants && (
          <Link to="/s/$societyId/tenants" params={params}>
            {m.nav.tenants}
          </Link>
        )}
        {seesComplaints && (
          <Link to="/s/$societyId/complaints" params={params}>
            {m.nav.complaints}
          </Link>
        )}
        {seesContracts && (
          <Link to="/s/$societyId/contracts" params={params}>
            {m.nav.contracts}
          </Link>
        )}
        {seesCommittee && (
          <Link to="/s/$societyId/committee" params={params}>
            {m.nav.committee}
          </Link>
        )}
        {seesDocuments && (
          <Link to="/s/$societyId/documents" params={params}>
            {m.nav.documents}
          </Link>
        )}
        {seesAccess && (
          <Link to="/s/$societyId/access" params={params}>
            {m.nav.access}
          </Link>
        )}
        {(decidesDeletion || seesConsents) && (
          <Link to="/s/$societyId/privacy" params={params}>
            {m.privacy.title}
          </Link>
        )}
        {seesProfile && (
          <Link to="/s/$societyId/settings" params={params}>
            {m.nav.settings}
          </Link>
        )}
        {(seesVisitors || seesHelpers || seesIncidents) && <span className="nav-part">{m.gateNav.label}</span>}
        {seesVisitors && (
          <Link to="/s/$societyId/visitors" params={params}>
            {m.gateNav.visitors}
          </Link>
        )}
        {seesHelpers && (
          <Link to="/s/$societyId/helpers" params={params}>
            {m.gateNav.helpers}
          </Link>
        )}
        {seesIncidents && (
          <Link to="/s/$societyId/gate" params={params}>
            {m.gateNav.gate}
          </Link>
        )}
        {(seesDues || seesReceipts) && <span className="nav-part">{m.billingNav.label}</span>}
        {seesDues && (
          <>
            <Link to="/s/$societyId/bills" params={params}>
              {m.billingNav.bills}
            </Link>
            <Link to="/s/$societyId/dues" params={params}>
              {m.billingNav.dues}
            </Link>
          </>
        )}
        {seesReceipts && (
          <Link to="/s/$societyId/receipts" params={params}>
            {m.billingNav.receipts}
          </Link>
        )}
        {seesDues && (
          <>
            <Link to="/s/$societyId/corrections" params={params}>
              {m.billingNav.corrections}
            </Link>
            <Link to="/s/$societyId/charges" params={params}>
              {m.billingNav.charges}
            </Link>
            <Link to="/s/$societyId/gst" params={params}>
              {m.billingNav.gst}
            </Link>
          </>
        )}
        {seesVendorBills && (
          <>
            <span className="nav-part">{m.expensesNav.label}</span>
            <Link to="/s/$societyId/vendor-bills" params={params}>
              {m.expensesNav.bills}
            </Link>
            {seesVendorPayments && (
              <Link to="/s/$societyId/vendor-payments" params={params}>
                {m.expensesNav.payments}
              </Link>
            )}
            <Link to="/s/$societyId/vendors" params={params}>
              {m.expensesNav.vendors}
            </Link>
            {seesVendorPayments && (
              <>
                <Link to="/s/$societyId/budget" params={params}>
                  {m.expensesNav.budget}
                </Link>
                <Link to="/s/$societyId/spending-reports" params={params}>
                  {m.expensesNav.reports}
                </Link>
              </>
            )}
            <Link to="/s/$societyId/spending-rules" params={params}>
              {m.expensesNav.rules}
            </Link>
          </>
        )}
        {seesPeriods && <span className="nav-part">{m.booksNav.label}</span>}
        {seesPeriods && (
          <Link to="/s/$societyId/books" params={params}>
            {m.booksNav.books}
          </Link>
        )}
        {seesBank && (
          <Link to="/s/$societyId/bank" params={params}>
            {m.bank.nav}
          </Link>
        )}
        {seesJournal && (
          <>
            <Link to="/s/$societyId/vouchers" params={params}>
              {m.booksNav.vouchers}
            </Link>
            <Link to="/s/$societyId/accounts" params={params}>
              {m.booksNav.accounts}
            </Link>
            <Link to="/s/$societyId/funds" params={params}>
              {m.booksNav.funds}
            </Link>
            <Link to="/s/$societyId/reports" params={params}>
              {m.booksNav.reports}
            </Link>
          </>
        )}
        {mayExport && (
          <Link to="/s/$societyId/export" params={params}>
            {m.booksNav.export}
          </Link>
        )}
      </nav>
      <main id="content" tabIndex={-1}>
        {capabilities.isPending && <Loading />}
        {refused && (
          <div className="empty">
            <h1>{m.societies.unknown}</h1>
            <p>{m.societies.unknownHelp}</p>
          </div>
        )}
        {capabilities.isError && !refused && (
          <Failure error={capabilities.error} retry={() => void capabilities.refetch()} />
        )}
        {capabilities.data?.society_status === "suspended" && <p className="notice warn">{m.suspended}</p>}
        {capabilities.data && <Outlet />}
      </main>
    </div>
  );
}

const root = createRootRoute({
  component: Frame,
  notFoundComponent: () => (
    <main id="content">
      <Failure error={new ApiError({ code: "resource.not_found" })} />
    </main>
  ),
});
const home = createRoute({ getParentRoute: () => root, path: "/", component: SocietiesPage });
const society = createRoute({
  getParentRoute: () => root,
  path: "/s/$societyId",
  component: function OneSociety() {
    // Nothing on screen may survive a switch to another society.
    const { societyId } = society.useParams();
    return (
      <SocietyScope key={societyId} societyId={societyId}>
        <SocietyFrame />
      </SocietyScope>
    );
  },
});
const overview = createRoute({ getParentRoute: () => society, path: "/", component: OverviewPage });
const buildings = createRoute({
  getParentRoute: () => society,
  path: "/buildings",
  component: BuildingsPage,
  validateSearch: (search: Record<string, unknown>): { node?: string } =>
    typeof search.node === "string" ? { node: search.node } : {},
});
const flat = createRoute({
  getParentRoute: () => society,
  path: "/flats/$unitId",
  component: function OneFlat() {
    const { unitId } = flat.useParams();
    return <FlatPage key={unitId} unitId={unitId} />;
  },
});
const people = createRoute({ getParentRoute: () => society, path: "/people", component: PeoplePage });
const person = createRoute({
  getParentRoute: () => society,
  path: "/people/$partyId",
  component: function OnePerson() {
    const { partyId } = person.useParams();
    return <PersonPage key={partyId} partyId={partyId} />;
  },
});
const registers = createRoute({ getParentRoute: () => society, path: "/registers", component: RegistersPage });
const memberRegisters = createRoute({
  getParentRoute: () => society,
  path: "/member-registers",
  component: function Forms() {
    return <MemberRegistersPage form={memberRegisters.useSearch().form} />;
  },
  validateSearch: formSearch,
});
const imports = createRoute({ getParentRoute: () => society, path: "/import", component: ImportPage });
const parking = createRoute({ getParentRoute: () => society, path: "/parking", component: ParkingPage });
const tenants = createRoute({ getParentRoute: () => society, path: "/tenants", component: TenantsPage });
const tenant = createRoute({
  getParentRoute: () => society,
  path: "/tenants/$applicationId",
  component: function OneTenant() {
    const { applicationId } = tenant.useParams();
    return <TenantPage key={applicationId} applicationId={applicationId} />;
  },
});
const committee = createRoute({ getParentRoute: () => society, path: "/committee", component: CommitteePage });
const notices = createRoute({
  getParentRoute: () => society,
  path: "/notices",
  component: function Notices() {
    return <NoticesPage show={notices.useSearch().show} />;
  },
  validateSearch: noticeSearch,
});
const newNotice = createRoute({ getParentRoute: () => society, path: "/notices/new", component: () => <EditNoticePage /> });
const notice = createRoute({
  getParentRoute: () => society,
  path: "/notices/$noticeId",
  component: function One() {
    const { noticeId } = notice.useParams();
    return <NoticePage key={noticeId} noticeId={noticeId} />;
  },
});
const editNotice = createRoute({
  getParentRoute: () => society,
  path: "/notices/$noticeId/edit",
  component: function Change() {
    const { noticeId } = editNotice.useParams();
    return <EditNoticePage key={noticeId} noticeId={noticeId} />;
  },
});
const complaints = createRoute({
  getParentRoute: () => society,
  path: "/complaints",
  component: ComplaintsPage,
  validateSearch: complaintSearch,
});
const complaintRules = createRoute({
  getParentRoute: () => society,
  path: "/complaints/rules",
  component: RulesPage,
});
const complaint = createRoute({
  getParentRoute: () => society,
  path: "/complaints/$complaintId",
  component: function OneComplaint() {
    const { complaintId } = complaint.useParams();
    return <ComplaintPage key={complaintId} complaintId={complaintId} />;
  },
});
const contracts = createRoute({
  getParentRoute: () => society,
  path: "/contracts",
  component: function Contracts() {
    return <ContractsPage show={contracts.useSearch().show} />;
  },
  validateSearch: contractSearch,
});
const contract = createRoute({
  getParentRoute: () => society,
  path: "/contracts/$contractId",
  component: function OneContract() {
    const { contractId } = contract.useParams();
    return <ContractPage key={contractId} contractId={contractId} />;
  },
});
const documents = createRoute({ getParentRoute: () => society, path: "/documents", component: DocumentsPage });
const paper = createRoute({
  getParentRoute: () => society,
  path: "/documents/$documentId",
  component: function OneDocument() {
    const { documentId } = paper.useParams();
    return <DocumentPage key={documentId} documentId={documentId} />;
  },
});
const access = createRoute({ getParentRoute: () => society, path: "/access", component: AccessPage });
const privacy = createRoute({ getParentRoute: () => society, path: "/privacy", component: PrivacyPage });
const settings = createRoute({ getParentRoute: () => society, path: "/settings", component: SettingsPage });
const books = createRoute({ getParentRoute: () => society, path: "/books", component: BooksPage });
const opening = createRoute({ getParentRoute: () => society, path: "/books/opening", component: OpeningPage });
const vouchers = createRoute({ getParentRoute: () => society, path: "/vouchers", component: VouchersPage });
const newVoucher = createRoute({ getParentRoute: () => society, path: "/vouchers/new", component: () => <EditVoucherPage /> });
const voucher = createRoute({
  getParentRoute: () => society,
  path: "/vouchers/$voucherId",
  component: function OneVoucher() {
    const { voucherId } = voucher.useParams();
    return <VoucherPage key={voucherId} voucherId={voucherId} />;
  },
});
const editVoucher = createRoute({
  getParentRoute: () => society,
  path: "/vouchers/$voucherId/edit",
  component: function ChangeVoucher() {
    const { voucherId } = editVoucher.useParams();
    return <EditVoucherPage key={voucherId} voucherId={voucherId} />;
  },
});
const journalEntry = createRoute({
  getParentRoute: () => society,
  path: "/entries/$entryId",
  component: function OneEntry() {
    const { entryId } = journalEntry.useParams();
    return <EntryPage key={entryId} entryId={entryId} />;
  },
});
const accounts = createRoute({ getParentRoute: () => society, path: "/accounts", component: AccountsPage });
const account = createRoute({
  getParentRoute: () => society,
  path: "/accounts/$accountId",
  component: function OneAccount() {
    const { accountId } = account.useParams();
    return <AccountPage key={accountId} accountId={accountId} />;
  },
});
const funds = createRoute({ getParentRoute: () => society, path: "/funds", component: FundsPage });
const reports = createRoute({
  getParentRoute: () => society,
  path: "/reports",
  component: function Reports() {
    return <ReportsPage search={reports.useSearch()} />;
  },
  validateSearch: reportSearch,
});
const exporting = createRoute({ getParentRoute: () => society, path: "/export", component: ExportPage });
const bank = createRoute({ getParentRoute: () => society, path: "/bank", component: BankPage });
const bankAccount = createRoute({
  getParentRoute: () => society,
  path: "/bank/$accountId",
  component: function One() {
    const { accountId } = bankAccount.useParams();
    return <BankAccountPage key={accountId} accountId={accountId} show={bankAccount.useSearch().show} />;
  },
  validateSearch: bankSearch,
});
const bankImport = createRoute({
  getParentRoute: () => society,
  path: "/bank/$accountId/import",
  component: function Import() {
    const { accountId } = bankImport.useParams();
    return <ImportStatementPage key={accountId} accountId={accountId} />;
  },
});
const bankStart = createRoute({
  getParentRoute: () => society,
  path: "/bank/$accountId/start",
  component: function Start() {
    const { accountId } = bankStart.useParams();
    return <BankStartPage key={accountId} accountId={accountId} />;
  },
});
const bankCompare = createRoute({
  getParentRoute: () => society,
  path: "/bank/$accountId/compare",
  component: function Compare() {
    const { accountId } = bankCompare.useParams();
    return <ComparePage key={accountId} accountId={accountId} />;
  },
});
const comparison = createRoute({
  getParentRoute: () => society,
  path: "/bank/comparisons/$comparisonId",
  component: function One() {
    const { comparisonId } = comparison.useParams();
    return <ComparisonPage key={comparisonId} comparisonId={comparisonId} />;
  },
});
const dues = createRoute({ getParentRoute: () => society, path: "/dues", component: DuesPage });
const flatDues = createRoute({
  getParentRoute: () => society,
  path: "/dues/$accountId",
  component: function OneFlatDues() {
    const { accountId } = flatDues.useParams();
    return <FlatDuesPage key={accountId} accountId={accountId} />;
  },
});
const bills = createRoute({ getParentRoute: () => society, path: "/bills", component: BillsPage });
const billRun = createRoute({
  getParentRoute: () => society,
  path: "/bills/runs/$runId",
  component: function One() {
    const { runId } = billRun.useParams();
    return <RunPage key={runId} runId={runId} />;
  },
});
const invoice = createRoute({
  getParentRoute: () => society,
  path: "/bills/$invoiceId",
  component: function One() {
    const { invoiceId } = invoice.useParams();
    return <InvoicePage key={invoiceId} invoiceId={invoiceId} />;
  },
});
const note = createRoute({
  getParentRoute: () => society,
  path: "/notes/$noteId",
  component: function One() {
    const { noteId } = note.useParams();
    return <NotePage key={noteId} noteId={noteId} />;
  },
});
const charges = createRoute({ getParentRoute: () => society, path: "/charges", component: ChargesPage });
const corrections = createRoute({ getParentRoute: () => society, path: "/corrections", component: CorrectionsPage });
const gst = createRoute({ getParentRoute: () => society, path: "/gst", component: GstPage });
const receipts = createRoute({
  getParentRoute: () => society,
  path: "/receipts",
  component: function Receipts() {
    return <ReceiptsPage show={receipts.useSearch().show} />;
  },
  validateSearch: receiptSearch,
});
const newReceipt = createRoute({ getParentRoute: () => society, path: "/receipts/new", component: RecordPage });
const payment = createRoute({
  getParentRoute: () => society,
  path: "/receipts/payments/$paymentId",
  component: function One() {
    const { paymentId } = payment.useParams();
    return <PaymentPage key={paymentId} paymentId={paymentId} />;
  },
});
const receipt = createRoute({
  getParentRoute: () => society,
  path: "/receipts/$receiptId",
  component: function One() {
    const { receiptId } = receipt.useParams();
    return <ReceiptPage key={receiptId} receiptId={receiptId} />;
  },
});
const visitors = createRoute({
  getParentRoute: () => society,
  path: "/visitors",
  component: function Visitors() {
    return <VisitorsPage show={visitors.useSearch().show} />;
  },
  validateSearch: visitorSearch,
});
const helpers = createRoute({
  getParentRoute: () => society,
  path: "/helpers",
  component: function Helpers() {
    return <HelpersPage show={helpers.useSearch().show} />;
  },
  validateSearch: helperSearch,
});
const gate = createRoute({ getParentRoute: () => society, path: "/gate", component: GatePage });

const one = (name: string) => (search: Record<string, unknown>) =>
  typeof search[name] === "string" ? search[name] : undefined;
const vendorBills = createRoute({
  getParentRoute: () => society,
  path: "/vendor-bills",
  component: function Bills() {
    return <VendorBillsPage show={vendorBills.useSearch().show} />;
  },
  validateSearch: vendorBillSearch,
});
const newVendorBill = createRoute({
  getParentRoute: () => society,
  path: "/vendor-bills/new",
  component: function New() {
    const { against } = newVendorBill.useSearch();
    return <EditBillPage key={against} against={against} />;
  },
  validateSearch: (search: Record<string, unknown>): { against?: string } => {
    const against = one("against")(search);
    return against ? { against } : {};
  },
});
const vendorBill = createRoute({
  getParentRoute: () => society,
  path: "/vendor-bills/$billId",
  component: function One() {
    const { billId } = vendorBill.useParams();
    return <VendorBillPage key={billId} billId={billId} />;
  },
});
const editVendorBill = createRoute({
  getParentRoute: () => society,
  path: "/vendor-bills/$billId/edit",
  component: function Edit() {
    const { billId } = editVendorBill.useParams();
    return <EditBillPage key={billId} billId={billId} />;
  },
});
const vendorPayments = createRoute({
  getParentRoute: () => society,
  path: "/vendor-payments",
  component: function Payments() {
    return <VendorPaymentsPage show={vendorPayments.useSearch().show} />;
  },
  validateSearch: vendorPaymentSearch,
});
const newVendorPayment = createRoute({
  getParentRoute: () => society,
  path: "/vendor-payments/new",
  component: function New() {
    const { vendor } = newVendorPayment.useSearch();
    return <NewPaymentPage key={vendor} vendorId={vendor} />;
  },
  validateSearch: (search: Record<string, unknown>): { vendor?: string } => {
    const vendor = one("vendor")(search);
    return vendor ? { vendor } : {};
  },
});
const vendorPayment = createRoute({
  getParentRoute: () => society,
  path: "/vendor-payments/$paymentId",
  component: function One() {
    const { paymentId } = vendorPayment.useParams();
    return <VendorPaymentPage key={paymentId} paymentId={paymentId} />;
  },
});
const vendors = createRoute({ getParentRoute: () => society, path: "/vendors", component: VendorsPage });
const vendor = createRoute({
  getParentRoute: () => society,
  path: "/vendors/$vendorId",
  component: function One() {
    const { vendorId } = vendor.useParams();
    return <VendorPage key={vendorId} vendorId={vendorId} />;
  },
});
const budget = createRoute({ getParentRoute: () => society, path: "/budget", component: BudgetPage });
const spendingReports = createRoute({
  getParentRoute: () => society,
  path: "/spending-reports",
  component: function Reports() {
    return <SpendingReportsPage show={spendingReports.useSearch().show} />;
  },
  validateSearch: spendingSearch,
});
const spendingRules = createRoute({ getParentRoute: () => society, path: "/spending-rules", component: SpendingRulesPage });

const createAppRouter = (history?: RouterHistory) =>
  createRouter({
    routeTree: root.addChildren([
      home,
      society.addChildren([
        overview,
        buildings,
        flat,
        people,
        person,
        registers,
        memberRegisters,
        imports,
        parking,
        tenants,
        tenant,
        committee,
        notices,
        newNotice,
        notice,
        editNotice,
        complaints,
        complaintRules,
        complaint,
        contracts,
        contract,
        documents,
        paper,
        access,
        privacy,
        settings,
        books,
        opening,
        vouchers,
        newVoucher,
        voucher,
        editVoucher,
        journalEntry,
        accounts,
        account,
        funds,
        reports,
        exporting,
        bank,
        bankAccount,
        bankImport,
        bankStart,
        bankCompare,
        comparison,
        dues,
        flatDues,
        bills,
        billRun,
        invoice,
        note,
        charges,
        corrections,
        gst,
        receipts,
        newReceipt,
        payment,
        receipt,
        vendorBills,
        newVendorBill,
        vendorBill,
        editVendorBill,
        vendorPayments,
        newVendorPayment,
        vendorPayment,
        vendors,
        vendor,
        budget,
        spendingReports,
        spendingRules,
        visitors,
        helpers,
        gate,
      ]),
    ]),
    ...(history ? { history } : {}),
  });

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>;
  }
}

export function App(props: {
  api: SocietyApi;
  session: SocietySession;
  queries: QueryClient;
  history?: RouterHistory;
}) {
  const [router] = useState(() => createAppRouter(props.history));
  const state = useSessionState(props.session);
  useEffect(() => {
    // Nothing that one person saw may be shown to the next.
    if (state === "out" || state === "expired") props.queries.clear();
  }, [state, props.queries]);
  return (
    <UiWording words={words}>
      <QueryClientProvider client={props.queries}>
        {state === "starting" ? (
          <main>
            <Loading />
          </main>
        ) : state === "in" ? (
          <AppContext api={props.api} session={props.session}>
            <RouterProvider router={router} />
          </AppContext>
        ) : (
          <SignInPage api={props.api} session={props.session} state={state} />
        )}
      </QueryClientProvider>
    </UiWording>
  );
}
