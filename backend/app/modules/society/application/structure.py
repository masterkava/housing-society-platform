import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.access import Scope
from app.core.clock import Clock
from app.core.database import SocietyUnitOfWork
from app.core.errors import Conflict, FieldError, Invalid
from app.core.records import apply, created, get_row, touch
from app.modules.audit.public import record_audit, text_changes
from app.modules.society.domain.structure import NodeKind, may_contain
from app.modules.society.infrastructure.tables import StructureNode, Unit
from app.shared.labels import sort_key

READ_STRUCTURE = "society.structure.read"
MANAGE_STRUCTURE = "society.structure.manage"

MAX_NODES = 500


class NameTaken(Conflict):
    code = "society.name_taken"
    title = "There is already one with this name in the same place"


class NotEmpty(Conflict):
    code = "society.node_not_empty"
    title = "Move or remove what is inside first"


class NodeRemoved(Conflict):
    code = "society.node_removed"
    title = "This building was removed"


class TooManyNodes(Conflict):
    code = "society.too_many_nodes"
    title = f"A society can have at most {MAX_NODES} phases, towers, buildings and wings"


@dataclass(frozen=True)
class NewNode:
    kind: NodeKind
    name: str
    parent_id: uuid.UUID | None = None
    has_lift: bool = False


def _present(uow: SocietyUnitOfWork) -> Any:
    return (StructureNode.society_id == uow.society_id) & StructureNode.removed_at.is_(None)


def list_nodes(uow: SocietyUnitOfWork) -> list[tuple[StructureNode, int]]:
    """All of them at once, each with the number of its own current units. There are few."""
    uow.authorise(READ_STRUCTURE)
    units = (
        select(Unit.node_id, func.count().label("units"))
        .where(Unit.society_id == uow.society_id, Unit.ended_on.is_(None))
        .group_by(Unit.node_id)
        .subquery()
    )
    rows = uow.session.execute(
        select(StructureNode, func.coalesce(units.c.units, 0))
        .outerjoin(units, units.c.node_id == StructureNode.id)
        .where(_present(uow))
        .order_by(StructureNode.sort_key, StructureNode.id)
    )
    return [(row[0], row[1]) for row in rows]


def add_node(uow: SocietyUnitOfWork, clock: Clock, new: NewNode) -> StructureNode:
    uow.authorise(MANAGE_STRUCTURE)
    return insert_node(uow, clock, new)


def insert_node(uow: SocietyUnitOfWork, clock: Clock, new: NewNode) -> StructureNode:
    """Without a check of its own, for the register import."""
    uow.lock("structure")
    count = uow.session.scalar(select(func.count()).where(_present(uow))) or 0
    if count >= MAX_NODES:
        raise TooManyNodes
    _require_place(uow, new.kind, new.parent_id)
    _require_free_name(uow, new.parent_id, new.name)
    node = StructureNode(
        **created(uow, clock),
        parent_id=new.parent_id,
        kind=new.kind,
        name=new.name,
        sort_key=sort_key(new.name),
        has_lift=new.has_lift,
    )
    uow.session.add(node)
    uow.session.flush()
    _audit(uow, clock, node, "created", {"name": (None, new.name), "kind": (None, new.kind)})
    return node


def change_node(
    uow: SocietyUnitOfWork,
    clock: Clock,
    node_id: uuid.UUID,
    based_on: int,
    *,
    name: str,
    parent_id: uuid.UUID | None,
    has_lift: bool,
) -> StructureNode:
    uow.authorise(MANAGE_STRUCTURE)
    uow.lock("structure")
    node = require_node(uow, node_id)
    touch(uow, clock, node, based_on)
    if parent_id != node.parent_id:
        _require_place(uow, NodeKind(node.kind), parent_id)
    if (parent_id, sort_key(name)) != (node.parent_id, node.sort_key):
        _require_free_name(uow, parent_id, name)
    changed = apply(node, {"name": name, "parent_id": parent_id, "has_lift": has_lift})
    node.sort_key = sort_key(name)
    _audit(uow, clock, node, "updated", changed)
    return node


