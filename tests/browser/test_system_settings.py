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


def test_workspace_snapshot_preview_and_recovery(tmp_path, admin_page) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="layout-admin")
    with admin_page(kit, ScriptedStrandsModel(), viewport={"width": 1440, "height": 900}) as (
        page,
        origin,
    ):
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("layout-admin")
        page.get_by_role("button", name="进入工作台").click()
        panel = page.locator(".snapshot-workbench")
        expect(panel).to_be_visible()
        draft = kit.config.model_copy(
            update={"workspace": kit.config.workspace.model_copy(update={"name": "Draft"})}
        )
        kit.repository.save(draft, expected_generation=kit.config.config_generation)
        panel.get_by_role("button", name="创建快照").click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_text("创建工作空间快照", exact=True)).to_be_visible()
        expect(dialog.locator(".snapshot-notices")).to_contain_text("尚未应用")
        expect(dialog.locator(".summary-source")).to_contain_text("MeldFabric")
        dialog.get_by_label("快照名称").fill("上线前")
        dialog.get_by_label("备注").fill("已核对资源")
        dialog.get_by_role("button", name="创建快照", exact=True).click()
        expect(panel.get_by_text("上线前")).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        panel.get_by_role("button", name="查看").click()
        expect(dialog.get_by_text("已核对资源")).to_be_visible()
        dialog.get_by_role("button", name="恢复此快照").click()
        expect(dialog.get_by_role("switch", name="恢复前为当前运行配置创建快照")).to_be_checked()
        notice = dialog.locator(".snapshot-notices")
        expect(notice).to_contain_text(f"未应用的配置 #{draft.config_generation + 1}")
        expect(notice).to_contain_text("将被覆盖")
        details = dialog.get_by_role("button", name="快照明细")
        expect(details).to_have_attribute("aria-expanded", "false")
        details.click()
        expect(dialog.locator(".transfer-summary")).to_be_visible()
        details.click()
        assert dialog.locator(".dialog-body").evaluate("e=>e.scrollWidth<=e.clientWidth")
        dialog.get_by_role("button", name="确认恢复并应用").click()
        expect(panel.get_by_text("恢复 v1 前的运行配置")).to_be_visible()
        assert kit.runtime_config == kit.config
        assert kit.config.workspace.name == "MeldFabric"
