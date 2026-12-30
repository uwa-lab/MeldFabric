from __future__ import annotations

from io import BytesIO
from typing import Any
from zipfile import ZipFile

from playwright.sync_api import expect
from pydantic import BaseModel, Field

from meldfabric import register
from meldfabric.config.reconciliation import (
    ReconciliationEffect,
    ReconciliationIssue,
    ReconciliationReport,
)
from meldfabric.events import BeforeInvocationEvent, BeforeToolCallEvent
from meldfabric.interventions import Proceed
from meldfabric.models import DiscoveredModel
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import prepare_test_kit


def test_reconciliation_warning_explains_subject_impact_and_sums_planes(
    tmp_path, monkeypatch, admin_page
) -> None:
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")
    kit = prepare_test_kit(state_dir=tmp_path)
    issue = ReconciliationIssue(
        code="REGISTRATION_MISSING",
        severity="warning",
        registration_kind="tool",
        registration_id="orders.lookup",
        subject_name="order_lookup",
        resource_id="orders.lookup",
        message="legacy backend message",
        effects=[
            ReconciliationEffect(
                entity_type="agent",
                entity_id="agent_orders",
                entity_name="订单助手",
                relation="has an affected binding",
            )
        ],
    )
    normalized_issue = ReconciliationIssue(
        code="CONFIG_NORMALIZED",
        severity="info",
        registration_kind="hook",
        registration_id="audit.lifecycle",
        subject_name="audit_hook",
        resource_id="hook_audit",
        message="legacy backend message",
        details={
            "removed_fields": ["legacy_channel"],
            "defaulted_fields": ["audit_level"],
            "normalized_fields": ["retry_count"],
        },
    )
    report = ReconciliationReport(
        config_generation=kit.config.config_generation,
        catalog_digest=kit.catalog_digest,
        changed=True,
        issues=[issue, normalized_issue],
    )
    kit._active_reconciliation = report
    kit._latest_reconciliation = report
    with admin_page(kit) as (page, origin):
        page.goto(origin + "/admin/ui")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()

        bell = page.get_by_role("button", name="查看代码与配置影响")
        expect(bell.locator("span")).to_have_text("4")
        bell.click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("heading", name="资源失效预警")).to_be_visible()
        expect(dialog).to_contain_text("工具 order_lookup 丢失")
        expect(dialog).to_contain_text("下次保存最新配置时会移除失效项")
        expect(dialog).to_contain_text("Hook audit_hook 配置已调整")
        expect(dialog).to_contain_text(
            "audit_level，并使用代码中声明的默认值"  # noqa: RUF001
        )
        expect(dialog.get_by_text("受影响范围", exact=True)).to_be_visible()
        expect(dialog).to_contain_text("订单助手")
        warning_list = dialog.locator(".reconciliation-list")
        assert warning_list.evaluate("element => getComputedStyle(element).overflowY") == "auto"


def dismiss_notifications(page):
    # Stacked success notifications can cover a dialog's actions for eight seconds.
    page.locator(".toast button").evaluate_all("buttons => buttons.forEach(b => b.click())")


