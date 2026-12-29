from __future__ import annotations

from playwright.sync_api import expect

from meldfabric.config.http_startup import HTTPStartupSettings, ResolvedHTTPStartupSettings
from meldfabric.config.models import AgentDefinition
from meldfabric.management import create_management_app
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import prepare_test_kit


def test_startup_console_locks_fields_and_saves_settings(tmp_path, monkeypatch, admin_page) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="layout-admin")
    startup = ResolvedHTTPStartupSettings.resolve(
        HTTPStartupSettings(), host="0.0.0.0", port=9000, management_path="/admin"
    )
    monkeypatch.setattr(kit, "create_app", lambda: create_management_app(kit, startup=startup))
    with admin_page(kit, viewport={"width": 1440, "height": 900}) as (page, origin):
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("layout-admin")
        page.get_by_role("button", name="进入工作台").click()

        console = page.locator(".runtime-console")
        port = console.get_by_label("端口 PORT", exact=True)
        expect(port).to_have_value("9000")
        for label in ("监听地址 HOST", "端口 PORT", "后台路径 ADMIN PATH"):
            field = console.get_by_label(label, exact=True)
            expect(field).to_be_disabled()
            field.click(force=True)
            expect(field).not_to_be_focused()
        page.get_by_label("时区", exact=True).focus()
        page.keyboard.press("Tab")
        expect(console.get_by_label("进程数 WORKERS", exact=True)).to_be_focused()
        expect(console.get_by_text("由代码配置", exact=True)).to_have_count(0)
        lock = console.locator(".console-field.locked > svg")
        expect(lock).to_have_count(3)
        expect(lock.first).to_be_visible()
        save = console.get_by_role("button", name="保存配置", exact=True)
        expect(save).to_be_disabled()

        console.get_by_label("进程数 WORKERS", exact=True).fill("2")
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


def assert_import_footer_layout(dialog) -> None:
    footer = dialog.locator(".summary-footer")
    expect(footer.locator("time")).to_be_visible()
    assert footer.evaluate("""footer => {
        const row = footer.getBoundingClientRect();
        const left = footer.querySelector('.picker-note').getBoundingClientRect();
        const right = footer.querySelector('.picker-origin').getBoundingClientRect();
        return Math.abs(left.top - right.top) < 1 && left.right < right.left
            && Math.abs(row.left - left.left) < 1 && Math.abs(row.right - right.right) < 1
            && footer.scrollWidth <= footer.clientWidth;
    }""")


def test_export_switches_versions_without_replacing_the_picker(tmp_path, admin_page) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="layout-admin")
    with admin_page(kit, ScriptedStrandsModel()) as (page, origin):
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("layout-admin")
        page.get_by_role("button", name="进入工作台").click()
        expect(page.locator(".configuration-actions strong")).to_have_text(
            ["配置备份", "配置导出", "配置导入"]
        )
        page.get_by_role("button", name="配置导出").click()
        dialog = page.get_by_role("dialog", name="导出配置")
        picker = dialog.locator(".transfer-picker")
        versions = dialog.locator(".transfer-versions button")
        submit = dialog.get_by_role("button", name="导出并下载")
        search = dialog.get_by_label("搜索配置项")
        search.fill("coordinator")
        dialog.get_by_label("管理员 Key").fill("layout-admin")
        expect(submit).to_be_enabled()
        panel = picker.element_handle()
        assert panel is not None
        surface = dialog.locator(".dialog-surface")
        bounds = surface.bounding_box(), picker.bounding_box()
        pending = []
        page.route("**/admin/config/generations/1/summary", lambda route: pending.append(route))
        versions.last.click()
        expect(picker).to_have_attribute("aria-busy", "true")
        expect(submit).to_be_disabled()
        assert (surface.bounding_box(), picker.bounding_box()) == bounds
        pending.pop().fulfill(status=503, json={"error": {"message": "Preview unavailable"}})
        retry = picker.get_by_role("button", name="重新读取")
        expect(retry).to_be_visible()
        expect(submit).to_be_disabled()
        assert (surface.bounding_box(), picker.bounding_box()) == bounds
        retry.click()
        expect(picker).to_have_attribute("aria-busy", "true")
        versions.first.click()
        expect(submit).to_be_enabled()
        # The older response must not replace the more recently selected configuration.
        with page.expect_request_finished(lambda req: req.url.endswith("/generations/1/summary")):
            pending.pop().continue_()
        expect(search).to_have_value("coordinator")
        expect(picker.get_by_role("checkbox", name="coordinator", exact=True)).to_be_visible()
        assert panel.evaluate("el => el.isConnected")
        assert (surface.bounding_box(), picker.bounding_box()) == bounds


