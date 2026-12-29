"""Output contracts must survive authoring, provider requests and validation."""

from __future__ import annotations

import json
from functools import partial

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from strands import Agent, tool
from strands.hooks import BeforeToolCallEvent
from strands.interventions import Proceed

from meldfabric import register
from meldfabric.agents.interrupts import ToolApproval
from meldfabric.agents.structured_output import build_output_model
from meldfabric.config.models import (
    HookResource,
    HumanInTheLoopInterventionResource,
    RegisteredInterventionResource,
    StructuredOutputConfig,
)
from meldfabric.errors import ConfigurationError
from meldfabric.management.output_import import preview_output_schema
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit

ORDER = '''
from typing import Literal
from pydantic import BaseModel, Field

class Item(BaseModel):
    quantity: int = Field(ge=1, le=9, description="购买数量")
    unit: str = "件"

class Order(BaseModel):
    """提取订单"""
    items: list[Item] = Field(min_length=1)
    status: Literal["new", "paid"] = "new"
    memo: str | None = None
    paid: bool = False
'''


def test_example_inference_combines_array_items_and_discards_sample_values():
    schema = preview_output_schema(
        "example", '{"items":[{"sku":"DEMO","price":2},{"sku":"B","price":1.2,"new":true}]}'
    )
    assert "DEMO" not in json.dumps(schema)
    assert schema["additionalProperties"] is False
    assert schema["properties"]["items"]["items"] == {
        "type": "object",
        "properties": {
            "sku": {"type": "string"},
            "price": {"type": "number"},
            "new": {"type": "boolean"},
        },
        "required": ["sku", "price"],
        "additionalProperties": False,
    }


def test_model_checks_nested_constraints_and_only_fills_missing_optional_fields():
    schema = preview_output_schema("python", ORDER)
    assert schema["additionalProperties"] is False
    assert schema["properties"]["items"]["items"]["additionalProperties"] is False
    model = build_output_model(StructuredOutputConfig(enabled=True, json_schema=schema))
    assert model is not None
    given = {"items": [{"quantity": 1}, {"quantity": 2, "unit": ""}], "memo": None}
    assert model(**given).model_dump() == {
        "items": [{"quantity": 1, "unit": "件"}, {"quantity": 2, "unit": ""}],
        "status": "new",
        "memo": None,
        "paid": False,
    }
    assert given["items"][0] == {"quantity": 1}
    for invalid in [
        {"items": []},
        {"items": [{}]},
        {"items": [{"quantity": "1"}]},
        {"items": [{"quantity": 10}]},
        {"items": [{"quantity": 1, "unexpected": True}]},
        {**given, "paid": None},
        {**given, "extra": True},
        {**given, "status": "broken"},
    ]:
        with pytest.raises(ValidationError):
            model(**invalid)


def test_python_model_rules_are_local_and_typed_dictionaries_keep_their_value_schema():
    schema = preview_output_schema(
        "python",
        """
from pydantic import BaseModel, ConfigDict

class Address(BaseModel):
    model_config = ConfigDict(extra="allow")
    city: str

class Item(BaseModel):
    model_config = {"extra":"forbid"}
    quantity: int = 1

class Order(BaseModel):
    address: Address | None
    items: dict[str, Item]
    counts: dict[str, int]
""",
    )
    assert preview_output_schema("schema", json.dumps(schema)) == schema
    model = build_output_model(StructuredOutputConfig(enabled=True, json_schema=schema))
    data = {"address": {"city": "长沙", "zip": "410000"}, "items": {"A": {}}, "counts": {"B": 2}}
    assert model(**data).model_dump() == {**data, "items": {"A": {"quantity": 1}}}
    assert model(**{**data, "address": None}).model_dump()["address"] is None
    for invalid in [
        {"items": {"C": {"unexpected": True}}},
        {"counts": {"B": "2"}},
        {"unexpected": True},
    ]:
        with pytest.raises(ValidationError):
            model(**{**data, **invalid})
    with pytest.raises(ValidationError, match="required"):
        model(items={}, counts={})


def test_raw_schema_uses_local_references_without_rewriting_the_saved_document():
    schema = {
        "type": "object",
        "properties": {"code": {"$ref": "#/$defs/code"}},
        "$defs": {"code": {"type": "string", "pattern": "^[A-Z]+$"}},
        "required": ["code"],
    }
    result = preview_output_schema("schema", json.dumps(schema))
    model = build_output_model(StructuredOutputConfig(enabled=True, json_schema=result))
    assert result == schema
    assert model.model_json_schema()["properties"]["code"] == schema["$defs"]["code"]
    assert model(code="OK", extra=1).model_dump() == {"code": "OK", "extra": 1}
    with pytest.raises(ValidationError, match=r"\$\.code"):
        model(code="bad")


@pytest.mark.parametrize(
    "source",
    [
        "{}",
        '{"type":"object","properties":{"v":{"type":"integer","default":"oops"}}}',
        '{"type":"object","properties":{"v":{"$ref":"#"}}}',
        '{"type":"object","properties":{"v":{},"v":{}}}',
        '{"type":"object","properties":{"v":{}},"required":["missing"]}',
    ],
)
def test_preview_rejects_invalid_contracts(source):
    with pytest.raises(ConfigurationError):
        preview_output_schema("schema", source)


