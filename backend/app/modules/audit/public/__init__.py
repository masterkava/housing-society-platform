"""Public interface of the audit module. Other modules import only this package."""

from app.modules.audit.application.record_audit import Change, record_audit

__all__ = ["Change", "record_audit"]
