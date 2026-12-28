"""Exercise Strands callbacks, revision ownership and transaction boundaries."""

from __future__ import annotations

import asyncio
import threading

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import event, text
from strands import Agent
from strands.session import SnapshotSessionManager

from meldfabric.config.database import ControlDatabaseSpec
from meldfabric.config.defaults import create_default_config
from meldfabric.config.models import SessionManagerConfig
from meldfabric.errors import AgentStorageUnavailableError, RunLeaseLostError
from meldfabric.storage import PersistenceManager, SQLMemoryStore
from meldfabric.storage.database import run_write_guard
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit


@pytest_asyncio.fixture
async def agent_store(tmp_path):
    spec = ControlDatabaseSpec.resolve(
        "sqlite:///agent.db", state_dir=tmp_path, options={"pool_size": 2, "max_overflow": 0}
    )
    manager = PersistenceManager(config_dir=tmp_path, agent_database=spec)
    config = create_default_config()
    ref = config.default_database_ref
    try:
        await manager.initialize(config)
        yield await manager.strands_storage_for_database(config, ref)
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_strands_sync_bridge_and_async_callbacks_share_a_bounded_pool(agent_store):
    db = agent_store.database
    loops = set()
    connections = set()

    @event.listens_for(db.engine.sync_engine, "checkout")
    def observe(connection, record, proxy):
        loops.add(asyncio.get_running_loop())
        connections.add(connection)

    def build():
        manager = SnapshotSessionManager(session_id="sync", storage=agent_store)
        return Agent(
            model=ScriptedStrandsModel(), session_manager=manager, callback_handler=None
        ), manager

    agent, manager = await asyncio.to_thread(build)
    try:
        # Like the native context-overflow path, the caller synchronously waits for
        # a temporary Strands loop while the storage loop must remain available.
        manager.sync_agent(agent)
        await agent.invoke_async("first")
    finally:
        await agent.shutdown_async()

    async def use_storage(index):
        store = SQLMemoryStore(db, namespace="memory", scope_key=str(index), schema_ready=True)
        await store.add(f"fact {index}")
        await agent_store.write(f"session/{index}", str(index).encode())
        assert (await store.search("fact"))[0].content == f"fact {index}"
        assert await agent_store.read(f"session/{index}") == str(index).encode()

    await asyncio.gather(*(use_storage(i) for i in range(16)))
    assert len(loops) == 1 and asyncio.get_running_loop() not in loops
    assert len(connections) <= 2
    assert db.engine.pool.checkedout() == 0


@pytest.mark.asyncio
async def test_cancel_waits_for_remote_rollback_and_preserves_write_guard(agent_store):
    db = agent_store.database
    await agent_store.write("saved", b"original")
    started, cleaning, release = threading.Event(), threading.Event(), threading.Event()

    async def pending(session):
        await session.execute(text("DELETE FROM meldfabric_strands_storage"))
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaning.set()
            assert await asyncio.to_thread(release.wait, 5)

    task = asyncio.create_task(db.write(pending))
    try:
        assert await asyncio.to_thread(started.wait, 3)
        task.cancel()
        assert await asyncio.to_thread(cleaning.wait, 3)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert db.engine.pool.checkedout() == 0

    checks = 0

    def expire_after_flush():
        nonlocal checks
        checks += 1
        if checks > 1:
            raise RunLeaseLostError("expired")

    token = run_write_guard.set(expire_after_flush)
    try:
        with pytest.raises(RunLeaseLostError):
            await agent_store.write("saved", b"stale")
    finally:
        run_write_guard.reset(token)
    assert await agent_store.read("saved") == b"original"


@pytest.mark.asyncio
async def test_pool_retirement_drains_existing_work_even_if_caller_disconnects(agent_store):
    db = agent_store.database
    started, release, closed = threading.Event(), threading.Event(), threading.Event()

    @event.listens_for(db.engine.sync_engine, "close")
    def on_close(connection, record):
        closed.set()

    async def hold(session):
        await session.execute(text("SELECT 1"))
        started.set()
        assert await asyncio.to_thread(release.wait, 5)

    pending = asyncio.create_task(db.read(hold))
    try:
        assert await asyncio.to_thread(started.wait, 3)
        retiring = asyncio.create_task(db.close())
        await asyncio.sleep(0)
        with pytest.raises(AgentStorageUnavailableError):
            await agent_store.read("late")
        retiring.cancel()
        await asyncio.sleep(0)
        assert not retiring.done()
    finally:
        release.set()
        await pending
    with pytest.raises(asyncio.CancelledError):
        await retiring
    assert closed.is_set()


@pytest.mark.asyncio
async def test_pool_timeout_is_a_recoverable_service_error(tmp_path):
    kit = prepare_test_kit(
        state_dir=tmp_path,
        agent_db="sqlite:///agent.db",
        database_options={"pool_size": 1, "max_overflow": 0, "pool_timeout": 0.25},
    )
    model = ScriptedStrandsModel()
    wk = await configure_strands_workspace(kit, model, include_orchestrations=False)
    app = kit.create_app()
    async with app.router.lifespan_context(app):
        agent = wk["agents"][0]
        agent.session_manager = SessionManagerConfig(database_ref=kit.config.default_database_ref)
        loaded = await kit.apatch_config({"agents": [agent.model_dump(mode="json")]})
        await kit.aapply_latest_config(expected_generation=loaded.config.config_generation)
        db = kit.persistence.current.strands_databases[kit.config.default_database_ref]
        key = await kit.storage.secrets.create_inbound_key(
            kind="agent_api", agent_id="endpoint_agent", scopes=["invoke"]
        )
        started, release = threading.Event(), threading.Event()

        async def hold(session):
            await session.execute(text("SELECT 1"))
            started.set()
            assert await asyncio.to_thread(release.wait, 10)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Authorization": f"Bearer {key.value}"},
        ) as client:

            async def invoke():
                return await client.post(
                    "/api/invoke",
                    json={
                        "user_id": "one",
                        "thread_id": "thread",
                        "messages": [{"role": "user", "content": "hello"}],
                    },
                )

            held = asyncio.create_task(db.read(hold))
            try:
                assert await asyncio.to_thread(started.wait, 3)
                response = await invoke()
                assert response.status_code == 503, response.text
                assert response.json()["error"]["code"] == AgentStorageUnavailableError.code
                assert not model.calls
            finally:
                release.set()
                await held
            assert (await invoke()).status_code == 200
            assert len(model.calls) == 1
