<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { post } from "../api.js";
import { toolNamePattern } from "../formValidation.js";
import { modelCategories } from "../domain/metadata.js";
import { collection, notify, state, storageOptions } from "../store.js";
import SettingRow from "./SettingRow.vue";
import ToggleSwitch from "./ToggleSwitch.vue";
import SelectControl from "./SelectControl.vue";
import ConfigSchemaForm from "./ConfigSchemaForm.vue";
import StructuredSettings from "./StructuredSettings.vue";
import JsonValues from "./json-values/JsonValues.vue";
import { openContainer } from "../domain/jsonValues.js";
import ToolDescriptionEditor from "./ToolDescriptionEditor.vue";
import ConfigurationModes from "./ConfigurationModes.vue";

const props = defineProps({
  type: String,
  creating: Boolean,
  providerLocked: Boolean,
  entityId: String,
  secret: String,
});
const draft = defineModel("draft", { type: Object, required: true });
const emit = defineEmits(["update:secret"]);
const busy = ref("");
const result = ref(null);
const configurationMode = ref("basic");
const initialRegistration = draft.value.registration_id;
const remoteAuthOptions = [
  { value: "auto", label: "从 Agent Card 识别" },
  { value: "none", label: "无鉴权" },
  { value: "bearer", label: "Bearer Token" },
  { value: "api_key", label: "Header API Key" },
  { value: "oauth2", label: "OAuth 2.0 Client Credentials" },
];

function setRemoteAuth(kind) {
  const advertised = result.value?.auth_options?.find((option) => option.kind === kind);
  draft.value.auth = advertised ? { ...advertised } : { kind, scopes: [] };
  emit("update:secret", "");
}

const options = (items) =>
  items
    .filter((item) => item.enabled !== false)
    .map((item) => ({ value: item.id, label: item.display_name || item.name }));
const providerOptions = computed(() => options(collection("model_providers")));
const databaseOptions = computed(storageOptions);
const remoteCredentialRequired = computed(
  () =>
    ["bearer", "api_key", "oauth2"].includes(draft.value.auth?.kind) &&
    !draft.value.credential_secret_ref,
);
const structuredSchemas = computed(() => state.features?.structured_schemas || {});
const databaseOptionSchema = computed(
  () =>
    structuredSchemas.value.database_options?.[draft.value.engine] ||
    structuredSchemas.value.json_object ||
    {},
);
const selectedProvider = computed(() =>
  collection("model_providers").find((item) => item.id === draft.value.provider_ref),
);
const modelParametersSchema = computed(
  () =>
    structuredSchemas.value.model_parameters?.[selectedProvider.value?.adapter] ||
    structuredSchemas.value.json_object ||
    {},
);
const stringMapSchema = {
  type: "object",
  additionalProperties: { type: "string" },
};
const registeredDefinitions = (kind) => state.features?.code_registrations?.[kind] || [];
const registrationOptions = (kind) =>
  registeredDefinitions(kind).map((item) => ({
    value: item.id,
    label: item.name,
    description: item.description,
  }));
const configOptionSources = computed(() => {
  const result = {};
  for (const type of [
    "agents",
    "orchestrations",
    "endpoints",
    "model_providers",
    "models",
    "databases",
    "tools",
    "mcp_servers",
    "skill_sources",
    "plugins",
    "hooks",
    "interventions",
    "remote_agents",
  ]) {
    result[type] = collection(type)
      .filter((item) => item.enabled !== false)
      .map((item) => ({
        value: item.id,
        label: item.display_name || item.name,
        description: item.id,
      }));
  }
  return result;
});
const registrationKind = computed(() => {
  if (props.type === "hooks") return "hook";
  if (props.type === "plugins" && draft.value.kind === "registered") return "plugin";
  if (props.type === "interventions" && draft.value.kind === "registered") return "intervention";
  return null;
});
const registrationNeedsSelection = computed(
  () =>
    props.creating &&
    !registeredDefinitions(registrationKind.value).some((item) => item.id === initialRegistration),
);
const selectedRegistration = computed(() =>
  registrationKind.value
    ? registeredDefinitions(registrationKind.value).find(
        (item) => item.id === draft.value.registration_id,
      )
    : null,
);

