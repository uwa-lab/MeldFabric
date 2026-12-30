from __future__ import annotations

import re

from playwright.sync_api import expect

from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import prepare_test_kit


def observe_stream(page, expected):
    """Capture short-lived states before sending, even when the runner misses a frame."""
    page.locator(".playground-chat").evaluate(
        """(chat, expected) => {
            const state = window.streamState = {pending: false, partial: false, loading: false};
            new MutationObserver(() => {
                const pending = chat.querySelector('.stream-pending');
                state.pending ||= !!pending?.checkVisibility({checkVisibilityCSS: true});
                state.loading ||= !!chat.querySelector('.chat-loading');
                const text = chat.querySelector(
                    '.timeline-entry.assistant:not(.stream-pending) .reply-markdown'
                )?.textContent?.trim() || '';
                state.partial ||= !!text && text !== expected && expected.startsWith(text);
            }).observe(chat, { childList: true, subtree: true, characterData: true });
        }""",
        expected,
    )


def test_playground_creates_streams_reopens_and_deletes_history(
    tmp_path,
    monkeypatch,
    admin_page,
) -> None:
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")
    kit = prepare_test_kit(state_dir=tmp_path)
    model = ScriptedStrandsModel(lambda _messages, _tools, index: f"browser response {index}")
    with admin_page(
        kit,
        model,
        include_orchestrations=False,
        reduced_motion="no-preference",
        viewport={"width": 1440, "height": 900},
    ) as (page, origin):
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("Object.defineProperty(crypto, 'randomUUID', {value: undefined})")
        page.goto(origin + "/admin/ui/playground")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()

        expect(page.get_by_role("link", name="端点调试")).to_be_visible()
        page.get_by_role("button", name="选择端点").click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("heading", name="新建调试会话")).to_be_visible()
        endpoint = dialog.locator(".endpoint-picker > button").first
        expect(endpoint).to_contain_text("agent_endpoint")
        endpoint.click()
        dialog.get_by_role("button", name="创建会话").click()

        layout = page.locator(".playground-layout")
        expect(layout).to_be_visible()
        expect(page.locator(".playground-page")).to_have_count(0)
        history_box = page.locator(".playground-history").bounding_box()
        chat_box = page.locator(".playground-chat").bounding_box()
        assert history_box is not None and chat_box is not None
        assert history_box["x"] < chat_box["x"]
        assert history_box["height"] == chat_box["height"]
        assert (
            page.locator(".conversation-list").evaluate(
                "element => getComputedStyle(element).overflowY"
            )
            == "auto"
        )

        composer = page.locator(".composer-surface textarea")
        expect(composer).to_be_visible()
        composer.fill("pinyin-in-progress")
        composer.dispatch_event("compositionstart", {"data": "pinyin-in-progress"})
        composer.dispatch_event(
            "keydown",
            {
                "key": "Enter",
                "code": "Enter",
                "keyCode": 229,
                "isComposing": True,
            },
        )
        expect(composer).to_have_value("pinyin-in-progress")
        expect(page.locator(".timeline-entry.message.user")).to_have_count(0)
        composer.dispatch_event("compositionend", {"data": "pinyin-in-progress"})
        observe_stream(page, "browser response 1")
        composer.fill("hello from browser")
        with page.expect_request("**/admin/playground/conversations/*/runs") as run:
            composer.press("Enter")
        message_id = run.value.post_data_json["message_id"]
        assert re.fullmatch(r"message_[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}", message_id)
        expect(
            page.locator(".message-timeline").get_by_text("browser response 1", exact=True)
        ).to_be_visible()
        user_entry = page.locator(".timeline-entry.message.user").last
        assistant_entry = page.locator(".timeline-entry.message.assistant").last
        user_avatar = user_entry.locator(".speaker-mark").bounding_box()
        user_bubble = user_entry.locator(".message-copy > p").bounding_box()
        assistant_avatar = assistant_entry.locator(".speaker-mark").bounding_box()
        assistant_copy = assistant_entry.locator(".reply-markdown").bounding_box()
        assert all(
            item is not None
            for item in (user_avatar, user_bubble, assistant_avatar, assistant_copy)
        )
        assert user_avatar["x"] > user_bubble["x"]
        assert assistant_avatar["x"] < assistant_copy["x"]
        expect(user_entry.locator(".message-copy > header strong")).to_have_text(
            kit.config.workspace.name
        )
        assert (
            user_entry.locator(".message-copy > p").evaluate(
                "element => getComputedStyle(element).backgroundColor"
            )
            == "rgb(37, 37, 34)"
        )
        assert (
            user_entry.locator(".message-copy > p").evaluate(
                "element => getComputedStyle(element).color"
            )
            == "rgb(255, 255, 255)"
        )
        assert (
            assistant_entry.locator(".reply-markdown").evaluate(
                "element => getComputedStyle(element).backgroundColor"
            )
            == "rgba(0, 0, 0, 0)"
        )
        state = page.evaluate("window.streamState")
        assert state["partial"] and not state["loading"], state
        expect(page.locator(".conversation-list")).to_contain_text("hello from browser")

        page.reload()
        expect(page.get_by_text("hello from browser", exact=True).first).to_be_visible()
        expect(
            page.locator(".message-timeline").get_by_text("browser response 1", exact=True)
        ).to_be_visible()
        expect(page.locator(".chat-header .ui-description")).to_contain_text(
            f"playground:{kit.config.workspace.id}"
        )
        expect(page.locator(".chat-composer > small")).to_have_count(0)

        page.set_viewport_size({"width": 760, "height": 900})
        sidebar = page.locator(".sidebar")
        expect(sidebar).to_have_css("box-shadow", "none")
        page.locator(".mobile-menu").click()
        expect(sidebar).to_have_class("sidebar open")
        expect(sidebar).not_to_have_css("box-shadow", "none")
        page.evaluate("document.querySelector('.mobile-menu').click()")
        expect(sidebar).to_have_class("sidebar")
        expect(sidebar).to_have_css("box-shadow", "none")
        page.set_viewport_size({"width": 1440, "height": 900})

        page.get_by_role("button", name="删除历史").click()
        confirm = page.get_by_role("dialog")
        expect(confirm).to_contain_text("Agent 的会话快照和长期记忆会保留")
        confirm.get_by_role("button", name="删除").click()
        expect(page.get_by_role("heading", name="在这里验证已发布的 Agent")).to_be_visible()
        expect(page.locator(".conversation-list")).to_contain_text("暂无会话")
        assert not errors


