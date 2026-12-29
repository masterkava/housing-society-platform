"""Roles of our own staff. They give no access to the data of any society."""

READ_SOCIETIES = "platform.society.read"
CREATE_SOCIETY = "platform.society.create"
MANAGE_SOCIETY = "platform.society.manage"
READ_AUDIT = "platform.audit.read"

STAFF_ROLES: dict[str, frozenset[str]] = {
    "super_admin": frozenset({READ_SOCIETIES, CREATE_SOCIETY, MANAGE_SOCIETY, READ_AUDIT}),
    "operations": frozenset({READ_SOCIETIES, CREATE_SOCIETY}),
}