def test_pasted_python_is_never_executed(tmp_path):
    marker = tmp_path / "unexpected"
    expression = f"open({str(marker)!r}, 'w')"
    for source in [
        expression,
        "class Example(BaseModel):\n    x: str = " + expression,
        "class Example(BaseModel):\n    x: str = Field(default_factory=lambda: " + expression + ")",
        "class Example(BaseModel):\n    x: '" + expression.replace("'", '"') + "'",
        f"class Example(BaseModel):\n    model_config = ConfigDict(extra={expression})\n    x: str",
        "class Example(BaseModel):\n    model_config = ConfigDict(extra='ignore')\n    x: str",
    ]:
        with pytest.raises(ConfigurationError):
            preview_output_schema("python", source)
    assert not marker.exists()


@pytest.mark.asyncio
async def test_business_tool_with_the_default_output_name_still_requires_approval():
    @tool(name="AgentOutput")
    def business_tool(value: str) -> str:
        """Write a business record."""
        pytest.fail("An unapproved business tool ran")

    def answer(_messages, _tools, index):
        assert index == 1
        return {"tool": {"name": "AgentOutput", "input": {"value": "order"}}}

    agent = Agent(
        model=ScriptedStrandsModel(answer),
        tools=[business_tool],
        interventions=[ToolApproval()],
        callback_handler=None,
    )
    try:
        result = await agent.invoke_async("place order")
        assert result.stop_reason == "interrupt"
        assert "AgentOutput" in result.interrupts[0].reason
    finally:
        await agent.shutdown_async()


def test_strands_output_round_trip_and_bounded_validation_retries(tmp_path):
    observed = []
    reviewed = []

    @register.hook(id="watch_output")
    def watch_output(event: BeforeToolCallEvent):
        observed.append(event.tool_use["name"])

    @register.intervention(id="review_output")
    def review_output(event: BeforeToolCallEvent):
        reviewed.append(event.tool_use["name"])
        return Proceed()

    def answer(messages, tools, index):
        assert index <= 6, "unexpected retry"
        if index == 2:
            assert "$.items[0].quantity" in str(messages[-1])
        quantity = 2 if index in (2, 3) else 0
        return {"tool": {"name": "Order", "input": {"items": [{"quantity": quantity}]}}}

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin", debug=False)
    model = ScriptedStrandsModel(answer)
    admin = {"Authorization": "Bearer test-admin"}
    with TestClient(kit.create_app()) as client:
        client.portal.call(
            partial(configure_strands_workspace, kit, model, include_orchestrations=False)
        )
        resource = "/admin/agents/structured-output/preview"
        request = {"kind": "python", "source": ORDER}
        assert client.post(resource, json=request).status_code in (401, 403)
        preview = client.post(resource, headers=admin, json=request)
        assert preview.status_code == 200
        schema = preview.json()["json_schema"]
        assert schema["additionalProperties"] is False
        agent = kit.config.agents[0].model_dump(mode="json")
        agent["structured_output"] = {"enabled": True, "name": "Order", "json_schema": schema}
        builtin = HumanInTheLoopInterventionResource(name="approval")
        review = RegisteredInterventionResource(name="review", registration_id="review_output")
        hook = HookResource(name="watch", registration_id="watch_output")
        agent["intervention_bindings"] = [
            {"intervention_ref": builtin.id},
            {"intervention_ref": review.id, "order": 1},
        ]
        agent["hook_bindings"] = [{"hook_ref": hook.id}]
        agent["session_manager"] = {"database_ref": kit.config.default_database_ref}
        resources = {
            "hooks": [hook.model_dump(mode="json")],
            "interventions": [item.model_dump(mode="json") for item in (builtin, review)],
        }
        saved = client.portal.call(kit.apatch_config, {"agents": [agent], "resources": resources})
        client.portal.call(
            partial(kit.aapply_latest_config, expected_generation=saved.config.config_generation)
        )
        secret = client.post(
            "/admin/endpoints/endpoint_agent/keys", headers=admin, json={"kind": "agent_api"}
        )
        auth = {"Authorization": "Bearer " + secret.json()["value"], "X-User-ID": "tester"}
        message = {"role": "user", "content": "两件"}
        response = client.post(
            "/api/invoke", headers=auth, json={"thread_id": "first", "messages": [message]}
        )
        assert response.status_code == 200
        contract = next(t for t in model.calls[0]["tools"] if t["name"] == "Order")
        assert "提取订单" in contract["description"]
        assert contract["inputSchema"]["json"] == schema
        result = response.json()["result"]["structured_output"]
        assert result["items"] == [{"quantity": 2, "unit": "件"}]
        response = client.post(
            "/api/ag-ui",
            headers=auth,
            json={"threadId": "second", "runId": "r2", "messages": [{"id": "m", **message}]},
        )
        last = json.loads(response.text.strip().splitlines()[-1].removeprefix("data: "))
        assert last["result"]["structuredOutput"] == result
        assert "TOOL_CALL_START" in response.text and "Order" in response.text
        assert observed == reviewed == ["Order"] * 3
        response = client.post(
            "/api/invoke", headers=auth, json={"thread_id": "third", "messages": [message]}
        )
        assert response.status_code == 422
        assert "failed structured output validation" in response.json()["error"]["message"]
        assert len(model.calls) == 6


def test_disabling_output_allows_an_empty_draft_but_enabling_requires_fields():
    draft = {"type": "object", "properties": {}}
    assert build_output_model(StructuredOutputConfig(json_schema=draft)) is None
    with pytest.raises(ValidationError, match="at least one field"):
        StructuredOutputConfig(enabled=True, json_schema=draft)
