<script setup>
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../api.js";
import {
  collection,
  deleteEntity,
  notify,
  saveEntity,
  saveTool,
  setEditorDirty,
  state,
} from "../store.js";
import { confirmAction } from "../dialogs.js";
import { validateFields } from "../formValidation.js";
import { editorPath, listPath, modelProviderRoute } from "../router.js";
import { createModelDraft, labels } from "../domain/metadata.js";
import AgentConfigEditor from "../components/AgentConfigEditor.vue";
import OrchestrationConfigEditor from "../components/OrchestrationConfigEditor.vue";
import EndpointConfigEditor from "../components/EndpointConfigEditor.vue";
import ResourceConfigEditor from "../components/ResourceConfigEditor.vue";
import ResourceReferences from "../components/ResourceReferences.vue";
import ModalFrame from "../components/ModalFrame.vue";
import EditorHeading from "../components/EditorHeading.vue";
import ConnectionDialog from "../components/connections/ConnectionDialog.vue";
import ConnectionOverview from "../components/connections/ConnectionOverview.vue";
import McpTools from "../components/connections/McpTools.vue";

const props = defineProps({ type: String, id: String });
const route = useRoute();
const router = useRouter();
const effectiveType = computed(() =>
  props.type === "models" && route.query.entity === "model_providers"
    ? "model_providers"
    : props.type,
);
const creating = computed(() => props.id === "new");
const secret = ref("");
const topologyData = ref(null);
const form = ref();

const clone = (value) => JSON.parse(JSON.stringify(value));

function defaultEntity(type) {
  const firstAgent = collection("agents").find((item) => item.enabled !== false);
  const providers = collection("model_providers");
  const firstModel = collection("models").find(
    (item) =>
      item.category === "llm" &&
      item.enabled !== false &&
      providers.some((provider) => provider.id === item.provider_ref && provider.enabled !== false),
  );
  const firstProvider = providers.find((item) => item.id === route.query.provider) || providers[0];
  const defaults = {
    agents: {
      name: "new_agent",
      description: "",
      enabled: true,
      model_ref: firstModel?.id || null,
      prompt: {
        selected_version: "v1",
        versions: [{ version: "v1", content: "" }],
      },
      initial_state: {},
      tool_bindings: [],
      mcp_bindings: [],
      remote_tool_bindings: [],
      skill_source_refs: [],
      plugin_bindings: [],
      hook_bindings: [],
      intervention_bindings: [],
      conversation_manager: {
        strategy: "sliding_window",
        window_size: 40,
        truncate_tool_results: true,
        per_turn: false,
        summary_ratio: 0.3,
        preserve_recent_messages: 10,
        summarization_system_prompt: null,
        pin_first: null,
        proactive_compression: false,
      },
      context_manager: { strategy: "auto" },
      session_manager: null,
      memory_manager: null,
      retry_strategy: {
        enabled: true,
        max_attempts: 6,
        initial_delay_seconds: 4,
        max_delay_seconds: 128,
      },
      structured_output: {
        enabled: false,
        name: "AgentOutput",
        description: null,
        json_schema: {},
        prompt: null,
      },
      background_tasks: { enabled: false },
    },
    orchestrations: {
      kind: "agent_as_tool",
      name: "new_orchestration",
      description: "",
      enabled: true,
      coordinator_ref: firstAgent?.id || null,
      members: [],
    },
    endpoints: {
      name: "new_endpoint",
      description: firstAgent?.description || "",
      enabled: true,
      target_type: "agent",
      target_ref: firstAgent?.id || null,
      protocols: ["rest", "ag_ui"],
    },
    model_providers: {
      name: "New Provider",
      enabled: true,
      adapter: "openai_compatible",
      base_url: "",
      api_key_secret_ref: null,
      timeout_seconds: 30,
      headers: {},
    },
    models: createModelDraft(firstProvider, route.query.model_name || ""),
    databases: {
      name: "agent_data",
      enabled: true,
      engine: "sqlite",
      url: "sqlite+aiosqlite:///agent-data.db",
      options: {},
    },
    mcp_servers: {
      name: "mcp_server",
      enabled: true,
      transport: "streamable_http",
      url: "",
      credential_secret_ref: null,
      headers: {},
      credential_header: "Authorization",
      credential_scheme: "Bearer",
      timeout_seconds: 30,
    },
    hooks: { name: "hook", enabled: true, registration_id: "", config: {} },
    interventions: {
      kind: "human_in_the_loop",
      name: "human_approval",
      enabled: true,
      tool_refs: [],
      mcp_tool_names: [],
      enable_trust: false,
    },
    remote_agents: {
      name: "remote_agent",
      description: "",
      enabled: true,
      base_url: "",
      credential_secret_ref: null,
      auth: { kind: "auto", scopes: [] },
      timeout_seconds: 60,
    },
  };
  if (type === "plugins") {
    const kind = ["goal_loop", "registered"].includes(route.query.kind)
      ? route.query.kind
      : "context_offloader";
    defaults.plugins = { name: kind, enabled: true, kind };
    if (kind === "context_offloader")
      Object.assign(defaults.plugins, {
        database_ref: state.config.default_database_ref,
        max_result_tokens: 2500,
        preview_tokens: 1000,
        include_retrieval_tool: true,
      });
    if (kind === "goal_loop")
      Object.assign(defaults.plugins, {
        goal: "",
        max_attempts: 3,
        timeout_seconds: 300,
        preserve_context: true,
      });
    if (kind === "registered")
      Object.assign(defaults.plugins, {
        name: route.query.registration_name || "code_plugin",
        registration_id: route.query.registration_id || "",
        config: {},
      });
  }
  if (type === "hooks" && route.query.registration_id) {
    defaults.hooks = {
      name: route.query.registration_name || "code_hook",
      enabled: true,
      registration_id: route.query.registration_id,
      config: {},
    };
  }
  if (
    type === "interventions" &&
    (route.query.kind === "registered" || route.query.registration_id)
  ) {
    defaults.interventions = {
      kind: "registered",
      name: route.query.registration_name || "code_intervention",
      enabled: true,
      registration_id: route.query.registration_id || "",
      config: {},
      on_error: "throw",
    };
  }
  return clone(defaults[type]);
}

