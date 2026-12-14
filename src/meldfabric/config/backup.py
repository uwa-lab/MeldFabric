"""Verified control backups into an independently configured SQL database."""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import MetaData, Table, delete, func, inspect, select, text, update
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from meldfabric.config.connections import create_control_engine
from meldfabric.config.database import ControlDatabaseSpec
from meldfabric.config.schema import ControlConfigGeneration, ControlWorkspace
from meldfabric.config.sql_types import utc_now
from meldfabric.errors import ConfigurationError, ControlDatabaseUnavailableError
from meldfabric.migrations.control import (
    BACKUP_TABLE,
    control_metadata,
    control_revision,
    migration_transaction,
    owns_control_table,
    stamp_control_schema,
)

_EPHEMERAL_TABLES = {"meldfabric_runtime_instances", "meldfabric_thread_leases"}
_BATCH_SIZE = 500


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
        return value.astimezone(UTC).isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def _row_bytes(row: dict[str, Any]) -> bytes:
    return json.dumps(
        {key: _json_value(value) for key, value in row.items()},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _backup_row(table: Table, row: dict[str, Any]) -> dict[str, Any]:
    if table.name == "meldfabric_agent_runs" and row["status"] == "running":
        row = {**row, "status": "abandoned", "terminal_reason": "CONTROL_BACKUP"}
    elif table.name == "meldfabric_a2a_tasks" and row["state"] in {"submitted", "working"}:
        task = dict(row["task"])
        task["status"] = {"state": "failed", "timestamp": utc_now().isoformat()}
        metadata = dict(task.get("metadata") or {})
        metadata["meldfabric"] = {
            **metadata.get("meldfabric", {}),
            "failureReason": "CONTROL_BACKUP",
        }
        task["metadata"] = metadata
        row = {**row, "state": "failed", "owner_instance_id": None, "task": task}
    return row


def _copy_table(source: Connection, target: Connection, table: Table) -> tuple[int, str]:
    expected = hashlib.sha256()
    count = 0
    statement = select(table).order_by(*table.primary_key.columns)
    if table.name not in _EPHEMERAL_TABLES:
        records = source.execute(statement.execution_options(yield_per=_BATCH_SIZE)).mappings()
        for batch in records.partitions(_BATCH_SIZE):
            rows = [_backup_row(table, dict(row)) for row in batch]
            target.execute(table.insert(), rows)
            for row in rows:
                expected.update(_row_bytes(row))
            count += len(rows)
    actual = hashlib.sha256()
    copied = 0
    records = target.execute(statement.execution_options(yield_per=_BATCH_SIZE)).mappings()
    for copied_row in records:
        actual.update(_row_bytes(dict(copied_row)))
        copied += 1
    if copied != count or actual.digest() != expected.digest():
        raise ConfigurationError("backup verification failed", details={"table": table.name})
    return count, expected.hexdigest()


def _validate_target(
    connection: Connection, metadata: MetaData, workspace_id: str, *, overwrite: bool
) -> set[str]:
    names = {name for name in inspect(connection).get_table_names() if owns_control_table(name)}
    if not names:
        return names
    workspace = metadata.tables[ControlWorkspace.__tablename__]
    manifest = metadata.tables[BACKUP_TABLE]
    identities = list(connection.scalars(select(workspace.c.id))) if workspace.name in names else []
    if not identities and manifest.name in names:
        identities = list(connection.scalars(select(manifest.c.workspace_id)))
    if identities != [workspace_id]:
        raise ConfigurationError("backup target belongs to another or incomplete workspace")
    if not overwrite:
        raise ConfigurationError(
            "backup target already contains this workspace; explicit overwrite is required"
        )
    return names


def _advance_sequences(connection: Connection, tables: list[Table]) -> None:
    if connection.dialect.name != "postgresql":
        return
    for table in tables:
        column = table.autoincrement_column
        if column is None:
            continue
        largest = connection.scalar(select(func.max(column)))
        if largest is not None:
            connection.execute(
                text(
                    "SELECT setval(CAST(pg_get_serial_sequence(:table_name, :column_name) "
                    "AS regclass), :largest)"
                ),
                {"largest": largest, "table_name": table.name, "column_name": column.name},
            )


class ControlBackupService:
    def __init__(self, source: Engine, source_spec: ControlDatabaseSpec) -> None:
        self.source = source
        self.source_spec = source_spec

    def backup(
        self,
        target_url: str | ControlDatabaseSpec,
        *,
        target_options: dict[str, Any] | None = None,
        overwrite: bool = False,
    ) -> ControlBackupResult:
        spec = (
            target_url
            if isinstance(target_url, ControlDatabaseSpec)
            else ControlDatabaseSpec.resolve(
                target_url, state_dir=self.source_spec.state_dir, options=target_options
            )
        )
        if spec.fingerprint == self.source_spec.fingerprint:
            raise ConfigurationError("backup target must differ from the active control database")
        target = create_control_engine(spec)
        try:
            return self._copy(target, spec, overwrite=overwrite)
        except SQLAlchemyError as exc:
            raise ControlDatabaseUnavailableError(
                "control database backup failed",
                details={"target": spec.display, "exception_type": type(exc).__name__},
            ) from exc
        finally:
            target.dispose()

    def _copy(
        self, target: Engine, spec: ControlDatabaseSpec, *, overwrite: bool
    ) -> ControlBackupResult:
        metadata = control_metadata()
        tables = [table for table in metadata.sorted_tables if table.name != BACKUP_TABLE]
        manifest = metadata.tables[BACKUP_TABLE]
        backup_id = f"backup_{uuid.uuid4().hex}"
        with self.source.connect() as source:
            if source.dialect.name == "sqlite":
                source.exec_driver_sql("BEGIN")
            else:
                source = source.execution_options(isolation_level="REPEATABLE READ")
            revision = control_revision(source)
            workspace_rows = source.execute(select(ControlWorkspace)).mappings().all()
            if len(workspace_rows) != 1:
                raise ConfigurationError("source control database must contain one workspace")
            workspace = workspace_rows[0]
            workspace_id = str(workspace["id"])
            latest = source.scalar(
                select(func.max(ControlConfigGeneration.generation)).where(
                    ControlConfigGeneration.workspace_id == workspace_id
                )
            )
            with target.connect() as destination, migration_transaction(destination):
                names = _validate_target(destination, metadata, workspace_id, overwrite=overwrite)
                manifest.create(destination, checkfirst=True)
                destination.execute(delete(manifest))
                destination.execute(
                    manifest.insert().values(
                        workspace_id=workspace_id,
                        backup_id=backup_id,
                        source_fingerprint=self.source_spec.fingerprint,
                        schema_revision=revision,
                        active_generation=workspace["active_generation"],
                        last_snapshot_version=workspace["last_snapshot_version"],
                        content_hash="",
                        status="in_progress",
                    )
                )
                if destination.dialect.name == "mysql":
                    # The named database lock survives commits and DDL. Preserve
                    # this marker if table replacement is interrupted.
                    destination.commit()
                replaced = MetaData()
                drop_names = names - {BACKUP_TABLE}
                if drop_names:
                    replaced.reflect(bind=destination, only=sorted(drop_names))
                    replaced.drop_all(destination)
                metadata.create_all(destination)
                counts = {}
                digest = hashlib.sha256()
                for table in tables:
                    count, checksum = _copy_table(source, destination, table)
                    counts[table.name] = count
                    digest.update(f"{table.name}:{count}:{checksum}\n".encode())
                _advance_sequences(destination, tables)
                stamp_control_schema(destination)
                destination.execute(
                    update(manifest)
                    .where(manifest.c.workspace_id == workspace_id)
                    .values(content_hash=digest.hexdigest(), status="complete")
                )
        return ControlBackupResult(
            backup_id=backup_id,
            target=spec.display,
            workspace_id=workspace_id,
            active_generation=int(workspace["active_generation"]),
            latest_generation=int(latest or 0),
            last_snapshot_version=int(workspace["last_snapshot_version"]),
            table_counts=counts,
            content_hash=digest.hexdigest(),
        )
