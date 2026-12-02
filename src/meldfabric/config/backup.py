"""One-shot full control-database backup to an ad-hoc SQL target."""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import Table, create_engine, delete, func, inspect, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from meldfabric.config.database import ControlDatabaseSpec
from meldfabric.config.schema import (
    ControlBackupManifest,
    ControlConfigGeneration,
    ControlWorkspace,
)
from meldfabric.config.sql_types import configure_control_timezone
from meldfabric.errors import ConfigurationError, ControlDatabaseUnavailableError
from meldfabric.migrations.control import (
    control_metadata,
    control_revision,
    migration_transaction,
    upgrade_locked_schema,
)

_EPHEMERAL_TABLES = {
    "meldfabric_runtime_instances",
    "meldfabric_thread_leases",
    ControlBackupManifest.__tablename__,
}


@dataclass(frozen=True, slots=True)
class ControlBackupResult:
    backup_id: str
    target: str
    workspace_id: str
    active_generation: int
    latest_generation: int
    last_snapshot_version: int
    table_counts: dict[str, int]
    content_hash: str


def _json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"$bytes": base64.b64encode(value).decode("ascii")}
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(UTC).replace(tzinfo=None)
        return value.isoformat(timespec="microseconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def _row_hash(rows: dict[str, list[dict[str, Any]]]) -> str:
    digest = hashlib.sha256()
    for table_name in sorted(rows):
        digest.update(table_name.encode("utf-8"))
        payloads = (
            json.dumps(
                {key: _json_value(value) for key, value in row.items()},
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            for row in rows[table_name]
        )
        for payload in sorted(payloads):
            digest.update(payload)
    return digest.hexdigest()


def _read_rows(
    connection: Connection, tables: list[Table], *, skip_ephemeral: bool = False
) -> dict[str, list[dict[str, Any]]]:
    return {
        table.name: (
            []
            if skip_ephemeral and table.name in _EPHEMERAL_TABLES
            else [dict(row._mapping) for row in connection.execute(select(table))]
        )
        for table in tables
    }


def _row_for_target(row: dict[str, Any], *, aware_timestamps: bool) -> dict[str, Any]:
    normalized = dict(row)
    for key, value in row.items():
        if isinstance(value, datetime):
            utc_value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
            normalized[key] = utc_value if aware_timestamps else utc_value.replace(tzinfo=None)
    return normalized


def _validate_target(
    connection: Connection, tables: list[Table], workspace_id: str, *, overwrite: bool
) -> bool:
    names = set(inspect(connection).get_table_names())
    present = [table for table in tables if table.name in names]
    if not present:
        return False
    workspace = next(table for table in tables if table.name == ControlWorkspace.__tablename__)
    identities = list(connection.scalars(select(workspace.c.id))) if workspace.name in names else []
    if not identities:
        if any(connection.scalar(select(1).select_from(table).limit(1)) for table in present):
            raise ConfigurationError("backup target contains incomplete MeldFabric control data")
        return False
    if identities != [workspace_id]:
        raise ConfigurationError("backup target belongs to another MeldFabric workspace")
    if not overwrite:
        raise ConfigurationError(
            "backup target already contains this workspace; explicit overwrite is required"
        )
    return True


def _advance_postgresql_sequences(connection: Connection, tables: list[Table]) -> None:
    if connection.dialect.name != "postgresql":
        return
    for table in tables:
        column = table.autoincrement_column
        if column is None:
            continue
        largest = connection.scalar(select(func.max(column)))
        if largest is None:
            continue
        connection.execute(
            text(
                "SELECT setval(sequence_id, "
                "GREATEST(:largest, pg_sequence_last_value(sequence_id))) "
                "FROM (SELECT CAST(pg_get_serial_sequence(:table_name, :column_name) "
                "AS regclass) AS sequence_id) AS owned_sequence WHERE sequence_id IS NOT NULL"
            ),
            {"largest": largest, "table_name": table.name, "column_name": column.name},
        )


def _engine(spec: ControlDatabaseSpec) -> Engine:
    options = dict(spec.options)
    options.setdefault("pool_pre_ping", True)
    if spec.engine == "sqlite":
        connect_args = dict(options.pop("connect_args", {}))
        connect_args.setdefault("timeout", 30)
        options["connect_args"] = connect_args
    engine = create_engine(spec.sync_url, **options)
    configure_control_timezone(engine)
    return engine


class ControlBackupService:
    def __init__(self, source: Engine, source_spec: ControlDatabaseSpec) -> None:
        self.source = source
        self.source_spec = source_spec

    def backup(
        self,
        target_url: str,
        *,
        target_options: dict[str, Any] | None = None,
        overwrite: bool = False,
    ) -> ControlBackupResult:
        target_spec = ControlDatabaseSpec.resolve(
            target_url,
            state_dir=Path.cwd(),
            options=target_options,
        )
        if target_spec.fingerprint == self.source_spec.fingerprint:
            raise ConfigurationError("backup target must differ from the active control database")
        target = _engine(target_spec)
        try:
            return self._copy(target, target_spec, overwrite=overwrite)
        except ConfigurationError:
            raise
        except (SQLAlchemyError, OSError, ImportError) as exc:
            raise ControlDatabaseUnavailableError(
                "control database backup failed",
                details={
                    "target": target_spec.display,
                    "exception_type": type(exc).__name__,
                },
            ) from exc
        finally:
            target.dispose()

    def _copy(
        self,
        target: Engine,
        target_spec: ControlDatabaseSpec,
        *,
        overwrite: bool,
    ) -> ControlBackupResult:
        tables = [table for metadata in control_metadata() for table in metadata.sorted_tables]
        with self.source.connect() as source_connection:
            if source_connection.dialect.name == "sqlite":
                source_connection.exec_driver_sql("BEGIN")
            else:
                source_connection = source_connection.execution_options(
                    isolation_level="REPEATABLE READ"
                )
            source_revision = control_revision(source_connection)
            rows = _read_rows(source_connection, tables, skip_ephemeral=True)

        workspace_rows = rows[ControlWorkspace.__tablename__]
        if len(workspace_rows) != 1:
            raise ConfigurationError("source control database must contain one workspace")
        workspace = workspace_rows[0]
        workspace_id = str(workspace["id"])
        latest_generation = max(
            int(row["generation"])
            for row in rows[ControlConfigGeneration.__tablename__]
            if str(row["workspace_id"]) == workspace_id
        )
        expected_hash = _row_hash(rows)
        counts = {name: len(values) for name, values in rows.items()}
        backup_id = f"backup_{uuid.uuid4().hex}"
        manifest = next(
            table for table in tables if table.name == ControlBackupManifest.__tablename__
        )
        with target.connect() as target_connection, migration_transaction(target_connection):
            replace = _validate_target(target_connection, tables, workspace_id, overwrite=overwrite)
            if upgrade_locked_schema(target_connection) != source_revision:
                raise ConfigurationError("backup target revision differs from the source")
            if replace:
                for table in reversed(tables):
                    target_connection.execute(delete(table))
            for table in tables:
                values = rows[table.name]
                if values:
                    target_connection.execute(
                        table.insert(),
                        [
                            _row_for_target(
                                row, aware_timestamps=target_connection.dialect.name == "postgresql"
                            )
                            for row in values
                        ],
                    )
            copied = _read_rows(target_connection, tables)
            if counts != {name: len(values) for name, values in copied.items()} or (
                _row_hash(copied) != expected_hash
            ):
                raise ConfigurationError("backup verification failed")
            _advance_postgresql_sequences(target_connection, tables)
            target_connection.execute(
                manifest.insert(),
                {
                    "workspace_id": workspace_id,
                    "backup_id": backup_id,
                    "source_fingerprint": self.source_spec.fingerprint,
                    "active_generation": int(workspace["active_generation"]),
                    "last_snapshot_version": int(workspace["last_snapshot_version"]),
                    "content_hash": expected_hash,
                    "status": "complete",
                },
            )
        return ControlBackupResult(
            backup_id=backup_id,
            target=target_spec.display,
            workspace_id=workspace_id,
            active_generation=int(workspace["active_generation"]),
            latest_generation=latest_generation,
            last_snapshot_version=int(workspace["last_snapshot_version"]),
            table_counts=counts,
            content_hash=expected_hash,
        )
