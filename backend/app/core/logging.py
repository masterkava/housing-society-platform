"""Structured JSON logs. Personal data and secrets are filtered here, in one place."""

import logging
import re
import sys
import traceback
import uuid
from contextvars import ContextVar
from typing import Any

import structlog
from structlog.typing import EventDict, WrappedLogger

REDACTED = "[redacted]"

_SENSITIVE_KEY = re.compile(
    r"(^|_)(name|phone|mobile|email|address|token|password|secret|authorization|cookie|otp|pin"
    r"|pan|gstin|aadhaar|payload|body|url|dsn)($|_)",
    re.IGNORECASE,
)
_SENSITIVE_TEXT = (
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    re.compile(r"(?<![\w-])(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?![\w-])"),
    re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+"),
    re.compile(r"(?i)\bbearer\s+\S+"),
    re.compile(r"(?<=://)[^/\s@]+@"),
    # PostgreSQL error details quote the row's values, for example "Key (phone)=(...)".
    re.compile(r"(?m)^DETAIL:.*$"),
)

# The dictionary is shared, not copied, when FastAPI moves a request between threads. What the
# access check learns in one thread therefore reaches log lines written in another.
_context: ContextVar[dict[str, Any] | None] = ContextVar("log_context", default=None)


def start_log_context(**values: Any) -> dict[str, Any]:
    context = dict(values)
    _context.set(context)
    return context


def add_to_log_context(**values: Any) -> None:
    context = _context.get()
    if context is not None:
        context.update(values)


def scrub(text: str) -> str:
    for pattern in _SENSITIVE_TEXT:
        text = pattern.sub(REDACTED, text)
    return text


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {
            key: REDACTED if _SENSITIVE_KEY.search(str(key)) else _clean(item)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [_clean(item) for item in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    return scrub(str(value))


def _add_context(_: WrappedLogger, __: str, event: EventDict) -> EventDict:
    return {**(_context.get() or {}), **event}


def _describe_exception(_: WrappedLogger, __: str, event: EventDict) -> EventDict:
    info = event.pop("exc_info", None)
    if info is True:
        info = sys.exc_info()
    elif isinstance(info, BaseException):
        info = (type(info), info, info.__traceback__)
    if info and info[1] is not None:
        error = info[1]
        event["error_type"] = f"{type(error).__module__}.{type(error).__qualname__}"
        event["error"] = str(error)
        # Frames only. Source lines and local values stay out of the logs.
        event["stack"] = [
            f"{frame.filename}:{frame.lineno} in {frame.name}"
            for frame in traceback.extract_tb(info[2])[-15:]
        ]
    return event


def _redact(_: WrappedLogger, __: str, event: EventDict) -> EventDict:
    cleaned: EventDict = _clean(event)
    return cleaned


def configure_logging(level: str) -> None:
    shared: list[structlog.typing.Processor] = [
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _add_context,
        _describe_exception,
    ]
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=[structlog.stdlib.ExtraAdder(), *shared],
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                _redact,
                structlog.processors.JSONRenderer(),
            ],
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "celery"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    # Our own access log replaces this one, which prints full URLs.
    logging.getLogger("uvicorn.access").disabled = True


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    logger: structlog.stdlib.BoundLogger = structlog.stdlib.get_logger(name)
    return logger
