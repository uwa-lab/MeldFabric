<script setup>
import { computed, ref, shallowRef, watch } from "vue";
import { post } from "../../api.js";
import { notify, state } from "../../store.js";
import Icon from "../Icon.vue";
import ModalFrame from "../ModalFrame.vue";
import SearchField from "../SearchField.vue";
import OutputFields from "../structured-output/OutputFields.vue";

const props = defineProps({ server: { type: Object, required: true } });
const result = shallowRef(null);
const selected = shallowRef(null);
const query = ref("");
const testing = ref(false);
const tools = computed(() =>
  (result.value?.tools || []).map((tool) => {
    const schema = tool.args_schema?.json ?? tool.args_schema;
    const parameters = Object.keys(schema?.properties || {});
    return { ...tool, schema, parameters };
  }),
);
const visible = computed(() => {
  const term = query.value.trim().toLowerCase();
  if (!term) return tools.value;
  return tools.value.filter((tool) =>
    [tool.name, tool.description, ...tool.parameters].some((text) =>
      text?.toLowerCase().includes(term),
    ),
  );
});

// A saved connection, including a rotated credential, supersedes its running probe.
let controller;
watch(
  () => props.server,
  (_server, _previous, onCleanup) => {
    const request = new AbortController();
    controller = request;
    onCleanup(() => request.abort());
    testing.value = false;
    query.value = "";
    result.value = selected.value = null;
  },
  { immediate: true },
);

async function test() {
  if (testing.value) return;
  const { signal } = controller;
  testing.value = true;
  try {
    const response = await post(
      `/admin/resources/mcp-servers/${encodeURIComponent(props.server.id)}/test`,
      {},
      { signal },
    );
    if (signal.aborted) return;
    result.value = response;
  } catch (error) {
    if (signal.aborted) return;
    result.value = { error: error.message };
  } finally {
    if (!signal.aborted) testing.value = false;
  }
  selected.value = null;
  query.value = "";
  if (result.value.error || !result.value.reachable)
    notify(result.value.error || "MCP 连接失败", true);
  else notify(`MCP 连接正常 · 发现 ${tools.value.length} 个工具`);
}
</script>

<template>
  <section class="mcp-tools" aria-label="服务工具" :aria-busy="testing">
    <header class="connection-heading">
      <h2>
        服务工具<small v-if="tools.length">{{ tools.length }}</small>
      </h2>
      <SearchField
        v-if="tools.length"
        v-model="query"
        aria-label="搜索服务工具"
        placeholder="搜索工具名、描述或参数…"
      />
      <UiButton
        :disabled="state.saving"
        :busy="testing"
        label="测试连接"
        pending-label="测试中…"
        @click="test"
      />
    </header>
    <div v-if="!result" class="mcp-empty" role="status">
      <Icon name="config" />
      {{ testing ? "正在读取服务工具…" : "测试连接后，可在这里查看服务提供的工具。" }}
    </div>
    <template v-else>
      <div v-if="result.error || !result.reachable" class="mcp-error" role="alert">
        {{ result.error || "MCP 连接失败" }}
      </div>
      <div v-else-if="!tools.length" class="mcp-empty">连接成功，服务未提供工具。</div>
      <div v-if="visible.length" class="mcp-tool-list">
        <button
          v-for="tool in visible"
          :key="tool.name"
          class="mcp-tool"
          type="button"
          :aria-label="tool.name"
          aria-haspopup="dialog"
          @click="selected = tool"
        >
          <span class="entity-symbol"><Icon name="config" /></span>
          <span class="mcp-tool-copy">
            <strong :title="tool.name">{{ tool.name }}</strong>
            <span v-if="tool.description">{{ tool.description }}</span>
          </span>
          <small>{{
            tool.parameters.length ? tool.parameters.length + " 个参数" : "无参数"
          }}</small>
          <Icon name="chevron" />
        </button>
      </div>
      <div v-else-if="tools.length" class="mcp-empty">没有匹配的工具</div>
    </template>
    <ModalFrame
      v-if="selected"
      class="mcp-tool-dialog"
      :title="selected.name"
      @dismiss="selected = null"
    >
      <div v-if="selected.description" class="mcp-tool-description">{{ selected.description }}</div>
      <h3>输入参数</h3>
      <OutputFields
        v-if="selected.parameters.length"
        :schema="selected.schema"
        name-label="参数名"
      />
      <UiDescription v-else>此工具未声明具名参数。</UiDescription>
    </ModalFrame>
  </section>
</template>
