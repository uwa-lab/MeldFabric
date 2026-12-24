<script setup>
import { computed, ref } from "vue";
import { conflictFields, groupNames, outcomeLabels, reviewRows } from "../domain/transfer.js";
import Disclosure from "./Disclosure.vue";

const props = defineProps({
  preview: { type: Object, required: true },
  generation: { type: Number, required: true },
});
const changes = {
  added: "新增",
  updated: "更新",
  removed: "移除",
  unchanged: "无变化",
  skipped: "—",
};
const rows = computed(() => reviewRows(props.preview));
const difference = computed(() =>
  Object.entries(props.preview.changes)
    .filter(([, items]) => items.length)
    .map(([change, items]) => changes[change] + " " + items.length)
    .join(" · "),
);
const filters = computed(() => {
  const counts = new Map();
  for (const row of rows.value) counts.set(row.action, (counts.get(row.action) || 0) + 1);
  return [...counts].map(([action, count]) => ({ action, count, label: outcomeLabels[action] }));
});
const active = ref("");
const visible = computed(() =>
  active.value ? rows.value.filter((row) => row.action === active.value) : rows.value,
);
function identities(row) {
  const entries = [];
  if (row.action === "remove" || row.action === "base") {
    entries.push([row.action === "remove" ? "最新配置" : "本地版本", row.name, row.id]);
  } else {
    entries.push(["导入包", row.name, row.id]);
    if (row.conflict) entries.push(["本地版本", row.conflict.local.name, row.conflict.local.id]);
    if (row.target_id) entries.push(["新配置", row.target_name, row.target_id]);
  }
  return entries;
}
</script>
<template>
  <section class="import-review">
    <div class="transfer-title">
      <strong>与最新配置 #{{ generation }} 对比</strong>
      <span>{{ difference || "配置内容无变化" }}</span>
    </div>
    <div class="review-filters" v-if="filters.length > 1" role="group" aria-label="按处理方式筛选">
      <button type="button" :aria-pressed="!active" @click="active = ''">
        全部 {{ rows.length }}
      </button>
      <button
        v-for="filter in filters"
        :key="filter.action"
        type="button"
        :aria-pressed="active === filter.action"
        @click="active = filter.action"
      >
        {{ filter.label }} {{ filter.count }}
      </button>
    </div>
    <div v-else-if="filters.length" class="review-total">
      {{ filters[0].label }} {{ filters[0].count }} 项
    </div>
    <div class="review-list" :key="active">
      <div class="review-head">
        <span>配置项</span><span>处理方式</span><span>判断依据</span><span>版本变化</span>
      </div>
      <Disclosure v-for="row in visible" :key="row.action + ':' + row.id" class="review-row">
        <template #title>
          <span class="review-entity">
            <small>{{ groupNames[row.group] }}</small>
            <strong :title="row.name">{{ row.name }}</strong>
          </span>
          <span>{{ outcomeLabels[row.action] }}</span>
          <span class="review-reason" :title="row.reason">{{ row.reason }}</span>
          <span class="review-delta" :class="row.change">{{ changes[row.change] }}</span>
        </template>
        <dl class="review-details">
          <template v-for="[title, name, id] in identities(row)" :key="title">
            <dt>{{ title }}</dt>
            <dd>
              {{ name }} <code v-if="id !== '@workspace'">{{ id }}</code>
            </dd>
          </template>
          <template v-if="row.conflict?.changes.length">
            <dt>冲突字段</dt>
            <dd>
              {{ row.conflict.changes.map((field) => conflictFields[field] || field).join("、") }}
            </dd>
          </template>
        </dl>
      </Disclosure>
    </div>
  </section>
</template>
