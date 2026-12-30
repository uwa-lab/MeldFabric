"""Exercise value editors against the same API the admin UI uses to persist drafts."""

from __future__ import annotations

import json

from playwright.sync_api import expect

from meldfabric.models.registry import OpenAICompatibleAdapter
from tests.support.strands_model import ScriptedModelAdapter, ScriptedStrandsModel
from tests.support.workspace import prepare_test_kit


def test_initial_state_round_trip(tmp_path, admin_page):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="editor-admin", debug=False)
    with admin_page(kit, ScriptedStrandsModel(), include_orchestrations=False) as (page, origin):

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        page.goto(origin + "/admin/ui/agents/agent_coordinator")
        page.get_by_label("管理员 Key").fill("editor-admin")
        click("进入工作台")
        click("输出与运行")
        click("导入 JSON")
        source = page.get_by_label("JSON 数据")
        source.fill('{"meta":{"id":0,"id":1}}')
        click("校验并预览")
        expect(page.get_by_role("alert")).to_contain_text("重复")
        source.fill('{"meta":{"id":"001","note":null},"flags":[false,0]}')
        click("校验并预览")
        click("确认导入")
        click("编辑 id")
        page.get_by_label("字段名", exact=True).fill("code")
        click("完成")
        click("上移 [1]")
        click("为 meta 添加字段")
        page.get_by_label("字段名", exact=True).fill("ratio")
        page.get_by_role("combobox", name="值类型").click()
        page.get_by_role("option", name="数字", exact=True).click()
        page.get_by_label("数字值").fill("0.5")
        click("添加")
        with page.expect_response(
            lambda r: (
                r.url.endswith("/admin/agents/agent_coordinator") and r.request.method == "PUT"
            )
        ) as response:
            click("保存")
        assert response.value.ok
        page.reload()
        click("输出与运行")
        click("导入 JSON")
        click("载入当前值")
        state = json.loads(source.input_value())
        assert state == {
            "meta": {"code": "001", "note": None, "ratio": 0.5},
            "flags": [0, False],
        }
        assert state["flags"][1] is False
        source.fill("{}")
        click("校验并预览")
        expect(page.get_by_role("button", name="确认替换")).to_be_visible()
        click("返回编辑")
        click("取消")
        expect(page.get_by_role("button", name="编辑 code", exact=True)).to_contain_text('"001"')


def test_model_parameters_file_and_typed_presets(tmp_path, admin_page, monkeypatch):
    monkeypatch.setattr(
        ScriptedModelAdapter,
        "parameters_schema",
        OpenAICompatibleAdapter.parameters_schema,
        raising=False,
    )
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="editor-admin", debug=False)
    with admin_page(kit, ScriptedStrandsModel(), include_orchestrations=False) as (page, origin):

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        page.goto(origin + "/admin/ui/resources/models/model_scripted?entity=models")
        page.get_by_label("管理员 Key").fill("editor-admin")
        click("进入工作台")
        page.get_by_role("tab", name="额外参数").click()
        click("导入 JSON")
        page.locator("input[type=file]").last.set_input_files(
            {
                "name": "params.json",
                "mimeType": "application/json",
                "buffer": b'{"stop":["end"],"custom":{"enabled":true}}',
            }
        )
        click("校验并预览")
        click("确认导入")
        click("额外推理参数 · 添加字段")
        click("最大输出 Token")
        expect(page.get_by_label("字段名", exact=True)).to_have_value("max_tokens")
        page.get_by_label("数字值").fill("0")
        click("添加")
        expect(page.get_by_role("alert")).to_contain_text("不能小于 1")
        page.get_by_label("数字值").fill("128")
        click("添加")
        with page.expect_response(
            lambda r: (
                r.url.endswith("/admin/resources/models/model_scripted")
                and r.request.method == "PUT"
            )
        ) as response:
            click("保存")
        assert response.value.ok
        assert kit.config.resources.models[0].parameters == {
            "stop": ["end"],
            "custom": {"enabled": True},
            "max_tokens": 128,
        }
