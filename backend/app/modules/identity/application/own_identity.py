"""What other modules may ask about the person who is signed in. Works with the `app` role."""

from sqlalchemy import select, text

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork, UserUnitOfWork
from app.core.errors import StepUpNeeded
from app.modules.identity.domain.rules import STEP_UP_LIFETIME
from app.modules.identity.infrastructure.tables import UserAccount, UserSession


def enter_own_contacts(user: UserUnitOfWork) -> list[str]:
    """Returns the hashes of the person's proven contacts, and lets the database show rows
    that are addressed to them."""
    row = user.session.execute(
        select(UserAccount.phone_hash, UserAccount.email_hash).where(UserAccount.id == user.user_id)
    ).one()
    hashes = [value for value in row if value is not None]
    user.session.execute(
        text("SELECT set_config('app.contact_hashes', :value, true)"), {"value": ",".join(hashes)}
    )
    return hashes


def require_recent_second_factor(uow: SocietyUnitOfWork, clock: Clock) -> None:
    """For actions that could harm a society if a phone number or password was stolen."""
    actor = uow.context.actor
    used_at = uow.session.scalar(
        select(UserSession.second_factor_at).where(
            UserSession.id == actor.session_id, UserSession.user_account_id == actor.user_id
        )
    )
    if used_at is None or clock.now() - used_at > STEP_UP_LIFETIME:
        raise StepUpNeeded
