"""Run control-database migrations and configuration transfers on server databases."""

from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.engine import make_url

from meldfabric.migrations.control import (
    control_revision,
    migration_config,
    upgrade_control_schema,
)
from tests.support.workspace import prepare_test_kit
from tests.test_management_api import auth, catalog_digest, generation

SERVER_DATABASES = ["MELDFABRIC_TEST_POSTGRES", "MELDFABRIC_TEST_MYSQL"]


@pytest.fixture(params=SERVER_DATABASES)
def server_database(request, tmp_path):
    if request.param is None:
        database = create_engine(f"sqlite:///{tmp_path / 'control.db'}")
        try:
            yield database
        finally:
            database.dispose()
        return
    raw = os.getenv(request.param)
    if not raw:
        pytest.skip(f"{request.param} is not configured")
    name = f"meldfabric_test_{uuid4().hex[:16]}"
    url = make_url(raw)
    server = create_engine(url, isolation_level="AUTOCOMMIT")
    database = create_engine(url.set(database=name))
    try:
        with server.connect() as connection:
            connection.exec_driver_sql(f"CREATE DATABASE {name}")
        yield database
    finally:
        database.dispose()
        with server.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")
        server.dispose()


def test_control_migration_serializes_competing_server_connections(server_database) -> None:
    def migrate(_worker: int) -> str:
        with server_database.connect() as connection:
            return upgrade_control_schema(connection)

    with ThreadPoolExecutor(max_workers=2) as workers:
        revisions = list(workers.map(migrate, range(2)))
    with server_database.connect() as connection:
        assert revisions == [control_revision(connection)] * 2
        command.check(migration_config(connection))


@pytest.fixture
def agent_database_target(request, server_database):
    base_url = server_database.url
    separate_service = request.param is not None
    if separate_service:
        raw = os.getenv(request.param)
        if not raw:
            pytest.skip(f"{request.param} is not configured")
        base_url = make_url(raw)
    name = f"{server_database.url.database}_agent"
    admin = create_engine(base_url, isolation_level="AUTOCOMMIT")
    database = create_engine(base_url.set(database=name))
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f"CREATE DATABASE {name}")
        yield database, separate_service
    finally:
        database.dispose()
        with admin.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")
        admin.dispose()


@pytest.mark.parametrize(
    ("server_database", "agent_database_target"),
    [
        ("MELDFABRIC_TEST_POSTGRES", None),
        ("MELDFABRIC_TEST_MYSQL", None),
        ("MELDFABRIC_TEST_POSTGRES", "MELDFABRIC_TEST_MYSQL"),
    ],
    indirect=True,
    ids=["postgresql", "mysql", "postgresql-system-mysql-agent"],
)
def test_system_and_agent_storage_use_separate_databases(
    server_database, agent_database_target, tmp_path
) -> None:
    agent_database, separate_service = agent_database_target
    kit = prepare_test_kit(
        system_db=server_database.url.render_as_string(hide_password=False),
        agent_db=agent_database.url.render_as_string(hide_password=False)
        if separate_service
        else None,
        database_options={"pool_size": 1, "max_overflow": 0},
        state_dir=tmp_path,
        admin_key="test-admin-key",
    )
    with TestClient(kit.create_app()) as client:
        settings = client.get("/admin/system/database", headers=auth()).json()
        assert settings["system_db"]["name"] == server_database.url.database
        assert settings["agent_db"]["name"] == agent_database.url.database
        if separate_service:
            assert settings["service"] is None
            assert settings["system_db"]["engine"] == "postgresql"
            assert settings["agent_db"]["engine"] == "mysql"
            assert settings["system_db"]["address"].startswith("postgresql://")
            assert settings["agent_db"]["address"].startswith("mysql://")
        else:
            assert settings["service"]["engine"] == server_database.url.get_backend_name()
        for target in ("system_db", "agent_db"):
            response = client.post(
                "/admin/system/database/test", headers=auth(), json={"target": target}
            )
            assert response.json()["reachable"] is True
        response = client.post(
            "/admin/agents",
            headers=auth(),
            json={
                "resource": {"name": "server_agent", "session_manager": {}, "memory_manager": {}},
                "expected_generation": generation(client),
                "expected_catalog_digest": catalog_digest(client),
            },
        )
        assert response.status_code == 200, response.text
        applied = client.post(
            "/admin/runtime/apply",
            headers=auth(),
            json={
                "expected_generation": generation(client),
                "expected_catalog_digest": catalog_digest(client),
            },
        )
        assert applied.status_code == 200, applied.text
        storage = kit.persistence.current.strands_storages[kit.runtime_config.default_database_ref]
        connections = set()

        @event.listens_for(storage.database.engine.sync_engine, "checkout")
        def observe(connection, record, proxy):
            connections.add(connection)

        def round_trip(index):
            key = f"server-session-{index}"
            asyncio.run(storage.write(key, key.encode()))
            assert asyncio.run(storage.read(key)) == key.encode()

        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(round_trip, range(8)))
        assert len(connections) == 1
        system_tables = set(inspect(server_database).get_table_names())
        agent_tables = set(inspect(agent_database).get_table_names())
        strands_tables = {"meldfabric_strands_storage", "meldfabric_strands_memory"}
        assert "meldfabric_control_workspaces" in system_tables
        assert "meldfabric_control_workspaces" not in agent_tables
        assert not system_tables & strands_tables
        assert strands_tables <= agent_tables


