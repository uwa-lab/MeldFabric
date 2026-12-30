from __future__ import annotations

from playwright.sync_api import expect

from meldfabric import __version__
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import prepare_test_kit

VIEWPORTS = [(390, 844), (1100, 800), (1440, 900)]


def test_main_content_retains_scroll_end_spacing_and_reference_scrolls_to_viewport(
    tmp_path, admin_page
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="layout-admin")
    routes = [
        ("/", ".welcome-page"),
        ("/agents", ".directory-page"),
        ("/agents/new", ".entity-editor-page"),
        ("/orchestrations/new", ".orchestration-editor"),
        ("/orchestrations/orch_graph", ".orchestration-editor"),
        ("/orchestrations/orch_workflow", ".orchestration-editor"),
        ("/endpoints/new", ".entity-editor-page"),
        ("/resources", ".directory-page"),
        ("/resources/models/new", ".entity-editor-page"),
        ("/extensions/plugins/new", ".entity-editor-page"),
        ("/system", ".configuration-management"),
        ("/diagnostics", ".diagnostics-page"),
        ("/playground", ".playground-layout"),
    ]

    with admin_page(kit, ScriptedStrandsModel()) as (page, origin):
        page.goto(origin + "/admin/ui")
        page.get_by_label("管理员 Key").fill("layout-admin")
        page.get_by_role("button", name="进入工作台").click()
        expect(page.locator(".main-scroll")).to_be_visible()
        expect(page.locator(".sidebar .brand-version")).to_have_text(f"v{__version__}")
        for route, selector in routes:
            link = page.locator(f'.primary-nav a[href="/admin/ui{route}"]')
            if link.count():
                link.click()
            else:
                page.goto(origin + "/admin/ui" + route)
            expect(page.locator(selector).first).to_be_visible()
            for width, height in VIEWPORTS:
                page.set_viewport_size({"width": width, "height": height})
                measurements = page.locator(".main-scroll").evaluate(
                    """(scroll, selector) => {
                        scroll.scrollTop = scroll.scrollHeight;
                        const frame = scroll.querySelector('.main-content');
                        const content = frame.firstElementChild;
                        const bounds = scroll.getBoundingClientRect();
                        const style = getComputedStyle(frame);
                        const end = frame.querySelector(selector).getBoundingClientRect().bottom;
                        return {
                            gap: bounds.bottom - end,
                            expected: parseFloat(
                                style.getPropertyValue('--main-content-padding-bottom')),
                            left: content.getBoundingClientRect().left - bounds.left,
                            right: bounds.right - content.getBoundingClientRect().right,
                            inline: parseFloat(style.paddingLeft),
                            overflow: document.body.scrollWidth - window.innerWidth,
                        };
                    }""",
                    selector,
                )
                case = (route, width, measurements)
                assert measurements["gap"] >= measurements["expected"] - 1, case
                for side in ("left", "right"):
                    assert abs(measurements[side] - measurements["inline"]) < 1, case
                assert measurements["overflow"] <= 1, case

        page.locator('.primary-nav a[href$="/developer"]').click()
        docs = page.locator(".docs-content")
        expect(docs).to_be_visible()
        for width, height in VIEWPORTS:
            page.set_viewport_size({"width": width, "height": height})
            page.locator('.docs-index a[href$="/tools"]').click()
            expect(docs.get_by_role("heading", name="注册工具", exact=True)).to_be_visible()
            measurements = docs.evaluate(
                """scroll => {
                    scroll.scrollTop = scroll.scrollHeight;
                    const bounds = scroll.getBoundingClientRect();
                    const end = scroll.lastElementChild.getBoundingClientRect().bottom;
                    return {
                        viewportGap: window.innerHeight - bounds.bottom,
                        contentGap: bounds.bottom - end,
                        expected: parseFloat(getComputedStyle(scroll).paddingBottom),
                        outerScroll: document.querySelector('.main-scroll').scrollTop,
                    };
                }"""
            )
            assert abs(measurements["viewportGap"]) < 1
            assert abs(measurements["contentGap"] - measurements["expected"]) < 1
            assert measurements["outerScroll"] == 0

            page.locator('.docs-index a[href$="/plugins"]').click()
            expect(docs.get_by_role("heading", name="注册插件", exact=True)).to_be_visible()
            assert docs.evaluate("element => element.scrollTop") == 0
