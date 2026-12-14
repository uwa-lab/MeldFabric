from __future__ import annotations

import asyncio

import pytest
from playwright.sync_api import expect, sync_playwright

from meldfabric import register
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit


def login(page, origin, path):
    page.goto(origin + "/admin/ui" + path)
    page.get_by_label("管理员 Key").fill("error-browser-admin")
    page.get_by_role("button", name="进入工作台").click()


def fill_provider(page):
    page.get_by_label("名称", exact=True).fill("Example Provider")
    page.get_by_label("服务地址").fill("https://models.invalid/v1")


def fail_next_refresh(page):
    page.route(
        "**/admin/config",
        lambda route: route.fulfill(
            status=503,
            json={"error": {"code": "TEST_READ_FAILURE", "message": "Cannot read configuration"}},
        ),
        times=1,
    )


def test_duplicate_name_toast_displays_backend_reason_and_allows_correction(
    tmp_path, serve_admin
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="error-browser-admin")
    asyncio.run(configure_strands_workspace(kit, ScriptedStrandsModel()))
    origin = serve_admin(kit)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        login(page, origin, "/agents/new")
        page.get_by_label("名称", exact=True).fill("coordinator")
        page.get_by_label("用途描述").fill("Test duplicate name feedback")

        with page.expect_response(
            lambda response: (
                response.url.endswith("/admin/agents") and response.request.method == "POST"
            )
        ) as rejected:
            page.get_by_role("button", name="保存", exact=True).click()
        assert rejected.value.status == 422
        message = rejected.value.json()["error"]["message"]
        toast = page.locator(".toast.bad p")
        expect(toast).to_have_text(message)
        assert "Agent names already exist: coordinator" in message
        assert toast.evaluate("element => getComputedStyle(element).whiteSpace") == "pre-line"
        expect(page).to_have_url(origin + "/admin/ui/agents/new")

        page.get_by_label("名称", exact=True).fill("corrected_agent")
        page.get_by_role("button", name="保存", exact=True).click()
        expect(page).not_to_have_url(origin + "/admin/ui/agents/new")
        assert len(kit.config.agents) == 4
        browser.close()


def test_credential_failure_has_no_success_toast_and_retry_updates_saved_provider(
    tmp_path, monkeypatch, serve_admin
) -> None:
    from meldfabric.errors import ConfigurationError
    from meldfabric.storage.secrets import SecretRepository

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="error-browser-admin")
    origin = serve_admin(kit)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        login(page, origin, "/resources/models/new?entity=model_providers")
        fill_provider(page)
        page.get_by_label("API Key").fill("browser-credential")

        def reject_secret(*_args, **_kwargs):
            raise ConfigurationError("Credential store is unavailable for this test")

        with monkeypatch.context() as failing:
            failing.setattr(SecretRepository, "prepare_secret_write", reject_secret)
            page.get_by_role("button", name="保存", exact=True).click()
            expect(page.locator(".toast.bad")).to_contain_text(
                "Configuration saved, but credentials could not be saved"
            )
            expect(page.locator(".toast.bad")).to_contain_text(
                "Credential store is unavailable for this test"
            )
            provider_id = kit.config.resources.model_providers[0].id
            expect(page).to_have_url(
                origin + f"/admin/ui/resources/models?tab=providers&provider={provider_id}"
            )
            expect(page.locator(".toast:not(.bad)")).to_have_count(0)

        page.get_by_role("button", name="编辑提供商").click()
        editor = page.get_by_role("dialog", name="编辑提供商")
        editor.get_by_label("API Key").fill("browser-credential")
        editor.get_by_role("button", name="保存", exact=True).click()
        expect(page.locator(".toast:not(.bad)")).to_contain_text("配置与凭据已保存")
        assert len(kit.config.resources.model_providers) == 1
        assert kit.config.resources.model_providers[0].api_key_secret_ref is not None
        browser.close()


@pytest.mark.parametrize("with_credential", [False, True])
def test_refresh_failure_is_distinguished_from_successful_write(
    tmp_path, serve_admin, with_credential
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="error-browser-admin")
    origin = serve_admin(kit)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        login(page, origin, "/resources/models/new?entity=model_providers")
        fill_provider(page)
        if with_credential:
            page.get_by_label("API Key").fill("browser-credential")

        fail_next_refresh(page)
        page.get_by_role("button", name="保存", exact=True).click()
        toast = page.locator(".toast.bad")
        expect(toast).to_contain_text("配置与凭据已保存" if with_credential else "配置已保存")
        expect(toast).to_contain_text("刷新页面数据失败")
        expect(toast).to_contain_text("Cannot read configuration")
        provider_id = kit.config.resources.model_providers[0].id
        expect(page).to_have_url(
            origin + f"/admin/ui/resources/models?tab=providers&provider={provider_id}"
        )
        page.get_by_role("button", name="编辑提供商").click()
        page.get_by_role("dialog", name="编辑提供商").get_by_role(
            "button", name="保存", exact=True
        ).click()
        expect(page.locator(".toast:not(.bad)")).to_contain_text("配置已保存")
        assert len(kit.config.resources.model_providers) == 1
        if with_credential:
            assert kit.config.resources.model_providers[0].api_key_secret_ref is not None
        browser.close()


def test_tool_description_and_reset_survive_failed_refresh(tmp_path, serve_admin) -> None:
    @register.tool(id="browser_error_tool", description="Default code description")
    def browser_error_tool() -> str:
        return "OK"

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="error-browser-admin")
    origin = serve_admin(kit)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        login(page, origin, "/resources/tools/browser_error_tool")
        description = page.get_by_label("模型可见描述")
        description.fill("Administrative description")
        fail_next_refresh(page)
        page.get_by_role("button", name="保存", exact=True).click()
        expect(page.locator(".toast.bad")).to_contain_text("刷新页面数据失败")
        expect(description).to_have_value("Administrative description")
        page.get_by_role("button", name="重置", exact=True).click()
        expect(description).to_have_value("Default code description")
        page.get_by_role("button", name="保存", exact=True).click()
        expect(page.locator(".toast:not(.bad)")).to_contain_text("工具配置已保存")
        expect(description).to_have_value("Default code description")
        tool = next(item for item in kit.config.resources.tools if item.id == "browser_error_tool")
        assert tool.description == ""
        browser.close()


def test_database_probe_failure_shows_reason_in_error_toast(tmp_path, monkeypatch, serve_admin):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="error-browser-admin")
    origin = serve_admin(kit)

    async def fail_connection(_connection):
        return {
            "reachable": False,
            "error": "Connection refused by database server",
            "latency_ms": 1,
        }

    monkeypatch.setattr(kit.storage, "test_database", fail_connection)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        login(page, origin, "/resources/databases/new")
        page.get_by_role("button", name="保存", exact=True).click()
        expect(page).not_to_have_url(origin + "/admin/ui/resources/databases/new")
        page.get_by_role("button", name="测试连接", exact=True).click()
        expect(page.locator(".toast.bad")).to_contain_text("Connection refused by database server")
        expect(page.locator(".toast", has_text="数据库连接正常")).to_have_count(0)
        browser.close()
