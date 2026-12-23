from __future__ import annotations

from playwright.sync_api import expect

from meldfabric.config.http_startup import HTTPStartupSettings, ResolvedHTTPStartupSettings
from meldfabric.management import create_management_app
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import prepare_test_kit


def test_startup_console_locks_fields_and_saves_settings(tmp_path, monkeypatch, admin_page) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="layout-admin")
    startup = ResolvedHTTPStartupSettings.resolve(HTTPStartupSettings(), port=9000)
    monkeypatch.setattr(kit, "create_app", lambda: create_management_app(kit, startup=startup))
    with admin_page(kit, viewport={"width": 1440, "height": 900}) as (page, origin):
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


def test_transfer_dialog_download_preview_and_publish(tmp_path, admin_page) -> None:
    source = prepare_test_kit(state_dir=tmp_path / "source", admin_key="source-admin")
    with admin_page(source, viewport={"width": 1440, "height": 900}) as (page, origin):
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("source-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("button", name="导出配置", exact=True).click()
        export = page.get_by_role("dialog", name="导出配置")
        expect(export.get_by_text("运行中")).to_be_visible()
        export.get_by_label("管理员 Key").fill("source-admin")
        with page.expect_download(timeout=5000) as download:
            export.get_by_role("button", name="导出并下载").click()
        result = page.get_by_role("dialog", name="保存解密密钥")
        key = result.locator(".technical-id code").inner_text()
        file = tmp_path / download.value.suggested_filename
        download.value.save_as(file)
        assert file.suffix == ".mfc" and key not in file.read_text()

    target = prepare_test_kit(state_dir=tmp_path / "target", admin_key="target-admin")
    with admin_page(target, ScriptedStrandsModel(), viewport={"width": 390, "height": 844}) as (
        page,
        origin,
    ):
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("target-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("button", name="导入配置", exact=True).click()
        dialog = page.get_by_role("dialog", name="导入配置")
        dialog.locator('input[type="file"]').set_input_files(file)
        dialog.get_by_label("解密密钥").fill(key)
        dialog.get_by_role("button", name="预览配置").click()
        expect(dialog.get_by_text("应用后移除")).to_be_visible()
        expect(dialog.get_by_role("button", name="导入并应用")).to_be_disabled()
        assert dialog.locator(".dialog-body").evaluate("e => e.scrollWidth <= e.clientWidth")
        dialog.get_by_role("button", name="仅保存").click()
        expect(page.get_by_text("配置已导入并保存", exact=True)).to_be_visible()
        assert target.runtime_config.endpoints
        page.get_by_role("button", name="应用更新").click()
        confirm = page.get_by_role("dialog", name="应用更新")
        expect(confirm.get_by_text("应用后移除")).to_be_visible()
        confirm.get_by_role("button", name="确认应用").click()
        expect(page.get_by_text("最新配置已应用", exact=True)).to_be_visible()
        assert not target.runtime_config.endpoints


def test_database_settings_and_agent_overrides_keep_urls_write_only(tmp_path, admin_page) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="layout-admin")
    with admin_page(kit, ScriptedStrandsModel(), viewport={"width": 1440, "height": 900}) as (
        page,
        origin,
    ):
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
