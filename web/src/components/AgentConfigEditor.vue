<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from "vue";
import { post } from "../api.js";
import { collection, notify, state } from "../store.js";
import SettingRow from "./SettingRow.vue";
import ToggleSwitch from "./ToggleSwitch.vue";
import SelectControl from "./SelectControl.vue";
import BindingPicker from "./BindingPicker.vue";
import { initialToolName } from "../formValidation.js";
import AgentToolName from "./AgentToolName.vue";
import PromptEditor from "./PromptEditor.vue";
import StructuredSettings from "./StructuredSettings.vue";

const draft = defineModel("draft", { type: Object, required: true });
const tabs = [
  ["basic", "基本设置"],
  ["prompt", "Prompt"],
  ["capabilities", "能力挂载"],
  ["context", "上下文"],
  ["persistence", "会话与记忆"],
  ["extensions", "扩展"],
  ["runtime", "输出与运行"],
];
const tab = ref("basic");
const capabilityTab = ref("tools");
const skillScans = ref(null);
const skillSources = computed(() =>
  collection("skill_sources")
    .slice()
    .sort((a, b) => a.order - b.order),
);
const skillItemId = (binding) => `${binding.skill_source_ref}/${binding.skill_name}`;
const skillItems = computed(() => {
  const items = new Map();
  const scanned = new Map(skillScans.value?.map((scan) => [scan.source_id, scan.skills]));
  for (const source of skillSources.value) {
    const sourceName = source.display_name || source.name;
    const skills =
      source.package_digest && source.metadata?.skill_name
        ? [{ name: source.metadata.skill_name, description: source.metadata.description }]
        : scanned.get(source.id) || [];
    for (const skill of skills) {
      const binding = { skill_source_ref: source.id, skill_name: skill.name };
      const id = skillItemId(binding);
      items.set(id, {
        id,
        display_name: skill.name === sourceName ? skill.name : `${skill.name} · ${sourceName}`,
        description: skill.description,
        binding,
      });
    }
  }
  for (const binding of draft.value.skill_source_refs) {
    const id = skillItemId(binding);
    if (!items.has(id)) {
      items.set(id, {
        id,
        display_name: `${binding.skill_name} · ${skillScans.value ? "不可用" : "扫描中"}`,
        enabled: false,
        binding,
      });
    }
  }
  return items;
});
const skillScanErrors = computed(() => skillScans.value?.flatMap((scan) => scan.errors) || []);
const skillBindings = computed({
  get: () => draft.value.skill_source_refs.map((binding) => ({ id: skillItemId(binding) })),
  set: (items) => {
    const bindings = items.map(({ id }) => skillItems.value.get(id).binding);
    if (new Set(bindings.map((binding) => binding.skill_name)).size !== bindings.length) {
      notify("已挂载同名 Skill，请先移除再添加。", true);
      return;
    }
    draft.value.skill_source_refs = bindings;
  },
});

watch(
  [
    () => tab.value === "capabilities" && capabilityTab.value === "skills",
    () => state.config?.config_generation,
  ],
  async ([visible], _, onCleanup) => {
    if (!visible) return;
    const controller = new AbortController();
    onCleanup(() => controller.abort());
    skillScans.value = null;
    const scans = await Promise.all(
      skillSources.value
        .filter((source) => !source.package_digest || !source.metadata?.skill_name)
        .map(async (source) => {
          try {
            return await post(
              `/admin/resources/skill-sources/${source.id}/scan`,
              {},
              {
                signal: controller.signal,
              },
            );
          } catch (error) {
            return {
              source_id: source.id,
              skills: [],
              errors: [`${source.display_name || source.name} · ${error.message}`],
            };
          }
        }),
    );
    if (!controller.signal.aborted) skillScans.value = scans;
  },
);

