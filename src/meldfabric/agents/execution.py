"""Bridge the native event producer to a streaming HTTP consumer with backpressure."""

from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing
from typing import TYPE_CHECKING, Any

from anyio import CancelScope

from meldfabric.errors import RunCancelledError
from meldfabric.storage.database import run_write_guard

if TYPE_CHECKING:
    from meldfabric.agents.logging_hooks import RunLog
    from meldfabric.agents.types import ActiveRun

logger = logging.getLogger(__name__)


async def stream_events(iterator: Any, control: ActiveRun, activity: RunLog):
    """Keep Strands context tokens on one task, including generator finalization."""
    events = control.events

    async def produce() -> None:
        try:
            async with aclosing(iterator):
                async for item in iterator:
                    if control.cancel_requested:
                        return
                    await events.put(("item", item))
        except asyncio.CancelledError:
            if not control.cancel_requested:
                control.request_cancel()
            raise
        except Exception as exc:
            if not control.cancel_requested:
                await events.put(("error", exc))
        else:
            if not control.cancel_requested:
                await events.put(("done", None))

    # Only the producer and its descendants inherit the guard.
    token = run_write_guard.set(control.check_writer)
    try:
        with activity.observe(control.record.config_generation):
            producer = asyncio.create_task(
                produce(), name=f"meldfabric-strands-stream-{control.run_id}"
            )
    finally:
        run_write_guard.reset(token)
    try:
        while True:
            kind, item = await events.get()
            if control.abort_error is not None:
                raise control.abort_error
            if control.cancel_requested:
                raise RunCancelledError(
                    f"run {control.run_id!r} was cancelled", details={"run_id": control.run_id}
                )
            if kind == "done":
                return
            if kind == "error":
                raise item
            yield item
    finally:
        if not producer.done():
            control.request_cancel()
            producer.cancel()
            # Never hold a caller hostage to a non-cooperative external SDK. Leave
            # the lease to expire if a producer is still executing side effects.
            with CancelScope(shield=True):
                _, pending = await asyncio.wait({producer}, timeout=5)
            if pending:
                control.abandoned = True
                logger.error("Producer did not stop; abandoning run %s", control.run_id)
