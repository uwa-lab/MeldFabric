from __future__ import annotations

from playwright.sync_api import expect, sync_playwright

from meldfabric.config.http_startup import HTTPStartupSettings, ResolvedHTTPStartupSettings
from meldfabric.management import create_management_app
from tests.support.workspace import prepare_test_kit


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
        browser.close()