def test_server_database_retries_an_interrupted_baseline(server_database) -> None:
    created = 0

    def interrupt(connection, cursor, statement, *_args):
        nonlocal created
        if statement.lstrip().startswith("CREATE TABLE meldfabric_"):
            created += 1
            if created == 4:
                raise RuntimeError("injected baseline interruption")

    event.listen(server_database, "before_cursor_execute", interrupt)
    try:
        with (
            server_database.connect() as connection,
            pytest.raises(RuntimeError, match="injected"),
        ):
            upgrade_control_schema(connection)
    finally:
        event.remove(server_database, "before_cursor_execute", interrupt)
    with server_database.connect() as connection:
        assert upgrade_control_schema(connection) == control_revision(connection)
        command.check(migration_config(connection))


def test_import_from_sqlite_on_server_database(server_database, tmp_path) -> None:
    local = prepare_test_kit(state_dir=tmp_path / "local", admin_key="test-admin-key")
    with TestClient(local.create_app(), headers=auth()) as client:
        exported = client.post(
            "/admin/config/export",
            json={
                "generation": generation(client),
                "admin_key": "test-admin-key",
            },
        ).json()
    target = prepare_test_kit(
        system_db=server_database.url.render_as_string(hide_password=False),
        state_dir=tmp_path / "server",
        admin_key="test-admin-key",
    )
    with TestClient(target.create_app(), headers=auth()) as client:
        result = client.post(
            "/admin/config/import",
            json={
                **exported,
                "expected_generation": generation(client),
                "expected_catalog_digest": catalog_digest(client),
                "apply": True,
            },
        )
        assert result.json()["applied"]
        assert target.config.workspace.id != local.config.workspace.id