def test_provider_is_saved_then_discovers_and_registers_models(
    tmp_path, monkeypatch, admin_page
) -> None:
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")
    monkeypatch.delenv("MELDFABRIC_MASTER_KEY", raising=False)
    kit = prepare_test_kit(state_dir=tmp_path)
    alpha_name = "anthropic/claude-chat-alpha"

    class Adapter:
        name = "openai_compatible"
        requires_api_key = True

        async def discover(self, provider, *, api_key):
            assert api_key == "browser-model-key"
            return [
                DiscoveredModel(id="chat-beta", metadata={}),
                DiscoveredModel(id=alpha_name, metadata={"owned_by": "anthropic"}),
                DiscoveredModel(id="vision", metadata={}),
            ]

    kit.model_adapters.register(Adapter())
    with admin_page(kit) as (page, origin):
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(origin + "/admin/ui/resources/models")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()
        tabs = page.get_by_role("navigation", name="模型页面").get_by_role("link")
        expect(tabs).to_have_text(["模型提供商", "模型广场"])
        expect(tabs.first).to_have_attribute("aria-current", "page")
        expect(tabs.last).to_have_attribute("aria-current", "false")
        page.get_by_role("link", name="添加提供商").click()

        page.get_by_role("tab", name="自定义 Header").click()
        expect(page.get_by_text("自定义请求 Header", exact=True)).to_have_count(0)
        page.get_by_role("tab", name="基本配置").click()
        page.get_by_label("名称").fill("公司服务")
        page.get_by_label("服务地址").fill("https://openrouter.ai/api/v1")
        page.get_by_label("API Key").fill("browser-model-key")
        page.get_by_role("button", name="保存").click()
        overview = page.get_by_role("region", name="连接概览")
        expect(overview.get_by_text("https://openrouter.ai/api/v1", exact=True)).to_be_visible()
        expect(overview.get_by_text("0 / 待探测", exact=True)).to_be_visible()
        provider_id = kit.config.resources.model_providers[0].id
        detail_url = f"{origin}/admin/ui/resources/models?tab=providers&provider={provider_id}"
        page.goto(f"{origin}/admin/ui/resources/models/{provider_id}?entity=model_providers")
        expect(page).to_have_url(detail_url)
        expect(page.locator(".editor-title-row .technical-id")).to_contain_text(provider_id)

        edit_button = overview.get_by_role("button", name="编辑提供商")
        provider_editor = page.get_by_role("dialog", name="编辑提供商")
        edit_button.click()
        expect(provider_editor.locator(".dialog-head")).to_contain_text("公司服务")
        expect(provider_editor.locator(".dialog-head")).not_to_contain_text(provider_id)
        provider_editor.get_by_label("请求超时").fill("45")
        provider_editor.get_by_role("button", name="取消").click()
        expect(overview).to_contain_text("30 秒")
        edit_button.click()
        provider_editor.get_by_label("请求超时").fill("45")
        provider_editor.get_by_role("tab", name="自定义 Header").click()
        provider_editor.get_by_role("button", name="自定义 Header · 添加字段").click()
        field_editor = page.get_by_role("dialog", name="添加字段")
        expect(field_editor).to_be_visible()
        field_editor.get_by_label("字段名", exact=True).fill("X-Workspace")
        field_editor.get_by_label("字段名", exact=True).hover()
        page.mouse.down()
        page.mouse.move(8, 8, steps=6)
        page.mouse.up()
        expect(field_editor.get_by_label("字段名", exact=True)).to_have_value("X-Workspace")
        page.mouse.click(8, 8)
        expect(field_editor).not_to_be_visible()
        expect(provider_editor).to_be_visible()
        provider_editor.get_by_role("button", name="导入 JSON").click()
        page.get_by_label("JSON 数据").fill('{"X-Workspace":"lab"}')
        page.get_by_role("button", name="校验并预览").click()
        page.get_by_role("button", name="确认导入").click()
        provider_editor.get_by_role("button", name="保存").click()
        expect(overview).to_contain_text("45 秒")
        assert kit.config.resources.model_providers[0].headers == {"X-Workspace": "lab"}
        expect(page).to_have_url(detail_url)

        model_list = page.get_by_role("region", name="模型列表")
        model_list.get_by_role("button", name="添加模型").click()
        model_editor = page.get_by_role("dialog", name="添加模型")
        model_editor.get_by_label("服务商模型 ID").fill("custom-chat")
        expect(model_editor.get_by_role("radio", name="Chat Completions API")).to_be_checked()
        model_editor.get_by_role("radio", name="Responses API").click()
        model_editor.get_by_label("温度", exact=True).fill("0.25")
        model_editor.get_by_label("Top P", exact=True).fill("0.9")
        model_editor.get_by_label("Top P", exact=True).clear()
        model_editor.get_by_role("tab", name="模型能力").click()
        model_editor.get_by_role("radiogroup", name="工具调用").get_by_role(
            "radio", name="支持", exact=True
        ).click()
        model_editor.get_by_role("button", name="保存").click()
        manual_model = model_list.get_by_role("article").filter(has_text="custom-chat")
        expect(manual_model).to_contain_text("LLM")
        model = kit.config.resources.models[0]
        assert model.protocol == "responses"
        assert model.temperature == 0.25 and model.top_p is None
        assert model.capabilities.tool_calling is True
        expect(page).to_have_url(detail_url)

        model_edit = page.get_by_role("dialog", name="编辑模型")
        manual_model.click(position={"x": 6, "y": 6})
        expect(model_edit).to_be_visible()
        model_edit.get_by_role("button", name="取消").click()
        page.get_by_role("button", name="查看引用").click()
        references = page.get_by_role("dialog", name="资源引用")
        references.get_by_role("button", name="公司服务/custom-chat").click()
        model_subtitle = model_edit.locator(".dialog-head .ui-description")
        expect(model_subtitle).to_have_text("公司服务/custom-chat")
        model_name_field = model_edit.get_by_label("服务商模型 ID")
        expect(model_name_field).to_have_value("custom-chat")
        model_name_field.fill("discarded-name")
        model_edit.get_by_role("button", name="取消").click()
        expect(manual_model).to_be_visible()
        expect(page).to_have_url(detail_url)

        model_list.get_by_role("button", name="探测模型").click()
        discovery = page.get_by_role("dialog", name="探测模型")
        alpha = discovery.get_by_role("article").filter(has_text=alpha_name)
        expect(alpha.get_by_role("img", name="Anthropic")).to_be_visible()
        expect(alpha).to_contain_text("归属 anthropic")
        search_models = discovery.get_by_role("searchbox", name="检索模型")
        search_models.fill("chat-")
        select_all = discovery.get_by_role("checkbox", name="全选当前结果")
        select_all.check()
        discovery.get_by_role("combobox", name="chat-beta 的模型类别").click()
        page.get_by_role("option", name="EMBEDDING").click()
        search_models.fill("vision")
        dismiss_notifications(page)
        discovery.get_by_role("button", name="注册 2 个模型").click()
        expect(discovery).to_be_hidden()
        expect(model_list.get_by_role("article").filter(has_text="chat-beta")).to_contain_text(
            "EMBEDDING"
        )
        expect(overview.get_by_text("3 / 4", exact=True)).to_be_visible()

        registered_alpha = model_list.get_by_role("article").filter(has_text=alpha_name)
        registered_alpha.get_by_role("button", name="删除", exact=True).click()
        page.get_by_role("dialog", name="删除模型注册").get_by_role(
            "button", name="删除", exact=True
        ).click()
        expect(registered_alpha).to_have_count(0)
        expect(overview.get_by_text("2 / 4", exact=True)).to_be_visible()
        model_list.get_by_role("button", name="探测模型").click()
        expect(discovery.get_by_role("article").first).to_contain_text(alpha_name)
        search_models.fill("chat-beta")
        expect(select_all).to_be_disabled()
        search_models.fill("")
        discovery.get_by_role("checkbox", name=f"选择 {alpha_name}").check()
        dismiss_notifications(page)
        discovery.get_by_role("button", name="注册 1 个模型").click()
        expect(registered_alpha).to_be_visible()
        expect(overview.get_by_text("3 / 4", exact=True)).to_be_visible()

        page.get_by_role("link", name="模型广场", exact=True).click()
        expect(page).to_have_url(origin + "/admin/ui/resources/models?tab=plaza")
        expect(tabs.last).to_have_attribute("aria-current", "page")
        alpha_switch = page.get_by_role("switch", name=f"{alpha_name} 启用状态")
        beta_switch = page.get_by_role("switch", name="chat-beta 启用状态")
        models = {model.model_name: model.id for model in kit.config.resources.models}
        beta_id = models["chat-beta"]
        alpha_test = page.get_by_role("button", name=f"测试 公司服务/{alpha_name}")
        beta_test = page.get_by_role("button", name="测试 公司服务/chat-beta")
        beta_card = page.get_by_role("article").filter(has=beta_test)
        pencil = beta_card.locator(".catalog-entry-name .icon")
        expect(pencil).to_have_css("opacity", "0")
        beta_card.hover()
        expect(pencil).to_have_css("opacity", "1")
        beta_card.click(position={"x": 6, "y": 6})
        expect(model_subtitle).to_have_text("公司服务/chat-beta")
        expect(model_edit.locator(".dialog-head")).not_to_contain_text(beta_id)
        model_edit.get_by_role("button", name="取消").click()
        list_view = page.get_by_role("radio", name="列表")
        expect(beta_test).to_have_css("opacity", "0")
        beta_card.hover()
        expect(beta_test).to_have_css("opacity", "1")
        expect(alpha_test).to_have_css("opacity", "0")
        test_url = f"{origin}/admin/resources/model-providers/test-preview"
        pending_test = []
        page.route(test_url, lambda route: pending_test.append(route), times=1)
        with page.expect_request(test_url) as request:
            beta_test.click()
        try:
            payload = request.value.post_data_json
            assert payload["model"]["id"] == beta_id
            assert payload["resource"]["id"] == kit.config.resources.model_providers[0].id
            expect(beta_test).to_be_disabled()
            list_view.hover()
            expect(beta_test).not_to_have_css("opacity", "0")
            list_view.click()
            expect(beta_test).to_have_text("测试中")
        finally:
            pending_test.pop().fulfill(json={"ok": True, "duration_ms": 246, "dimensions": 768})
        expect(
            page.get_by_text("「公司服务/chat-beta」测试通过 · 响应延迟 246 ms · 向量维度 768")
        ).to_be_visible()
        expect(model_edit).not_to_be_visible()
        expect(beta_test).to_be_enabled()

        save_url = f"{origin}/admin/resources/models/{beta_id}"
        pending_save = []
        page.route(save_url, lambda route: pending_save.append(route), times=1)
        with page.expect_request(save_url):
            beta_switch.click()
        try:
            expect(beta_switch).to_be_disabled()
            expect(alpha_switch).to_be_enabled()
            expect(alpha_switch).to_be_checked()
        finally:
            pending_save.pop().continue_()
        expect(beta_switch).not_to_be_checked()
        beta_switch.click()
        expect(beta_switch).to_be_checked()

        created_agent = page.request.post(
            origin + "/admin/agents",
            headers={"Authorization": "Bearer browser-admin"},
            data={
                "resource": {"name": "模型助手", "model_ref": models[alpha_name]},
                "expected_generation": kit.config.config_generation,
                "expected_catalog_digest": kit.catalog_digest,
            },
        )
        assert created_agent.ok, created_agent.text()
        page.reload()
        alpha_switch.click()
        confirmation = page.get_by_role("dialog", name=f"停用「{alpha_name}」")
        expect(confirmation).to_contain_text("模型助手")
        confirmation.get_by_role("button", name="停用", exact=True).click()
        expect(alpha_switch).not_to_be_checked()
        expect(alpha_switch).to_be_enabled()

        page.get_by_role("link", name="模型提供商", exact=True).click()
        provider_link = page.get_by_role("link", name="公司服务", exact=True)
        provider_switch = page.get_by_role("switch", name="公司服务 启用状态")
        provider_switch.click()
        expect(provider_switch).not_to_be_checked()
        expect(provider_switch).to_be_enabled()
        provider_card = page.locator(".entity-card").filter(has=provider_link)
        provider_card.hover()
        expect(provider_card.locator(".catalog-entry-name .icon")).to_have_css("opacity", "1")
        provider_card.click(position={"x": 6, "y": 6})
        expect(model_list).to_be_visible()
        expect(overview.get_by_text("3 / 4", exact=True)).to_be_visible()
        page.get_by_role("link", name="模型广场", exact=True).click()
        expect(beta_switch).to_be_disabled()
        expect(beta_switch).not_to_be_checked()
        expect(beta_test).to_be_disabled()

        page.go_back()
        provider_switch.press("Space")
        expect(provider_switch).to_be_checked()
        expect(alpha_switch).not_to_be_checked()
        expect(beta_switch).to_be_checked()
        model_list.get_by_role("radio", name="列表").click()
        page.set_viewport_size({"width": 390, "height": 600})
        model_list.get_by_role("article").filter(has_text="chat-beta").get_by_role(
            "button", name="编辑"
        ).click()
        expect(model_name_field).to_have_value("chat-beta")
        expect(model_edit.get_by_role("combobox", name="模型服务商")).to_have_count(0)
        model_name_field.fill("chat-beta-updated")
        save_model = model_edit.get_by_role("button", name="保存")
        expect(save_model).to_be_in_viewport()
        dismiss_notifications(page)
        save_model.click()
        expect(model_list.get_by_text("chat-beta-updated", exact=True)).to_be_visible()
        expect(page).to_have_url(detail_url)
        page.set_viewport_size({"width": 1280, "height": 720})
        page.get_by_role("button", name="删除提供商").click()
        deletion = page.get_by_role("dialog", name="永久删除提供商")
        expect(deletion).to_contain_text("3 个已注册模型")
        deletion.get_by_role("button", name="删除", exact=True).click()
        expect(page).to_have_url(origin + "/admin/ui/resources/models?tab=providers")
        expect(provider_link).to_have_count(0)
        assert not errors