const options = (items, empty = "不使用") => [
  { value: null, label: empty },
  ...items
    .filter((item) => item.enabled !== false)
    .map((item) => ({
      value: item.id,
      label: item.display_name || item.name,
    })),
];
const modelOptions = computed(() => {
  const providers = new Set(
    collection("model_providers")
      .filter((item) => item.enabled !== false)
      .map((item) => item.id),
  );
  const models = collection("models").filter((item) => item.category === "llm");
  const available = models.filter(
    (item) => item.enabled !== false && providers.has(item.provider_ref),
  );
  const choices = options(available, "尚未选择");
  const stopped = models.find(
    (item) => item.id === draft.value.model_ref && !available.includes(item),
  );
  if (stopped) {
    choices.push({
      value: stopped.id,
      label: `${stopped.display_name || stopped.name}（已停用）`,
      disabled: true,
    });
  }
  return choices;
});
const defaultDatabaseRef = computed(() => state.config.default_database_ref);
const jsonObjectSchema = computed(
  () =>
    state.features?.structured_schemas?.json_object || {
      type: "object",
      additionalProperties: {},
    },
);
const remoteNames = computed(
  () => new Map(collection("remote_agents").map((item) => [item.id, item.name])),
);
const sessionPolicyOptions = [
  { value: "per_call", label: "每次调用新会话" },
  { value: "parent_thread", label: "父会话复用" },
  { value: "per_user", label: "用户复用" },
];
const interactionPolicyOptions = [
  { value: "fail", label: "需要交互时失败" },
  { value: "bubble_to_parent", label: "交给父调用方处理" },
  { value: "parent_auto_answer", label: "父 Agent 自动回答" },
];

function setRemoteSession(binding, value) {
  binding.session_policy = value;
  if (value === "per_call") binding.interaction_policy = "fail";
}

const persistenceFields = [
  {
    field: "session_manager",
    title: "会话快照",
    description: "保存会话消息和 Agent 状态，支持恢复中断。",
    defaults: { save_latest_on: "invocation", checkpointing: false },
  },
  {
    field: "memory_manager",
    title: "长期记忆",
    description: "每个 Agent 按用户分别保存记忆。",
    defaults: { namespace: null, search_tool: true, add_tool: false, injection: true },
  },
];
const databaseModes = [
  { value: "default", label: "使用系统默认" },
  { value: "custom", label: "自定义连接" },
];
const connectionStates = reactive({});
for (const { field } of persistenceFields) {
  connectionStates[field] = { custom: false, probe: null, message: "" };
  watch(
    [() => draft.value[field], () => draft.value[field]?.database_url],
    ([binding], [previous]) => {
      if (binding !== previous) connectionStates[field].custom = false;
      clearProbe(field);
    },
    { flush: "sync" },
  );
}
onBeforeUnmount(() => persistenceFields.forEach(({ field }) => clearProbe(field)));

function hasOverride(field) {
  const reference = draft.value[field].database_ref;
  return Boolean(reference && reference !== defaultDatabaseRef.value);
}

function selectDatabase(field, mode) {
  connectionStates[field].custom = mode === "custom";
  if (mode === "default") {
    draft.value[field].database_ref = defaultDatabaseRef.value;
    draft.value[field].database_url = "";
  }
  clearProbe(field);
}

function clearProbe(field) {
  const connection = connectionStates[field];
  connection.probe?.abort();
  connection.probe = null;
  connection.message = "";
}

async function probeDatabase(field) {
  clearProbe(field);
  const connection = connectionStates[field];
  const probe = new AbortController();
  connection.probe = probe;
  try {
    const result = await post(
      "/admin/agents/database/test",
      {
        field,
        database_url: draft.value[field].database_url?.trim() || null,
        agent_id: draft.value.id || null,
      },
      { signal: probe.signal },
    );
    if (connection.probe === probe) {
      connection.message = result.reachable ? "数据库连接正常" : result.error || "数据库连接失败";
    }
  } catch (error) {
    if (connection.probe === probe) connection.message = error.message;
  } finally {
    if (connection.probe === probe) connection.probe = null;
  }
}
</script>

