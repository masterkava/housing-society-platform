from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.paper import Letterhead
from app.core.records import Stale, apply, created, touch
from app.modules.audit.public import record_audit, text_changes
from app.modules.platform.public import (
    JurisdictionProfile,
    Registration,
    find_profile,
    latest_profile,
    read_registration,
)
from app.modules.society.infrastructure.tables import SocietyProfile
from app.shared.wording import Catalogue, Language, translate

_WORDS: Catalogue = {"Registration number": ("नोंदणी क्रमांक", "पंजीकरण संख्या")}

READ_PROFILE = "society.profile.read"
UPDATE_PROFILE = "society.profile.update"


@dataclass(frozen=True)
class ProfileInUse:
    registration: Registration
    # None until somebody has filled it in.
    details: SocietyProfile | None
    jurisdiction: JurisdictionProfile


def read_profile(uow: SocietyUnitOfWork) -> ProfileInUse:
    uow.authorise(READ_PROFILE)
    return _load(uow)


def current_jurisdiction(uow: SocietyUnitOfWork) -> JurisdictionProfile:
    """For use cases of other modules, which have checked their own permission."""
    return _load(uow).jurisdiction


def financial_year_start_month(uow: SocietyUnitOfWork) -> int:
    """April, unless the society's details say otherwise."""
    details = _load(uow).details
    return details.financial_year_start_month if details else 4


def letterhead(uow: SocietyUnitOfWork, language: Language = Language.ENGLISH) -> Letterhead:
    """What stands at the top of a paper. Whoever may have the paper may read this."""
    found = _load(uow)
    details = found.details
    if details is None:
        return Letterhead(found.registration.name)
    numbers = (
        (translate(_WORDS, language, "Registration number"), details.registration_number),
        ("GSTIN", details.gstin),
    )
    lines = (
        " ".join(one for one in (details.address, details.pin_code) if one),
        ", ".join(f"{name} {value}" for name, value in numbers if value),
    )
    return Letterhead(details.legal_name, [line for line in lines if line])


def _load(uow: SocietyUnitOfWork) -> ProfileInUse:
    registration = read_registration(uow.session, uow.society_id)
    details = uow.session.scalar(
        select(SocietyProfile).where(SocietyProfile.society_id == uow.society_id)
    )
    jurisdiction = (
        latest_profile(registration.state_code, registration.organisation_type)
        if details is None
        else find_profile(details.jurisdiction_key, details.jurisdiction_version)
    )
    return ProfileInUse(registration, details, jurisdiction)


def save_profile(
    uow: SocietyUnitOfWork, clock: Clock, values: Mapping[str, Any], based_on: int | None
) -> ProfileInUse:
    """The first save also adopts the legal defaults of the state."""
    uow.authorise(UPDATE_PROFILE)
    uow.lock("society-profile")
    before = _load(uow)
    details = before.details
    if details is None:
        if based_on is not None:
            raise Stale
        details = SocietyProfile(
            **created(uow, clock),
            **values,
            jurisdiction_key=before.jurisdiction.key,
            jurisdiction_version=before.jurisdiction.version,
        )
        uow.session.add(details)
        changed = {name: (None, value) for name, value in values.items() if value is not None}
    else:
        touch(uow, clock, details, based_on or 0)
        changed = apply(details, values)
    record_audit(
        uow,
        clock,
        action="society.profile.updated",
        object_type="society.society",
        object_id=details.id,
        changes=text_changes(changed),
    )
    return ProfileInUse(before.registration, details, before.jurisdiction)
