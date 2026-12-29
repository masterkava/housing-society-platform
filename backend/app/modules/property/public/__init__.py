"""Public interface of the property module."""

from app.modules.property.application.common import refuse_own
from app.modules.property.application.for_others import (
    CurrentOwnership,
    current_ownership,
    my_tenures,
    owners_to_bill,
)
from app.modules.property.application.occupancy import (
    NewLease,
    NewOccupancy,
    NewOccupant,
    end_occupancy,
    insert_occupancy,
)
from app.modules.property.application.roles import RegisterRoles
from app.modules.property.domain.register import OccupancyKind, PoliceCheck, Relationship

__all__ = [
    "CurrentOwnership",
    "NewLease",
    "NewOccupancy",
    "NewOccupant",
    "OccupancyKind",
    "PoliceCheck",
    "RegisterRoles",
    "Relationship",
    "current_ownership",
    "end_occupancy",
    "insert_occupancy",
    "my_tenures",
    "owners_to_bill",
    "refuse_own",
]
