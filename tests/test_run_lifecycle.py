from __future__ import annotations

import asyncio
from contextvars import copy_context

import pytest
from sqlalchemy.exc import OperationalError

from meldfabric.agents.concurrency import KeyedAsyncLock
from meldfabric.agents.types import NativeExecutionResult
from meldfabric.errors import (
    ControlDatabaseUnavailableError,
    RunCancelledError,
    RunConflictError,
    RunLeaseLostError,
    ThreadBusyError,
)
from meldfabric.storage.strands import SQLStorage
from tests.support.strands_model import ScriptedModelAdapter, ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit


class BlockingModel(ScriptedStrandsModel):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def stream(self, *args, **kwargs):
        self.started.set()
        await self.release.wait()
        async for event in super().stream(*args, **kwargs):
            yield event


def start_inference(kit, name: str):
    return asyncio.create_task(
        kit.agent_runtime.invoke(
            "endpoint_agent",
            [{"role": "user", "content": "hello"}],
            user_id="user",
            thread_id=name,
        )
    )


@pytest.mark.asyncio
async def test_blocked_worker_poll_does_not_delay_inference_or_lease_renewal(tmp_path, monkeypatch):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    model = BlockingModel()
    await configure_strands_workspace(kit, model, include_orchestrations=False)
    coordinator = kit.agent_runtime.coordinator
    coordinator.poll_seconds = coordinator.renewal_seconds = 0.02
    entered, renewed, release_poll = asyncio.Event(), asyncio.Event(), asyncio.Event()
    async with kit._runtime_lifespan():
        repository = kit.storage.system
        renew = repository.renew_thread_leases

        async def stalled_poll(owner):
            entered.set()
            await release_poll.wait()
            return set()

        async def observe_renewal(owner, leases, **kwargs):
            result = await renew(owner, leases, **kwargs)
            if len(result) == 4:
                renewed.set()
            return result

        monkeypatch.setattr(repository, "cancellation_requests", stalled_poll)
        monkeypatch.setattr(repository, "renew_thread_leases", observe_renewal)
        tasks = [start_inference(kit, str(i)) for i in range(4)]
        try:
            async with asyncio.timeout(5):
                await entered.wait()
                await renewed.wait()
                model.release.set()
                await asyncio.gather(*tasks)
                assert not coordinator.active
                assert not (await repository.runtime_coordination_status())["active_leases"]
        finally:
            release_poll.set()
            model.release.set()
            await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_worker_batch_cancels_only_the_selected_remote_run(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    model = BlockingModel()
    await configure_strands_workspace(kit, model, include_orchestrations=False)
    other = prepare_test_kit(state_dir=tmp_path)
    other.model_adapters.register(ScriptedModelAdapter(ScriptedStrandsModel()))
    kit.agent_runtime.coordinator.poll_seconds = 0.03
    async with kit._runtime_lifespan(), other._runtime_lifespan(), asyncio.timeout(8):
        target = start_inference(kit, "target")
        await model.started.wait()
        sibling = start_inference(kit, "sibling")
        try:
            control = kit.agent_runtime.coordinator.active["endpoint_agent", "user", "target"]
            await other.agent_runtime.cancel_run(
                control.run_id, endpoint_id="endpoint_agent", user_id="user", thread_id="target"
            )
            with pytest.raises(RunCancelledError):
                await target
            assert not sibling.done()
            model.release.set()
            await sibling
            await start_inference(kit, "target")
            assert not kit.agent_runtime.active_run_count
        finally:
            model.release.set()
            await asyncio.gather(target, sibling, return_exceptions=True)


@pytest.mark.asyncio
async def test_lease_deadline_is_independent_of_blocked_database(tmp_path, monkeypatch):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    model = BlockingModel()
    await configure_strands_workspace(kit, model, include_orchestrations=False)
    coordinator = kit.agent_runtime.coordinator
    coordinator.renewal_seconds = 0.02
    coordinator.abort_margin_seconds = coordinator.ttl_seconds - 0.5
    blocked = asyncio.Event()
    async with kit._runtime_lifespan(), asyncio.timeout(4):

        async def stall(*args, **kwargs):
            blocked.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(kit.storage.system, "renew_thread_leases", stall)
        task = start_inference(kit, "guarded")
        await blocked.wait()
        with pytest.raises(RunLeaseLostError):
            await task
        assert not coordinator.active


@pytest.mark.asyncio
async def test_keyed_lock_serializes_one_key_without_blocking_other_keys() -> None:
    locks: KeyedAsyncLock[str] = KeyedAsyncLock()
    first_entered = asyncio.Event()
    release_first = asyncio.Event()
    same_key_entered = asyncio.Event()
    other_key_entered = asyncio.Event()

    async def first() -> None:
        async with locks.hold("thread-a"):
            first_entered.set()
            await release_first.wait()

    async def same_key() -> None:
        async with locks.hold("thread-a"):
            same_key_entered.set()

    async def other_key() -> None:
        async with locks.hold("thread-b"):
            other_key_entered.set()

    first_task = asyncio.create_task(first())
    await first_entered.wait()
    same_task = asyncio.create_task(same_key())
    other_task = asyncio.create_task(other_key())

    await asyncio.wait_for(other_key_entered.wait(), timeout=1)
    assert not same_key_entered.is_set()

    release_first.set()
    await asyncio.gather(first_task, same_task, other_task)
    assert same_key_entered.is_set()


@pytest.mark.asyncio
async def test_runtime_state_lookup_for_one_thread_does_not_block_another(
    tmp_path, monkeypatch
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    first_lookup_started = asyncio.Event()
    release_first_lookup = asyncio.Event()

    class PausedRunRepository:
        async def get_paused_agent_run(self, *, external_thread_id: str, **_kwargs):
            if external_thread_id == "thread-a":
                first_lookup_started.set()
                await release_first_lookup.wait()
            return None

    repository = PausedRunRepository()

    async def control_repository(_config):
        return repository

    monkeypatch.setattr(kit.storage, "control_repository", control_repository)

    first = asyncio.create_task(
        kit.agent_runtime.pending_run(
            endpoint_id="endpoint-agent",
            user_id="user-one",
            thread_id="thread-a",
        )
    )
    await asyncio.wait_for(first_lookup_started.wait(), timeout=1)

    second_pending = await asyncio.wait_for(
        kit.agent_runtime.pending_run(
            endpoint_id="endpoint-agent",
            user_id="user-one",
            thread_id="thread-b",
        ),
        timeout=1,
    )
    assert second_pending is None

    release_first_lookup.set()
    assert await first is None


@pytest.mark.asyncio
async def test_two_pods_reject_the_later_run_for_the_same_thread(tmp_path) -> None:
    first_model = BlockingModel()
    first = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    await configure_strands_workspace(first, first_model, include_orchestrations=False)
    second = prepare_test_kit(state_dir=tmp_path)
    second.model_adapters.register(ScriptedModelAdapter(ScriptedStrandsModel()))

    await first.storage.initialize(first.runtime_config)
    await first.persistence.initialize(first.runtime_config)
    await second.storage.initialize(second.runtime_config)
    await second.persistence.initialize(second.runtime_config)

    async def consume_first() -> None:
        async for _event in first.agent_runtime.stream(
            "endpoint_agent",
            {"messages": [{"role": "user", "content": "hold"}]},
            user_id="same-user",
            thread_id="same-thread",
            run_id="run-first",
        ):
            pass

    task = asyncio.create_task(consume_first())
    await asyncio.wait_for(first_model.started.wait(), timeout=2)
    try:
        with pytest.raises(ThreadBusyError):
            async for _event in second.agent_runtime.stream(
                "endpoint_agent",
                {"messages": [{"role": "user", "content": "later"}]},
                user_id="same-user",
                thread_id="same-thread",
                run_id="run-second",
            ):
                pass
    finally:
        first_model.release.set()
        await asyncio.wait_for(task, timeout=2)
        await first.persistence.close()
        await first.storage.close()
        await second.persistence.close()
        await second.storage.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("lease_held", [True, False])
async def test_runtime_yields_result_only_after_terminal_write(
    tmp_path, monkeypatch, lease_held: bool
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    await configure_strands_workspace(kit, ScriptedStrandsModel(), include_orchestrations=False)
    terminal_saved = False
    received_result = False
    async with kit._runtime_lifespan():
        repository = await kit.storage.control_repository(kit.runtime_config)
        finish = repository.finish_agent_run

        async def record(*args, **kwargs) -> bool:
            nonlocal terminal_saved
            if not lease_held:
                await repository.release_thread_lease(kwargs["lease"])
            terminal_saved = await finish(*args, **kwargs)
            return terminal_saved

        monkeypatch.setattr(repository, "finish_agent_run", record)

        async def consume() -> None:
            nonlocal received_result
            async for event in kit.agent_runtime.stream(
                "endpoint_agent",
                {"messages": [{"role": "user", "content": "hello"}]},
                user_id="user-one",
                thread_id="thread-1",
                run_id="run-1",
            ):
                if isinstance(event, NativeExecutionResult):
                    received_result = True
                    assert terminal_saved

        if lease_held:
            await consume()
        else:
            with pytest.raises(RunLeaseLostError):
                await consume()
    assert received_result is lease_held


@pytest.mark.asyncio
async def test_old_producer_cannot_write_to_session_after_handoff(tmp_path):
    contexts = []

    def capture(*args):
        contexts.append(copy_context())
        return "ok"

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    await configure_strands_workspace(
        kit, ScriptedStrandsModel(capture), include_orchestrations=False
    )
    async with kit._runtime_lifespan():
        await start_inference(kit, "writer")
        storage = SQLStorage(kit.storage.system.database, namespace="test")
        await storage.write("session", b"new")
        with pytest.raises(RunLeaseLostError):
            await contexts[0].run(asyncio.create_task, storage.write("session", b"stale"))
        assert await storage.read("session") == b"new"


@pytest.mark.asyncio
@pytest.mark.parametrize("error_code", [1213, 2006])
async def test_retry_only_a_rolled_back_admission(tmp_path, monkeypatch, error_code):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    model = ScriptedStrandsModel()
    await configure_strands_workspace(kit, model, include_orchestrations=False)
    async with kit._runtime_lifespan():
        repository = kit.storage.system
        claim = repository._claim
        attempts = 0

        async def fail_once(*args, **kwargs):
            nonlocal attempts
            lease = await claim(*args, **kwargs)
            attempts += 1
            if attempts == 1:
                raise OperationalError("insert", {}, Exception(error_code, "server error"))
            return lease

        monkeypatch.setattr(repository, "_claim", fail_once)
        if error_code == 1213:
            await start_inference(kit, "retry")
            assert attempts == 2
        else:
            with pytest.raises(ControlDatabaseUnavailableError):
                await start_inference(kit, "retry")
            assert attempts == 1
            assert not model.calls
            await start_inference(kit, "retry")
        assert len(model.calls) == 1


@pytest.mark.asyncio
async def test_consumer_disconnect_releases_run_and_lease(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    model = BlockingModel()
    await configure_strands_workspace(kit, model, include_orchestrations=False)
    async with kit._runtime_lifespan(), asyncio.timeout(5):
        pending = start_inference(kit, "disconnect")
        await model.started.wait()
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert not kit.agent_runtime.active_run_count
        model.release.set()
        await start_inference(kit, "disconnect")


@pytest.mark.asyncio
async def test_cancel_without_thread_checks_other_workers_before_signalling(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    model = BlockingModel()
    await configure_strands_workspace(kit, model, include_orchestrations=False)
    async with kit._runtime_lifespan(), asyncio.timeout(6):
        task = start_inference(kit, "local")
        await model.started.wait()
        entry = kit.agent_runtime.coordinator.active["endpoint_agent", "user", "local"]
        repository = kit.storage.system
        try:
            lease, other = await repository.admit_run(
                workspace_id=kit.runtime_config.workspace.id,
                agent_id="endpoint_agent",
                user_id="user",
                external_thread_id="remote",
                owner_instance_id="another-worker",
                run_id=entry.run_id,
                config_generation=entry.record.config_generation,
                ttl_seconds=45,
                session_database_ref=None,
                memory_database_ref=None,
                resume_record_id=None,
            )
            with pytest.raises(RunConflictError, match="ambiguous"):
                await kit.agent_runtime.cancel_run(
                    entry.run_id, endpoint_id="endpoint_agent", user_id="user"
                )
            assert not entry.cancel_requested
            assert not await repository.cancellation_requests("another-worker")
            assert not await repository.finish_agent_run(other.id, status="cancelled")
            assert await repository.finish_agent_run(other.id, status="completed", lease=lease)
            await kit.agent_runtime.cancel_run(
                entry.run_id, endpoint_id="endpoint_agent", user_id="user", thread_id="local"
            )
            with pytest.raises(RunCancelledError):
                await task
        finally:
            model.release.set()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_remote_cancel_wins_between_last_poll_and_completion(tmp_path, monkeypatch):
    kit = prepare_test_kit(state_dir=tmp_path)
    await configure_strands_workspace(kit, ScriptedStrandsModel(), include_orchestrations=False)
    other = prepare_test_kit(state_dir=tmp_path)
    async with kit._runtime_lifespan(), other._runtime_lifespan():
        repository = kit.storage.system
        finish = repository.finish_agent_run

        async def cancel_first(record_id, **kwargs):
            assert kwargs["status"] == "completed"
            lease = kwargs["lease"]
            await other.agent_runtime.cancel_run(
                lease.run_id,
                endpoint_id=lease.agent_id,
                user_id=lease.user_id,
                thread_id=lease.thread_id,
            )
            outcome = await finish(record_id, **kwargs)
            assert outcome == "cancelled"
            return outcome

        monkeypatch.setattr(repository, "finish_agent_run", cancel_first)
        with pytest.raises(RunCancelledError):
            await start_inference(kit, "late-cancel")
        assert not (await repository.runtime_coordination_status())["active_leases"]


@pytest.mark.asyncio
async def test_failed_lease_batch_does_not_skip_other_batches(tmp_path, monkeypatch):
    kit = prepare_test_kit(state_dir=tmp_path)
    model = BlockingModel()
    await configure_strands_workspace(kit, model, include_orchestrations=False)
    coordinator = kit.agent_runtime.coordinator
    coordinator.batch_size = 1
    async with kit._runtime_lifespan(), asyncio.timeout(5):
        tasks = [start_inference(kit, str(n)) for n in range(2)]
        try:
            while len(coordinator.active) != 2:
                await asyncio.sleep(0.01)
            repository = kit.storage.system
            renew = repository.renew_thread_leases
            first, second = coordinator.active.values()
            deadlines = first.deadline, second.deadline

            async def fail_first(owner, leases, **kwargs):
                if leases[0] == first.lease:
                    raise ControlDatabaseUnavailableError("one failed batch")
                return await renew(owner, leases, **kwargs)

            monkeypatch.setattr(repository, "renew_thread_leases", fail_first)
            await coordinator._renew(repository)
            assert first.deadline is deadlines[0]
            assert second.deadline is not deadlines[1]
        finally:
            model.release.set()
            await asyncio.gather(*tasks)