const existing = computed(() =>
  creating.value ? null : collection(effectiveType.value).find((item) => item.id === props.id),
);
const mcpDetail = computed(() => effectiveType.value === "mcp_servers" && !creating.value);
const editingConnection = ref(false);
const draft = ref(
  creating.value ? defaultEntity(effectiveType.value) : clone(existing.value ?? null),
);
const entity = computed(() => (mcpDetail.value ? existing.value : draft.value));
const returnTo = computed(() => {
  if (props.type !== "models") return listPath(props.type);
  if (effectiveType.value === "model_providers") return modelProviderRoute();
  return modelProviderRoute(draft.value?.provider_ref || route.query.provider);
});
const initial = ref(JSON.stringify(draft.value));
watch(draft, (value) => setEditorDirty(JSON.stringify(value) !== initial.value), { deep: true });

const title = computed(() =>
  creating.value
    ? `创建${labels[effectiveType.value] || "配置"}`
    : entity.value.display_name || entity.value.name,
);

async function save() {
  if (state.saving || !(await validateFields(form.value))) return;
  try {
    let result;
    if (effectiveType.value === "tools") {
      result = await saveTool(props.id, {
        enabled: draft.value.enabled,
        display_name: draft.value.display_name,
        description: draft.value.description_overridden ? draft.value.description : "",
        parameter_descriptions: draft.value.parameter_descriptions,
      });
    } else {
      const credential =
        (effectiveType.value !== "remote_agents" || draft.value.auth.kind !== "none") &&
        ["model_providers", "mcp_servers", "remote_agents"].includes(effectiveType.value)
          ? secret.value
          : null;
      result = await saveEntity(
        effectiveType.value,
        draft.value,
        creating.value ? null : props.id,
        credential,
      );
    }
    if (!result) return;
    secret.value = "";
    await showSavedEntity(result);
  } catch (error) {
    // A credential failure must not cause the next attempt to create a duplicate resource.
    if (error.savedEntity && creating.value) await showSavedEntity(error.savedEntity);
  }
}