def test_selectively_imports_local_skills_into_the_library(
    tmp_path, monkeypatch, admin_page
) -> None:
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")
    skill_dir = tmp_path / "skills" / "reviewer"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: reviewer\ndescription: Review changes carefully\n"
        "allowed-tools: [read_file]\n---\nInstructions\n",
        encoding="utf-8",
    )
    notes = skill_dir.parent / "team-notes.md"
    note_text = "---\nname: notes\ndescription: Summarize team notes\n---\nSummarize decisions.\n"
    notes.write_text(note_text, encoding="utf-8")
    (skill_dir.parent / "private.md").write_text(
        "---\nname: private-notes\ndescription: Personal notes\n---\nPrivate workflow.\n",
        encoding="utf-8",
    )
    scripts = skill_dir / "scripts" / "checks"
    scripts.mkdir(parents=True)
    (scripts / "verify.py").write_text("print('Verified')\n", encoding="utf-8")
    kit = prepare_test_kit(state_dir=tmp_path)
    initial_generation = kit.config.config_generation
    with admin_page(kit) as (page, origin):
        page.goto(origin + "/admin/ui/resources/skill_sources")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("link", name="添加 Skill", exact=True).click()
        expect(page.get_by_role("heading", level=1, name="添加 Skill")).to_be_visible()
        path = page.get_by_label("服务器路径")
        next_step = page.get_by_role("button", name="下一步", exact=True)
        path.fill("./missing")
        next_step.click()
        expect(page.get_by_role("alert")).to_contain_text("Skill source directory does not exist")
        expect(path).to_be_visible()
        assert not kit.config.resources.skill_sources

        path.fill("./skills")
        next_step.click()
        candidates = page.get_by_role("region", name="候选 Skill")
        skill_list = candidates.locator(".entity-list")
        import_button = page.get_by_role("button", name="导入", exact=True)
        expect(skill_list.get_by_role("checkbox")).to_have_count(3)
        expect(import_button).to_be_disabled()
        reviewer = candidates.get_by_role("checkbox", name="选择 reviewer")
        team_notes = candidates.get_by_role("checkbox", name="选择 notes", exact=True)
        select_all = candidates.get_by_role("checkbox", name="全选", exact=True)
        select_all.check()
        expect(skill_list.get_by_role("checkbox", checked=True)).to_have_count(3)
        search = candidates.get_by_label("搜索候选 Skill")
        search.fill("private")
        select_all.uncheck()
        search.clear()
        expect(select_all).to_have_js_property("indeterminate", True)
        assert not kit.config.resources.skill_sources
        notes.write_text(note_text + "Updated after preview.\n", encoding="utf-8")
        import_button.click()
        expect(page.get_by_role("alert")).to_contain_text("Selected Skills changed")
        assert kit.config.config_generation == initial_generation

        page.get_by_role("button", name="上一步", exact=True).click()
        expect(path).to_have_value("./skills")
        next_step.click()
        expect(reviewer).not_to_be_checked()
        reviewer.check()
        team_notes.check()
        import_button.click()
        expect(page).to_have_url(origin + "/admin/ui/resources/skill_sources")
        expect(page.locator(".directory-grid .entity-card")).to_have_count(2)
        expect(page.locator(".directory-grid").get_by_role("switch")).to_have_count(0)
        expect(page.get_by_label("状态筛选", exact=True)).to_have_count(0)
        sources = {source.name: source for source in kit.config.resources.skill_sources}
        assert set(sources) == {"reviewer", "notes"}
        assert kit.config.config_generation == initial_generation + 1
        package = kit.skills.resolve_path(sources["reviewer"], workspace_id=kit.config.workspace.id)
        assert (package / "reviewer/scripts/checks/verify.py").is_file()

        page.get_by_role("radio", name="列表", exact=True).click()
        expect(page.locator(".entity-list .entity-row")).to_have_count(2)
        requested_urls = []
        page.on("request", lambda request: requested_urls.append(request.url))
        page.locator(".entity-open").filter(has_text="reviewer").click()
        expect(page.get_by_role("heading", name="reviewer", level=1)).to_be_visible()
        expect(page.get_by_text("Review changes carefully", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="扫描 Skill", exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="替换文件包", exact=True)).to_have_count(0)
        assert not any(url.endswith("/scan") for url in requested_urls)


