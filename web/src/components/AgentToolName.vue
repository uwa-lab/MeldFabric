<script setup>
import { toolNamePattern } from "../formValidation.js";

const name = defineModel({ type: String, required: true });
</script>

<template>
  <label class="agent-tool-name">
    <span>工具名<RequiredMark /></span>
    <input
      v-model="name"
      class="field"
      aria-label="工具名"
      placeholder="例如 search_orders"
      required
      :pattern="toolNamePattern"
      title="工具名限 1–64 个英文字母、数字、下划线或连字符"
    />
  </label>
</template>
