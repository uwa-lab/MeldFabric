<script setup>
import { ref } from "vue";
import { notify } from "../store.js";

const props = defineProps({
  label: { type: String, default: "ID" },
  value: { type: String, required: true },
  detail: String,
  plain: Boolean,
});

const copied = ref(false);

async function copy() {
  try {
    await navigator.clipboard.writeText(props.value);
    copied.value = true;
    notify(`${props.label} 已复制`);
    window.setTimeout(() => (copied.value = false), 1600);
  } catch {
    notify("无法访问剪贴板，请手动复制", true);
  }
}
</script>

<template>
  <button
    type="button"
    :class="plain ? 'code-button' : ['technical-id', { 'has-detail': detail }]"
    :title="`复制 ${label}`"
    :aria-label="plain ? `复制 ${label} ${value}` : undefined"
    @click="copy"
  >
    <span v-if="!plain">{{ label }}</span>
    <code>{{ value }}</code>
    <small v-if="!plain && detail">{{ detail }}</small>
    <em v-if="!plain">{{ copied ? "已复制" : "复制" }}</em>
  </button>
</template>