@pytest.mark.asyncio
async def test_concurrent_run_transactions_on_default_isolation(server_database, tmp_path):
    """Exercise the real drivers and default isolation, including MySQL next-key locks."""
    import asyncio

    from meldfabric.config.database import ControlDatabaseSpec
    from meldfabric.errors import ThreadBusyError
    from meldfabric.storage import AsyncDatabase, SystemRepository

    with server_database.connect() as conn:
        upgrade_control_schema(conn)
    database = AsyncDatabase(ControlDatabaseSpec.resolve(server_database.url, state_dir=tmp_path))
    repository = SystemRepository(database)

    async def admit(thread, run):
        return await repository.admit_run(
            workspace_id="workspace",
            agent_id="endpoint",
            user_id="user",
            external_thread_id=thread,
            owner_instance_id="worker",
            run_id=run,
            ttl_seconds=45,
            config_generation=1,
            session_database_ref=None,
            memory_database_ref=None,
            resume_record_id=None,
        )

    async def complete(pair):
        lease, record = pair
        outcome = await repository.finish_agent_run(record.id, status="completed", lease=lease)
        assert outcome == ("cancelled" if record.run_id == "3" else "completed")

    try:
        async with asyncio.timeout(20):
            active = await asyncio.gather(*(admit(str(i), str(i)) for i in range(100)))
            with pytest.raises(ThreadBusyError):
                await admit("1", "another")
            leases = [lease for lease, _ in active]
            assert await repository.renew_thread_leases("worker", leases, ttl_seconds=45) == {
                lease.id for lease in leases
            }
            assert (
                await repository.request_run_cancellation(
                    workspace_id="workspace", agent_id="endpoint", run_id="3"
                )
                == 1
            )
            assert await repository.cancellation_requests("worker") == {active[3][1].id}
            await asyncio.gather(*(complete(pair) for pair in active))
            assert not (await repository.runtime_coordination_status())["active_leases"]
    finally:
        await database.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("server_database", [None, *SERVER_DATABASES], indirect=True)
async def test_exact_thread_identity_and_concurrent_memory(server_database, tmp_path):
    import asyncio

    from meldfabric.config.database import ControlDatabaseSpec
    from meldfabric.storage import AsyncDatabase, SystemRepository
    from meldfabric.storage.memory import SQLMemoryStore
    from meldfabric.storage.schema import AgentRunRecord

    with server_database.connect() as conn:
        upgrade_control_schema(conn)
    database = AsyncDatabase(ControlDatabaseSpec.resolve(server_database.url, state_dir=tmp_path))
    repository = SystemRepository(database)
    scope = dict(workspace_id="workspace", agent_id="endpoint", external_thread_id="chat")

    async def admit(user, ttl=45):
        return await repository.admit_run(
            **scope,
            user_id=user,
            owner_instance_id="worker",
            run_id="Run",
            ttl_seconds=ttl,
            config_generation=1,
            session_database_ref="sessions",
            memory_database_ref=None,
            resume_record_id=None,
        )

    try:
        lease, first = await admit("Alice")
        assert (
            await repository.finish_agent_run(
                first.id, status="interrupted", lease=lease, interrupt_ids=["approval"]
            )
            == "interrupted"
        )
        assert await repository.get_paused_agent_run(**scope, user_id="alice") is None
        lease, second = await admit("alice")
        assert first.internal_thread_id != second.internal_thread_id
        assert not await repository.request_run_cancellation(**scope, run_id="run")
        assert not await repository.request_run_cancellation(
            workspace_id="workspace", agent_id="endpoint", user_id="álice", run_id="Run"
        )
        _, expired = await admit("álice", ttl=0)
        assert await repository.request_run_cancellation(**scope, user_id="álice", run_id="Run")
        assert (await repository.cleanup_expired_runtime_state())["runs"] == 1
        async with database.session() as session:
            assert (await session.get(AgentRunRecord, expired.id)).status == "cancelled"
        assert (
            await repository.finish_agent_run(second.id, status="completed", lease=lease)
            == "completed"
        )
        assert (await repository.get_paused_agent_run(**scope, user_id="Alice")).id == first.id

        memory = SQLMemoryStore(database, namespace="test", scope_key="Alice")
        await memory.initialize()
        keys = await asyncio.gather(*(memory.add("same fact", {"index": n}) for n in range(12)))
        assert len(set(keys)) == 1
        await memory.add("same fact", {"index": 42})
        entries = await memory.search("fact")
        assert len(entries) == 1 and entries[0].metadata["index"] == 42
    finally:
        await database.close()
