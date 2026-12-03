"""SQLAlchemy engine setup shared by control startup and backup targets."""

from __future__ import annotations

import sqlite3
import time

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine

from meldfabric.config.database import ControlDatabaseSpec


def create_control_engine(spec: ControlDatabaseSpec) -> Engine:
    options = dict(spec.options)
    options.setdefault("pool_pre_ping", True)
    if spec.engine == "sqlite":
        arguments = dict(options.pop("connect_args", {}))
        arguments.setdefault("timeout", 30)
        options["connect_args"] = arguments
    engine = create_engine(spec.sync_url, **options)
    if spec.engine == "sqlite":
        event.listen(engine, "connect", _configure_sqlite)
    return engine


def _configure_sqlite(connection, _record) -> None:
    cursor = connection.cursor()
    try:
        cursor.execute("PRAGMA busy_timeout=30000")
        deadline = time.monotonic() + 30
        while True:
            try:
                if cursor.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                    cursor.execute("PRAGMA journal_mode=WAL").fetchone()
                return
            except sqlite3.OperationalError as exc:
                code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
                if code not in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
                    raise
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
    finally:
        cursor.close()
