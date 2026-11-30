from __future__ import annotations

import asyncio

from playwright.sync_api import expect, sync_playwright

from meldfabric import AgentKit
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace


def test_a2a_key_dialog_aligns_urls_and_keeps_toasts_interactive(tmp_path, serve_admin) -> None:
    kit = AgentKit(state_dir=tmp_path, admin_key="endpoint-key-admin")
    asyncio.run(configure_strands_workspace(kit, ScriptedStrandsModel()))
    origin = serve_admin(kit)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=origin)
        page.goto(origin + "/admin/ui/endpoints/endpoint_agent")
        page.get_by_label("管理员 Key").fill("endpoint-key-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("button", name="生成 A2A Key").click()

        dialog = page.get_by_role("dialog", name="A2A Key 已生成")
        rows = dialog.locator(".endpoint-key-connections .technical-id")
        expect(rows).to_have_count(2)
        expect(rows.first.locator("small")).to_have_text("GET")
        expect(rows.last.locator("small")).to_have_text("POST")
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 800})
            columns = rows.evaluate_all(
                "rows => rows.map(row => getComputedStyle(row).gridTemplateColumns)"
            )
            assert columns[0] == columns[1]

        example = dialog.get_by_role("button", name="查看 curl 示例")
        expect(example.locator("svg")).to_be_visible()
        example.click()
        expect(dialog.locator("pre code")).to_contain_text("Authorization: Bearer <KEY>")
        expect(dialog.get_by_text("先在终端设置", exact=False)).to_have_count(0)
        expect(dialog.get_by_text("调用 message/send 发起任务", exact=False)).to_have_count(0)

        dialog.get_by_role("button", name="复制 Key").click()
        toast = dialog.get_by_role("status").filter(has_text="Key 已复制")
        expect(toast).to_be_visible()
        toast.get_by_role("button", name="关闭通知").click()
        expect(toast).to_have_count(0)

        dialog.get_by_role("button", name="复制 Key").click()
        dialog.get_by_role("button", name="关闭A2A Key 已生成").click()
        expect(dialog).to_have_count(0)
        expect(page.get_by_role("status").filter(has_text="Key 已复制")).to_be_visible()
        browser.close()
