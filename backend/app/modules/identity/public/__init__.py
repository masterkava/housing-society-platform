"""Public interface of the identity module."""

from app.modules.identity.application.sessions import SessionAuthenticator

__all__ = ["SessionAuthenticator"]