watch(
  () => draft.value.registration_id,
  (next, previous) => {
    if (!next || next === previous || !selectedRegistration.value) return;
    draft.value.config = {};
  },
);
watch(
  () => [props.type, props.entityId, draft.value.kind],
  () => {
    configurationMode.value = "basic";
  },
);
const mcpToolNamesText = computed({
  get: () => draft.value.mcp_tool_names?.join(",") || "",
  set: (value) => {
    draft.value.mcp_tool_names = value === "" ? [] : value.split(",");
  },
});
const resultFacts = computed(() => {
  if (!result.value || typeof result.value !== "object") return [];
  return Object.entries(result.value)
    .filter(
      ([, value]) =>
        ["string", "number", "boolean"].includes(typeof value) ||
        (Array.isArray(value) &&
          value.every((item) => ["string", "number", "boolean"].includes(typeof item))),
    )
    .map(([key, value]) => [
      { dimensions: "向量维度", ranked_documents: "排序文档数" }[key] || key.replaceAll("_", " "),
      Array.isArray(value) ? value.join("、") : String(value),
    ]);
});

async function testCurrent(silent = false) {
  busy.value = "test";
  try {
    if (props.type === "databases")
      result.value = await post(`/admin/resources/databases/${props.entityId}/test`);
    if (props.type === "mcp_servers")
      result.value = await post(`/admin/resources/mcp-servers/${props.entityId}/test`);
    if (props.type === "skill_sources")
      result.value = await post(`/admin/resources/skill-sources/${props.entityId}/scan`);
    if (props.type === "models") {
      const provider = collection("model_providers").find(
        (item) => item.id === draft.value.provider_ref,
      );
      result.value = await post("/admin/resources/model-providers/test-preview", {
        resource: provider,
        model: draft.value,
      });
    }
    if (!silent) {
      if (props.type === "databases")
        notify(
          result.value?.reachable
            ? `数据库连接正常${result.value?.capabilities?.length ? ` · ${result.value.capabilities.join("、")}` : ""}`
            : result.value?.error || "Database connection test failed",
          !result.value?.reachable,
        );
      if (props.type === "mcp_servers")
        notify(
          result.value?.error ||
            (result.value?.reachable
              ? `MCP 连接正常 · 发现 ${result.value.tools?.length || 0} 个工具`
              : "MCP 连接失败"),
          !result.value?.reachable || Boolean(result.value?.error),
        );
      if (props.type === "models")
        notify(
          result.value?.ok
            ? "模型请求测试通过"
            : result.value?.error?.message || "模型请求测试失败",
          !result.value?.ok,
        );
      if (props.type === "skill_sources")
        notify(
          result.value?.status === "ok"
            ? `Skill 扫描完成 · 找到 ${result.value.skills?.length || 0} 个`
            : `Skill 扫描完成 · ${result.value.errors?.length || 0} 个问题`,
          result.value?.status === "error",
        );
    }
  } catch (error) {
    notify(error.message, true);
  } finally {
    busy.value = "";
  }
}

async function discoverRemote() {
  busy.value = "discover";
  try {
    const discovered = await post("/admin/resources/remote-agents/discover", {
      base_url: draft.value.base_url,
      credential: props.secret || null,
      auth: draft.value.auth,
      resource_id: props.creating ? null : props.entityId,
      timeout_seconds: draft.value.timeout_seconds,
    });
    if (draft.value.auth.kind === "auto" && discovered.auth_options.length === 1) {
      draft.value.auth = { ...discovered.auth_options[0] };
    }
    if (!draft.value.description) draft.value.description = discovered.description;
    result.value = discovered;
    notify(`发现 A2A Agent · ${discovered.name}`);
  } catch (error) {
    notify(error.message, true);
  } finally {
    busy.value = "";
  }
}

