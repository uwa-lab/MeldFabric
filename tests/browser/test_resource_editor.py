from __future__ import annotations

import asyncio

from playwright.sync_api import expect, sync_playwright
from pydantic import BaseModel, Field

from meldfabric import register
from meldfabric.config.models import SkillSource
from meldfabric.config.reconciliation import (
    ReconciliationEffect,
    ReconciliationIssue,
    ReconciliationReport,
)
from meldfabric.events import BeforeInvocationEvent, BeforeToolCallEvent
from meldfabric.interventions import Proceed
from meldfabric.models import DiscoveredModel
from tests.support.workspace import prepare_test_kit


def test_reconciliation_warning_explains_subject_impact_and_sums_planes(
    tmp_path, monkeypatch, serve_admin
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
    origin = serve_admin(kit)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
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
        browser.close()


def test_provider_is_saved_then_discovers_and_registers_models(
    tmp_path, monkeypatch, serve_admin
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
    origin = serve_admin(kit)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(reduced_motion="reduce")
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(origin + "/admin/ui/resources/models")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("link", name="模型提供商", exact=True).click()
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
        expect(overview.get_by_title("复制 模型提供商 ID")).to_contain_text(provider_id)

        edit_button = overview.get_by_role("button", name="编辑提供商")
        provider_editor = page.get_by_role("dialog", name="编辑提供商")
        edit_button.click()
        provider_editor.get_by_label("请求超时").fill("45")
        provider_editor.get_by_role("button", name="取消").click()
        expect(overview).to_contain_text("30 秒")
        edit_button.click()
        provider_editor.get_by_label("请求超时").fill("45")
        provider_editor.get_by_role("button", name="保存").click()
        expect(overview).to_contain_text("45 秒")
        expect(page).to_have_url(detail_url)

        model_list = page.get_by_role("region", name="模型列表")
        model_list.get_by_role("button", name="添加模型").click()
        model_editor = page.get_by_role("dialog", name="添加模型")
        model_editor.get_by_label("服务商模型 ID").fill("custom-chat")
        model_editor.get_by_role("button", name="保存").click()
        manual_model = model_list.get_by_role("article").filter(has_text="custom-chat")
        expect(manual_model).to_contain_text("LLM")
        expect(page).to_have_url(detail_url)

        page.get_by_role("button", name="查看引用").click()
        references = page.get_by_role("dialog", name="资源引用")
        references.get_by_role("button", name="公司服务/custom-chat").click()
        model_edit = page.get_by_role("dialog", name="编辑模型")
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
        discovery.get_by_role("button", name="注册 1 个模型").click()
        expect(registered_alpha).to_be_visible()
        expect(overview.get_by_text("3 / 4", exact=True)).to_be_visible()

        page.get_by_role("link", name="模型广场", exact=True).click()
        alpha_switch = page.get_by_role("switch", name=f"{alpha_name} 启用状态")
        beta_switch = page.get_by_role("switch", name="chat-beta 启用状态")
        models = {model.model_name: model.id for model in kit.config.resources.models}
        beta_id = models["chat-beta"]
        alpha_test = page.get_by_role("button", name=f"测试 公司服务/{alpha_name}")
        beta_test = page.get_by_role("button", name="测试 公司服务/chat-beta")
        list_view = page.get_by_role("radio", name="列表")
        expect(beta_test).to_have_css("opacity", "0")
        page.get_by_role("article").filter(has=beta_test).hover()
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
            pending_test.pop().fulfill(json={"ok": True, "dimensions": 768})
        expect(page.get_by_text("「公司服务/chat-beta」测试通过 · 向量维度 768")).to_be_visible()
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
        page.locator(".entity-card").filter(has=provider_link).click(position={"x": 6, "y": 6})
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
        browser.close()


def test_skill_source_shows_scanned_skills_and_plugin_templates(
    tmp_path, monkeypatch, serve_admin
) -> None:
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")
    skill_dir = tmp_path / "skills" / "reviewer"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: reviewer\ndescription: Review changes carefully\n"
        "allowed-tools: [read_file]\n---\nInstructions\n",
        encoding="utf-8",
    )
    kit = prepare_test_kit(state_dir=tmp_path)
    source = SkillSource(id="skills_local", name="Local skills", path=str(tmp_path / "skills"))
    loaded = asyncio.run(
        kit.apatch_config({"resources": {"skill_sources": [source.model_dump(mode="json")]}})
    )
    asyncio.run(kit.aapply_latest_config(expected_generation=loaded.config.config_generation))
    origin = serve_admin(kit)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(origin + "/admin/ui/resources/skill_sources/skills_local")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()
        expect(page.locator(".skill-catalog article")).to_have_count(1)
        expect(page.locator(".skill-catalog article")).to_contain_text("reviewer")
        expect(page.locator(".skill-catalog article")).to_contain_text("Review changes carefully")
        page.goto(origin + "/admin/ui/resources/skill_sources")
        enabled = page.get_by_role("switch", name="Local skills 启用状态")
        expect(enabled).to_be_checked()
        page.locator(".entity-row .toggle-switch").click()
        expect(enabled).not_to_be_checked()
        expect(page.locator(".toast", has_text="配置已保存")).to_be_visible()
        assert kit.config.resources.skill_sources[0].enabled is False
        page.goto(origin + "/admin/ui/extensions/plugins")
        expect(page.locator(".template-grid button")).to_have_count(3)
        expect(page.get_by_text("AgentSkills", exact=True)).to_be_visible()
        expect(page.get_by_text("ContextOffloader", exact=True)).to_be_visible()
        expect(page.get_by_text("GoalLoop", exact=True)).to_be_visible()
        browser.close()


def test_agent_skills_editor_exposes_and_persists_required_skill_sources(
    tmp_path, monkeypatch, serve_admin
) -> None:
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")
    skill_dir = tmp_path / "skills" / "reviewer"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: reviewer\ndescription: Review changes carefully\n---\nInstructions\n",
        encoding="utf-8",
    )
    kit = prepare_test_kit(state_dir=tmp_path)
    source = SkillSource(id="skills_local", name="Local skills", path=str(tmp_path / "skills"))
    asyncio.run(
        kit.apatch_config({"resources": {"skill_sources": [source.model_dump(mode="json")]}})
    )
    origin = serve_admin(kit)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(origin + "/admin/ui/extensions/plugins/new?kind=agent_skills")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()

        expect(page.get_by_role("heading", name="Skill 目录")).to_be_visible()
        source_choice = page.locator(".plugin-skill-config label").filter(has_text="Local skills")
        expect(source_choice).to_be_visible()
        expect(page.get_by_text("请选择至少一个 Skill 目录后再保存。")).to_be_visible()
        source_choice.click()
        expect(page.get_by_text("已选择 1 项")).to_be_visible()
        page.get_by_role("button", name="保存").click()
        expect(page.locator(".toast", has_text="配置已保存")).to_be_visible()

        assert len(kit.config.resources.plugins) == 1
        plugin = kit.config.resources.plugins[0]
        assert plugin.kind == "agent_skills"
        assert plugin.skill_source_refs == ["skills_local"]
        browser.close()


