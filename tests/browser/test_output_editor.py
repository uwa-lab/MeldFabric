from __future__ import annotations

import json

from playwright.sync_api import expect

from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import prepare_test_kit


def open_editor(page, origin):
    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    def toggle(name, scope=page):
        scope.get_by_role("switch", name=name, exact=True).locator("..").click()

    page.goto(origin + "/admin/ui/agents/agent_coordinator")
    page.get_by_label("管理员 Key").fill("editor-admin")
    click("进入工作台")
    click("输出与运行")
    toggle("结构化输出")
    return click, toggle


def save_agent(page):
    with page.expect_response(
        lambda r: r.url.endswith("/admin/agents/agent_coordinator") and r.request.method == "PUT"
    ) as response:
        page.get_by_role("button", name="保存", exact=True).click()
    assert response.value.ok


def test_output_schema_editor_and_playground(tmp_path, admin_page):
    def answer(messages, _tools, index):
        if index == 1:
            return "订购两件"
        assert index == 2
        assert "请按指定字段返回订单" in str(messages[-1])
        return {"tool": {"name": "Order", "input": {"items": [{"quantity": 2}]}}}

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="editor-admin", debug=False)
    with admin_page(kit, ScriptedStrandsModel(answer), include_orchestrations=False) as (
        page,
        origin,
    ):
        click, toggle = open_editor(page, origin)
        click("快速生成")
        source = page.get_by_label("结构定义")
        source.fill('{"items":[{"quantity":1}]}')
        click("校验并预览")
        expect(page.get_by_role("dialog")).to_contain_text("quantity")
        click("返回编辑")
        click("Python · Pydantic")
        source.fill(
            "class Item(BaseModel):\n    quantity: int = Field(ge=1)\n"
            "class Order(BaseModel):\n    items: list[Item]\n    memo: str | None = None"
        )
        click("校验并预览")
        toggle("使用类型名 Order")
        click("使用此结构")
        expect(page.locator(".output-contract > footer")).to_have_text("允许包含未定义的字段")
        expect(page.get_by_role("switch", name="允许包含未定义的字段")).not_to_be_checked()
        click("折叠 items")
        expect(page.get_by_role("button", name="编辑字段 quantity")).to_have_count(0)
        click("展开 items")
        expect(page.get_by_role("button", name="编辑字段 quantity")).to_be_visible()
        click("编辑字段 items")
        toggle("允许数组元素包含未定义的字段")
        click("完成")
        click("为 items 添加子字段")
        page.get_by_label("字段名", exact=True).fill("unit")
        page.get_by_label("字段描述", exact=True).fill("计量单位")
        toggle("必填字段")
        toggle("缺失时使用默认值")
        page.get_by_label("默认值", exact=True).fill("件")
        click("添加")
        click("JSON Schema")
        schema = json.loads(source.input_value())
        item = schema["properties"]["items"]["items"]
        assert schema["additionalProperties"] is False
        assert item["additionalProperties"] is True
        assert item["properties"]["unit"]["default"] == "件"
        assert item["required"] == ["quantity"]
        source.fill("{}")
        click("校验并预览")
        expect(page.get_by_role("alert")).to_contain_text("at least one field")
        del schema["additionalProperties"]
        source.fill(json.dumps(schema))
        click("校验并预览")
        click("使用此结构")
        expect(page.get_by_role("switch", name="允许包含未定义的字段")).to_be_checked()
        click("格式纠正提示词")
        page.get_by_label("格式纠正提示词", exact=True).fill("请按指定字段返回订单")
        save_agent(page)
        assert kit.config.agents[0].structured_output.json_schema == schema
        assert kit.config.agents[0].structured_output.prompt == "请按指定字段返回订单"
        click("应用更新")
        expect(page.get_by_text("最新配置已应用", exact=True)).to_be_visible()

        page.goto(origin + "/admin/ui/playground")
        click("选择端点")
        page.locator(".endpoint-picker > button").first.click()
        click("创建会话")
        composer = page.locator(".composer-surface textarea")
        composer.fill("两件")
        composer.press("Enter")
        result = page.locator(".output-result code")
        expect(result).to_contain_text("件")
        page.reload()
        expect(result).to_contain_text("件")
        assert json.loads(result.inner_text()) == {
            "items": [{"quantity": 2, "unit": "件"}],
            "memo": None,
        }


def test_output_schema_replacement_and_local_object_settings(tmp_path, admin_page):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="editor-admin", debug=False)
    with admin_page(kit, ScriptedStrandsModel(), include_orchestrations=False) as (page, origin):

        def save_and_reload():
            save_agent(page)
            page.reload()
            click("输出与运行")
            click("JSON Schema")
            result = json.loads(page.get_by_label("结构定义").input_value())
            click("取消")
            return result

        click, toggle = open_editor(page, origin)
        click("添加字段")
        page.get_by_label("字段名", exact=True).fill("address")
        page.get_by_role("combobox", name="字段类型").click()
        page.get_by_role("option", name="对象", exact=True).click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("switch", name="允许包含未定义的字段")).not_to_be_checked()
        toggle("允许包含未定义的字段", scope=dialog)
        toggle("允许 null")
        click("添加")
        click("为 address 添加子字段")
        page.get_by_label("字段名", exact=True).fill("city")
        click("添加")
        click("编辑字段 address")
        toggle("允许包含未定义的字段", scope=dialog)
        click("取消")
        manual = save_and_reload()
        assert manual["additionalProperties"] is False
        address = manual["properties"]["address"]["anyOf"][0]
        assert address["additionalProperties"] is True
        assert address["required"] == ["city"]

        click("编辑字段 address")
        toggle("必填字段")
        toggle("缺失时使用默认值")
        page.get_by_role("dialog").get_by_role("button", name="导入 JSON").click()
        page.get_by_label("JSON 数据").fill('{"city":"杭州"}')
        click("校验并预览")
        click("确认导入")
        click("完成")
        assert save_and_reload()["properties"]["address"]["default"] == {"city": "杭州"}

        click("快速生成")
        page.get_by_label("结构定义").fill('{"items":[{"quantity":2}]}')
        click("校验并预览")
        click("使用此结构")
        replaced = save_and_reload()
        assert replaced["required"] == ["items"]
        assert list(replaced["properties"]) == ["items"]
        assert replaced["properties"]["items"]["items"]["additionalProperties"] is False

        # Changing the object policy must not promote a branch default to a field default.
        branch = {"type": "object", "title": "备注", "default": {}, "additionalProperties": False}
        raw = {
            "type": "object",
            "properties": {"note": {"anyOf": [{"type": "null"}, branch]}},
        }
        click("JSON Schema")
        page.get_by_label("结构定义").fill(json.dumps(raw))
        click("校验并预览")
        click("使用此结构")
        click("编辑字段 note")
        expect(page.get_by_role("switch", name="缺失时使用默认值")).not_to_be_checked()
        toggle("允许包含未定义的字段", scope=dialog)
        click("完成")
        branch["additionalProperties"] = True
        assert save_and_reload() == raw
