"""How long each kind of complaint may take, and who gets it."""

import uuid
from dataclasses import dataclass

from sqlalchemy import select

from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import FieldError, Invalid
from app.core.records import Stale, apply, created, touch
from app.modules.access.public import names_of
from app.modules.audit.public import record_audit, text_changes
from app.modules.complaints.application.common import MANAGE_RULES, READ, WORK, holders
from app.modules.complaints.domain.complaints import USUAL, Category, Hours
from app.modules.complaints.infrastructure.tables import CategoryRule


@dataclass(frozen=True)
class Rule:
    category: Category
    normal_hours: int
    urgent_hours: int
    assignee_id: uuid.UUID | None = None
    assignee: str | None = None
    # Whoever gets these no longer has a role for it, so new ones wait for the office.
    assignee_left: bool = False
    # None as long as the society has not decided anything.
    version: int | None = None


def list_rules(uow: SocietyUnitOfWork, clock: Clock) -> list[Rule]:
    uow.authorise(READ)
    saved = {
        row.category: row
        for row in uow.session.scalars(
            select(CategoryRule).where(CategoryRule.society_id == uow.society_id)
        )
    }
    names = names_of(uow, {row.assignee_id for row in saved.values()})
    able = holders(uow, clock, WORK, None)

    def show(category: Category, usual: Hours) -> Rule:
        row = saved.get(category)
        if row is None:
            return Rule(category, usual.normal, usual.urgent)
        who = row.assignee_id
        return Rule(
            category,
            row.normal_hours,
            row.urgent_hours,
            who,
            names.get(who) if who else None,
            who is not None and who not in able,
            row.version,
        )

    return [show(category, usual) for category, usual in USUAL.items()]


def save_rule(
    uow: SocietyUnitOfWork,
    clock: Clock,
    category: Category,
    based_on: int | None,
    hours: Hours,
    assignee_id: uuid.UUID | None,
) -> list[Rule]:
    """Complaints that were raised already keep their time."""
    uow.authorise(MANAGE_RULES)
    if hours.urgent > hours.normal:
        message = "Urgent ones cannot take longer"
        raise Invalid(fields=[FieldError("body.urgent_hours", "urgent_longer", message)])
    if assignee_id is not None and assignee_id not in holders(uow, clock, WORK, None):
        message = "Complaints cannot be given to this person"
        raise Invalid(fields=[FieldError("body.assignee_id", "cannot_be_given", message)])
    uow.lock("complaints.rules")
    values = {
        "normal_hours": hours.normal,
        "urgent_hours": hours.urgent,
        "assignee_id": assignee_id,
    }
    row = uow.session.scalar(
        select(CategoryRule).where(
            CategoryRule.society_id == uow.society_id, CategoryRule.category == category
        )
    )
    if (row.version if row else None) != based_on:
        raise Stale
    if row is None:
        usual = USUAL[category]
        row = CategoryRule(**created(uow, clock), category=category, **values)
        before = {"normal_hours": usual.normal, "urgent_hours": usual.urgent, "assignee_id": None}
        changed = {name: (before[name], value) for name, value in values.items()}
        uow.session.add(row)
    else:
        touch(uow, clock, row, row.version)
        changed = apply(row, values)
    record_audit(
        uow,
        clock,
        action="complaints.rule.changed",
        object_type="complaints.category_rule",
        object_id=row.id,
        changes=text_changes(changed),
    )
    uow.session.flush()
    return list_rules(uow, clock)
