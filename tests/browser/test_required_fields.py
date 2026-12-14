from __future__ import annotations

import asyncio

from playwright.sync_api import expect, sync_playwright

from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit


def test_agent_required_fields_survive_tab_changes_and_prefilled_selects_are_unmarked(
    tmp_path, serve_admin
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="required-browser-admin")
    asyncio.run(configure_strands_workspace(kit, ScriptedStrandsModel()))
    origin = serve_admin(kit)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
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
        save.click()
        expect(page).not_to_have_url(origin + "/admin/ui/agents/new")
        browser.close()


def test_endpoint_remark_follows_selected_agent_and_remains_optional(tmp_path, serve_admin) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="required-browser-admin")
    asyncio.run(configure_strands_workspace(kit, ScriptedStrandsModel()))
    origin = serve_admin(kit)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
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
        browser.close()