def test_playground_streams_multiagent_node_output_before_run_finishes(
    tmp_path,
    monkeypatch,
    admin_page,
) -> None:
    monkeypatch.setenv("MELDFABRIC_ADMIN_KEY", "browser-admin")
    kit = prepare_test_kit(state_dir=tmp_path)
    model = ScriptedStrandsModel(lambda *_args: "multiagent streaming response")
    with admin_page(
        kit, model, reduced_motion="no-preference", viewport={"width": 1440, "height": 900}
    ) as (page, origin):
        page.goto(origin + "/admin/ui/playground")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("button", name="选择端点").click()
        dialog = page.get_by_role("dialog")
        swarm = dialog.locator(".endpoint-picker > button").filter(has_text="swarm_endpoint")
        swarm.click()
        dialog.get_by_role("button", name="创建会话").click()

        composer = page.locator(".composer-surface textarea")
        expect(composer).to_be_visible()
        expected = "coordinator: multiagent streaming response"
        observe_stream(page, expected)
        composer.fill("stream the team answer")
        page.get_by_role("button", name="发送").click()
        expect(
            page.locator(".timeline-entry.assistant:not(.stream-pending) .reply-markdown")
        ).to_have_text(expected)
        expect(page.locator(".stream-pending")).to_have_count(0)
        state = page.evaluate("window.streamState")
        assert state["pending"] and state["partial"], state


def test_playground_streams_markdown_and_reopens_it_safely(tmp_path, admin_page) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="browser-admin", debug=False)
    answer = """## 清单

**材料** 和 `deadline`

- 明细
- 报告

> 示例

| 项目 | 单位 | 材料 | 周期 |
| --- | --- | --- | ---: |
| 研发 | 企业 | 明细 | 7 天 |

~~~python
print("<example>")
~~~

[说明](https://example.com/docs) ![图片](https://example.com/image)
<img src=x onerror="window.injected=true"> [无效](javascript:alert(1))
"""
    model = ScriptedStrandsModel(lambda *_: answer)
    with admin_page(kit, model, include_orchestrations=False) as (page, origin):
        page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        page.goto(origin + "/admin/ui/playground")
        page.get_by_label("管理员 Key").fill("browser-admin")
        page.get_by_role("button", name="进入工作台").click()
        page.get_by_role("button", name="选择端点").click()
        page.locator(".endpoint-picker > button").first.click()
        page.get_by_role("button", name="创建会话").click()

        page.locator(".message-timeline").evaluate(
            """pane => new MutationObserver(() => {
                if (pane.querySelector('.reply-markdown.streaming strong')) window.sawBold = true;
            }).observe(pane, {childList: true, subtree: true})"""
        )
        composer = page.locator(".composer-surface textarea")
        composer.fill("**用户原文**")
        composer.press("Enter")
        reply = page.locator(".timeline-entry.assistant .reply-markdown:not(.streaming)")
        expect(reply.locator("h2")).to_have_text("清单")
        assert page.evaluate("window.sawBold")
        expect(page.locator(".timeline-entry.user .message-copy > p")).to_have_text("**用户原文**")
        expect(reply.locator("p code")).to_have_text("deadline")
        expect(reply.locator("li")).to_have_text(["明细", "报告"])
        expect(reply.locator("blockquote")).to_have_text("示例")
        expect(reply.locator("td").last).to_have_css("text-align", "right")
        expect(reply.locator(".hljs-string")).to_have_text('"<example>"')
        expect(reply.get_by_role("link", name="说明")).to_have_attribute(
            "href", "https://example.com/docs"
        )
        expect(reply.locator("img, script, a[href^='javascript:']")).to_have_count(0)
        expect(reply).to_contain_text("<img src=x")
        reply.get_by_role("button", name="复制", exact=True).click()
        expect(reply.get_by_role("button", name="已复制")).to_be_visible()
        assert page.evaluate("navigator.clipboard.readText()").strip() == 'print("<example>")'

        page.reload()
        expect(reply.locator("strong")).to_have_text("材料")
        expect(page.locator(".conversation-list > a > span")).to_contain_text(
            "清单 材料 和 deadline"
        )
        page.set_viewport_size({"width": 390, "height": 844})
        assert reply.locator(".reply-table").evaluate("e => e.scrollWidth > e.clientWidth")
        assert page.locator(".message-timeline").evaluate("e => e.scrollWidth === e.clientWidth")
