<script setup>
import { computed } from "vue";
import { notify } from "../../store.js";
import MarkdownReply from "../markdown/MarkdownReply.js";

const props = defineProps({ message: { type: Object, required: true } });
const output = computed(() => props.message.payload.structured_output);
const pretty = computed(() => JSON.stringify(output.value, null, 2));
const prose = computed(() => {
  const text = props.message.content;
  if (!text) return "";
  try {
    return JSON.stringify(JSON.parse(text)) === JSON.stringify(output.value) ? "" : text;
  } catch {
    return text;
  }
});
async function copy() {
  try {
    await navigator.clipboard.writeText(pretty.value);
    notify("结构化结果已复制");
  } catch {
    notify("无法访问剪贴板，请手动复制", true);
  }
}
</script>
<template>
  <MarkdownReply v-if="prose" :text="prose" />
  <section class="output-result">
    <header>
      <strong>结构化结果</strong><UiButton variant="ghost" @click="copy">复制 JSON</UiButton>
    </header>
    <pre><code>{{pretty}}</code></pre>
  </section>
</template>
