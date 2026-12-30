"""What people may do because of the register, as permissions of the access module."""

from collections.abc import Collection, Mapping

from app.modules.people.public import Power
from app.modules.property.domain.register import OccupancyKind, UnitPower

HOUSEHOLD = "property.household.manage"
VEHICLES = "property.vehicle.manage"
DELEGATE = "property.delegation.manage"
PAPERS = "documents.flat.read"
VISITORS = "visitors.household.manage"
COMPLAIN = "complaints.home.create"

OF_UNIT_POWER: Mapping[UnitPower, str] = {
    UnitPower.MANAGE_HOUSEHOLD: HOUSEHOLD,
    UnitPower.MANAGE_VEHICLES: VEHICLES,
}
# What a representative may do, never more than the person they act for.
OF_POWER: Mapping[Power, frozenset[str]] = {
    Power.MANAGE_HOUSEHOLD: frozenset({HOUSEHOLD, COMPLAIN}),
    Power.MANAGE_VEHICLES: frozenset({VEHICLES}),
    Power.GIVE_PERMISSIONS: frozenset({DELEGATE}),
    Power.CONFIRM_TENANTS: frozenset(
        {
            "residency.application.confirm",
            "residency.application.create",
            "residency.application.read",
        }
    ),
}
# Everybody who lives somewhere may open the door and complain.
AT_HOME = frozenset({COMPLAIN, VISITORS})
# Without anything from the owner, whoever lives in a flat that is not theirs.
OF_TENANT = AT_HOME | {HOUSEHOLD, DELEGATE, PAPERS}


def allowed_by(powers: Collection[str]) -> frozenset[str]:
    return frozenset(OF_UNIT_POWER[UnitPower(power)] for power in powers)


def may_be_given(kind: OccupancyKind, *, to_primary: bool) -> frozenset[UnitPower]:
    """An owner lets a tenant register vehicles. The head of a household gives others what is theirs
    to give, so what a tenant got from the owner cannot be passed on."""
    if to_primary:
        if kind is OccupancyKind.OWNER:
            return frozenset()
        return frozenset({UnitPower.MANAGE_VEHICLES})
    if kind is OccupancyKind.OWNER:
        return frozenset(UnitPower)
    return frozenset({UnitPower.MANAGE_HOUSEHOLD})