def test_transfer_dialog_download_preview_and_publish(tmp_path, admin_page) -> None:
    source = prepare_test_kit(state_dir=tmp_path / "source", admin_key="source-admin")
    with admin_page(source, viewport={"width": 1440, "height": 900}) as (page, origin):
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("source-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("button", name="配置导出", exact=True).click()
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
        page.get_by_role("button", name="配置导入", exact=True).click()
        dialog = page.get_by_role("dialog", name="导入配置")
        dialog.locator('input[type="file"]').set_input_files(file)
        dialog.get_by_label("解密密钥").fill(key)
        dialog.get_by_role("button", name="预览配置").click()
        expect(dialog.get_by_role("button", name="合并导入")).to_have_attribute(
            "aria-pressed", "true"
        )
        expect(dialog.get_by_role("heading", name="本地版本")).to_be_visible()
        replace = dialog.get_by_role("button", name="覆盖导入")
        expect(replace).not_to_contain_text("本地")
        replace.click()
        expect(dialog.get_by_role("heading", name="本地版本")).to_be_hidden()
        assert_import_footer_layout(dialog)
        dialog.get_by_role("button", name="下一步").click()
        expect(dialog.get_by_text("应用后移除")).to_be_visible()
        expect(dialog.locator(".import-recap")).to_contain_text("覆盖导入")
        dialog.get_by_role("button", name="未保留 14").click()
        expect(dialog.locator(".review-delta.removed")).to_have_count(14)
        dialog.get_by_role("button", name="按包导入 1").click()
        expect(dialog.locator(".review-row")).to_have_count(1)
        expect(dialog.locator(".review-row")).to_contain_text("工作空间设置")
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


def test_database_diagnostics_and_agent_overrides_keep_urls_write_only(
    tmp_path, admin_page
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="layout-admin")
    with admin_page(kit, ScriptedStrandsModel(), viewport={"width": 1440, "height": 900}) as (
        page,
        origin,
    ):
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("layout-admin")
        page.get_by_role("button", name="进入工作台").click()
        expect(page.get_by_role("heading", name="系统配置管理")).to_be_visible()
        expect(page.locator("#database")).to_have_count(0)
        page.goto(origin + "/admin/ui/diagnostics")
        section = page.locator("#database")
        expect(section.get_by_text(kit.repository.database.name, exact=True)).to_be_visible()
        expect(section.get_by_text(kit.agent_database.name, exact=True)).to_be_visible()
        section.get_by_role("button", name="测试Agent 存储库连接").click()
        expect(page.get_by_text("Agent 存储库连接正常", exact=True)).to_be_visible()
        results = section.get_by_role("status")
        expect(results.first).to_have_text("未测试")
        expect(results.last).to_contain_text("连接正常")
        expect(results.last).to_contain_text("ms")
        page.route(
            "**/admin/system/database/test",
            lambda route: route.fulfill(
                json={"reachable": False, "error": "Database connection failed (TimeoutError)"}
            ),
            times=1,
        )
        section.get_by_role("button", name="测试系统库连接").click()
        expect(results.first).to_contain_text("连接失败")
        expect(section).to_contain_text("TimeoutError")
        expect(results.last).to_contain_text("连接正常")
        expect(page.locator(".diagnostic-hero")).to_contain_text("需要处理")
        page.get_by_role("button", name="重新检查").click()
        expect(results.first).to_contain_text("连接正常")
        expect(results.last).to_contain_text("连接正常")
        expect(section).not_to_contain_text("TimeoutError")
        expect(page.locator(".diagnostic-hero")).not_to_contain_text("需要处理")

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
        panel = page.locator(".configuration-management")
        expect(panel).to_be_visible()
        draft = kit.config.model_copy(
            update={"workspace": kit.config.workspace.model_copy(update={"name": "Draft"})}
        )
        kit.repository.save(draft, expected_generation=kit.config.config_generation)
        panel.get_by_role("button", name="配置备份").click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("heading", name="创建备份", exact=True)).to_be_visible()
        expect(dialog.locator(".snapshot-notices")).to_contain_text("尚未应用")
        expect(dialog.locator(".summary-source")).to_contain_text("MeldFabric")
        dialog.get_by_label("备份名称").fill("上线前")
        dialog.get_by_label("备注").fill("已核对资源")
        dialog.get_by_role("button", name="创建备份", exact=True).click()
        expect(panel.get_by_text("上线前")).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        panel.get_by_role("button", name="查看").click()
        expect(dialog.get_by_text("已核对资源")).to_be_visible()
        dialog.get_by_role("button", name="恢复此备份").click()
        expect(dialog.get_by_role("switch", name="恢复前备份当前运行配置")).to_be_checked()
        notice = dialog.locator(".snapshot-notices")
        expect(notice).to_contain_text(f"未应用的配置 #{draft.config_generation + 1}")
        expect(notice).to_contain_text("将被覆盖")
        details = dialog.get_by_role("button", name="备份明细")
        expect(details).to_have_attribute("aria-expanded", "false")
        details.click()
        expect(dialog.locator(".transfer-summary")).to_be_visible()
        details.click()
        assert dialog.locator(".dialog-body").evaluate("e=>e.scrollWidth<=e.clientWidth")
        dialog.get_by_role("button", name="确认恢复并应用").click()
        expect(panel.get_by_text("恢复 v1 前的运行配置")).to_be_visible()
        assert kit.runtime_config == kit.config
        assert kit.config.workspace.name == "MeldFabric"
        original = panel.get_by_role("article").filter(has_text="上线前")
        original.get_by_role("button", name="删除").click()
        dialog.get_by_role("button", name="删除", exact=True).click()
        expect(original).to_have_count(0)
        expect(panel.get_by_role("article")).to_have_count(1)


