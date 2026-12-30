import { defineComponent, h } from "vue";
import MarkdownIt from "markdown-it";
import remend from "remend";
import MarkdownCode from "./MarkdownCode.vue";

const parser = new MarkdownIt({ html: false, linkify: true });
const partial = {
  linkMode: "text-only",
  htmlTags: false,
  katex: false,
  pendingInlineMarkers: true,
};

// The conversation list receives one whitespace-normalized line, not the full message.
export function markdownPreview(text) {
  if (!text) return "";
  const inline = parser.parse(text, {}).find((token) => token.type === "inline");
  return inline ? parser.renderer.renderInlineAsText(inline.children, parser.options, {}) : text;
}

function link(href, title, children) {
  if (!/^(?:https?:\/\/|mailto:)/i.test(href)) return h("span", children);
  return h("a", { href, title, target: "_blank", rel: "noopener noreferrer" }, children);
}

function element(token, children) {
  switch (token.tag) {
    case "a":
      return link(token.attrGet("href"), token.attrGet("title"), children);
    case "table":
      return h("div", { class: "reply-table", tabindex: 0 }, [h("table", children)]);
    case "td":
    case "th": {
      const align = token.attrGet("style")?.split(":")[1];
      return h(token.tag, { class: align && "align-" + align }, children);
    }
    case "ol":
      return h("ol", { start: token.attrGet("start") }, children);
    default:
      return h(token.tag, children);
  }
}

// Use Vue nodes so appending a delta leaves earlier code blocks and tables mounted.
// Raw HTML is disabled. Only parser-generated tags become elements.
function renderTokens(tokens, streaming) {
  const root = [];
  const stack = [root];
  for (const token of tokens) {
    if (token.hidden) continue;
    const target = stack.at(-1);
    if (token.nesting === -1) {
      stack.pop();
    } else if (token.nesting === 1) {
      const children = [];
      target.push(element(token, children));
      stack.push(children);
    } else if (token.type === "inline") {
      target.push(renderTokens(token.children, streaming));
    } else if (token.type === "fence" || token.type === "code_block") {
      target.push(
        h(MarkdownCode, {
          code: token.content,
          language: token.info.trim().split(/\s+/, 1)[0],
          streaming: streaming && token === tokens.at(-1),
        }),
      );
    } else if (token.type === "code_inline") {
      target.push(h("code", token.content));
    } else if (token.type === "softbreak" || token.type === "hardbreak") {
      target.push(h("br"));
    } else if (token.type === "hr") {
      target.push(h("hr"));
    } else if (token.type === "image") {
      // Model output must not automatically fetch arbitrary URLs from the administrator's browser.
      target.push(link(token.attrGet("src"), token.attrGet("title"), token.content || "查看图片"));
    } else {
      target.push(token.content);
    }
  }
  return root;
}

export default defineComponent({
  name: "MarkdownReply",
  props: { text: { type: String, required: true }, streaming: Boolean },
  setup(props) {
    return () => {
      const text = props.streaming ? remend(props.text, partial) : props.text;
      return h(
        "div",
        { class: ["reply-markdown", { streaming: props.streaming }] },
        renderTokens(parser.parse(text, {}), props.streaming),
      );
    };
  },
});