def test_upload_imports_only_checked_skills_for_agent_mounting(tmp_path, monkeypatch, admin_page):
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")
    kit = prepare_test_kit(state_dir=tmp_path)

    def respond(messages, _tools, index):
        if index == 1:
            return {"tool": {"name": "skills", "input": {"skill_name": "reviewer"}}}
        assert "Read the pending changes carefully." in str(messages)
        assert "references/internal/checklist.md" in str(messages)
        return "Skill instructions loaded"

    model = ScriptedStrandsModel(respond)
    archive = BytesIO()
    with ZipFile(archive, "w") as bundle:
        bundle.writestr(
            "team/reviewer/SKILL.md",
            "---\nname: reviewer\ndescription: Review pending changes\n---\n"
            "Read the pending changes carefully.",
        )
        bundle.writestr("team/reviewer/references/internal/checklist.md", "Check the report.")
        bundle.writestr(
            "team/unused/SKILL.md",
            "---\nname: unused\ndescription: An unselected Skill\n---\nUnused instructions.",
        )
    markdown = {
        "name": "meeting-workflow.md",
        "mimeType": "text/markdown",
        "buffer": (
            b"---\nname: meeting-notes\ndescription: Summarize notes\n---\nSummarize decisions."
        ),
    }
    zip_file = {"name": "team.zip", "mimeType": "application/zip", "buffer": archive.getvalue()}

    with admin_page(kit, model, include_orchestrations=False) as (
        page,
        origin,
    ):
        page.goto(origin + "/admin/ui/resources/skill_sources")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()
        add = page.get_by_role("link", name="添加 Skill", exact=True)
        add.click()
        upload = page.get_by_role("radio", name="上传导入", exact=True)
        upload.click()
        files = page.get_by_label("Skill 文件", exact=True)
        next_step = page.get_by_role("button", name="下一步", exact=True)
        candidates = page.get_by_role("region", name="候选 Skill")
        skill_list = candidates.locator(".entity-list")
        import_button = page.get_by_role("button", name="导入", exact=True)
        files.set_input_files(markdown)
        next_step.click()
        expect(candidates.get_by_role("checkbox", name="选择 meeting-notes")).not_to_be_checked()
        expect(import_button).to_be_disabled()

        page.get_by_role("button", name="上一步", exact=True).click()
        files.set_input_files([zip_file, markdown])
        next_step.click()
        expect(skill_list.get_by_role("checkbox")).to_have_count(3)
        candidates.get_by_role("checkbox", name="选择 reviewer", exact=True).check()
        candidates.get_by_role("checkbox", name="选择 meeting-notes", exact=True).check()
        import_button.click()
        expect(page).to_have_url(origin + "/admin/ui/resources/skill_sources")
        assert {item.name for item in kit.config.resources.skill_sources} == {
            "reviewer",
            "meeting-notes",
        }

        add.click()
        upload.click()
        files.set_input_files(zip_file)
        next_step.click()
        expect(
            candidates.get_by_role("checkbox", name="选择 reviewer", exact=True)
        ).to_be_disabled()
        expect(candidates.get_by_text("已导入", exact=True)).to_be_visible()
        candidates.get_by_role("checkbox", name="全选", exact=True).check()
        expect(skill_list.get_by_role("checkbox", checked=True)).to_have_count(1)

        page.goto(origin + "/admin/ui/agents/agent_coordinator")
        page.get_by_role("navigation", name="Agent 配置区域").get_by_role(
            "button", name="能力挂载", exact=True
        ).click()
        page.get_by_role("button", name="Skill", exact=True).click()
        capabilities = page.locator('[data-agent-tab="capabilities"]')
        available = capabilities.locator(".binding-column.available")
        attached = capabilities.locator(".binding-column.attached")
        expect(available.get_by_role("article")).to_have_count(2)
        expect(available.get_by_role("button", name="导入 Skill", exact=True)).to_have_count(0)
        reviewer = available.get_by_role("article").filter(has_text="reviewer")
        add_reviewer = reviewer.get_by_role("button", name="添加", exact=True)
        add_reviewer.click()
        expect(attached.get_by_text("Review pending changes", exact=True)).to_be_visible()
        attached.get_by_role("button", name="移除", exact=True).click()
        expect(reviewer.get_by_text("Review pending changes", exact=True)).to_be_visible()
        add_reviewer.click()
        expect(page.get_by_text("未保存", exact=True)).to_be_visible()
        page.get_by_role("button", name="保存", exact=True).click()
        page.get_by_role("button", name="应用更新", exact=True).click()
        expect(page.get_by_text("最新配置已应用")).to_be_visible()

        playground = f"{origin}/admin/playground/conversations"
        headers = {"Authorization": "Bearer browser-admin"}
        conversation = page.request.post(
            playground, headers=headers, data={"endpoint_id": "endpoint_agent"}
        )
        assert conversation.ok, conversation.text()
        run = page.request.post(
            f"{playground}/{conversation.json()['id']}/runs",
            headers=headers,
            data={"message_id": "use-skill", "content": "Review the changes"},
        )
        assert run.ok and "Skill instructions loaded" in run.text(), run.text()


