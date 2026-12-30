<script setup>
import { ref, onUnmounted } from "vue";
import { notify } from "../store.js";

const props = defineProps({ code: { type: String, required: true } });
const copied = ref(false);
let reset;

async function copyCode() {
  try {
    await navigator.clipboard.writeText(props.code);
    copied.value = true;
    notify("代码已复制");
    window.clearTimeout(reset);
    reset = window.setTimeout(() => (copied.value = false), 1800);
  } catch {
    notify("无法访问剪贴板，请手动复制", true);
  }
}

onUnmounted(() => window.clearTimeout(reset));
</script>

<template>
  <UiButton variant="ghost" @click="copyCode">{{ copied ? "已复制" : "复制" }}</UiButton>
</template>