def test_transfer_picker_locks_dependencies_until_last_reference_is_gone(
    tmp_path, admin_page
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
    with admin_page(kit, ScriptedStrandsModel(), include_orchestrations=False) as (page, origin):
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("source-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("button", name="配置导出", exact=True).click()
        dialog = page.get_by_role("dialog", name="导出配置")
        search = dialog.get_by_label("搜索配置项")
        model = dialog.get_by_role("checkbox", name="Scripted/scripted-model", exact=True)
        provider = dialog.get_by_role("checkbox", name="Scripted", exact=True)
        search.fill("Scripted")
        expect(model).to_be_checked()
        expect(model).to_be_disabled()
        expect(provider).to_be_disabled()
        expect(dialog.get_by_role("checkbox", name="选择全部模型", exact=True)).to_be_disabled()

        # Bulk changes must leave the endpoint's required Agent untouched.
        search.fill("agent")
        dialog.get_by_role("checkbox", name="选择全部Agent", exact=True).uncheck()
        coordinator = dialog.get_by_role("checkbox", name="coordinator", exact=True)
        expect(coordinator).to_be_checked()
        expect(coordinator).to_be_disabled()
        dialog.get_by_role("checkbox", name="agent_endpoint", exact=True).uncheck()
        expect(coordinator).to_be_enabled()
        expect(coordinator).to_be_checked()
        search.fill("Scripted")
        expect(model).to_be_disabled()
        search.fill("coordinator")
        coordinator.uncheck()
        search.fill("Scripted")
        expect(model).to_be_enabled()
        expect(model).to_be_checked()
        model.uncheck()
        expect(provider).to_be_enabled()

        # Implicit dependencies disappear again when their only owner is removed.
        dialog.get_by_role("button", name="清空").click()
        search.fill("coordinator")
        coordinator.check()
        search.fill("Scripted")
        expect(model).to_be_checked()
        expect(model).to_be_disabled()
        expect(provider).to_be_disabled()
        search.fill("coordinator")
        coordinator.uncheck()
        search.fill("Scripted")
        expect(model).not_to_be_checked()
        expect(model).to_be_enabled()
        expect(provider).not_to_be_checked()
        expect(provider).to_be_enabled()


def test_transfer_select_dependencies_and_resolve_agent_name(tmp_path, admin_page) -> None:
    source = prepare_test_kit(state_dir=tmp_path / "source", admin_key="source-admin")
    with admin_page(source, ScriptedStrandsModel()) as (page, origin):
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("source-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("button", name="配置导出", exact=True).click()
        dialog = page.get_by_role("dialog", name="导出配置")
        expect(dialog.get_by_text("运行中")).to_be_visible()
        dialog.get_by_role("button", name="清空").click()
        dialog.get_by_label("搜索配置项").fill("agent_endpoint")
        dialog.get_by_role("checkbox", name="agent_endpoint", exact=True).check()
        expect(dialog.locator(".picker-note")).to_contain_text("已选 4 项")
        expect(dialog.locator(".picker-note")).to_contain_text("3 项必选")
        dialog.get_by_label("搜索配置项").fill("coordinator")
        expect(dialog.get_by_role("checkbox", name="coordinator", exact=True)).to_be_disabled()
        dialog.get_by_label("管理员 Key").fill("source-admin")
        with page.expect_download(timeout=5000) as download:
            dialog.get_by_role("button", name="导出并下载").click()
        key = (
            page.get_by_role("dialog", name="保存解密密钥")
            .locator(".technical-id code")
            .inner_text()
        )
        file = tmp_path / download.value.suggested_filename
        download.value.save_as(file)
        page.get_by_role("button", name="完成", exact=True).click()
        page.get_by_role("button", name="配置导入", exact=True).click()
        dialog = page.get_by_role("dialog", name="导入配置")
        dialog.locator('input[type="file"]').set_input_files(file)
        dialog.get_by_label("解密密钥").fill(key)
        dialog.get_by_role("button", name="预览配置").click()
        dialog.get_by_role("button", name="下一步").click()
        expect(dialog.get_by_text("自动复用 4 项", exact=True)).to_be_visible()
        expect(dialog.locator(".review-delta.unchanged")).to_have_count(4)
        reused = dialog.locator(".review-row").filter(has_text="coordinator")
        expect(reused).to_contain_text("ID 和配置一致")
        reused.get_by_role("button").click()
        expect(reused.locator(".review-details")).to_contain_text("agent_coordinator")
    target = prepare_test_kit(state_dir=tmp_path / "target", admin_key="target-admin")
    target.repository.create_snapshot(label="初始配置")
    target.repository.save(
        target.config.model_copy(
            update={"agents": [AgentDefinition(id="local", name="coordinator")]}
        ),
        expected_generation=target.config.config_generation,
    )
    with admin_page(target, viewport={"width": 1280, "height": 850}) as (page, origin):
        page.goto(origin + "/admin/ui/system")
        page.get_by_label("管理员 Key").fill("target-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("button", name="配置导入", exact=True).click()
        dialog = page.get_by_role("dialog", name="导入配置")
        dialog.locator('input[type="file"]').set_input_files(file)
        dialog.get_by_label("解密密钥").fill(key)
        dialog.get_by_role("button", name="预览配置").click()
        expect(dialog.get_by_text("最新", exact=True)).to_be_visible()
        merge = dialog.get_by_role("button", name="合并导入")
        expect(merge).to_contain_text("本地 #2")
        expect(merge).to_contain_text("新配置 #3")
        dialog.get_by_role("button", name="备份", exact=True).click()
        expect(merge).to_contain_text("本地 #1")
        dialog.get_by_role("button", name="下一步").click()
        expect(dialog.locator(".import-recap")).to_contain_text("本地 #1")
        expect(dialog.get_by_text("与最新配置 #2 对比")).to_be_visible()
        dialog.get_by_role("button", name="上一步").click()
        dialog.get_by_role("button", name="配置版本", exact=True).click()
        expect(merge).to_contain_text("本地 #2")
        dialog.get_by_label("搜索配置项").fill("coordinator")
        coordinator = dialog.get_by_role("checkbox", name="coordinator", exact=True)
        expect(coordinator).to_be_checked()
        expect(coordinator).to_be_disabled()
        dialog.get_by_role("button", name="清空").click()
        expect(merge).to_contain_text("包内 0 项")
        dialog.get_by_label("搜索配置项").fill("agent_endpoint")
        dialog.get_by_role("checkbox", name="agent_endpoint", exact=True).check()
        expect(merge).to_contain_text("包内 4 项")
        dialog.get_by_role("button", name="覆盖导入").click()
        merge.click()
        expect(merge).to_contain_text("本地 #2")
        dialog.get_by_label("搜索配置项").clear()
        expect(dialog.locator(".picker-note")).to_contain_text("已选 4 项")
        expect(dialog.locator(".picker-note")).to_contain_text("3 项必选")
        assert_import_footer_layout(dialog)
        dialog.get_by_role("button", name="下一步").click()
        dialog.get_by_role("button", name="两者保留").click()
        expect(dialog.get_by_label("新名称")).to_have_value("")
        dialog.get_by_role("button", name="检查结果").click()
        expect(page.get_by_text("请为「coordinator」填写新名称")).to_be_visible()
        dialog.get_by_label("新名称").fill("team assistant")
        expect(dialog.locator(".conflict-compare")).to_contain_text("Scripted/scripted-model")
        page.set_viewport_size({"width": 390, "height": 844})
        assert dialog.locator(".dialog-body").evaluate("e=>e.scrollWidth<=e.clientWidth")
        dialog.get_by_role("button", name="检查结果").click()
        dialog.get_by_role("button", name="两者保留 1").click()
        copied = dialog.locator(".review-row")
        expect(copied).to_have_count(1)
        expect(copied.locator(".review-reason")).to_contain_text("ID 不同")
        copied.get_by_role("button").click()
        expect(copied.locator(".review-details")).to_contain_text("team assistant")
        assert dialog.locator(".dialog-body").evaluate("e=>e.scrollWidth<=e.clientWidth")
        dialog.get_by_role("button", name="仅保存").click()
        expect(page.get_by_text("配置已导入并保存", exact=True)).to_be_visible()
        result = target.repository.load_config()
        assert [a.name for a in result.agents] == ["coordinator", "team assistant"]
        assert result.endpoints[0].target_ref == result.agents[1].id
