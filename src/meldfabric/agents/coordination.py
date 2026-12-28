"""Worker-owned cancellation polling and lease renewal. Neither runs in a request task."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from meldfabric.errors import RunLeaseLostError

if TYPE_CHECKING:
    from meldfabric.agents.types import ActiveRun
    from meldfabric.storage import SystemRepository

logger = logging.getLogger(__name__)


class RunCoordinator:
    ttl_seconds = 45
    renewal_seconds = 10.0
    abort_margin_seconds = 10.0
    poll_seconds = 0.5
    batch_size = 200

    def __init__(self, owner: str) -> None:
        self.owner = owner
        self.active: dict[tuple[str, str, str], ActiveRun] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self._stopping = False

    def start(self, repository: SystemRepository) -> None:
        self._stopping = False
        for interval, operation in (
            (self.poll_seconds, self._poll),
            (self.renewal_seconds, self._renew),
        ):
            self._tasks.append(
                asyncio.create_task(
                    self._periodic(interval, operation, repository),
                    name=f"meldfabric-{operation.__name__}-{self.owner}",
                )
            )

    async def close(self) -> None:
        self._stopping = True
        for control in tuple(self.active.values()):
            control.request_cancel()
            self.remove(control)
        if not self._tasks:
            return
        for task in self._tasks:
            task.cancel()
        _, pending = await asyncio.wait(self._tasks, timeout=5)
        if pending:
            logger.error("Worker coordination did not stop in time")
        self._tasks.clear()

    async def _periodic(
        self,
        interval: float,
        operation: Callable[[SystemRepository], Awaitable[None]],
        repository: SystemRepository,
    ) -> None:
        # The stop flag is authoritative even when a driver consumes cancellation.
        loop = asyncio.get_running_loop()
        deadline = loop.time() + interval
        while not self._stopping:
            await asyncio.sleep(deadline - loop.time())
            if self.active and not self._stopping:
                try:
                    await operation(repository)
                except Exception:
                    logger.exception("Worker coordination failed operation=%s", operation.__name__)

            # Keep the original cadence, skipping missed ticks without overlapping work.
            deadline += interval
            now = loop.time()
            if deadline <= now:
                deadline += (1 + (now - deadline) // interval) * interval

    def add(self, control: ActiveRun, started_at: float) -> None:
        self.active[control.key] = control
        self._arm(control, started_at)

    def remove(self, control: ActiveRun) -> None:
        control.write_until = 0
        if self.active.get(control.key) is control:
            del self.active[control.key]
        if control.deadline is not None:
            control.deadline.cancel()
            control.deadline = None

    def _arm(self, control: ActiveRun, started_at: float) -> None:
        if control.deadline is not None:
            control.deadline.cancel()
        # Use the start of the DB operation, not its return time. Never depend on
        # a blocked connection or a successful heartbeat to notice an expired lease.
        control.write_until = started_at + self.ttl_seconds - self.abort_margin_seconds
        control.deadline = asyncio.get_running_loop().call_later(
            max(0, control.write_until - time.monotonic()), self._lost, control
        )

    def _lost(self, control: ActiveRun) -> None:
        if self.active.get(control.key) is control:
            control.request_cancel(
                RunLeaseLostError(
                    "the execution lease for this Agent thread was lost",
                    details={
                        "run_id": control.run_id,
                        "endpoint_id": control.lease.agent_id,
                        "thread_id": control.lease.thread_id,
                    },
                )
            )

    async def _poll(self, repository: SystemRepository) -> None:
        cancelled = await repository.cancellation_requests(self.owner)
        if cancelled:
            for control in self.active.values():
                if control.record.id in cancelled:
                    control.request_cancel()

    async def _renew(self, repository: SystemRepository) -> None:
        controls = [c for c in self.active.values() if not c.cancel_requested]
        for offset in range(0, len(controls), self.batch_size):
            if self._stopping:
                break
            batch = controls[offset : offset + self.batch_size]
            started = time.monotonic()
            try:
                renewed = await repository.renew_thread_leases(
                    self.owner, [c.lease for c in batch], ttl_seconds=self.ttl_seconds
                )
            except Exception:
                # The existing deadlines still fence this batch if retries fail.
                logger.exception("Lease renewal failed for %d runs", len(batch))
                continue
            for control in batch:
                if self.active.get(control.key) is not control or control.cancel_requested:
                    continue
                if control.lease.id in renewed:
                    self._arm(control, started)
                else:
                    self._lost(control)