async function showSavedEntity(result) {
  setEditorDirty(false);
  if (creating.value) {
    await router.replace(
      effectiveType.value === "model_providers"
        ? modelProviderRoute(result.id)
        : editorPath(props.type, result.id),
    );
  } else {
    const fresh = collection(effectiveType.value).find((item) => item.id === props.id);
    if (fresh) {
      draft.value = clone(fresh);
      initial.value = JSON.stringify(draft.value);
    }
  }
}

async function remove() {
  const name = entity.value.display_name || entity.value.name;
  const retained = effectiveType.value === "agents" ? "会话快照和长期记忆将保留。" : "";
  const ok = await confirmAction(`删除「${name}」并解除相关挂载。${retained}`, {
    title: "永久删除配置？",
    confirmText: "删除",
    danger: true,
  });
  if (!ok) return;
  try {
    await deleteEntity(effectiveType.value, props.id);
    setEditorDirty(false);
    await router.push(listPath(props.type));
  } catch {
    // Store operations already provide the user-facing error notification.
  }
}

async function showTopology() {
  try {
    topologyData.value = await api(`/admin/agents/${encodeURIComponent(props.id)}/remote-topology`);
  } catch (error) {
    notify(error.message, true);
  }
}

onBeforeUnmount(() => setEditorDirty(false));
</script>

<template>
  <div class="route-view">
    <div v-if="entity" class="entity-editor-page">
      <EditorHeading
        :title="title"
        :label="labels[effectiveType] || effectiveType"
        :entity-id="creating ? null : id"
      >
        <template #navigation>
          <button type="button" class="back-link" @click="router.push(returnTo)">
            ← {{ type === "models" ? "返回模型提供商" : "返回列表" }}
          </button>
        </template>
        <UiButton
          v-if="!creating && effectiveType === 'agents'"
          variant="secondary"
          @click="showTopology"
          >查看拓扑</UiButton
        >
        <ResourceReferences v-if="!creating" :key="id" :entity-id="id" />
        <UiButton
          v-if="!creating && effectiveType !== 'tools'"
          variant="danger"
          :disabled="state.saving"
          @click="remove"
          >删除</UiButton
        >
        <UiButton v-if="!mcpDetail" variant="primary" :busy="state.saving" @click="save"
          >保存</UiButton
        >
      </EditorHeading>
      <div v-if="mcpDetail" class="connection-detail">
        <ConnectionOverview :resource="entity" mcp @edit="editingConnection = true" />
        <McpTools :server="entity" />
        <ConnectionDialog
          v-if="editingConnection"
          title="编辑连接"
          :description="title"
          type="mcp_servers"
          :resource="entity"
          @dismiss="editingConnection = false"
        />
      </div>
      <form v-else ref="form" novalidate @submit.prevent="save">
        <AgentConfigEditor v-if="effectiveType === 'agents'" v-model:draft="draft" />
        <OrchestrationConfigEditor
          v-else-if="effectiveType === 'orchestrations'"
          v-model:draft="draft"
          :creating="creating"
        />
        <EndpointConfigEditor
          v-else-if="effectiveType === 'endpoints'"
          v-model:draft="draft"
          :creating="creating"
          :entity-id="id"
        />
        <ResourceConfigEditor
          v-else
          v-model:draft="draft"
          v-model:secret="secret"
          :type="effectiveType"
          :creating="creating"
          :entity-id="id"
        />
      </form>
    </div>
    <div v-else class="empty-state large">
      <strong>配置不存在</strong
      ><UiButton variant="secondary" @click="router.push(listPath(type))">返回列表</UiButton>
    </div>

    <ModalFrame v-if="topologyData" title="远程 Agent 调用拓扑" @dismiss="topologyData = null">
      <div v-if="topologyData.bindings.length" class="topology-list">
        <article v-for="binding in topologyData.bindings" :key="binding.id">
          <span>{{ topologyData.agent.name }}</span>
          <span aria-hidden="true">→</span>
          <span>{{ binding.name }}</span>
          <small v-if="!binding.enabled">已禁用</small>
        </article>
      </div>
      <p v-else class="empty-copy">当前 Agent 没有远程挂载。</p>
    </ModalFrame>
  </div>
</template>
