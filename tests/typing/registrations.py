"""Mypy checks for the public decorator API, including the decorated call signatures."""

from typing import assert_type

from strands.hooks import BeforeToolCallEvent
from strands.interventions import Proceed

from meldfabric import (
    GraphState,
    hook_callback,
    intervention_callback,
    plugin_hook,
    plugin_tool,
    register,
)


@register.tool
def double(value: int) -> int:
    return value * 2


@register.tool(id="orders.search", name="search_orders", description="Search orders")
async def search(query: str, *, limit: int = 10) -> list[str]:
    return [query] * limit


@register.hook(priority=1)
def audit(event: BeforeToolCallEvent) -> None:
    pass


@register.intervention(on_error="deny")
def approve(event: BeforeToolCallEvent) -> Proceed:
    return Proceed()


@register.graph_condition
def ready(state: GraphState) -> bool:
    return bool(state.results)


@register.plugin(name="orders")
class Orders:
    @plugin_tool(name="lookup")
    def lookup(self, order_id: str) -> str:
        return order_id

    @plugin_hook
    def before(self, event: BeforeToolCallEvent) -> None:
        pass


@register.hook_group
class AuditHooks:
    @hook_callback(priority=1)
    def before(self, event: BeforeToolCallEvent) -> None:
        pass


@register.intervention_group()
class Policy:
    @intervention_callback
    def check(self, event: BeforeToolCallEvent) -> Proceed:
        return Proceed()


async def check_signatures(event: BeforeToolCallEvent, state: GraphState) -> None:
    assert_type(double(value=1), int)
    assert_type(await search(query="sample", limit=1), list[str])
    assert_type(audit(event), None)
    assert_type(approve(event), Proceed)
    assert_type(ready(state), bool)
    assert_type(Orders().lookup(order_id="1"), str)
    assert_type(Orders().before(event), None)
    assert_type(AuditHooks().before(event), None)
    assert_type(Policy().check(event), Proceed)
