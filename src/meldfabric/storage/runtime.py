"""One long-lived asyncio loop for a worker's Agent storage pools."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import ExitStack
from typing import TypeVar

from anyio import CancelScope, to_thread
from anyio.from_thread import start_blocking_portal

from meldfabric.errors import AgentStorageUnavailableError

_T = TypeVar("_T")


class DatabaseRuntime:
    """Run whole operations on a loop independent of Strands and the HTTP loop.

    A synchronous Strands callback can block its caller waiting for a temporary
    loop. Neither of those loops can own a shared async connection pool.
    """

    def __init__(self) -> None:
        self._stack = ExitStack()
        self._loop: asyncio.AbstractEventLoop | None = None

    def _start(self) -> None:
        with ExitStack() as stack:
            portal = stack.enter_context(start_blocking_portal(name="meldfabric-storage"))
            self._loop = portal.call(asyncio.get_running_loop)
            self._stack = stack.pop_all()

    async def start(self) -> None:
        # The worker serializes first use with pool acquisition.
        if self._loop is None:
            await to_thread.run_sync(self._start)

    async def close(self) -> None:
        if self._loop is not None:
            self._loop = None
            await to_thread.run_sync(self._stack.close)

    async def run(self, operation: Callable[[], Awaitable[_T]], *, cancellable: bool = True) -> _T:
        loop = self._loop
        if loop is None:
            raise AgentStorageUnavailableError("Agent storage is stopped.")
        if asyncio.get_running_loop() is loop:
            return await operation()

        # Both callbacks access this state only on the storage loop. Cancelling
        # the concurrent Future directly would report completion before rollback.
        task: asyncio.Task[object] | None = None
        cancelled = False

        async def invoke() -> _T:
            nonlocal task
            if cancelled:
                raise asyncio.CancelledError
            task = asyncio.current_task()
            return await operation()

        def cancel() -> None:
            nonlocal cancelled
            cancelled = True
            if task is not None:
                task.cancel()

        result = asyncio.wrap_future(asyncio.run_coroutine_threadsafe(invoke(), loop))
        try:
            return await asyncio.shield(result)
        except asyncio.CancelledError:
            if cancellable and not result.done():
                loop.call_soon_threadsafe(cancel)
            # Even repeated disconnect/cancel signals must not release a thread
            # lease while the storage loop is unwinding its transaction.
            with CancelScope(shield=True):
                while not result.done():
                    try:
                        await asyncio.wait({result})
                    except asyncio.CancelledError:
                        continue
            if not result.cancelled():
                result.result()
            raise
