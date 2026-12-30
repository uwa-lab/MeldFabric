<script setup>
import { computed, ref, watch } from "vue";
import { RouterLink, useRouter } from "vue-router";
import { collection, load, setEntityEnabled, state } from "../store.js";
import { editorPath } from "../router.js";
import {
  labels,
  orchestrationKinds,
  resourceSections,
  extensionSections,
  directoryDescriptions,
  valueLabel,
} from "../domain/metadata.js";
import SearchField from "../components/SearchField.vue";
import ToggleSwitch from "../components/ToggleSwitch.vue";
import CodeRegistrationCatalog from "../components/CodeRegistrationCatalog.vue";
import PageHeadingCopy from "../components/PageHeadingCopy.vue";
import ChoiceControl from "../components/ChoiceControl.vue";
import Icon from "../components/Icon.vue";

const props = defineProps({ type: String });
const router = useRouter();
const search = ref("");
const status = ref("all");
const toggling = ref("");
const skillLibrary = computed(() => props.type === "skill_sources");
const hasStatusFilter = computed(() => !skillLibrary.value && status.value !== "all");
const skillView = ref(localStorage.getItem("meldfabric.skills.view") === "list" ? "list" : "card");
const skillCards = computed(() => skillLibrary.value && skillView.value === "card");
watch(skillView, (view) => localStorage.setItem("meldfabric.skills.view", view));

const isGraphConditions = computed(() => props.type === "graph_conditions");
const registrationKind = computed(
  () =>
    ({
      plugins: "plugin",
      hooks: "hook",
      interventions: "intervention",
      graph_conditions: "graph_condition",
    })[props.type],
);
const registeredDefinitions = computed(
  () => state.features?.code_registrations?.[registrationKind.value] || [],
);
const title = computed(
  () =>
    labels[props.type] ||
    resourceSections[props.type]?.label ||
    extensionSections[props.type]?.label,
);
const description = computed(() => directoryDescriptions[props.type]);
const items = computed(() =>
  collection(props.type).filter((item) => {
    if (skillLibrary.value && !item.package_digest) return false;
    const matches = (item.display_name || item.name || "")
      .toLowerCase()
      .includes(search.value.toLowerCase());
    return (
      matches &&
      (!hasStatusFilter.value || (item.enabled !== false) === (status.value === "enabled"))
    );
  }),
);
const pluginTemplates = [
  {
    key: "context_offloader",
    kind: "context_offloader",
    name: "ContextOffloader",
    description: "移出较长的工具结果，供 Agent 按需取回。",
  },
  {
    key: "goal_loop",
    kind: "goal_loop",
    name: "GoalLoop",
    description: "围绕固定目标多轮检查和改进结果。",
  },
];

function open(type, id) {
  router.push(editorPath(type, id));
}

function create(type = props.type, query = {}) {
  router.push({ path: editorPath(type, "new"), query });
}

function createFromRegistration(item) {
  if (props.type === "graph_conditions") return;
  const query =
    props.type === "plugins"
      ? {
          kind: "registered",
          registration_id: item.id,
          registration_name: item.name,
        }
      : props.type === "interventions"
        ? {
            kind: "registered",
            registration_id: item.id,
            registration_name: item.name,
          }
        : { registration_id: item.id, registration_name: item.name };
  create(props.type, query);
}

async function toggle(type, item, enabled) {
  if (toggling.value) return;
  toggling.value = item.id;
  try {
    await setEntityEnabled(type, item, enabled);
  } catch {
    await load().catch(() => {});
  } finally {
    toggling.value = "";
  }
}

function summary(item, type = props.type) {
  if (type === "agents")
    return (
      state.config.resources.models.find((model) => model.id === item.model_ref)?.name ||
      "尚未选择模型"
    );
  if (type === "orchestrations") return orchestrationKinds[item.kind];
  if (type === "endpoints") {
    const pool = item.target_type === "agent" ? state.config.agents : state.config.orchestrations;
    const target = pool.find((entry) => entry.id === item.target_ref);
    return `${item.target_type === "agent" ? "Agent" : "编排"} · ${target?.name || "目标不可用"}`;
  }
  if (type === "databases") return valueLabel(item.engine);
  if (type === "tools") return item.description || item.python_path || "未填写模型可见描述";
  if (type === "skill_sources") return item.metadata?.description || "";
  if (
    type === "hooks" ||
    ((type === "plugins" || type === "interventions") && item.kind === "registered")
  ) {
    const kind = type === "plugins" ? "plugin" : type === "hooks" ? "hook" : "intervention";
    return (
      (state.features?.code_registrations?.[kind] || []).find(
        (definition) => definition.id === item.registration_id,
      )?.name || item.registration_id
    );
  }
  if (type === "plugins" || type === "interventions") return valueLabel(item.kind);
  return item.url || item.base_url || item.host || item.description || "已配置";
}
</script>