def test_registered_code_capabilities_are_visible_in_their_own_catalogs(
    tmp_path, monkeypatch, admin_page
) -> None:
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")

    @register.plugin(name="browser_catalog_plugin", description="catalog plugin")
    class BrowserCatalogPlugin:
        pass

    @register.hook(name="browser_catalog_hook", description="catalog hook")
    def browser_catalog_hook(event: BeforeInvocationEvent) -> None:
        return None

    @register.intervention(
        name="browser_catalog_intervention",
        description="catalog intervention",
    )
    def browser_catalog_intervention(event: BeforeToolCallEvent):
        return Proceed()

    @register.graph_condition(
        name="browser_catalog_condition",
        description="catalog condition",
    )
    def browser_catalog_condition(state) -> bool:
        return True

    with admin_page(prepare_test_kit(state_dir=tmp_path)) as (page, origin):
        page.goto(origin + "/admin/ui/extensions/plugins")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()

        expect(page.locator(".template-grid").get_by_text("AgentSkills", exact=True)).to_have_count(
            0
        )
        expect(
            page.locator(".template-grid").get_by_text("browser_catalog_plugin", exact=True)
        ).to_have_count(0)
        plugin = page.locator(".code-catalog-list article").filter(
            has_text="browser_catalog_plugin"
        )
        expect(plugin).to_be_visible()
        expect(plugin).to_contain_text("catalog plugin")
        plugin.get_by_role("button", name="创建配置").click()
        expect(page.get_by_role("tab", name="基本配置")).to_have_attribute("aria-selected", "true")
        expect(
            page.locator(
                f'.select-trigger[data-value="{BrowserCatalogPlugin.__meldfabric_registration__.id}"]'
            )
        ).to_be_visible()
        page.get_by_role("tab", name="参数配置").click()
        expect(page.locator(".schema-config-workspace")).to_be_visible()
        expect(page.get_by_text("实现参数", exact=True)).to_have_count(0)

        page.goto(origin + "/admin/ui/extensions/hooks")
        expect(page.get_by_role("heading", name="Hook", exact=True)).to_be_visible()
        hook = page.locator(".code-catalog-list article").filter(has_text="browser_catalog_hook")
        expect(hook).to_be_visible()
        hook.get_by_role("button", name="创建配置").click()
        expect(
            page.locator(
                f'.select-trigger[data-value="{browser_catalog_hook.__meldfabric_registration__.id}"]'
            )
        ).to_be_visible()
        page.get_by_role("tab", name="参数配置").click()
        expect(page.locator(".schema-config-workspace")).to_be_visible()

        page.goto(origin + "/admin/ui/extensions/interventions")
        expect(page.get_by_role("heading", name="Intervention", exact=True)).to_be_visible()
        intervention = page.locator(".code-catalog-list article").filter(
            has_text="browser_catalog_intervention"
        )
        expect(intervention).to_be_visible()
        intervention.get_by_role("button", name="创建配置").click()
        expect(
            page.locator(
                f'.select-trigger[data-value="{browser_catalog_intervention.__meldfabric_registration__.id}"]'
            )
        ).to_be_visible()
        page.get_by_role("tab", name="参数配置").click()
        expect(page.locator(".schema-config-workspace")).to_be_visible()

        page.goto(origin + "/admin/ui/extensions/graph_conditions")
        condition = page.locator(".code-catalog-list article").filter(
            has_text="browser_catalog_condition"
        )
        expect(condition).to_be_visible()
        expect(condition).to_contain_text("在 Graph 边中配置")