function resetVariant(kind) {
  const common = { name: draft.value.name, enabled: draft.value.enabled, kind };
  let specific = {};
  if (props.type === "plugins" && kind === "context_offloader")
    specific = {
      database_ref: state.config.default_database_ref,
      max_result_tokens: 2500,
      preview_tokens: 1000,
      include_retrieval_tool: true,
    };
  if (props.type === "plugins" && kind === "goal_loop")
    specific = {
      goal: "",
      max_attempts: 3,
      timeout_seconds: 300,
      preserve_context: true,
    };
  if (props.type === "plugins" && kind === "registered")
    specific = { registration_id: "", config: {} };
  if (props.type === "interventions" && kind === "human_in_the_loop")
    specific = { tool_refs: [], mcp_tool_names: [], enable_trust: false };
  if (props.type === "interventions" && kind === "registered")
    specific = { registration_id: "", config: {}, on_error: "throw" };
  for (const key of Object.keys(draft.value))
    if (!["id", "display_name", "managed_by", "metadata"].includes(key)) delete draft.value[key];
  Object.assign(draft.value, common, specific);
}

onMounted(() => {
  if (props.type === "skill_sources" && !props.creating && !draft.value.package_digest)
    testCurrent(true);
});
</script>

<template>
  <div class="resource-editor-form">
    <section v-if="type !== 'models' || !providerLocked" class="editor-panel">
      <div class="stacked-fields">
        <label
          ><span>名称<RequiredMark v-if="type !== 'tools'" /></span
          ><input v-model="draft.name" class="field" :readonly="type === 'tools'" required
        /></label>
        <label v-if="type === 'remote_agents'"
          ><span>模型可见描述<RequiredMark /></span
          ><textarea
            v-model="draft.description"
            class="field"
            required
            placeholder="说明该能力何时应该被使用。"
          />
        </label>
      </div>
    </section>

    <section v-if="type === 'model_providers'" class="editor-panel">
      <ConfigurationModes v-model="configurationMode" advanced-label="自定义 Header">
        <template #basic>
          <div class="settings-group">
            <SettingRow
              title="服务地址"
              description="兼容 OpenAI API 的基础 URL，例如 https://example.com/v1。"
              required
              ><input v-model="draft.base_url" class="field control-wide" type="url" required
            /></SettingRow>
            <SettingRow title="协议适配器"
              ><SelectControl
                v-model="draft.adapter"
                :options="[{ value: 'openai_compatible', label: 'OpenAI Compatible' }]"
            /></SettingRow>
            <SettingRow title="请求超时（秒）" description="用于发现模型，也是模型请求的默认超时。"
              ><input
                v-model.number="draft.timeout_seconds"
                class="field compact-control"
                type="number"
                required
                min="1"
            /></SettingRow>
            <SettingRow
              title="API Key"
              :description="draft.api_key_secret_ref ? '留空沿用已保存的 Key。' : undefined"
              ><input
                :value="secret"
                class="field control-wide"
                type="password"
                placeholder="输入新凭据"
                @input="emit('update:secret', $event.target.value)"
            /></SettingRow>
          </div>
        </template>
        <template #advanced>
          <StructuredSettings v-model="draft.headers" :schema="stringMapSchema" headerless />
        </template>
      </ConfigurationModes>
    </section>

    <section v-else-if="type === 'models'" class="editor-panel">
      <div class="settings-group">
        <SettingRow title="模型类别" required>
          <SelectControl v-model="draft.category" :options="modelCategories" required />
        </SettingRow>
        <SettingRow v-if="creating && !providerLocked" title="模型服务商">
          <SelectControl v-model="draft.provider_ref" :options="providerOptions" required />
        </SettingRow>
        <SettingRow title="服务商模型 ID" required
          ><input v-model="draft.model_name" class="field control-wide" required
        /></SettingRow>
      </div>
      <Disclosure v-if="draft.category === 'llm'">
        <template #title>推理设置</template>
        <div class="settings-group">
          <SettingRow title="调用接口" description="根据模型提供商的接口选择。">
            <SelectControl
              :model-value="draft.protocol || 'chat_completions'"
              :options="[
                { value: 'chat_completions', label: '标准对话接口' },
                { value: 'responses', label: 'Responses API' },
              ]"
              @update:model-value="draft.protocol = $event"
            />
          </SettingRow>
          <SettingRow title="温度" description="留空使用服务商默认值。"
            ><input
              v-model.number="draft.temperature"
              class="field compact-control"
              type="number"
              min="0"
              max="2"
              step="0.1"
          /></SettingRow>
          <SettingRow title="Top P" description="留空使用服务商默认值。"
            ><input
              v-model.number="draft.top_p"
              class="field compact-control"
              type="number"
              min="0"
              max="1"
              step="0.05"
          /></SettingRow>
          <SettingRow title="请求超时" description="留空继承模型服务商设置。"
            ><input
              v-model.number="draft.timeout_seconds"
              class="field compact-control"
              type="number"
              min="0.1"
              step="0.1"
          /></SettingRow>
          <SettingRow title="最大重试" description="留空使用模型适配器默认值。"
            ><input
              v-model.number="draft.max_retries"
              class="field compact-control"
              type="number"
              min="0"
          /></SettingRow>
        </div>
        <div class="section-divider" />
        <div class="subsection-heading">
          <div>
            <h3>显式能力</h3>
            <UiDescription>未确认的能力可保留为「未知」。</UiDescription>
          </div>
        </div>
        <div class="model-capability-grid">
          <SettingRow
            v-for="[field, label] in [
              ['tool_calling', '工具调用'],
              ['image_inputs', '图片输入'],
              ['audio_inputs', '语音输入'],
              ['video_inputs', '视频输入'],
              ['pdf_inputs', 'PDF 输入'],
            ]"
            :key="field"
            :title="label"
            ><SelectControl
              v-model="draft.capabilities[field]"
              :options="[
                { value: null, label: '未知' },
                { value: true, label: '支持' },
                { value: false, label: '不支持' },
              ]"
          /></SettingRow>
        </div>
      </Disclosure>
      <div class="section-divider" />
      <JsonValues
        v-if="openContainer(modelParametersSchema) && !modelParametersSchema.required?.length"
        v-model="draft.parameters"
        title="额外推理参数"
        description="随请求传给模型提供商，支持嵌套对象和列表。"
        :labels="draft.category === 'llm' ? modelParametersSchema.properties : undefined"
      />
      <StructuredSettings
        v-else
        v-model="draft.parameters"
        title="额外推理参数"
        description="留空时使用模型适配器的默认参数。"
        :schema="modelParametersSchema"
      />
      <div v-if="!creating" class="action-strip">
        <UiButton variant="secondary" :busy="busy === 'test'" @click="testCurrent()"
          >测试模型</UiButton
        ><span>{{
          {
            embedding: "发送样例文本，验证返回的向量。",
            rerank: "对样例文档排序，验证返回的评分。",
          }[draft.category] || "发送最小文本请求验证协议、参数和凭据。"
        }}</span>
      </div>
    </section>

    <section v-else-if="type === 'databases'" class="editor-panel">
      <ConfigurationModes v-model="configurationMode" advanced-label="连接选项">
        <template #basic>
          <div class="settings-group">
            <SettingRow title="数据库类型"
              ><SelectControl
                v-model="draft.engine"
                :options="
                  state.features.database_engines.map((value) => ({
                    value,
                    label: value.toUpperCase(),
                  }))
                " /></SettingRow
            ><SettingRow
              title="连接 URL"
              description="SQLite 可使用相对于 state_dir 的路径。"
              :required="draft.engine !== 'sqlite'"
              ><input v-model="draft.url" class="field control-wide" required
            /></SettingRow>
          </div>
        </template>
        <template #advanced>
          <StructuredSettings v-model="draft.options" :schema="databaseOptionSchema" headerless />
        </template>
      </ConfigurationModes>
      <div v-if="!creating" class="action-strip">
        <UiButton variant="secondary" :busy="busy === 'test'" @click="testCurrent()"
          >测试连接</UiButton
        ><span v-if="result?.capabilities">能力：{{ result.capabilities.join("、") }}</span>
      </div>
    </section>

    <section v-else-if="type === 'tools'" class="editor-panel">
      <div class="settings-group">
        <SettingRow title="Python 位置"
          ><code>{{ draft.python_path }}</code></SettingRow
        >
      </div>
      <ToolDescriptionEditor v-model:draft="draft" />
    </section>

    <section v-else-if="type === 'mcp_servers'" class="editor-panel">
      <ConfigurationModes v-model="configurationMode" advanced-label="自定义 Header">
        <template #basic>
          <div class="settings-group">
            <SettingRow title="Streamable HTTP URL" required
              ><input
                v-model="draft.url"
                class="field control-wide"
                type="url"
                required /></SettingRow
            ><SettingRow
              title="认证凭据"
              :description="draft.credential_secret_ref ? '留空沿用已保存的凭据。' : undefined"
              ><input
                :value="secret"
                class="field control-wide"
                type="password"
                @input="emit('update:secret', $event.target.value)" /></SettingRow
            ><SettingRow title="请求超时（秒）" description="同时用于连接和工具调用。"
              ><input
                v-model.number="draft.timeout_seconds"
                class="field compact-control"
                type="number"
                required
                min="1"
            /></SettingRow>
          </div>
        </template>
        <template #advanced>
          <StructuredSettings v-model="draft.headers" :schema="stringMapSchema" headerless />
        </template>
      </ConfigurationModes>
      <div v-if="!creating" class="action-strip">
        <UiButton variant="secondary" :busy="busy === 'test'" @click="testCurrent()"
          >测试连接</UiButton
        >
      </div>
    </section>

    <section v-else-if="type === 'remote_agents'" class="editor-panel">
      <div class="settings-group">
        <SettingRow title="A2A 地址" description="填写服务根地址或完整的 Agent Card URL。" required
          ><input
            v-model="draft.base_url"
            class="field control-wide"
            type="url"
            required /></SettingRow
        ><SettingRow title="鉴权方式" description="按对方 Agent Card 声明选择。"
          ><SelectControl
            :model-value="draft.auth.kind"
            :options="remoteAuthOptions"
            @update:model-value="setRemoteAuth"
        /></SettingRow>
        <SettingRow v-if="draft.auth.kind === 'api_key'" title="鉴权 Header" required
          ><input v-model="draft.auth.header_name" class="field control-wide" required
        /></SettingRow>
        <template v-if="draft.auth.kind === 'oauth2'">
          <SettingRow title="Client ID" required
            ><input v-model="draft.auth.client_id" class="field control-wide" required
          /></SettingRow>
          <SettingRow title="Token URL" required
            ><input v-model="draft.auth.token_url" class="field control-wide" type="url" required
          /></SettingRow>
          <SettingRow title="Scopes" description="多个 scope 用空格分隔。"
            ><input
              :value="draft.auth.scopes.join(' ')"
              class="field control-wide"
              @change="draft.auth.scopes = $event.target.value.trim().split(/\s+/).filter(Boolean)"
          /></SettingRow>
        </template>
        <SettingRow
          v-if="draft.auth.kind !== 'none'"
          :title="draft.auth.kind === 'oauth2' ? 'Client Secret' : '访问凭证'"
          :required="remoteCredentialRequired"
          :description="
            draft.credential_secret_ref
              ? '已配置凭证，留空沿用。'
              : remoteCredentialRequired
                ? undefined
                : '公开 Agent Card 可直接发现。'
          "
          ><input
            :value="secret"
            class="field control-wide"
            type="password"
            :required="remoteCredentialRequired"
            @input="emit('update:secret', $event.target.value)" /></SettingRow
        ><SettingRow title="调用超时（秒）"
          ><input
            v-model.number="draft.timeout_seconds"
            class="field compact-control"
            type="number"
            required
            min="1"
        /></SettingRow>
      </div>
      <div class="action-strip">
        <UiButton
          variant="secondary"
          :busy="busy === 'discover'"
          :disabled="!draft.base_url"
          @click="discoverRemote"
          >发现远程 Agent</UiButton
        ><span v-if="result?.protocol_version"
          >{{ result.name }} · A2A {{ result.protocol_version }}</span
        >
      </div>
      <UiDescription v-if="result?.auth_options?.length > 1">
        Agent Card 支持
        {{
          result.auth_options
            .map((option) => remoteAuthOptions.find((item) => item.value === option.kind)?.label)
            .join("、")
        }}。
      </UiDescription>
      <UiDescription v-else-if="result?.auth_options?.length === 0">
        Agent Card 要求的鉴权方式目前无法使用。
      </UiDescription>
    </section>

    <section v-else-if="type === 'skill_sources'" class="editor-panel">
      <div class="settings-group">
        <SettingRow
          v-if="!draft.package_digest"
          title="Skill 目录"
          description="相对路径基于 state_dir。支持带 Skill 元数据的 .md 和含 SKILL.md 的子目录。"
          required
          ><input v-model="draft.path" class="field control-wide" required
        /></SettingRow>
        <SettingRow v-else title="来源">
          <span>已导入 · {{ draft.metadata?.skill_name || draft.name }}</span>
        </SettingRow>
        <SettingRow title="加载顺序" description="数字较大的来源后加载。"
          ><input v-model.number="draft.order" class="field compact-control" type="number" required
        /></SettingRow>
      </div>
      <template v-if="!draft.package_digest">
        <div v-if="!creating" class="action-strip">
          <UiButton variant="secondary" :busy="busy === 'test'" @click="testCurrent()"
            >扫描 Skill</UiButton
          ><span v-if="result" role="status">发现 {{ result.skills?.length || 0 }} 个 Skill</span>
        </div>
        <div v-if="result?.skills?.length" class="skill-catalog">
          <article v-for="skill in result.skills" :key="skill.path">
            <span class="skill-mark">S</span>
            <div>
              <strong>{{ skill.name }}</strong
              ><small>{{ skill.description || skill.path }}</small>
            </div>
            <code v-if="skill.allowed_tools?.length">{{ skill.allowed_tools.join(", ") }}</code>
          </article>
        </div>
        <div v-else-if="result?.status === 'ok'" class="empty-state compact">
          该目录中没有发现有效的 Skill。
        </div>
        <div v-if="result?.errors?.length" class="inline-errors" role="alert">
          <p v-for="error in result.errors" :key="error">{{ error }}</p>
        </div>
      </template>
      <SettingRow v-else-if="draft.metadata?.description" title="描述">
        <UiDescription>{{ draft.metadata.description }}</UiDescription>
      </SettingRow>
    </section>

    <section v-else-if="type === 'plugins'" class="editor-panel">
      <div class="settings-group">
        <SettingRow title="插件类型" :description="creating ? '保存后插件类型固定。' : undefined"
          ><SelectControl
            v-model="draft.kind"
            :disabled="!creating"
            :options="[
              { value: 'context_offloader', label: 'ContextOffloader' },
              { value: 'goal_loop', label: 'GoalLoop' },
              { value: 'registered', label: '代码注册插件' },
            ]"
            @change="resetVariant"
        /></SettingRow>
      </div>
      <template v-if="draft.kind === 'context_offloader'"
        ><div class="settings-group">
          <SettingRow title="存储数据库"
            ><SelectControl
              v-model="draft.database_ref"
              :options="databaseOptions"
              required /></SettingRow
          ><SettingRow title="最大结果 Token" description="超过阈值的工具结果会被卸载。"
            ><input
              v-model.number="draft.max_result_tokens"
              class="field compact-control"
              type="number"
              required
              min="100" /></SettingRow
          ><SettingRow title="预览 Token" description="卸载后留在上下文中的结果预览长度。"
            ><input
              v-model.number="draft.preview_tokens"
              class="field compact-control"
              type="number"
              required
              min="50" /></SettingRow
          ><SettingRow title="提供检索工具" description="让模型取回移出上下文的工具结果。"
            ><ToggleSwitch v-model="draft.include_retrieval_tool"
          /></SettingRow></div
      ></template>
      <template v-else-if="draft.kind === 'goal_loop'"
        ><div class="stacked-fields">
          <label
            ><span>固定目标<RequiredMark /></span
            ><textarea v-model="draft.goal" class="field" required />
          </label>
        </div>
        <div class="settings-group">
          <SettingRow title="最大尝试次数"
            ><input
              v-model.number="draft.max_attempts"
              class="field compact-control"
              type="number"
              required
              min="1"
              max="20"
          /></SettingRow>
          <SettingRow title="运行超时（秒）"
            ><input
              v-model.number="draft.timeout_seconds"
              class="field compact-control"
              type="number"
              required
              min="0.1"
              step="0.1"
          /></SettingRow>
          <SettingRow title="保留上下文" description="在改进轮次之间继续使用已有会话上下文。"
            ><ToggleSwitch v-model="draft.preserve_context"
          /></SettingRow></div
      ></template>
      <template v-else>
        <ConfigurationModes v-model="configurationMode" advanced-label="参数配置">
          <template #basic>
            <div class="settings-group">
              <SettingRow title="代码注册项" :required="registrationNeedsSelection"
                ><SelectControl
                  v-model="draft.registration_id"
                  :disabled="!creating"
                  :options="registrationOptions('plugin')"
                  required
              /></SettingRow>
            </div>
          </template>
          <template #advanced>
            <ConfigSchemaForm
              v-model="draft.config"
              :schema="selectedRegistration?.config_schema || {}"
              :option-sources="configOptionSources"
              headerless
            />
          </template>
        </ConfigurationModes>
      </template>
    </section>

    <section v-else-if="type === 'hooks'" class="editor-panel">
      <ConfigurationModes v-model="configurationMode" advanced-label="参数配置">
        <template #basic>
          <div class="settings-group">
            <SettingRow title="代码注册项" :required="registrationNeedsSelection"
              ><SelectControl
                v-model="draft.registration_id"
                :disabled="!creating"
                :options="registrationOptions('hook')"
                required
            /></SettingRow>
          </div>
        </template>
        <template #advanced>
          <ConfigSchemaForm
            v-model="draft.config"
            :schema="selectedRegistration?.config_schema || {}"
            :option-sources="configOptionSources"
            headerless
          />
        </template>
      </ConfigurationModes>
    </section>

    <section v-else-if="type === 'interventions'" class="editor-panel">
      <div class="settings-group">
        <SettingRow title="Intervention 类型"
          ><SelectControl
            v-model="draft.kind"
            :disabled="!creating"
            :options="[
              { value: 'human_in_the_loop', label: 'Human in the Loop' },
              { value: 'registered', label: '代码注册 Intervention' },
            ]"
            @change="resetVariant"
        /></SettingRow>
      </div>
      <template v-if="draft.kind === 'human_in_the_loop'"
        ><div class="choice-grid">
          <label
            v-for="tool in collection('tools')"
            :key="tool.id"
            :class="{ selected: draft.tool_refs.includes(tool.id) }"
            ><input v-model="draft.tool_refs" type="checkbox" :value="tool.id" /><span
              ><strong>{{ tool.name }}</strong
              ><small>{{ tool.description || "代码工具" }}</small></span
            ></label
          >
        </div>
        <SettingRow
          title="MCP 免审批工具"
          description="填写 MCP 服务返回的原名，多个工具名用英文逗号分隔。"
          ><input
            v-model="mcpToolNamesText"
            class="field control-wide"
            :pattern="`${toolNamePattern}(,${toolNamePattern})*`"
            title="每个工具名限 1–64 个英文字母、数字、下划线或连字符。请用英文逗号分隔，不加空格。"
            placeholder="search_orders,read_order"
        /></SettingRow>
        <SettingRow title="允许信任选择" description="用户可以在后续调用中信任同类操作。"
          ><ToggleSwitch v-model="draft.enable_trust" /></SettingRow></template
      ><template v-else>
        <ConfigurationModes v-model="configurationMode" advanced-label="参数配置">
          <template #basic>
            <div class="settings-group">
              <SettingRow title="代码注册项" :required="registrationNeedsSelection"
                ><SelectControl
                  v-model="draft.registration_id"
                  :disabled="!creating"
                  :options="registrationOptions('intervention')"
                  required
              /></SettingRow>
              <SettingRow title="异常策略" description="Intervention 自身报错时采用此策略。">
                <SelectControl
                  v-model="draft.on_error"
                  :options="[
                    { value: 'throw', label: '抛出异常' },
                    { value: 'proceed', label: '继续执行' },
                    { value: 'deny', label: '拒绝执行' },
                  ]"
                />
              </SettingRow>
            </div>
          </template>
          <template #advanced>
            <ConfigSchemaForm
              v-model="draft.config"
              :schema="selectedRegistration?.config_schema || {}"
              :option-sources="configOptionSources"
              headerless
            />
          </template>
        </ConfigurationModes>
      </template>
    </section>

    <section
      v-if="resultFacts.length && !result?.items && type !== 'skill_sources'"
      class="operation-result"
    >
      <strong>操作结果</strong>
      <dl>
        <template v-for="[key, value] in resultFacts" :key="key"
          ><dt>{{ key }}</dt>
          <dd>{{ value }}</dd></template
        >
      </dl>
    </section>
  </div>
</template>
