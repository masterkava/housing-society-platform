"""Public interface of the platform module."""

from app.modules.platform.application.societies import read_status
from app.modules.platform.domain.societies import SocietyStatus

__all__ = ["SocietyStatus", "read_status"]