def test_structured_configuration_uses_one_responsive_editor(
    tmp_path, monkeypatch, admin_page
) -> None:
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")

    class Channel(BaseModel):
        name: str = Field(description="Channel name")
        weight: int = Field(default=1, description="Route weight")
        active: bool = Field(default=True, description="Whether this route participates")

    class PluginConfig(BaseModel):
        tenant: str = Field(description="Tenant identifier")
        audit_enabled: bool = Field(default=False, description="Record audit events")
        retries: int = Field(default=0, description="Retry count")
        tags: list[str] = Field(default_factory=list, description="Routing tags")
        channels: list[Channel] = Field(default_factory=list, description="Routes")
        metadata: dict[str, str] = Field(default_factory=dict, description="Metadata")
        events: list[dict[str, Any]] = Field(default_factory=list, title="Events")

    @register.plugin(
        name="browser_structured_plugin",
        description="structured editor fixture",
        config_model=PluginConfig,
    )
    class BrowserStructuredPlugin:
        pass

    with admin_page(
        prepare_test_kit(state_dir=tmp_path), viewport={"width": 760, "height": 900}
    ) as (page, origin):
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(
            origin
            + "/admin/ui/extensions/plugins/new?kind=registered"
            + f"&registration_id={BrowserStructuredPlugin.__meldfabric_registration__.id}"
            + "&registration_name=browser_structured_plugin"
        )
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()

        expect(page.get_by_role("tab", name="基本配置")).to_have_attribute("aria-selected", "true")
        expect(
            page.locator(".setting-row").filter(has_text="代码注册项").locator(".required-mark")
        ).to_have_count(0)
        page.get_by_role("button", name="保存", exact=True).click()
        expect(page.get_by_role("tab", name="参数配置")).to_have_attribute("aria-selected", "true")
        editor = page.locator(".schema-config-workspace .structured-settings")
        expect(editor).to_be_visible()
        expect(editor.locator(".structured-field-row")).to_have_count(3)
        expect(editor.locator(".structured-array")).to_have_count(2)
        expect(editor.locator(".structured-collection")).to_have_count(1)
        expect(editor.get_by_label("Tenant")).to_be_focused()
        expect(editor.locator(".required-mark")).to_have_count(1)
        expect(editor.get_by_label("Retries")).to_have_value("0")
        expect(editor.get_by_role("switch", name="Audit Enabled")).not_to_be_checked()
        editor.get_by_label("Tenant").fill("demo")
        events = editor.locator(".json-values").filter(has_text="Events")
        events.get_by_role("button", name="导入 JSON").click()
        page.get_by_label("JSON 数据").fill("[1]")
        page.get_by_role("button", name="校验并预览").click()
        expect(page.get_by_role("alert")).to_contain_text("应为对象")
        page.get_by_label("JSON 数据").fill('[{"active": false}]')
        page.get_by_role("button", name="校验并预览").click()
        page.get_by_role("button", name="确认导入").click()
        expect(events.get_by_role("button", name="编辑 active")).to_contain_text("false")
        assert page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )

        channels = editor.locator(".structured-array").filter(has_text="Channels")
        channels.get_by_role("button", name="添加条目").click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_text("Channel name", exact=True)).to_be_visible()
        expect(dialog.get_by_text("Route weight", exact=True)).to_be_visible()
        expect(dialog.get_by_text("Whether this route participates", exact=True)).to_be_visible()
        expect(dialog.get_by_role("button", name="重置")).to_have_count(0)
        dialog.get_by_role("button", name="确认").click()
        expect(dialog.get_by_label("Name")).to_be_focused()
        dialog.get_by_label("Name").fill("primary")
        dialog.get_by_role("button", name="确认").click()
        expect(channels.locator(".structured-entry-list")).to_contain_text("primary")

        page.goto(origin + "/admin/ui/resources/databases/new")
        expect(page.get_by_role("tab", name="基本配置")).to_have_attribute("aria-selected", "true")
        page.get_by_role("tab", name="连接选项").click()
        options = page.locator(".configuration-mode-content .structured-settings")
        expect(options).to_be_visible()
        expect(options.get_by_text("连接选项", exact=True)).to_have_count(0)
        expect(options.locator(".structured-field-row").first).to_be_visible()
        expect(options.locator(".choice-control")).to_have_count(2)
        expect(options.get_by_role("button", name="导入 JSON")).to_have_count(2)
        expect(options.locator(".structured-union")).to_have_count(0)
        expect(
            options.locator(".choice-control").first.get_by_role("radio", name="调试模式")
        ).to_be_visible()
        assert not errors