def remove_node(uow: SocietyUnitOfWork, clock: Clock, node_id: uuid.UUID) -> None:
    uow.authorise(MANAGE_STRUCTURE)
    uow.lock("structure")
    node = require_node(uow, node_id)
    inside = uow.session.scalar(
        select(StructureNode.id).where(_present(uow), StructureNode.parent_id == node.id).limit(1)
    ) or uow.session.scalar(
        select(Unit.id)
        .where(Unit.society_id == uow.society_id, Unit.node_id == node.id, Unit.ended_on.is_(None))
        .limit(1)
    )
    if inside:
        raise NotEmpty
    touch(uow, clock, node, node.version)
    node.removed_at = clock.now()
    _audit(uow, clock, node, "removed", {"name": (node.name, None)})


def present_nodes(uow: SocietyUnitOfWork) -> Sequence[StructureNode]:
    """For use cases of other modules, which have checked their own permission."""
    return uow.session.scalars(select(StructureNode).where(_present(uow))).all()


def require_node(uow: SocietyUnitOfWork, node_id: uuid.UUID) -> StructureNode:
    """A node that has not been removed."""
    node = get_row(uow, StructureNode, node_id)
    if node.removed_at is not None:
        raise NodeRemoved
    return node


def containing_nodes(session: Session, society_id: uuid.UUID, target: Scope) -> frozenset[Scope]:
    """The building of a unit, and everything that this building stands in."""
    start = target.id
    if target.kind == "unit":
        start = session.scalar(
            select(Unit.node_id).where(Unit.society_id == society_id, Unit.id == target.id)
        )
    elif target.kind != "node":
        return frozenset()
    if start is None:
        return frozenset()
    up = (
        select(StructureNode.id, StructureNode.parent_id)
        .where(StructureNode.society_id == society_id, StructureNode.id == start)
        .cte("up", recursive=True)
    )
    up = up.union(
        select(StructureNode.id, StructureNode.parent_id).where(
            StructureNode.society_id == society_id, StructureNode.id == up.c.parent_id
        )
    )
    return frozenset(Scope("node", node_id) for node_id in session.scalars(select(up.c.id)))


def nodes_below(uow: SocietyUnitOfWork, node_id: uuid.UUID) -> Sequence[uuid.UUID]:
    """The node itself and everything inside it."""
    down = (
        select(StructureNode.id)
        .where(StructureNode.society_id == uow.society_id, StructureNode.id == node_id)
        .cte("down", recursive=True)
    )
    down = down.union(
        select(StructureNode.id).where(
            StructureNode.society_id == uow.society_id, StructureNode.parent_id == down.c.id
        )
    )
    return uow.session.scalars(select(down.c.id)).all()


def _require_place(uow: SocietyUnitOfWork, kind: NodeKind, parent_id: uuid.UUID | None) -> None:
    if parent_id is None:
        return
    parent = require_node(uow, parent_id)
    if not may_contain(NodeKind(parent.kind), kind):
        raise Invalid(
            fields=[
                FieldError("body.parent_id", "wrong_parent", f"A {parent.kind} cannot hold this")
            ]
        )


def _require_free_name(uow: SocietyUnitOfWork, parent_id: uuid.UUID | None, name: str) -> None:
    if uow.session.scalar(
        select(StructureNode.id).where(
            _present(uow),
            StructureNode.parent_id.is_not_distinct_from(parent_id),
            StructureNode.sort_key == sort_key(name),
        )
    ):
        raise NameTaken


def _audit(
    uow: SocietyUnitOfWork,
    clock: Clock,
    node: StructureNode,
    what: str,
    changed: dict[str, tuple[Any, Any]],
) -> None:
    record_audit(
        uow,
        clock,
        action=f"society.structure_node.{what}",
        object_type="society.structure_node",
        object_id=node.id,
        changes=text_changes(changed),
    )
