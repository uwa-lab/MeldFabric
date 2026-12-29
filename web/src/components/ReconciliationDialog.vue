<script setup>
import { computed, ref } from "vue";
import ModalFrame from "./ModalFrame.vue";

const props = defineProps({ reports: { type: Object, default: () => ({}) } });
defineEmits(["dismiss"]);
const plane = ref("latest");
const report = computed(() => props.reports?.[plane.value] || { issues: [], counts: {} });
const kindLabels = {
  tool: "工具",
  plugin: "插件",
  hook: "Hook",
  intervention: "Intervention",
  graph_condition: "Graph 条件",
};
const effectTypeLabels = {
  resource: "资源",
  agent: "Agent",
  orchestration: "编排",
  endpoint: "发布端点",
};
const relationLabels = {
  "code-backed configuration": "代码配置受到影响",
  "has an affected binding": "包含受影响的挂载",
  "uses affected condition": "使用了受影响的条件",
  "uses affected Agent": "使用了受影响的 Agent",
  "publishes affected target": "发布目标受到影响",
};

function issueTitle(issue) {
  const kind = kindLabels[issue.registration_kind] || issue.registration_kind;
  const name = issue.subject_name || issue.registration_id;
  if (issue.code === "REGISTRATION_MISSING") return `${kind} ${name} 丢失`;
  if (issue.code === "REGISTRATION_CHANGED") return `${kind} ${name} 发生变动`;
  if (issue.code === "CONFIG_NORMALIZED") return `${kind} ${name} 配置已调整`;
  if (issue.code === "CONFIG_INCOMPATIBLE") return `${kind} ${name} 配置不兼容`;
  return `${kind} ${name}`;
}

function fieldList(value) {
  return Array.isArray(value) && value.length ? value.join("、") : "";
}

function issueDetails(issue) {
  const details = issue.details || {};
  if (issue.code === "REGISTRATION_MISSING") {
    if (issue.registration_kind === "graph_condition")
      return `编排 ${details.orchestration_id || "—"} 的边 ${details.edge_id || "—"} 已改为无条件通行。`;
    return "该资源及其挂载已从有效配置中移除。";
  }
  if (issue.code === "REGISTRATION_CHANGED") {
    if (details.current_name && details.previous_name !== details.current_name)
      return `代码中的工具名已从「${details.previous_name}」改为「${details.current_name}」。原有挂载继续生效。`;
    return "继续使用已有挂载，并按代码中的新签名、Schema 或元数据运行。";
  }
  if (issue.code === "CONFIG_INCOMPATIBLE") {
    const consequence = details.edge_id
      ? `边 ${details.edge_id} 的条件参数校验失败，已改为无条件通行。`
      : "实例参数校验失败，已从有效配置中移除该实例及其挂载。";
    return details.validation_error
      ? `${consequence} 校验信息：${details.validation_error}`
      : consequence;
  }
  const parts = [];
  const removedParameters = fieldList(details.removed_parameter_descriptions);
  const removed = fieldList(details.removed_fields);
  const defaults = fieldList(details.defaulted_fields);
  const normalized = fieldList(details.normalized_fields);
  if (removedParameters)
    parts.push(`参数 ${removedParameters} 已不存在，对应的后台描述覆盖已移除。`);
  if (removed) parts.push(`已移除当前 Schema 不再接受的字段：${removed}。`);
  if (defaults) parts.push(`已新增字段：${defaults}，并使用代码中声明的默认值。`);
  if (normalized) parts.push(`已按当前字段类型重新规范化：${normalized}。`);
  return parts.join(" ") || "配置已按照当前代码声明的 Schema 重新整理。";
}
</script>

<template>
  <ModalFrame
    title="资源失效预警"
    description="现有版本保留。下次保存最新配置时会移除失效项。"
    @dismiss="$emit('dismiss')"
  >
    <div class="reconciliation-tabs" role="tablist">
      <button
        v-for="item in [
          ['latest', '最新配置'],
          ['active', '运行配置'],
        ]"
        :key="item[0]"
        type="button"
        :class="{ active: plane === item[0] }"
        @click="plane = item[0]"
      >
        {{ item[1] }}
        <span>{{ reports?.[item[0]]?.total || 0 }}</span>
      </button>
    </div>
    <div v-if="report.issues?.length" class="reconciliation-list">
      <article
        v-for="(issue, index) in report.issues"
        :key="`${issue.registration_id}-${issue.code}-${index}`"
        :class="['reconciliation-item', issue.severity]"
      >
        <header>
          <span>{{ issueTitle(issue) }}</span>
          <code>{{ issue.registration_kind }} · {{ issue.registration_id }}</code>
        </header>
        <p>{{ issueDetails(issue) }}</p>
        <section
          v-if="issue.effects?.length"
          class="reconciliation-effects"
          aria-label="受影响范围"
        >
          <header>
            <strong>受影响范围</strong><span>{{ issue.effects.length }} 项</span>
          </header>
          <div>
            <article
              v-for="effect in issue.effects"
              :key="`${effect.entity_type}-${effect.entity_id}-${effect.relation}`"
            >
              <span>{{ effectTypeLabels[effect.entity_type] }}</span>
              <strong>{{ effect.entity_name }}</strong>
              <small>{{ relationLabels[effect.relation] || effect.relation }}</small>
            </article>
          </div>
        </section>
      </article>
    </div>
    <div v-else class="reconciliation-empty">
      <strong>代码目录与配置一致</strong>
    </div>
  </ModalFrame>
</template>
