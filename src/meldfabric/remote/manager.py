"""Remote Agent discovery, delegation, session mapping, and topology."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager, nullcontext
from typing import TYPE_CHECKING, Any

from a2a.types import DataPart, Part, TaskState, TextPart
from strands.types.tools import ToolContext

from meldfabric.config.models import (
    AgentDefinition,
    RemoteAgent,
    RemoteToolBinding,
    WorkspaceConfig,
)
from meldfabric.domain import InteractionPolicy, SessionPolicy
from meldfabric.domain.identity import identity_digest
from meldfabric.domain.names import resolve_agent_tool_name
from meldfabric.domain.serialization import jsonable
from meldfabric.errors import (
    AgentNotReadyError,
    RemoteAgentUnreachableError,
    RemoteInteractionNotSupportedError,
)
from meldfabric.remote.a2a_client import A2ARemoteClient
from meldfabric.remote.models import RemoteAgentDescriptor, RemoteRunResult
from meldfabric.runtime.logging import log_event, resource_name

if TYPE_CHECKING:
    from meldfabric.storage import SecretReader, StoredRemoteInteraction, SystemRepository

ClientFactory = Callable[[RemoteAgent, str | None], A2ARemoteClient]
MappingRepositoryGetter = Callable[[WorkspaceConfig], Awaitable["SystemRepository"]]
logger = logging.getLogger(__name__)


class RemoteAgentManager:
    def __init__(
        self,
        *,
        secrets_getter: Callable[[int], SecretReader | None],
        mapping_repository_getter: MappingRepositoryGetter,
        coordination_lease: Callable[..., AbstractAsyncContextManager[None]],
        client_factory: ClientFactory | None = None,
    ) -> None:
        self._secrets_getter = secrets_getter
        self._mapping_repository_getter = mapping_repository_getter
        self._coordination_lease = coordination_lease
        self._client_factory = client_factory or self._default_client_factory
        self._clients: dict[tuple[int, str], A2ARemoteClient] = {}

    @staticmethod
    def _default_client_factory(resource: RemoteAgent, credential: str | None) -> A2ARemoteClient:
        return A2ARemoteClient(
            resource.base_url,
            credential,
            auth=resource.auth,
            timeout_seconds=resource.timeout_seconds,
        )

    async def discover_resource(
        self,
        revision: int,
        resource: RemoteAgent,
        *,
        refresh: bool = False,
    ) -> RemoteAgentDescriptor:
        if refresh:
            self._clients.pop((revision, resource.id), None)
        client = await self.client_for(resource, revision=revision)
        return await client.discover()

    async def credential_for(self, resource: RemoteAgent, *, revision: int) -> str | None:
        if resource.auth.kind == "none" or resource.credential_secret_ref is None:
            return None
        secrets_repository = self._secrets_getter(revision)
        if secrets_repository is None:
            raise AgentNotReadyError(
                "the control secret store is not ready for remote Agent credentials",
                details={"remote_agent_ref": resource.id},
            )
        credential = await secrets_repository.get_secret(resource.credential_secret_ref)
        if credential is None:
            raise AgentNotReadyError(
                f"remote Agent credential {resource.credential_secret_ref!r} was not found",
                details={"remote_agent_ref": resource.id},
            )
        return credential

    async def client_for(self, resource: RemoteAgent, *, revision: int) -> A2ARemoteClient:
        key = (revision, resource.id)
        if key not in self._clients:
            credential = await self.credential_for(resource, revision=revision)
            self._clients.setdefault(key, self._client_factory(resource, credential))
            log_event(
                "A2A",
                f'Created client for "{resource_name(resource)}"',
                id=resource.id,
                config=revision,
                level=logging.DEBUG,
            )
        return self._clients[key]

    async def strands_tools_for_agent(
        self,
        config: WorkspaceConfig,
        agent: AgentDefinition,
    ) -> list[Any]:
        """Compile remote bindings as native Strands delegation tools."""

        from strands import tool

        resources = {item.id: item for item in config.resources.remote_agents}
        result: list[Any] = []
        names: set[str] = set()
        for binding in agent.remote_tool_bindings:
            if not binding.enabled:
                continue
            resource = resources.get(binding.remote_agent_ref)
            if resource is None or not resource.enabled:
                raise AgentNotReadyError(
                    f"remote Agent {binding.remote_agent_ref!r} is unavailable",
                    details={"agent_id": agent.id, "binding_id": binding.id},
                )
            descriptor = await self.discover_resource(config.config_generation, resource)
            tool_name = resolve_agent_tool_name(binding.name, resource.name, agent.name)
            if tool_name in names:
                raise AgentNotReadyError(f"duplicate remote Agent tool name {tool_name!r}")
            names.add(tool_name)

            def make_delegate(
                selected_resource: RemoteAgent,
                selected_binding: RemoteToolBinding,
            ):
                async def delegate(request: str, tool_context: ToolContext) -> str:
                    """Delegate a task to the selected remote Agent."""

                    return await self._invoke_strands_tool(
                        config,
                        agent,
                        selected_resource,
                        selected_binding,
                        request,
                        tool_context,
                    )

                return delegate

            result.append(
                tool(
                    name=tool_name,
                    description=resource.description or descriptor.description,
                    context="tool_context",
                )(make_delegate(resource, binding))
            )
        return result

    async def _invoke_strands_tool(
        self,
        config: WorkspaceConfig,
        local_agent: AgentDefinition,
        resource: RemoteAgent,
        binding: RemoteToolBinding,
        request: str,
        tool_context: ToolContext,
    ) -> str:
        invocation_state = tool_context.invocation_state
        user_id = str(invocation_state.get("meldfabric_user_id") or "anonymous")
        parent_thread_id = str(
            invocation_state.get("meldfabric_internal_thread_id") or f"thread_{uuid.uuid4().hex}"
        )
        repository = await self._mapping_repository_getter(config)
        mapping_key = self._mapping_key(
            config, local_agent, resource, binding, user_id, parent_thread_id
        )
        return await self._delegate(
            repository,
            config,
            local_agent,
            resource,
            binding,
            request,
            tool_context,
            user_id=user_id,
            parent_thread_id=parent_thread_id,
            mapping_key=mapping_key,
        )

    async def _delegate(
        self,
        repository: SystemRepository,
        config: WorkspaceConfig,
        local_agent: AgentDefinition,
        resource: RemoteAgent,
        binding: RemoteToolBinding,
        request: str,
        tool_context: ToolContext,
        *,
        user_id: str,
        parent_thread_id: str,
        mapping_key: str | None,
    ) -> str:
        log_event(
            "A2A",
            f'Delegated "{resource_name(local_agent)}" → "{resource_name(resource)}"',
            agent_id=local_agent.id,
            remote_id=resource.id,
            binding_id=binding.id,
        )
        interaction_id = repository.remote_interaction_id(
            workspace_id=config.workspace.id,
            local_agent_id=local_agent.id,
            binding_id=binding.id,
            parent_thread_id=parent_thread_id,
            origin_run_id=tool_context.invocation_state["meldfabric_origin_run_id"],
            tool_use_id=tool_context.tool_use["toolUseId"],
        )
        interaction = await repository.get_remote_interaction(interaction_id)
        client = await self.client_for(resource, revision=config.config_generation)
        if interaction is None:
            lease = (
                self._coordination_lease(
                    "a2a-context", mapping_key, ttl_seconds=math.ceil(resource.timeout_seconds + 45)
                )
                if mapping_key
                else nullcontext()
            )
            async with lease:
                mapping = await repository.get_remote_mapping(mapping_key) if mapping_key else None
                remote_result = await client.invoke(
                    request, context_id=mapping.remote_thread_id if mapping else None
                )
                if mapping_key and mapping is None and remote_result.context_id:
                    await repository.put_remote_mapping(
                        mapping_key=mapping_key,
                        local_agent_id=local_agent.id,
                        remote_agent_id=resource.id,
                        remote_thread_id=remote_result.context_id,
                        policy=binding.session_policy.value,
                        user_id=user_id
                        if binding.session_policy == SessionPolicy.PER_USER
                        else None,
                        parent_thread_id=(
                            parent_thread_id
                            if binding.session_policy == SessionPolicy.PARENT_THREAD
                            else None
                        ),
                    )
            if not remote_result.input_required:
                return remote_result.text
            if not remote_result.task_id or not remote_result.context_id:
                raise RemoteInteractionNotSupportedError("The A2A task provided no resume IDs")
            if binding.interaction_policy == InteractionPolicy.FAIL:
                await self._cancel_interrupted_remote(client, remote_result.task_id)
                raise RemoteInteractionNotSupportedError(
                    "remote Agent requested interaction but this binding is configured to fail",
                    details={"binding_id": binding.id, "remote_agent_ref": resource.id},
                )
            stages = [
                {
                    "request": self._interaction_request(
                        remote_result,
                        binding=binding,
                        resource=resource,
                    ),
                    "delegation_request": request,
                    "status_message_id": remote_result.status_message_id,
                }
            ]
            interaction = await repository.start_remote_interaction(
                interaction_id=interaction_id,
                workspace_id=config.workspace.id,
                local_agent_id=local_agent.id,
                binding_id=binding.id,
                remote_agent_id=resource.id,
                user_id=user_id,
                parent_thread_id=parent_thread_id,
                remote_thread_id=remote_result.context_id,
                remote_run_id=remote_result.task_id,
                stages=stages,
            )
        return await self._continue_strands_interaction(
            repository, interaction, binding, resource, client, tool_context
        )

    async def close_interactions(self, config: WorkspaceConfig, parent_thread_id: str) -> None:
        if not config.resources.remote_agents:
            return
        repository = await self._mapping_repository_getter(config)
        rows = await repository.remote_interactions_for_thread(
            config.workspace.id, parent_thread_id
        )
        resources = {item.id: item for item in config.resources.remote_agents}

        async def close(row: StoredRemoteInteraction) -> None:
            resource = resources.get(row.remote_agent_id)
            if resource is not None and row.status == "pending":
                try:
                    async with asyncio.timeout(5):
                        client = await self.client_for(resource, revision=config.config_generation)
                        await self._cancel_interrupted_remote(client, row.remote_run_id)
                except Exception:
                    logger.warning(
                        "Could not close remote A2A task %s", row.remote_run_id, exc_info=True
                    )
            await repository.delete_remote_interaction(row.id)

        await asyncio.gather(*(close(row) for row in rows))

    async def _continue_strands_interaction(
        self,
        repository: SystemRepository,
        interaction: StoredRemoteInteraction,
        binding: RemoteToolBinding,
        resource: RemoteAgent,
        client: A2ARemoteClient,
        tool_context: ToolContext,
    ) -> str:
        stages = [dict(item) for item in interaction.stages]
        if interaction.status == "completed":
            return str(stages[-1]["response"])
        while True:
            stage = stages[-1]
            previous_message_id = stage.get("message_id")
            if previous_message_id is not None:
                answer = stage["answer"]
                message_id = previous_message_id
            else:
                if binding.interaction_policy == InteractionPolicy.PARENT_AUTO_ANSWER:
                    if len(stages) > 8:
                        raise RemoteInteractionNotSupportedError(
                            "The parent Agent exceeded eight automatic replies to the remote task"
                        )
                    answer = await self._strands_auto_answer(
                        tool_context,
                        {**stage["request"], "delegation_request": stages[0]["delegation_request"]},
                    )
                else:
                    answer = tool_context.interrupt(
                        f"meldfabric:remote:{binding.id}:{len(stages) - 1}",
                        reason=stage["request"],
                    )
                message_id = str(uuid.uuid4())
                stage.update(message_id=message_id, answer=jsonable(answer, include_object_id=True))
                await repository.update_remote_interaction(interaction.id, stages=stages)
            result = None
            if previous_message_id is not None:
                result = await self._recover_remote_reply(client, interaction, stage)
            if result is None:
                try:
                    result = await client.resume(
                        task_id=interaction.remote_run_id,
                        context_id=interaction.remote_thread_id,
                        parts=self._resume_parts(stage["request"], answer),
                        message_id=message_id,
                    )
                except RemoteAgentUnreachableError:
                    result = await self._recover_remote_reply(client, interaction, stage)
                    if result is None:
                        raise
            if not result.input_required:
                stage["response"] = result.text
                await repository.update_remote_interaction(
                    interaction.id, stages=stages, status="completed"
                )
                return result.text
            stages.append(
                {
                    "request": self._interaction_request(
                        result, binding=binding, resource=resource
                    ),
                    "status_message_id": result.status_message_id,
                }
            )
            await repository.update_remote_interaction(interaction.id, stages=stages)

    @staticmethod
    async def _recover_remote_reply(
        client: A2ARemoteClient, interaction: StoredRemoteInteraction, stage: dict[str, Any]
    ) -> RemoteRunResult | None:
        task = await client.get_task(interaction.remote_run_id, wait=True)
        if task.context_id != interaction.remote_thread_id:
            raise RemoteAgentUnreachableError(
                "The recovered task belongs to a different A2A context"
            )
        current_message = task.status.message
        previous_status = stage.get("status_message_id")
        answered = (
            task.status.state != TaskState.input_required
            or (
                previous_status is not None
                and current_message is not None
                and current_message.message_id != previous_status
            )
            or any(message.message_id == stage["message_id"] for message in task.history or [])
        )
        return client.task_result(task) if answered else None

    async def _strands_auto_answer(self, tool_context: Any, request: dict[str, Any]) -> Any:
        from strands import Agent

        action_requests = request.get("action_requests")
        action_count = len(action_requests) if isinstance(action_requests, list) else 0
        instruction = (
            "Answer a delegated Agent interaction. Return only JSON as "
            '{"decisions":[{"type":"approve|reject|edit","message":"..."}]} '
            f"with exactly {action_count} decisions. Reject when intent or safety is unclear."
            if action_count
            else "Answer the delegated Agent's question concisely and directly."
        )
        helper = Agent(
            model=tool_context.agent.model,
            system_prompt=instruction,
            callback_handler=None,
        )
        try:
            result = await helper.invoke_async(
                json.dumps(request, ensure_ascii=False),
                invocation_context=tool_context.invocation_context,
            )
        finally:
            await helper.shutdown_async()
        content = str(result).strip()
        if not action_count:
            return content
        if content.startswith("```"):
            lines = content.splitlines()
            content = "\n".join(lines[1:-1]).removeprefix("json").lstrip()
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            parsed = None
        if (
            isinstance(parsed, dict)
            and isinstance(parsed.get("decisions"), list)
            and len(parsed["decisions"]) == action_count
        ):
            return parsed
        return {
            "decisions": [
                {"type": "reject", "message": "Parent Agent returned no valid decision"}
                for _ in range(action_count)
            ]
        }

    @staticmethod
    async def _cancel_interrupted_remote(
        client: A2ARemoteClient,
        task_id: str,
    ) -> None:
        try:
            await client.cancel(task_id=task_id)
        except Exception:
            logger.warning("failed to cancel interrupted A2A task %s", task_id, exc_info=True)

    @classmethod
    def _interaction_request(
        cls,
        result: RemoteRunResult,
        *,
        binding: RemoteToolBinding,
        resource: RemoteAgent,
    ) -> dict[str, Any]:
        serialized = result.interrupts
        action_requests: list[dict[str, Any]] = []
        review_configs: list[dict[str, Any]] = []
        messages: list[str] = []
        for item in serialized:
            value = item.get("reason", item.get("value")) if isinstance(item, dict) else None
            if isinstance(value, str):
                messages.append(value)
            if not isinstance(value, dict):
                continue
            raw_actions = value.get("action_requests")
            raw_reviews = value.get("review_configs")
            if isinstance(raw_actions, list):
                action_requests.extend(
                    dict(action) for action in raw_actions if isinstance(action, dict)
                )
                if isinstance(raw_reviews, list):
                    review_configs.extend(
                        dict(review) for review in raw_reviews if isinstance(review, dict)
                    )
            message = value.get("message") or value.get("prompt") or value.get("description")
            if message:
                messages.append(str(message))
        request: dict[str, Any] = {
            "kind": "remote_agent_interaction",
            "message": "\n".join(messages)
            or result.text
            or f"Remote Agent {resource.name!r} requires input.",
            "interaction_policy": binding.interaction_policy.value,
            "remote": {
                "resource_id": resource.id,
                "binding_id": binding.id,
                "context_id": result.context_id,
                "task_id": result.task_id,
            },
            "remote_interrupts": serialized,
        }
        if action_requests:
            while len(review_configs) < len(action_requests):
                review_configs.append({"allowed_decisions": ["approve", "reject", "edit"]})
            request["action_requests"] = action_requests
            request["review_configs"] = review_configs
        return request

    @staticmethod
    def _resume_parts(
        request: dict[str, Any],
        answer: Any,
    ) -> list[Part]:
        interrupts = request.get("remote_interrupts", [])
        decisions = answer.get("decisions") if isinstance(answer, dict) else None
        decision_index = 0
        if not interrupts:
            if isinstance(answer, str):
                return [Part(root=TextPart(text=answer))]
            if isinstance(answer, dict):
                return [Part(root=DataPart(data=answer))]
            return [Part(root=TextPart(text=json.dumps(answer, ensure_ascii=False)))]
        entries: list[Part] = []
        for item in interrupts:
            if not isinstance(item, dict) or not item.get("id"):
                raise RemoteInteractionNotSupportedError(
                    "remote Agent returned an interrupt without an id"
                )
            value = item.get("reason", item.get("value"))
            action_count = 0
            if isinstance(value, dict) and isinstance(value.get("action_requests"), list):
                action_count = len(value["action_requests"])
            if action_count and isinstance(decisions, list):
                selected = decisions[decision_index : decision_index + action_count]
                if len(selected) != action_count:
                    raise RemoteInteractionNotSupportedError(
                        "the parent answer does not cover every remote tool decision"
                    )
                payload: Any = {"decisions": selected}
                decision_index += action_count
            else:
                payload = answer
            entries.append(
                Part(
                    root=DataPart(
                        data={
                            "interruptResponse": {
                                "interruptId": str(item["id"]),
                                "response": payload,
                            }
                        }
                    )
                )
            )
        return entries

    @staticmethod
    def _mapping_key(
        config: WorkspaceConfig,
        local_agent: AgentDefinition,
        resource: RemoteAgent,
        binding: RemoteToolBinding,
        user_id: str,
        parent_thread_id: str,
    ) -> str | None:
        if binding.session_policy == SessionPolicy.PER_CALL:
            return None
        scope = (
            parent_thread_id if binding.session_policy == SessionPolicy.PARENT_THREAD else user_id
        )
        return identity_digest(
            "a2a",
            config.workspace.id,
            local_agent.id,
            binding.id,
            resource.id,
            resource.base_url,
            resource.credential_secret_ref or "",
            resource.auth.model_dump_json(),
            binding.session_policy.value,
            scope,
        )

    @staticmethod
    def topology(config: WorkspaceConfig, agent: AgentDefinition) -> dict[str, Any]:
        resources = {item.id: item for item in config.resources.remote_agents}
        return {
            "agent": {"id": agent.id, "name": agent.display_name or agent.name},
            "bindings": [
                {
                    "id": binding.id,
                    "name": resource.display_name or resource.name,
                    "enabled": binding.enabled and resource.enabled,
                }
                for binding in agent.remote_tool_bindings
                if (resource := resources.get(binding.remote_agent_ref)) is not None
            ],
        }

    def prune(self, active_revisions: set[int]) -> None:
        for key in list(self._clients):
            if key[0] not in active_revisions:
                self._clients.pop(key, None)
