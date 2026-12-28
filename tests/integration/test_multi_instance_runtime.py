"""Exercise runtime coordination in two independent MeldFabric processes."""

from __future__ import annotations

import asyncio
import multiprocessing
import sqlite3
from contextlib import closing

from meldfabric.config.database import ControlDatabaseSpec
from meldfabric.errors import ThreadBusyError
from tests.support.workspace import prepare_test_kit


def _worker(state_dir, worker_id, barrier, results) -> None:
    barrier.wait()
    kit = prepare_test_kit(state_dir=state_dir)
    runtime = kit.agent_runtime
    runtime.maintenance_interval_seconds = 0.05

    async def run() -> None:
        async with kit._runtime_lifespan():
            initial = kit.runtime_config.config_generation
            await asyncio.to_thread(barrier.wait)
            try:
                async with runtime._exclusive_thread(
                    kit.config.workspace.id,
                    "agent-shared",
                    "user-shared",
                    "thread-shared",
                    run_id=f"run-worker-{worker_id}",
                ) as lease:
                    assert lease.fencing_token == 1
                    # Hold the lease until the other process has actually been rejected.
                    await asyncio.to_thread(barrier.wait)
            except ThreadBusyError as exc:
                assert exc.code == "THREAD_BUSY"
                await asyncio.to_thread(barrier.wait)
                async with asyncio.timeout(15):
                    while kit.runtime_config.config_generation == initial:
                        await asyncio.sleep(0.05)
                results.put(("adopted", kit.runtime_config.config_generation))
            else:
                saved = await kit.apatch_config({"workspace": {"name": "Published by peer"}})
                generation = saved.config.config_generation
                await kit.aapply_latest_config(expected_generation=generation)
                assert kit.runtime_config.config_generation == generation > initial
                results.put(("published", generation))

    asyncio.run(run())


def test_multi_instance_runtime_coordination(tmp_path) -> None:
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2, timeout=20)
    results = context.Queue()
    processes = [
        context.Process(target=_worker, args=(tmp_path, worker_id, barrier, results))
        for worker_id in range(2)
    ]
    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=40)
            assert process.exitcode == 0
        generations = dict(results.get(timeout=2) for _ in processes)
        assert generations["published"] == generations["adopted"]
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
                process.join(timeout=5)
        results.close()

    database_path = ControlDatabaseSpec.resolve(None, state_dir=tmp_path).sqlite_path
    assert database_path is not None
    with closing(sqlite3.connect(database_path)) as db:
        for table, expected in (
            ("meldfabric_control_workspaces", 1),
            ("meldfabric_control_admin_credentials", 1),
            ("meldfabric_thread_leases", 0),
            ("meldfabric_runtime_instances", 2),
        ):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (expected,), table
