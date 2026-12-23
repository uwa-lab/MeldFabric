<script setup>
import { labels, orchestrationKinds } from "../domain/metadata.js";
import Disclosure from "./Disclosure.vue";

defineProps({ summary: Object, heading: String });

function previewNames(items) {
  const names = items.slice(0, 3).map((item) => item.name);
  return names.join("、") + (items.length > names.length ? "…" : "");
}
</script>
<template>
  <section class="transfer-summary">
    <header class="transfer-title">
      <strong v-if="heading">{{ heading }}</strong>
      <strong v-else-if="summary" :title="summary.workspace">{{ summary.workspace }}</strong>
      <span v-if="summary" class="summary-source">
        <span v-if="heading" :title="summary.workspace">{{ summary.workspace }}</span>
        <span>配置 #{{ summary.generation }}</span>
      </span>
    </header>
    <div v-if="summary" :key="summary.generation" class="summary-groups">
      <Disclosure v-for="(items, group) in summary.groups" :key="group">
        <template #title>
          <span class="summary-group-label">{{ labels[group] || group }}</span>
          <span v-if="heading" class="summary-names" aria-hidden="true">{{
            previewNames(items)
          }}</span>
          <span class="summary-count">{{ items.length }}</span>
        </template>
        <ul class="summary-items">
          <li v-for="(item, index) in items" :key="index" class="transfer-item">
            <span :title="item.name">{{ item.name }}</span>
            <small v-if="item.detail">{{
              group === "orchestrations" ? orchestrationKinds[item.detail] : item.detail
            }}</small>
            <small v-if="!item.enabled">已禁用</small>
          </li>
        </ul>
      </Disclosure>
    </div>
    <slot v-else />
  </section>
</template>
