"""Public interface of the platform module."""

from app.modules.platform.application.registry import (
    ADMINISTRATOR_INVITED,
    AdministratorInvited,
    first_administrator,
    read_names,
    read_status,
)
from app.modules.platform.domain.societies import SocietyStatus

__all__ = [
    "ADMINISTRATOR_INVITED",
    "AdministratorInvited",
    "SocietyStatus",
    "first_administrator",
    "read_names",
    "read_status",
]
