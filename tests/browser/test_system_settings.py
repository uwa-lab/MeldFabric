from __future__ import annotations

from playwright.sync_api import expect, sync_playwright

from meldfabric.config.http_startup import HTTPStartupSettings, ResolvedHTTPStartupSettings
from meldfabric.management import create_management_app
from tests.support.workspace import prepare_test_kit


def test_startup_console_locks_fields_and_saves_beside_management_action(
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
        close = console.get_by_role("button", name="关闭后台", exact=True)
        expect(save).to_be_disabled()

        console.get_by_label("WORKERS", exact=True).fill("2")
        expect(save).to_be_enabled()
        for width in (1440, 1100, 390):
            page.set_viewport_size({"width": width, "height": 900})
            save_box, close_box = save.bounding_box(), close.bounding_box()
            title_box = console.locator("footer > strong").bounding_box()
            assert save_box is not None and close_box is not None and title_box is not None
            assert abs(save_box["y"] - close_box["y"]) < 1
            assert save_box["x"] + save_box["width"] < close_box["x"]
            assert (
                abs(
                    title_box["y"]
                    + title_box["height"] / 2
                    - save_box["y"]
                    - save_box["height"] / 2
                )
                < 1
            )
            assert save.evaluate(
                "button => getComputedStyle(button).color !== "
                "getComputedStyle(button).backgroundColor"
            )
            assert port.evaluate(
                "input => { const lock = input.nextElementSibling.getBoundingClientRect(); "
                "const field = input.getBoundingClientRect(); "
                "return lock.left > field.left && lock.right < field.right && "
                "lock.top > field.top && lock.bottom < field.bottom; }"
            )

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
