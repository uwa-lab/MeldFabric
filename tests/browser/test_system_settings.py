from __future__ import annotations

import asyncio

from playwright.sync_api import expect, sync_playwright

from meldfabric.config.http_startup import HTTPStartupSettings, ResolvedHTTPStartupSettings
from meldfabric.management import create_management_app
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit


def test_startup_console_locks_fields_and_saves_settings(
    tmp_path, monkeypatch, serve_admin
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="layout-admin")
    startup = ResolvedHTTPStartupSettings.resolve(HTTPStartupSettings(), port=9000)
    monkeypatch.setattr(kit, "create_app", lambda: create_management_app(kit, startup=startup))
    origin = serve_admin(kit)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("layout-admin")
        page.get_by_role("button", name="进入工作台").click()

        console = page.locator(".runtime-console")
        port = console.get_by_label("PORT", exact=True)
        expect(port).to_have_value("9000")
        expect(port).to_have_attribute("readonly", "")
        expect(console.get_by_text("由代码配置", exact=True)).to_have_count(0)
        lock = console.locator(".console-field.locked > svg")
        expect(lock).to_be_visible()
        save = console.get_by_role("button", name="保存配置", exact=True)
        expect(save).to_be_disabled()

        console.get_by_label("WORKERS", exact=True).fill("2")
        expect(save).to_be_enabled()

        with page.expect_response(
            lambda response: (
                response.url.endswith("/admin/system/startup-settings")
                and response.request.method == "PATCH"
            )
        ) as saved:
            save.click()
        assert saved.value.status == 200
        assert saved.value.request.post_data_json["patch"] == {"workers": 2}
        expect(save).to_be_disabled()
        expect(console.get_by_role("status")).to_contain_text("待重启生效")
        stored = kit.repository.load_http_startup_settings(kit.config.workspace.id)
        assert stored.values.workers == 2
        assert stored.values.port == 8000

        expect(page.get_by_role("heading", name="数据库导出")).to_be_visible()
        page.get_by_role("button", name="导出数据库").click()
        export = page.get_by_role("dialog", name="导出到其他数据库")
        target = tmp_path / "export.sqlite"
        export.get_by_label("连接 URL").fill(f"sqlite:///{target}")
        export.get_by_label("管理员 Key").fill("layout-admin")
        export.get_by_role("button", name="开始导出").click()
        expect(export.get_by_text("导出数据已通过校验", exact=True)).to_be_visible()
        expect(page.get_by_text("数据库导出完成", exact=True)).to_be_visible()
        expect(export.get_by_text("导出 ID")).to_be_visible()
        assert target.is_file()
        browser.close()


def test_database_settings_and_agent_overrides_keep_urls_write_only(tmp_path, serve_admin) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="layout-admin")
    asyncio.run(configure_strands_workspace(kit, ScriptedStrandsModel()))
    origin = serve_admin(kit)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("layout-admin")
        page.get_by_role("button", name="进入工作台").click()
        section = page.locator("#database")
        expect(section.get_by_text(kit.repository.database.name, exact=True)).to_be_visible()
        expect(section.get_by_text(kit.agent_database.name, exact=True)).to_be_visible()
        section.get_by_role("button", name="测试Agent 存储库连接").click()
        expect(page.get_by_text("Agent 存储库连接正常", exact=True)).to_be_visible()

        page.goto(origin + "/admin/ui/agents/agent_coordinator")
        page.get_by_role("button", name="会话与记忆", exact=True).click()
        page.get_by_role("switch", name="启用会话快照").click()
        page.get_by_role("switch", name="启用长期记忆").click()
        timing = page.get_by_role("combobox", name="保存时机")
        namespace = page.get_by_label("命名空间", exact=True)
        memory = page.get_by_role("combobox", name="长期记忆数据库")
        for title, description, setting in (
            ("会话快照数据库", "保存会话消息和 Agent 状态", timing),
            ("长期记忆数据库", "每个 Agent 按用户分别保存记忆。", namespace),
        ):
            database_box = page.get_by_role("combobox", name=title).bounding_box()
            setting_box = setting.bounding_box()
            description_box = page.get_by_text(description).bounding_box()
            title_box = page.get_by_role("heading", name=title, exact=True).bounding_box()
            assert database_box and setting_box and description_box and title_box
            assert database_box["x"] < setting_box["x"]
            database_bottom = database_box["y"] + database_box["height"]
            setting_bottom = setting_box["y"] + setting_box["height"]
            assert abs(database_bottom - setting_bottom) <= 1
            assert title_box["y"] - (description_box["y"] + description_box["height"]) >= 16

        memory.click()
        page.get_by_role("option", name="自定义连接").click()
        memory_url = page.get_by_label("长期记忆数据库连接 URL")
        memory_url.fill("sqlite:///browser-memory.db")
        page.get_by_role("button", name="测试长期记忆数据库连接").click()
        expect(page.get_by_text("数据库连接正常", exact=True)).to_be_visible()
        page.get_by_role("button", name="保存", exact=True).click()
        expect(memory_url).to_have_value("")

        page.set_viewport_size({"width": 390, "height": 844})
        memory_box = memory.bounding_box()
        namespace_box = namespace.bounding_box()
        url_box = memory_url.bounding_box()
        assert memory_box and namespace_box and url_box
        assert memory_box["y"] < namespace_box["y"] < url_box["y"]
        browser.close()
