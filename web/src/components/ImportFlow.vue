<script setup>
import Icon from "./Icon.vue";

defineProps({
  strategy: { type: String, required: true },
  base: Number,
  count: { type: Number, required: true },
  next: { type: Number, required: true },
});
</script>
<template>
  <span class="import-flow">
    <template v-if="strategy === 'merge'">
      <span class="import-source">
        <Icon name="resources" />{{ base ? "本地 #" + base : "待选版本" }}
      </span>
      <Icon name="plus" />
    </template>
    <span class="import-source"><Icon name="package" />包内 {{ count }} 项</span>
    <Icon name="arrowRight" />
    <strong>新配置 #{{ next }}</strong>
  </span>
</template>