def test_agent_skills_editor_guides_missing_skill_source_creation(
    tmp_path, monkeypatch, serve_admin
) -> None:
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")
    origin = serve_admin(prepare_test_kit(state_dir=tmp_path))

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(origin + "/admin/ui/extensions/plugins/new?kind=agent_skills")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()

        expect(page.get_by_text("还没有可用的 Skill 目录")).to_be_visible()
        page.get_by_role("button", name="创建 Skill 目录").click()
        expect(page).to_have_url(origin + "/admin/ui/resources/skill_sources/new")
        browser.close()


def test_registered_code_capabilities_are_visible_in_their_own_catalogs(
    tmp_path, monkeypatch, serve_admin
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

    origin = serve_admin(prepare_test_kit(state_dir=tmp_path))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(origin + "/admin/ui/extensions/plugins")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()

        expect(page.locator(".template-grid button")).to_have_count(3)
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
        browser.close()


def test_structured_configuration_uses_one_responsive_editor(
    tmp_path, monkeypatch, serve_admin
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

    @register.plugin(
        name="browser_structured_plugin",
        description="structured editor fixture",
        config_model=PluginConfig,
    )
    class BrowserStructuredPlugin:
        pass

    origin = serve_admin(prepare_test_kit(state_dir=tmp_path))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 760, "height": 900})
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
        expect(options.locator(".structured-union")).to_have_count(0)
        expect(
            options.locator(".choice-control").first.get_by_role("radio", name="调试模式")
        ).to_be_visible()
        assert not errors
        browser.close()
