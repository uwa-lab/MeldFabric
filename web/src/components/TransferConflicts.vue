<script setup>
import { computed, ref, watch } from "vue";
import {
  groupNames,
  conflictActions as actions,
  conflictFields as fields,
  conflictReason,
} from "../domain/transfer.js";
const props = defineProps({ conflicts: { type: Array, required: true }, disabled: Boolean });
const resolutions = defineModel({ type: Object, required: true });
function decision(row) {
  const value = resolutions.value[row.id];
  return value?.target_id === row.local.id && row.actions.includes(value.action) ? value : null;
}
const selected = ref(props.conflicts.find((row) => !decision(row))?.id);
const current = computed(
  () => props.conflicts.find((row) => row.id === selected.value) || props.conflicts[0],
);
const chosen = computed(() => decision(current.value));
function needsName(item, action) {
  return (
    item.rename &&
    ((action === "copy" && item.name_taken) ||
      (action === "replace" && item.reason === "identity_and_name"))
  );
}
const rename = computed(() => needsName(current.value, chosen.value?.action));
watch(
  () => props.conflicts,
  (rows) => {
    const unresolved = rows.find((row) => !decision(row));
    if (unresolved) selected.value = unresolved.id;
  },
);
function choose(action) {
  const item = current.value;
  if (chosen.value?.action === action) return;
  const choice = { target_id: item.local.id, action };
  if (needsName(item, action)) choice.name = "";
  resolutions.value = { ...resolutions.value, [item.id]: choice };
}
function keepRemaining() {
  const next = { ...resolutions.value };
  for (const row of props.conflicts) {
    if (!decision(row) && row.actions.includes("keep"))
      next[row.id] = { target_id: row.local.id, action: "keep" };
  }
  resolutions.value = next;
}
function format(value) {
  if (Array.isArray(value)) return value.join("、") || "无";
  if (value == null) return "默认";
  if (typeof value === "boolean") return value ? "已启用" : "已禁用";
  return value;
}
</script>
<template>
  <div class="transfer-selector conflict-selector">
    <div class="transfer-versions">
      <UiButton
        v-if="conflicts.length > 1"
        variant="ghost"
        :disabled="disabled"
        @click="keepRemaining"
        >其余保留本地</UiButton
      >
      <button
        type="button"
        v-for="item in conflicts"
        :key="item.id"
        :aria-pressed="current.id === item.id"
        @click="selected = item.id"
      >
        <span :title="item.incoming.name">{{ item.incoming.name }}</span>
        <small
          >{{ groupNames[item.group] }} · {{ actions[decision(item)?.action] || "待处理" }}</small
        >
      </button>
    </div>
    <section class="conflict-details">
      <strong>{{ conflictReason(current) }}</strong>
      <div class="conflict-compare">
        <div v-for="(title, key) in { local: '本地', incoming: '导入' }" :key="key">
          <small>{{ title }}</small>
          <strong>{{ current[key].name }}</strong>
          <code v-if="current.id !== '@workspace'">{{ current[key].id }}</code>
          <span v-for="(value, field) in current[key].values" :key="field"
            >{{ fields[field] || field }} · {{ format(value) }}</span
          >
        </div>
      </div>
      <UiDescription v-if="current.changes.length"
        >差异项 · {{ current.changes.map((f) => fields[f] || f).join("、") }}</UiDescription
      >
      <UiDescription v-if="current.dependents.length"
        >本地引用 · {{ current.dependents.join("、") }}</UiDescription
      >
      <div class="conflict-actions" v-if="current.actions.length">
        <UiButton
          v-for="action in current.actions"
          :key="action"
          :aria-pressed="chosen?.action === action"
          :disabled="disabled"
          @click="choose(action)"
          >{{ actions[action] }}</UiButton
        >
      </div>
      <UiDescription v-else
        >同名工具的注册 ID 不同。请返回调整选择，或在代码中统一工具注册。</UiDescription
      >
      <label class="transfer-field" v-if="rename">
        <span>新名称<RequiredMark /></span>
        <input
          class="field"
          v-model="chosen.name"
          :disabled="disabled"
          required
          placeholder="请输入一个未使用的名称"
        />
        <UiDescription>Prompt 中写明的名称需自行更新。</UiDescription>
      </label>
      <UiDescription v-if="chosen?.action === 'replace' && current.id !== '@workspace'"
        >保留本地 ID，已有引用将使用导入的配置。</UiDescription
      >
      <UiDescription v-if="chosen?.action === 'keep' && current.id !== '@workspace'"
        >导入项将引用本地配置，不再引入仅供该项使用的依赖。</UiDescription
      >
    </section>
  </div>
</template>