<template>
  <div
    class="entity-workspace"
    @reveal-invalid-field="tab = $event.target.closest('[data-agent-tab]')?.dataset.agentTab || tab"
  >
    <nav class="editor-tabs" aria-label="Agent 配置区域">
      <button
        v-for="[id, label] in tabs"
        :key="id"
        type="button"
        :class="{ active: tab === id }"
        @click="tab = id"
      >
        {{ label }}
      </button>
    </nav>

    <section v-show="tab === 'basic'" data-agent-tab="basic" class="editor-panel">
      <div class="stacked-fields">
        <label
          ><span>名称<RequiredMark /></span
          ><input v-model="draft.name" class="field" required placeholder="research_agent"
        /></label>
        <label
          ><span>用途描述<RequiredMark /></span
          ><textarea
            v-model="draft.description"
            class="field"
            required
            placeholder="描述职责和适用场景，编排和模型会使用这段说明。"
          />
        </label>
      </div>
      <div class="settings-group">
        <SettingRow title="推理模型"
          ><SelectControl v-model="draft.model_ref" :options="modelOptions" required
        /></SettingRow>
      </div>
    </section>

    <section v-show="tab === 'prompt'" data-agent-tab="prompt" class="editor-panel flush">
      <PromptEditor v-model="draft.prompt" />
    </section>

    <section
      v-show="tab === 'capabilities'"
      data-agent-tab="capabilities"
      class="editor-panel flush"
    >
      <div class="split-editor capability-editor">
        <aside class="split-index">
          <button
            v-for="[id, label] in [
              ['tools', '工具'],
              ['mcp', 'MCP'],
              ['remote', '远程 Agent'],
              ['skills', 'Skill'],
            ]"
            :key="id"
            type="button"
            :class="{ active: capabilityTab === id }"
            @click="capabilityTab = id"
          >
            {{ label }}
          </button>
        </aside>
        <div class="split-editor-body">
          <BindingPicker
            v-if="capabilityTab === 'tools'"
            v-model="draft.tool_bindings"
            :items="collection('tools')"
            ref-field="tool_ref"
            empty-available="暂无可用工具。请在启动时导入使用 @register.tool 的模块。"
          />
          <BindingPicker
            v-else-if="capabilityTab === 'mcp'"
            v-model="draft.mcp_bindings"
            :items="collection('mcp_servers')"
            ref-field="mcp_ref"
          />
          <template v-else-if="capabilityTab === 'remote'">
            <BindingPicker
              v-model="draft.remote_tool_bindings"
              :items="collection('remote_agents')"
              ref-field="remote_agent_ref"
              :defaults="
                (agent) => ({
                  name: initialToolName(agent),
                  session_policy: 'parent_thread',
                  interaction_policy: 'bubble_to_parent',
                })
              "
            />
            <div v-if="draft.remote_tool_bindings.length" class="remote-binding-settings">
              <header>
                <h3>调用策略</h3>
              </header>
              <article
                v-for="binding in draft.remote_tool_bindings"
                :key="binding.id || binding.remote_agent_ref"
              >
                <div class="remote-tool">
                  <strong>{{ remoteNames.get(binding.remote_agent_ref) || "资源不可用" }}</strong>
                  <AgentToolName v-model="binding.name" />
                </div>
                <SelectControl
                  :model-value="binding.session_policy"
                  :options="sessionPolicyOptions"
                  aria-label="远程会话策略"
                  @update:model-value="setRemoteSession(binding, $event)"
                />
                <SelectControl
                  v-model="binding.interaction_policy"
                  :options="
                    binding.session_policy === 'per_call'
                      ? interactionPolicyOptions.filter((item) => item.value === 'fail')
                      : interactionPolicyOptions
                  "
                  aria-label="远程交互策略"
                />
              </article>
            </div>
          </template>
          <template v-else>
            <BindingPicker
              v-model="skillBindings"
              :items="[...skillItems.values()]"
              ref-field="id"
              skill
              :empty-available="skillScans ? '没有可挂载的 Skill' : '正在扫描 Skill…'"
            />
            <div v-if="skillScanErrors.length" class="inline-errors">
              <p v-for="error in skillScanErrors" :key="error">{{ error }}</p>
            </div>
          </template>
        </div>
      </div>
    </section>

    <section v-show="tab === 'context'" data-agent-tab="context" class="editor-panel">
      <div class="settings-group">
        <SettingRow
          title="上下文管理"
          description="选择「使用会话裁剪」后，可配置滑动窗口或摘要压缩。"
          ><SelectControl
            v-model="draft.context_manager.strategy"
            :options="
              [
                ['auto', '自动管理'],
                ['agentic', 'Agent 主动管理'],
                ['disabled', '使用会话裁剪'],
              ].map(([value, label]) => ({ value, label }))
            "
        /></SettingRow>
      </div>
      <template v-if="draft.context_manager.strategy === 'disabled'">
        <div class="section-divider" />
        <div class="settings-group">
          <SettingRow title="会话裁剪策略"
            ><SelectControl
              v-model="draft.conversation_manager.strategy"
              :options="
                [
                  ['sliding_window', '滑动窗口'],
                  ['summarizing', '摘要压缩'],
                  ['none', '不裁剪'],
                ].map(([value, label]) => ({ value, label }))
              "
          /></SettingRow>
          <SettingRow
            v-if="draft.conversation_manager.strategy === 'sliding_window'"
            title="窗口大小"
            description="滑动窗口内保留的消息条数。"
            ><input
              v-model.number="draft.conversation_manager.window_size"
              class="field compact-control"
              type="number"
              required
              min="2"
          /></SettingRow>
          <SettingRow
            title="固定首部消息"
            description="在裁剪时保留开头的 N 条消息。留空使用 Strands 默认值。"
            ><input
              v-model.number="draft.conversation_manager.pin_first"
              class="field compact-control"
              type="number"
              min="0"
          /></SettingRow>
          <SettingRow title="主动压缩" description="接近模型上下文限制前主动整理内容。"
            ><ToggleSwitch v-model="draft.conversation_manager.proactive_compression"
          /></SettingRow>
        </div>
      </template>
    </section>

    <section v-show="tab === 'persistence'" data-agent-tab="persistence" class="editor-panel">
      <template
        v-for="({ field, title, description, defaults }, index) in persistenceFields"
        :key="field"
      >
        <div v-if="index" class="section-divider" />
        <div class="subsection-heading">
          <div>
            <h3>{{ title }}</h3>
            <UiDescription>{{ description }}</UiDescription>
          </div>
          <ToggleSwitch
            :model-value="!!draft[field]"
            :aria-label="`启用${title}`"
            @update:model-value="
              (enabled) =>
                (draft[field] = enabled ? { ...defaults, database_ref: defaultDatabaseRef } : null)
            "
          />
        </div>
        <div v-if="draft[field]" class="settings-group persistence-settings">
          <SettingRow :title="`${title}数据库`">
            <SelectControl
              :model-value="
                connectionStates[field].custom || hasOverride(field) ? 'custom' : 'default'
              "
              :options="databaseModes"
              @update:model-value="selectDatabase(field, $event)"
            />
          </SettingRow>
          <SettingRow v-if="field === 'session_manager'" title="保存时机">
            <SelectControl
              v-model="draft[field].save_latest_on"
              :options="[
                { value: 'invocation', label: '调用结束' },
                { value: 'message', label: '每条消息' },
              ]"
            />
          </SettingRow>
          <SettingRow v-else title="命名空间" description="为同一 Agent 和用户划分独立的记忆空间。">
            <input v-model="draft[field].namespace" class="field" placeholder="default" />
          </SettingRow>
          <SettingRow
            v-if="connectionStates[field].custom || hasOverride(field)"
            class="database-binding-credentials"
            :title="`${title}数据库连接 URL`"
            :description="hasOverride(field) ? '连接已保存。留空保留当前连接。' : undefined"
            :required="!hasOverride(field)"
          >
            <div class="database-binding-control">
              <div class="database-binding-input">
                <input
                  v-model="draft[field].database_url"
                  type="text"
                  autocomplete="off"
                  autocapitalize="none"
                  spellcheck="false"
                  class="field control-wide"
                  :required="!hasOverride(field)"
                />
                <UiButton
                  type="button"
                  variant="secondary"
                  :aria-label="`测试${title}数据库连接`"
                  :busy="!!connectionStates[field].probe"
                  :disabled="
                    !!connectionStates[field].probe ||
                    !(hasOverride(field) || draft[field].database_url?.trim())
                  "
                  @click="probeDatabase(field)"
                  >测试连接</UiButton
                >
              </div>
              <UiDescription v-if="connectionStates[field].message" role="status">
                {{ connectionStates[field].message }}
              </UiDescription>
            </div>
          </SettingRow>
          <SettingRow
            v-if="field === 'session_manager'"
            title="启用 Checkpoint"
            description="为原生干预和恢复记录中间检查点。"
            ><ToggleSwitch v-model="draft[field].checkpointing"
          /></SettingRow>
          <template v-else>
            <SettingRow title="记忆搜索工具"
              ><ToggleSwitch v-model="draft[field].search_tool"
            /></SettingRow>
            <SettingRow title="记忆写入工具"
              ><ToggleSwitch v-model="draft[field].add_tool"
            /></SettingRow>
            <SettingRow title="自动注入" description="运行时自动把相关记忆注入上下文。"
              ><ToggleSwitch v-model="draft[field].injection"
            /></SettingRow>
          </template>
        </div>
      </template>
    </section>

    <section v-show="tab === 'extensions'" data-agent-tab="extensions" class="editor-panel">
      <div class="extension-stack">
        <div>
          <h3>插件</h3>
          <BindingPicker
            v-model="draft.plugin_bindings"
            :items="collection('plugins')"
            ref-field="plugin_ref"
            :defaults="{ order: 0 }"
            adaptive-height
          />
        </div>
        <div>
          <h3>Hooks</h3>
          <BindingPicker
            v-model="draft.hook_bindings"
            :items="collection('hooks')"
            ref-field="hook_ref"
            :defaults="{ order: 0 }"
            adaptive-height
          />
        </div>
        <div>
          <h3>Interventions</h3>
          <UiDescription>人工确认需要启用会话快照。</UiDescription>
          <BindingPicker
            v-model="draft.intervention_bindings"
            :items="collection('interventions')"
            ref-field="intervention_ref"
            :defaults="{ order: 0 }"
            adaptive-height
          />
        </div>
      </div>
    </section>

    <section v-show="tab === 'runtime'" data-agent-tab="runtime" class="editor-panel">
      <div class="settings-group">
        <SettingRow title="失败重试" description="模型请求遇到可重试的错误时自动重试。"
          ><ToggleSwitch v-model="draft.retry_strategy.enabled"
        /></SettingRow>
        <SettingRow
          v-if="draft.retry_strategy.enabled"
          title="最大尝试次数"
          description="包括首次请求。"
          ><input
            v-model.number="draft.retry_strategy.max_attempts"
            class="field compact-control"
            type="number"
            required
            min="1"
            max="20"
        /></SettingRow>
        <SettingRow title="后台任务" description="允许工具在当前调用结束前并行执行长耗时工作。"
          ><ToggleSwitch v-model="draft.background_tasks.enabled"
        /></SettingRow>
      </div>
      <div class="section-divider" />
      <div class="subsection-heading">
        <div>
          <h3>结构化输出</h3>
          <UiDescription>让 Agent 结果按 JSON Schema 解析为结构化对象。</UiDescription>
        </div>
        <ToggleSwitch v-model="draft.structured_output.enabled" />
      </div>
      <div v-if="draft.structured_output.enabled" class="stacked-fields">
        <label
          ><span>输出类型名称</span
          ><input v-model="draft.structured_output.name" class="field" required
        /></label>
        <StructuredSettings
          v-model="draft.structured_output.json_schema"
          title="JSON Schema"
          :schema="jsonObjectSchema"
        />
      </div>
      <div class="section-divider" />
      <StructuredSettings
        v-model="draft.initial_state"
        title="初始状态"
        description="创建 Agent 实例时载入的 JSON 状态。"
        :schema="jsonObjectSchema"
        collapsible
      />
    </section>
  </div>
</template>
