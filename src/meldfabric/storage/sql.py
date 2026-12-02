"""Typed SQLAlchemy helpers shared by storage repositories."""

from __future__ import annotations

from typing import Any, cast

from sqlalchemy.engine import CursorResult, Result


def affected_rows(result: Result[Any]) -> int:
    """Return a portable non-negative row count for one UPDATE or DELETE result."""

    rowcount = cast(CursorResult[Any], result).rowcount
    return rowcount if rowcount >= 0 else 0