def test_mcp_connection_headers_and_discovered_tools(tmp_path, admin_page, monkeypatch):
    from meldfabric.mcp.manager import MCPServerStatus

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="editor-admin", debug=False)
    tools = (
        {
            "name": "search_orders",
            "description": "按条件搜索订单",
            "args_schema": {
                "json": {
                    "type": "object",
                    "properties": {"order_id": {"type": "string", "description": "订单编号"}},
                    "required": ["order_id"],
                },
            },
        },
        {"name": "ping", "description": "检查版本", "args_schema": {"type": "object"}},
    )

    async def probe(_revision, server):
        assert server.headers == {"X-Team": "support", "X-Region": "east"}
        return MCPServerStatus(server.id, True, tools)

    monkeypatch.setattr(kit.mcp, "test_server", probe)
    with admin_page(kit) as (page, origin):

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        page.goto(origin + "/admin/ui/resources/mcp_servers/new")
        page.get_by_label("管理员 Key").fill("editor-admin")
        click("进入工作台")
        page.get_by_role("textbox", name="服务地址").fill("https://example.invalid/mcp")
        page.get_by_role("tab", name="自定义 Header").click()
        click("导入 JSON")
        source = page.get_by_label("JSON 数据")
        source.fill('{"X-Team": 123}')
        click("校验并预览")
        expect(page.get_by_role("alert")).to_contain_text("X-Team")
        source.fill('{"X-Team":"support"}')
        click("校验并预览")
        click("确认导入")
        click("自定义 Header · 添加字段")
        key = page.get_by_label("字段名", exact=True)
        key.fill("x-team")
        page.get_by_label("文本值").fill("east")
        click("添加")
        expect(page.get_by_role("alert")).to_contain_text("重复")
        key.fill("X-Region")
        click("添加")
        click("保存")
        overview = page.get_by_role("region", name="连接概览")
        expect(overview).to_contain_text("https://example.invalid/mcp")
        expect(overview).to_contain_text("2 项")
        expect(page.get_by_role("button", name="保存", exact=True)).to_have_count(0)
        click("测试连接")
        catalogue = page.get_by_role("region", name="服务工具")
        rows = catalogue.locator(".mcp-tool")
        expect(rows).to_have_count(2)
        catalogue.get_by_role("searchbox").fill("order_id")
        expect(rows).to_have_count(1)
        catalogue.get_by_role("button", name="search_orders").click()
        detail = page.get_by_role("dialog", name="search_orders")
        expect(detail.get_by_text("订单编号", exact=True)).to_be_visible()
        expect(detail.locator(".required-mark")).to_have_count(1)
        page.keyboard.press("Escape")
        expect(detail).not_to_be_visible()
        click("编辑连接")
        page.get_by_role("textbox", name="服务地址").fill("https://example.invalid/discard")
        page.mouse.click(8, 8)
        expect(overview).to_contain_text("https://example.invalid/mcp")
        expect(rows).to_have_count(1)
        click("编辑连接")
        expect(page.get_by_role("textbox", name="服务地址")).to_have_value(
            "https://example.invalid/mcp"
        )
        page.get_by_role("textbox", name="服务地址").fill("https://example.invalid/another")
        page.get_by_role("tab", name="自定义 Header").click()
        click("自定义 Header · 添加字段")
        expect(key).to_be_visible()
        page.keyboard.press("Escape")
        expect(key).not_to_be_visible()
        click("保存")
        expect(overview).to_contain_text("https://example.invalid/another")
        expect(rows).to_have_count(0)
        click("测试连接")
        expect(rows).to_have_count(2)