<template>
  <div class="directory-page">
    <header class="page-heading">
      <PageHeadingCopy
        :eyebrow="skillLibrary ? 'SKILLS' : type.toUpperCase()"
        :title="title"
        :description="description"
      />
      <div class="heading-actions">
        <RouterLink v-if="skillLibrary" class="ui-button primary" :to="{ name: 'skill-import' }">
          添加 Skill
        </RouterLink>
        <UiButton
          v-else-if="!['tools', 'plugins', 'graph_conditions'].includes(type)"
          variant="primary"
          @click="create()"
          >创建{{ title }}</UiButton
        >
      </div>
    </header>

    <section v-if="type === 'plugins'" class="template-gallery">
      <header>
        <div>
          <h2>内置插件</h2>
        </div>
      </header>
      <div class="template-grid">
        <button
          v-for="template in pluginTemplates"
          :key="template.key"
          type="button"
          @click="
            create('plugins', {
              kind: template.kind,
            })
          "
        >
          <span class="template-mark">{{ template.name.slice(0, 1) }}</span>
          <span
            ><strong>{{ template.name }}</strong
            ><small>{{ template.description }}</small></span
          >
          <span class="row-chevron">→</span>
        </button>
      </div>
    </section>

    <CodeRegistrationCatalog
      v-if="registrationKind"
      :items="registeredDefinitions"
      :title="
        type === 'plugins'
          ? '已注册的插件'
          : type === 'hooks'
            ? '已注册的 Hook'
            : type === 'interventions'
              ? '已注册的 Intervention'
              : '已注册的 Graph 条件'
      "
      :actionable="!isGraphConditions"
      action-label="创建配置"
      usage-label="在 Graph 边中配置"
      @create="createFromRegistration"
    />

    <template v-if="!isGraphConditions">
      <div
        v-if="['plugins', 'hooks', 'interventions'].includes(type)"
        class="directory-section-title"
      >
        <h2>配置实例</h2>
      </div>
      <div class="directory-toolbar">
        <SearchField v-model="search" placeholder="搜索名称…" />
        <div v-if="!skillLibrary" class="segmented-filter" aria-label="状态筛选">
          <button
            v-for="[value, text] in [
              ['all', '全部'],
              ['enabled', '启用'],
              ['disabled', '停用'],
            ]"
            :key="value"
            type="button"
            :class="{ active: status === value }"
            @click="status = value"
          >
            {{ text }}
          </button>
        </div>
        <div v-if="skillLibrary" class="button-row">
          <ChoiceControl
            v-model="skillView"
            :options="[
              { value: 'card', label: '卡片' },
              { value: 'list', label: '列表' },
            ]"
            aria-label="显示方式"
          />
          <small>{{ items.length }} 项</small>
        </div>
        <span v-else>{{ items.length }} 项</span>
      </div>
      <div v-if="items.length" :class="skillCards ? 'directory-grid' : 'entity-list'">
        <article
          v-for="item in items"
          :key="item.id"
          :class="skillCards ? 'entity-card' : 'entity-row'"
        >
          <component
            :is="skillLibrary ? RouterLink : 'button'"
            :to="skillLibrary ? editorPath(type, item.id) : undefined"
            :type="skillLibrary ? undefined : 'button'"
            :aria-label="skillLibrary ? item.display_name || item.name : undefined"
            class="entity-open"
            :class="{ 'entity-open-full': skillLibrary }"
            @click="!skillLibrary && open(type, item.id)"
          >
            <span class="entity-symbol">
              <Icon v-if="skillLibrary" name="resources" />
              <template v-else>{{
                (item.display_name || item.name || "?").slice(0, 1).toUpperCase()
              }}</template>
            </span>
            <span class="entity-main"
              ><strong>{{ item.display_name || item.name }}</strong
              ><small :title="skillLibrary ? summary(item) : undefined">{{
                summary(item)
              }}</small></span
            >
          </component>
          <span v-if="!skillLibrary" class="entity-status">{{
            item.enabled === false ? "已禁用" : "已启用"
          }}</span>
          <ToggleSwitch
            v-if="!skillLibrary"
            :model-value="item.enabled !== false"
            :disabled="Boolean(toggling) || state.saving"
            :aria-label="`${item.name} 启用状态`"
            @update:model-value="toggle(type, item, $event)"
          />
        </article>
      </div>
      <div v-else class="empty-state large">
        <strong>暂无{{ title }}</strong>
        <p>
          {{ search || hasStatusFilter ? "暂无匹配的配置。" : "暂无配置。" }}
        </p>
      </div>
    </template>
  </div>
</template>
