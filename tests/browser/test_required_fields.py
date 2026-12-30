from __future__ import annotations

from playwright.sync_api import expect

from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import prepare_test_kit


def test_agent_required_fields_survive_tab_changes_and_prefilled_selects_are_unmarked(
    tmp_path, admin_page
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="required-browser-admin")
    with admin_page(kit, ScriptedStrandsModel()) as (page, origin):
        page.goto(origin + "/admin/ui/agents/new")
        page.get_by_label("管理员 Key").fill("required-browser-admin")
        page.get_by_role("button", name="进入工作台").click()

        basic = page.locator("[data-agent-tab='basic']")
        model = basic.locator(".setting-row").filter(has_text="推理模型")
        expect(model.locator(".required-mark")).to_have_count(0)
        description = basic.get_by_label("用途描述")
        expect(description.locator("..").locator(".required-mark")).to_be_visible()
        description.fill("   ")

        save = page.get_by_role("button", name="保存", exact=True)
        page.get_by_role("button", name="Prompt", exact=True).click()
        save.click()
        expect(description).to_be_focused()
        expect(page).to_have_url(origin + "/admin/ui/agents/new")

        description.fill("整理并归纳调研结果")
        name = basic.get_by_label("名称", exact=True)
        name.fill("   ")
        save.click()
        expect(name).to_be_focused()
        name.fill("browser_required_agent")
        page.get_by_role("button", name="Prompt", exact=True).click()
        version = page.get_by_label("版本名称").first
        version_top = version.bounding_box()["y"]
        version.fill("测试 版本")
        page.get_by_role("button", name="新增版本").click()
        expect(version).not_to_be_visible()
        assert page.get_by_label("版本名称").last.bounding_box()["y"] == version_top
        save.click()
        expect(version).to_be_focused()
        expect(version).to_have_value("测试 版本")
        expect(page.get_by_text("Prompt 版本名称限", exact=False)).to_be_visible()
        version.fill("测试版本")
        save.click()
        expect(page).not_to_have_url(origin + "/admin/ui/agents/new")


def test_chinese_agent_name_survives_edit_reload_and_delegation(tmp_path, admin_page) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="required-browser-admin")
    with admin_page(kit, ScriptedStrandsModel()) as (page, origin):
        page.goto(origin + "/admin/ui/agents/new")
        page.get_by_label("管理员 Key").fill("required-browser-admin")
        page.get_by_role("button", name="进入工作台").click()
        name = page.get_by_label("名称", exact=True)
        description = page.get_by_label("用途描述")
        save = page.get_by_role("button", name="保存", exact=True)
        name.fill("订单审核 助手")
        description.fill("查订单")
        save.click()
        expect(page).not_to_have_url(origin + "/admin/ui/agents/new")
        agent_id = kit.config.agents[-1].id
        for label in ("订单审核 助手", "订单审核 / 二组"):
            if label != "订单审核 助手":
                name.fill(label)
            description.fill(f"查询并核对订单 · {label}")
            with page.expect_response(
                lambda r: r.url.endswith(f"/admin/agents/{agent_id}") and r.request.method == "PUT"
            ) as saved:
                save.click()
            assert saved.value.ok
            page.reload()
            expect(name).to_have_value(label)
            expect(page.locator(".editor-heading h1")).to_have_text(label)
            assert kit.config.agents[-1].name == label
            assert kit.config.agents[-1].id == agent_id

        page.goto(origin + "/admin/ui/orchestrations/new")
        name.fill("订单分派")
        page.locator(".member-pool button").filter(has_text="订单审核 / 二组").click()
        tool_name = page.get_by_label("工具名", exact=True)
        save.click()
        expect(tool_name).to_be_focused()
        tool_name.fill("review_orders")
        save.click()
        expect(page).not_to_have_url(origin + "/admin/ui/orchestrations/new")
        page.reload()
        expect(name).to_have_value("订单分派")
        expect(tool_name).to_have_value("review_orders")
        assert kit.config.orchestrations[-1].members[0].agent_ref == agent_id


def test_endpoint_remark_follows_selected_agent_and_remains_optional(tmp_path, admin_page) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="required-browser-admin")
    with admin_page(kit, ScriptedStrandsModel()) as (page, origin):
        page.goto(origin + "/admin/ui/endpoints/new")
        page.get_by_label("管理员 Key").fill("required-browser-admin")
        page.get_by_role("button", name="进入工作台").click()

        remark = page.get_by_label("用途备注")
        expect(remark).to_have_value("coordinator test Agent")
        expect(remark.locator("..").locator(".required-mark")).to_have_count(0)
        target = page.get_by_role("combobox", name="目标", exact=True)
        expect(
            target.locator("xpath=ancestor::section[1]").locator(".required-mark")
        ).to_have_count(0)
        target.click()
        page.get_by_role("option", name="researcher", exact=True).click()
        expect(remark).to_have_value("researcher test Agent")

        remark.clear()
        page.get_by_role("button", name="保存", exact=True).click()
        expect(page).not_to_have_url(origin + "/admin/ui/endpoints/new")
        expect(page.get_by_label("用途备注")).to_have_value("")
