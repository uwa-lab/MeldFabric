"""Built-in tool approval and session interrupt handling."""

from __future__ import annotations

from typing import Any

from strands import Agent
from strands.hooks import BeforeMultiAgentInvocationEvent, BeforeToolCallEvent
from strands.interventions import InterventionAction, Proceed
from strands.session import SnapshotSessionManager
from strands.session.snapshot_session_manager import _multi_agent_latest_key
from strands.tools.structured_output.structured_output_tool import StructuredOutputTool
from strands.vended_interventions.hitl import HumanInTheLoop

from meldfabric.errors import AgentRunError, InterruptStateError
from meldfabric.storage import StoredAgentRun


class ToolApproval(HumanInTheLoop):
    """Exempt the output formatter without granting privileges to a tool by name."""

    async def before_tool_call(
        self, event: BeforeToolCallEvent, **kwargs: Any
    ) -> InterventionAction:
        if isinstance(event.selected_tool, StructuredOutputTool):
            return Proceed()
        return await super().before_tool_call(event, **kwargs)


def _manager(root: Any) -> SnapshotSessionManager | None:
    manager = root._session_manager if isinstance(root, Agent) else root.session_manager
    return manager if isinstance(manager, SnapshotSessionManager) else None


def _pending_ids(root: Any) -> set[str]:
    state = root._interrupt_state
    if not state.activated:
        return set()
    return {key for key, item in state.interrupts.items() if item.response is None}


def check_resumable(root: Any, interrupts: list[dict[str, Any]]) -> None:
    if _manager(root) is None:
        raise AgentRunError(
            "This execution requires user input. Enable session storage before retrying."
        )
    if _pending_ids(root) != {item.get("id") or item.get("interruptId") for item in interrupts}:
        raise InterruptStateError("The session did not retain the requested interrupts.")


async def guard_interrupts(root: Any, paused: StoredAgentRun | None) -> None:
    """Validate after the SDK restores state, before it can invoke a pending tool."""
    if paused is None and _manager(root) is None:
        return

    async def validate() -> None:
        actual = _pending_ids(root)
        expected = set(paused.interrupt_ids) if paused else set()
        if actual == expected:
            return
        if actual:
            await discard_interrupt(root)
        raise InterruptStateError(
            "The session no longer matches this run. No tools were resumed. Send a new message."
        )

    if isinstance(root, Agent):
        await validate()
    else:
        # Graph and Swarm restore in their first before-invocation hook.
        async def after_restore(_event: BeforeMultiAgentInvocationEvent) -> None:
            await validate()

        root.add_hook(after_restore, BeforeMultiAgentInvocationEvent)


async def discard_interrupt(root: Any, *, cancelled_resume: bool = False) -> None:
    manager = _manager(root)
    if manager is None:
        return
    if not isinstance(root, Agent):
        # Strands delete_session also erases unrelated agent history and immutable
        # checkpoints. Only this orchestrator's latest execution is abandoned.
        key = _multi_agent_latest_key(manager.session_id, root.id)
        await manager._resolved_storage.delete(key)
        return
    agent = root
    snapshot = agent.take_snapshot(preset="session")
    interrupted = snapshot.data["interrupt_state"]
    # On a stopped resume, memory may already contain the tool result while
    # storage still holds the original approval. Persist the completed work.
    if not interrupted["activated"] and not cancelled_resume:
        return
    messages = snapshot.data["messages"]
    pending = interrupted.get("pending_tool_execution") or {}
    assistant = pending.get("assistant_message")
    if messages and messages[-1]["role"] == "assistant":
        # Keep the transcript valid for model providers requiring a tool result.
        completed = {
            result["toolUseId"]: result for result in pending.get("completed_tool_results", [])
        }
        last = messages[-1]
        if assistant is not None and last != assistant:
            completed = {}
        results = []
        for block in last["content"]:
            if "toolUse" in block:
                tool_id = block["toolUse"]["toolUseId"]
                results.append(
                    {
                        "toolResult": completed.get(tool_id)
                        or {
                            "toolUseId": tool_id,
                            "status": "error",
                            "content": [{"text": "The pending tool call was canceled."}],
                        }
                    }
                )
        if results:
            messages.append({"role": "user", "content": results})
    snapshot.data["interrupt_state"] = {"interrupts": {}, "context": {}, "activated": False}
    agent.load_snapshot(snapshot)
    await manager.save_snapshot(agent, is_latest=True)
