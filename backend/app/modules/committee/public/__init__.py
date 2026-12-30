"""Public interface of the committee module."""

from app.modules.committee.application.roles import OfficeRoles, office_holders, parties_in_office

__all__ = ["OfficeRoles", "office_holders", "parties_in_office"]
