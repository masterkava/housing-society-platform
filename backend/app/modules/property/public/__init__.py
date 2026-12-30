"""Public interface of the property module."""

from app.modules.property.application.common import refuse_own
from app.modules.property.application.for_others import (
    CurrentOwnership,
    Tenure,
    UseOnDay,
    current_occupancy,
    current_ownership,
    my_occupancies,
    my_tenures,
    owners_to_bill,
    ownership_on,
    tenures_by_id,
    tenures_of,
    use_on,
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
    "Tenure",
    "UseOnDay",
    "current_occupancy",
    "current_ownership",
    "end_occupancy",
    "insert_occupancy",
    "my_occupancies",
    "my_tenures",
    "owners_to_bill",
    "ownership_on",
    "refuse_own",
    "tenures_by_id",
    "tenures_of",
    "use_on",
]
