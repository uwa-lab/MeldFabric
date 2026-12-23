"""Exercise SQLite first-start initialization in independent worker processes."""

from __future__ import annotations

import asyncio
import multiprocessing
from pathlib import Path

from sqlalchemy import text

from meldfabric.config.models import DatabaseConnection
from meldfabric.migrations.control import upgrade_control_schema
from meldfabric.storage.database import AsyncDatabase


def worker(directory: Path, barrier) -> None:
    async def initialize(database: AsyncDatabase) -> None:
        async with database.engine.connect() as connection:
            await connection.run_sync(upgrade_control_schema)
            assert await connection.scalar(text("PRAGMA journal_mode")) == "wal"

    async def run():
        for index in range(2):
            await asyncio.to_thread(barrier.wait, 30)
            databases = [
                AsyncDatabase(
                    DatabaseConnection(
                        id="stress",
                        name="stress",
                        engine="sqlite",
                        url=f"sqlite+aiosqlite:///concurrent-{index}.db",
                    ),
                    config_dir=directory,
                )
                for _ in range(3)
            ]
            try:
                await asyncio.gather(*(initialize(database) for database in databases))
            finally:
                await asyncio.gather(*(database.close() for database in databases))

    asyncio.run(run())


def test_sqlite_first_start_is_safe_across_workers(tmp_path: Path) -> None:
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(4)
    processes = [context.Process(target=worker, args=(tmp_path, barrier)) for _ in range(4)]
    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=60)
            assert process.exitcode == 0, (
                f"SQLite worker {process.pid} exited with {process.exitcode}"
            )
    finally:
        for process in processes:
            if process.is_alive():
                process.kill()
                process.join()
