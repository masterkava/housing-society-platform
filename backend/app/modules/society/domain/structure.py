import enum


class NodeKind(enum.StrEnum):
    PHASE = "phase"
    TOWER = "tower"
    BUILDING = "building"
    WING = "wing"


# A node may stand only inside one with a lower level, so a circle is impossible.
_LEVEL = {NodeKind.PHASE: 0, NodeKind.TOWER: 1, NodeKind.BUILDING: 1, NodeKind.WING: 2}


def may_contain(parent: NodeKind, child: NodeKind) -> bool:
    return _LEVEL[parent] < _LEVEL[child]


class UnitKind(enum.StrEnum):
    FLAT = "flat"
    VILLA = "villa"
    ROW_HOUSE = "row_house"
    SHOP = "shop"
    OFFICE = "office"


class MeasurementKind(enum.StrEnum):
    CARPET = "carpet"
    BUILT_UP = "built_up"
    SUPER_BUILT_UP = "super_built_up"
    PRIVATE = "private"
    UNDIVIDED_SHARE = "undivided_share"
    WATER_INLETS_15_MM = "water_inlets_15_mm"
    WATER_INLETS_20_MM = "water_inlets_20_mm"
    WATER_INLETS_25_MM = "water_inlets_25_mm"


# Each kind has one unit of measure, so that nobody can add square metres to square feet.
MEASURED_IN = {
    MeasurementKind.CARPET: "sq_ft",
    MeasurementKind.BUILT_UP: "sq_ft",
    MeasurementKind.SUPER_BUILT_UP: "sq_ft",
    MeasurementKind.PRIVATE: "sq_ft",
    MeasurementKind.UNDIVIDED_SHARE: "percent",
    MeasurementKind.WATER_INLETS_15_MM: "count",
    MeasurementKind.WATER_INLETS_20_MM: "count",
    MeasurementKind.WATER_INLETS_25_MM: "count",
}
