"""The one place where modules are put together. Both the API and the workers use it."""

# Each of these registers its tables.
from collections.abc import Sequence

import app.modules.access.infrastructure.tables
import app.modules.accounting.infrastructure.tables
import app.modules.announcements.infrastructure.tables
import app.modules.assets.infrastructure.tables
import app.modules.audit.infrastructure.tables
import app.modules.billing.infrastructure.tables
import app.modules.committee.infrastructure.tables
import app.modules.complaints.infrastructure.tables
import app.modules.documents.infrastructure.tables
import app.modules.expenses.infrastructure.tables
import app.modules.identity.infrastructure.tables
import app.modules.notifications.infrastructure.tables
import app.modules.payments.infrastructure.bank_tables
import app.modules.payments.infrastructure.tables
import app.modules.people.infrastructure.tables
import app.modules.platform.infrastructure.tables
import app.modules.privacy.infrastructure.tables
import app.modules.property.infrastructure.tables
import app.modules.residency.infrastructure.tables
import app.modules.society.infrastructure.tables
import app.modules.visitors.infrastructure.helper_tables
import app.modules.visitors.infrastructure.tables  # noqa: F401
from app.core.clock import Clock
from app.core.config import ContactSettings
from app.core.crypto import FieldCipher, KeyedHash
from app.core.database import Database
from app.core.events import EventCatalogue
from app.core.jobs import JobRunner
from app.core.retention import OLD_ANSWERS
from app.modules.access.application.invitations import FirstAdministratorInviter
from app.modules.access.public import AccessControl, AppointedRoles
from app.modules.accounting.api.dependencies import AccountingHttp
from app.modules.announcements.public import NOTICE_DUE, NoticeSender
from app.modules.assets.public import CONTRACT_ENDING, ContractReminder
from app.modules.billing.api.dependencies import BillingHttp
from app.modules.billing.public import (
    BILL_BATCH_DUE,
    BILLING_FILES,
    BillIssuer,
    ReceivableNames,
    bills_complete,
    keep_old_dues,
    open_items_agree,
)
from app.modules.committee.public import OfficeRoles
from app.modules.complaints.public import CONFIRMATION_LAPSED, DEADLINE_PASSED, Clockwork
from app.modules.expenses.public import EXPENSE_FILES, bring_vendors, vendor_items_agree
from app.modules.identity.public import ContactVault
from app.modules.notifications.public import (
    MESSAGE_DUE,
    OLD_MESSAGES,
    AlertProvider,
    AlertSender,
)
from app.modules.payments.public import PAYMENT_FILES, bank_accounts_confirmed, bank_matches_agree
from app.modules.platform.public import ADMINISTRATOR_INVITED
from app.modules.privacy.api.dependencies import PrivacyHttp
from app.modules.privacy.public import DELETION_DUE, Deleter, offers
from app.modules.property.api.dependencies import PropertyHttp
from app.modules.property.public import RegisterRoles
from app.modules.residency.public import OLD_APPLICATIONS
from app.modules.system.public import system_check_job
from app.modules.visitors.public import (
    ANSWER_DUE,
    OLD_HELPERS,
    OLD_INCIDENTS,
    OLD_VISITORS,
    AnswerClock,
)

OLD_RECORDS = (
    OLD_VISITORS,
    OLD_HELPERS,
    OLD_INCIDENTS,
    OLD_APPLICATIONS,
    OLD_MESSAGES,
    OLD_ANSWERS,
)


def build_access(clock: Clock) -> AccessControl:
    return AccessControl([AppointedRoles(clock), RegisterRoles(clock), OfficeRoles(clock)])


def build_accounting() -> AccountingHttp:
    """What members and vendors are owed or owe has names, checks and files of its own."""
    return AccountingHttp(
        names=(ReceivableNames(),),
        checks=(open_items_agree, bills_complete, vendor_items_agree, bank_matches_agree),
        notes=(bank_accounts_confirmed,),
        files=(*BILLING_FILES, *PAYMENT_FILES, *EXPENSE_FILES),
    )


def build_billing() -> BillingHttp:
    return BillingHttp(after_opening=(bring_vendors,))


def build_property() -> PropertyHttp:
    return PropertyHttp(keep_old_dues=keep_old_dues)


def build_privacy() -> PrivacyHttp:
    return PrivacyHttp(offers(OLD_RECORDS))


def build_vault(settings: ContactSettings) -> ContactVault:
    return ContactVault(
        FieldCipher([key.get_secret_value() for key in settings.field_encryption_keys]),
        KeyedHash(settings.lookup_hash_key.get_secret_value()),
    )


def build_catalogue(
    clock: Clock, alerts: Sequence[AlertProvider] = (), retention: Database | None = None
) -> EventCatalogue:
    """`alerts` are the push services, tried in order. None is chosen yet. `retention` is the
    connection that deletes old data. Only the society worker has it."""
    catalogue = EventCatalogue()
    jobs = JobRunner(clock)
    jobs.add(system_check_job)
    jobs.register(catalogue)
    inviter = FirstAdministratorInviter(clock)
    catalogue.add(ADMINISTRATOR_INVITED, ("access.first_administrator", inviter.handle, None))
    issuer = BillIssuer(clock)
    catalogue.add(BILL_BATCH_DUE, ("billing.issue_bills", issuer.handle, issuer.give_up))
    notices = NoticeSender(clock)
    catalogue.add(NOTICE_DUE, ("announcements.send", notices.handle, notices.give_up))
    catalogue.add(ANSWER_DUE, ("visitors.no_answer", AnswerClock(clock).handle, None))
    clockwork = Clockwork(clock)
    catalogue.add(DEADLINE_PASSED, ("complaints.escalate", clockwork.escalate, None))
    catalogue.add(CONFIRMATION_LAPSED, ("complaints.close", clockwork.close, None))
    catalogue.add(CONTRACT_ENDING, ("assets.remind", ContractReminder(clock).handle, None))
    sender = AlertSender(clock, alerts)
    catalogue.add_task(MESSAGE_DUE, "notifications.alerts", sender.run, sender.give_up)
    deleter = Deleter(clock, offers(OLD_RECORDS), retention)
    catalogue.add_task(DELETION_DUE, "privacy.delete_old", deleter.run, deleter.give_up)
    return catalogue
