"""Kinds of input that several modules use in their request schemas."""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import Query
from pydantic import AfterValidator, Field, StringConstraints

from app.shared.pagination import MAX_PAGE_SIZE

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Version = Annotated[int, Field(ge=1, description="The version this change is based on")]

# Rupees. JSON carries it as text, because it is never a floating-point number.
Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]

Limit = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]
Cursor = Annotated[str | None, Query(max_length=300)]
Search = Annotated[str | None, Query(min_length=1, max_length=60)]


def _sensible(value: date) -> date:
    if not date(1900, 1, 1) <= value <= date(2199, 12, 31):
        raise ValueError("Choose a date between 1900 and 2199")
    return value


Day = Annotated[date, AfterValidator(_sensible)]


def contains(text: str) -> str:
    """A LIKE pattern that finds the text anywhere. Its wildcards count as ordinary letters."""
    return f"%{re.sub(r'([\\%_])', r'\\\1', text)}%"
