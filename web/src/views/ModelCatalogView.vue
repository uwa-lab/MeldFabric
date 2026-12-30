<script setup>
import { computed, onBeforeUnmount, ref, useId, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";
import { adminBase, api, post } from "../api.js";
import { confirmAction } from "../dialogs.js";
import { createModelDraft, modelCategories, resourceSections } from "../domain/metadata.js";
import { modelBrand, providerBrand } from "../domain/modelBrands.js";
import { validateFields } from "../formValidation.js";
import { useMotion } from "../motion.js";
import { editorPath, modelProviderRoute } from "../router.js";
import {
  collection,
  deleteEntity,
  importModels,
  notify,
  saveEntity,
  setEntityEnabled,
  state,
} from "../store.js";
import ChoiceControl from "../components/ChoiceControl.vue";
import Icon from "../components/Icon.vue";
import ModalFrame from "../components/ModalFrame.vue";
import PageHeadingCopy from "../components/PageHeadingCopy.vue";
import ResourceConfigEditor from "../components/ResourceConfigEditor.vue";
import ResourceReferences from "../components/ResourceReferences.vue";
import SearchField from "../components/SearchField.vue";
import SelectControl from "../components/SelectControl.vue";
import TechnicalId from "../components/TechnicalId.vue";
import ToggleSwitch from "../components/ToggleSwitch.vue";

const route = useRoute();
const router = useRouter();
const plazaRoute = { name: "model-catalog", query: { tab: "plaza" } };
const manage = computed(() => route.query.tab !== plazaRoute.query.tab);
const viewKey = (tab) => `meldfabric:model-view:${adminBase}:${tab}`;
const layouts = ref({
  plaza: localStorage.getItem(viewKey("plaza")),
  management: localStorage.getItem(viewKey("management")),
});
const viewTab = computed(() => (manage.value ? "management" : "plaza"));
const view = computed({
  get: () => (layouts.value[viewTab.value] === "list" ? "list" : "card"),
  set: (value) => {
    layouts.value[viewTab.value] = value;
    localStorage.setItem(viewKey(viewTab.value), value);
  },
});

const viewOptions = [
  { value: "card", label: "卡片" },
  { value: "list", label: "列表" },
];
const search = ref("");
const providerFilter = ref("");
const results = ref(null);
const toggling = ref("");
const testingModels = ref(new Set());
const editor = ref(null);
const editorFormId = useId();
const editingModel = computed(
  () => editor.value?.type === "models" && Boolean(editor.value.draft.id),
);
const { play } = useMotion();
const displayName = (item) => item?.display_name || item?.name;
const providers = computed(() => collection("model_providers"));
const models = computed(() => collection("models"));
const providerId = computed(() =>
  manage.value && typeof route.query.provider === "string" ? route.query.provider : "",
);
const providersById = computed(() => new Map(providers.value.map((item) => [item.id, item])));
const provider = computed(() => providersById.value.get(providerId.value));
const currentProviderBrand = computed(() => providerBrand(provider.value?.base_url));
const showProviders = computed(() => manage.value && !providerId.value);
const entryType = computed(() => (showProviders.value ? "model_providers" : "models"));
const providerOptions = computed(() => [
  { value: "", label: "全部提供商" },
  ...providers.value.map((item) => ({ value: item.id, label: displayName(item) })),
]);
const modelCounts = computed(() => {
  const counts = new Map();
  for (const model of models.value) {
    counts.set(model.provider_ref, (counts.get(model.provider_ref) || 0) + 1);
  }
  return counts;
});
const scopedModels = computed(() =>
  models.value.filter((item) => item.provider_ref === providerId.value),
);
const registered = computed(() => new Set(scopedModels.value.map((item) => item.model_name)));
const entries = computed(() => {
  const source = showProviders.value
    ? providers.value
    : manage.value
      ? scopedModels.value
      : models.value.filter(
          (item) => !providerFilter.value || item.provider_ref === providerFilter.value,
        );
  const term = search.value.trim().toLowerCase();
  return source
    .filter((item) =>
      [displayName(item), item.id, showProviders.value ? item.base_url : item.model_name].some(
        (value) => value?.toLowerCase().includes(term),
      ),
    )
    .map((item) => {
      if (showProviders.value) {
        return {
          item,
          name: displayName(item),
          brand: providerBrand(item.base_url),
          providerStopped: false,
          summary: `${modelCounts.value.get(item.id) || 0} 个模型 · ${item.base_url}`,
        };
      }
      const accessProvider = providersById.value.get(item.provider_ref);
      const providerStopped = accessProvider?.enabled === false;
      let testDisabledReason = "";
      if (!accessProvider) testDisabledReason = "提供商不存在";
      else if (providerStopped) testDisabledReason = "提供商已停用";
      else if (item.enabled === false) testDisabledReason = "模型已停用";
      const details = [item.category?.toUpperCase() || "LLM"];
      if (providerStopped) details.push("提供商停用");
      if (!manage.value) details.push(displayName(accessProvider) || item.provider_ref);
      return {
        item,
        name: item.model_name,
        brand: modelBrand(item.model_name),
        providerStopped,
        accessProvider,
        testDisabledReason,
        summary: details.join(" · "),
      };
    });
});

async function testModel(model, resource) {
  if (testingModels.value.has(model.id)) return;
  testingModels.value.add(model.id);
  const name = `「${displayName(resource)}/${model.model_name}」`;
  try {
    const result = await post("/admin/resources/model-providers/test-preview", {
      resource,
      model,
    });
    const details = [`${name}${result.ok ? "测试通过" : "测试失败"}`];
    if (Number.isFinite(result.duration_ms)) {
      details.push(`${result.ok ? "响应延迟" : "耗时"} ${result.duration_ms} ms`);
    }
    if (result.error?.message) details.push(result.error.message);
    if (Number.isInteger(result.dimensions)) details.push(`向量维度 ${result.dimensions}`);
    if (Number.isInteger(result.ranked_documents)) {
      details.push(`排序文档数 ${result.ranked_documents}`);
    }
    notify(details.join(" · "), !result.ok);
  } catch (error) {
    notify([`${name}测试失败`, error.message].filter(Boolean).join(" · "), true);
  } finally {
    testingModels.value.delete(model.id);
  }
}

async function toggle(type, item, enabled) {
  if (state.saving) return;
  if (!enabled) {
    const isProvider = type === "model_providers";
    const affectedModels = new Set(
      isProvider
        ? models.value
            .filter((model) => model.provider_ref === item.id && model.enabled !== false)
            .map((model) => model.id)
        : [item.id],
    );
    const agents = collection("agents")
      .filter((agent) => affectedModels.has(agent.model_ref))
      .map(displayName);
    const name = isProvider ? displayName(item) : item.model_name;
    const subject = isProvider ? "该提供商下的模型" : "此模型";
    if (
      agents.length &&
      !(await confirmAction(
        `${agents.join("、")} 使用${subject}。应用更新后，这些 Agent 的新调用会失败，重新启用并应用更新后恢复。`,
        { title: `停用「${name}」？`, confirmText: "停用", danger: true },
      ))
    )
      return;
  }
  toggling.value = `${type}:${item.id}`;
  try {
    await setEntityEnabled(type, item, enabled);
  } catch {
    // The store displays the save error.
  } finally {
    toggling.value = "";
  }
}

async function removeModel(item) {
  if (
    !(await confirmAction(`删除「${displayName(item)}」的注册并解除相关挂载。`, {
      title: "删除模型注册？",
      confirmText: "删除",
      danger: true,
    }))
  )
    return;
  try {
    await deleteEntity("models", item.id);
  } catch {
    // The store displays the deletion error.
  }
}

async function removeProvider(item) {
  const confirmed = await confirmAction(
    `删除「${displayName(item)}」及其 ${registered.value.size} 个已注册模型，并解除相关引用。`,
    { title: "永久删除提供商？", confirmText: "删除", danger: true },
  );
  if (!confirmed) return;
  try {
    const removed = await deleteEntity("model_providers", item.id);
    if (removed && providerId.value === item.id) await router.push(modelProviderRoute());
  } catch {
    // The store displays the deletion error.
  }
}

function openEditor(type, item) {
  editor.value = {
    type,
    draft: item ? JSON.parse(JSON.stringify(item)) : createModelDraft(provider.value),
    secret: "",
  };
}

async function saveEditor(form, dismiss) {
  const current = editor.value;
  if (state.saving || !(await validateFields(form)) || editor.value !== current) return;
  try {
    const { type, draft, secret } = current;
    const saved = await saveEntity(type, draft, draft.id, secret);
    if (saved && editor.value === current) {
      if (type === "model_providers" && secret) discoverySnapshot.value = null;
      dismiss(true);
    }
  } catch {
    // The store displays the save error and the draft stays open.
  }
}

const discoveryOpen = ref(false);
const discovering = ref(false);
const discoveryError = ref("");
const discovered = ref([]);
const discoverySnapshot = ref();
const discoverySearch = ref("");
const selection = ref(new Map());
let discoveryRequest;
let snapshotRequest;
const totalModelCount = computed(() =>
  discoverySnapshot.value
    ? new Set([...registered.value, ...discoverySnapshot.value.model_ids]).size
    : null,
);
const discoveryMatches = computed(() => {
  const term = discoverySearch.value.trim().toLowerCase();
  return discovered.value
    .filter((item) => [item.id, item.name].some((value) => value.toLowerCase().includes(term)))
    .sort(
      (left, right) =>
        Number(registered.value.has(left.id)) - Number(registered.value.has(right.id)),
    );
});
const selectableMatches = computed(() =>
  discoveryMatches.value.filter((item) => !registered.value.has(item.id)),
);
const selectedMatchCount = computed(
  () => selectableMatches.value.filter((item) => selection.value.has(item.id)).length,
);
const selected = computed(() =>
  discovered.value.filter((item) => selection.value.has(item.id) && !registered.value.has(item.id)),
);

function discoveryEntry(item) {
  const { name, owned_by, context_length } = item.metadata || {};
  const details = [];
  if (typeof owned_by === "string" && owned_by.trim()) details.push(`归属 ${owned_by.trim()}`);
  if (Number.isSafeInteger(context_length) && context_length > 0) {
    details.push(`上下文 ${context_length.toLocaleString()} tokens`);
  }
  for (const [key, label] of [
    ["tool_calling", "工具调用"],
    ["image_inputs", "图片输入"],
    ["audio_inputs", "音频输入"],
    ["video_inputs", "视频输入"],
    ["pdf_inputs", "PDF 输入"],
  ]) {
    if (item.capabilities?.[key] === true) details.push(label);
  }
  return {
    ...item,
    name: typeof name === "string" && name.trim() ? name : item.id,
    brand: modelBrand(item.id),
    summary: details.join(" · "),
  };
}

function closeDiscovery() {
  discoveryRequest?.abort();
  discoveryRequest = undefined;
  discoveryOpen.value = false;
}

async function loadDiscoverySnapshot() {
  snapshotRequest?.abort();
  if (!provider.value) return;
  const request = new AbortController();
  snapshotRequest = request;
  try {
    const snapshot = await api(
      `/admin/resources/model-providers/${encodeURIComponent(providerId.value)}/discovery`,
      { signal: request.signal },
    );
    if (!request.signal.aborted) discoverySnapshot.value = snapshot;
  } catch (error) {
    if (!request.signal.aborted) {
      discoverySnapshot.value ??= null;
      notify(error.message, true);
    }
  }
}

async function discover() {
  const request = new AbortController();
  discoveryRequest = request;
  discoverySearch.value = "";
  discoveryError.value = "";
  discovered.value = [];
  selection.value.clear();
  discovering.value = true;
  discoveryOpen.value = true;
  try {
    const result = await post(
      "/admin/resources/model-providers/discover-preview",
      { resource: provider.value },
      { signal: request.signal },
    );
    if (discoveryRequest === request) {
      discovered.value = [...new Map(result.items.map((item) => [item.id, item])).values()].map(
        discoveryEntry,
      );
      if (result.discovery) {
        snapshotRequest?.abort();
        discoverySnapshot.value = result.discovery;
      }
    }
  } catch (error) {
    if (discoveryRequest === request) discoveryError.value = error.message;
  } finally {
    if (discoveryRequest === request) discovering.value = false;
  }
}

function selectModel(id, checked) {
  if (!checked) selection.value.delete(id);
  else if (!selection.value.has(id)) selection.value.set(id, "llm");
}

function selectMatches(checked) {
  for (const item of selectableMatches.value) selectModel(item.id, checked);
}

async function registerModels(dismiss) {
  try {
    const result = await importModels(
      providerId.value,
      selected.value.map((item) => ({
        model_name: item.id,
        category: selection.value.get(item.id),
        capabilities: item.capabilities || {},
      })),
    );
    if (result && discoveryOpen.value) dismiss(false);
  } catch {
    // The store displays the registration error and the selection stays open.
  }
}

watch([manage, providerId], () => {
  search.value = "";
  editor.value = null;
});
watch(
  [
    () =>
      JSON.stringify([
        providerId.value,
        provider.value?.adapter,
        provider.value?.base_url,
        provider.value?.timeout_seconds,
        provider.value?.api_key_secret_ref,
        provider.value?.headers,
      ]),
    () => state.config,
  ],
  ([connection], [previousConnection]) => {
    if (connection !== previousConnection) {
      closeDiscovery();
      discoverySnapshot.value = undefined;
    }
    void loadDiscoverySnapshot();
  },
  { immediate: true },
);
watch(
  () => route.query.edit_model,
  async (id) => {
    if (typeof id !== "string" || route.name !== "model-catalog") return;
    const model = models.value.find((item) => item.id === id);
    const failure = await router.replace(modelProviderRoute(model?.provider_ref));
    if (failure || route.name !== "model-catalog") return;
    if (!model) notify("模型不存在。", true);
    else if (providerId.value === model.provider_ref) openEditor("models", model);
  },
  { immediate: true },
);
watch(
  [manage, providerId, view],
  () => {
    void play(results.value, [
      { opacity: 0.7, transform: "translateY(4px)" },
      { opacity: 1, transform: "none" },
    ]);
  },
  { flush: "post" },
);
onBeforeUnmount(() => {
  closeDiscovery();
  editor.value = null;
  snapshotRequest?.abort();
});
</script>

<template>
  <div class="directory-page">
    <nav v-if="providerId" class="directory-toolbar" aria-label="模型页面">
      <RouterLink class="back-link" :to="modelProviderRoute()">← 返回提供商列表</RouterLink>
      <RouterLink class="back-link" :to="plazaRoute">模型广场</RouterLink>
    </nav>
    <header class="page-heading">
      <div v-if="provider" class="heading-copy">
        <div class="button-row">
          <span class="entity-symbol">
            <img
              v-if="currentProviderBrand"
              :src="currentProviderBrand.src"
              :alt="currentProviderBrand.name"
              width="20"
              height="20"
            />
            <Icon v-else name="resources" />
          </span>
          <h1 :title="displayName(provider)">{{ displayName(provider) }}</h1>
          <span class="button-row entity-status">
            <ToggleSwitch
              label="启用"
              :model-value="provider.enabled !== false"
              :disabled="toggling === `model_providers:${provider.id}`"
              :aria-label="`${displayName(provider)} 启用状态`"
              @click.prevent="toggle('model_providers', provider, provider.enabled === false)"
            />
          </span>
        </div>
      </div>
      <PageHeadingCopy
        v-else
        eyebrow="MODELS"
        :title="resourceSections.models.label"
        :description="resourceSections.models.description"
      />
      <div v-if="provider" class="heading-actions">
        <ResourceReferences :key="provider.id" :entity-id="provider.id" />
        <UiButton
          variant="danger"
          aria-label="删除提供商"
          :disabled="state.saving"
          @click="removeProvider(provider)"
        >
          删除
        </UiButton>
      </div>
      <div v-else-if="showProviders" class="heading-actions">
        <RouterLink
          class="ui-button primary"
          :to="{ path: editorPath('models', 'new'), query: { entity: 'model_providers' } }"
        >
          添加提供商
        </RouterLink>
      </div>
    </header>

    <p v-if="providerId && !provider" class="empty-state large">提供商不存在。</p>
    <div v-else :class="{ 'stacked-fields': provider }">
      <section v-if="provider" class="workspace-card" aria-labelledby="provider-connection-heading">
        <header class="directory-toolbar">
          <h2 id="provider-connection-heading">连接概览</h2>
          <div class="button-row">
            <UiButton
              variant="secondary"
              aria-label="编辑提供商"
              :disabled="state.saving"
              @click="openEditor('model_providers', provider)"
            >
              编辑
            </UiButton>
          </div>
        </header>
        <dl>
          <div>
            <dt><small>服务地址</small></dt>
            <dd><TechnicalId label="服务地址" :value="provider.base_url" plain /></dd>
          </div>
          <div>
            <dt><small>模型提供商 ID</small></dt>
            <dd><TechnicalId label="模型提供商 ID" :value="provider.id" plain /></dd>
          </div>
          <div
            v-for="[label, value] in [
              ['API Key', provider.api_key_secret_ref ? '已配置' : '未配置'],
              [
                '协议适配器',
                provider.adapter === 'openai_compatible' ? 'OpenAI Compatible' : provider.adapter,
              ],
              ['请求超时', `${provider.timeout_seconds} 秒`],
            ]"
            :key="label"
          >
            <dt>
              <small>{{ label }}</small>
            </dt>
            <dd>{{ value }}</dd>
          </div>
          <div>
            <dt><small>已注册模型 / 全部模型</small></dt>
            <dd
              :title="
                discoverySnapshot
                  ? `上次探测 ${new Date(discoverySnapshot.discovered_at).toLocaleString()}`
                  : undefined
              "
            >
              {{ registered.size }} /
              {{ totalModelCount ?? (discoverySnapshot === undefined ? "读取中" : "待探测") }}
            </dd>
          </div>
        </dl>
      </section>
      <section
        :class="{ 'workspace-card': provider }"
        :aria-labelledby="provider ? 'provider-models-heading' : undefined"
      >
        <header v-if="provider" class="directory-toolbar">
          <h2 id="provider-models-heading">模型列表</h2>
          <div class="button-row">
            <UiButton variant="secondary" @click="discover">探测模型</UiButton>
            <UiButton variant="primary" :disabled="state.saving" @click="openEditor('models')">
              添加模型
            </UiButton>
          </div>
        </header>
        <div v-if="!provider" class="directory-toolbar">
          <nav class="segmented-filter" aria-label="模型页面">
            <RouterLink
              :to="modelProviderRoute()"
              :class="{ active: manage }"
              :aria-current="manage ? 'page' : 'false'"
            >
              模型提供商
            </RouterLink>
            <RouterLink
              :to="plazaRoute"
              :class="{ active: !manage }"
              :aria-current="!manage ? 'page' : 'false'"
            >
              模型广场
            </RouterLink>
          </nav>
          <ChoiceControl v-model="view" :options="viewOptions" aria-label="显示方式" />
        </div>
        <div class="directory-toolbar">
          <SearchField
            v-model="search"
            :aria-label="showProviders ? '搜索提供商' : '搜索模型'"
            :placeholder="showProviders ? '搜索提供商名称或地址…' : '搜索模型名称或 ID…'"
          />
          <div v-if="provider" class="button-row">
            <ChoiceControl v-model="view" :options="viewOptions" aria-label="显示方式" />
            <small>{{ entries.length }}&nbsp;项</small>
          </div>
          <SelectControl
            v-if="!manage"
            v-model="providerFilter"
            :options="providerOptions"
            aria-label="筛选提供商"
          />
          <span v-if="!provider">{{ entries.length }} 项</span>
        </div>
        <div
          v-if="entries.length"
          ref="results"
          :class="view === 'card' ? 'directory-grid' : 'entity-list'"
        >
          <article
            v-for="{
              item,
              name,
              summary,
              brand,
              providerStopped,
              accessProvider,
              testDisabledReason,
            } in entries"
            :key="item.id"
            :class="view === 'card' ? 'entity-card' : 'entity-row'"
          >
            <component
              :is="showProviders ? RouterLink : 'div'"
              :to="showProviders ? modelProviderRoute(item.id) : undefined"
              :aria-label="showProviders ? name : undefined"
              :title="showProviders ? summary : undefined"
              class="entity-open"
            >
              <span class="entity-symbol">
                <img v-if="brand" :src="brand.src" :alt="brand.name" width="20" height="20" />
                <Icon v-else name="resources" />
              </span>
              <span class="entity-main">
                <strong :title="name">{{ name }}</strong>
                <span class="button-row entity-meta">
                  <small :title="summary">{{ summary }}</small>
                  <button
                    v-if="!manage"
                    type="button"
                    class="text-button"
                    :aria-label="`测试 ${displayName(item) || name}`"
                    :aria-busy="testingModels.has(item.id) || undefined"
                    :disabled="Boolean(testDisabledReason) || testingModels.has(item.id)"
                    :title="testDisabledReason || undefined"
                    @click="testModel(item, accessProvider)"
                  >
                    {{ testingModels.has(item.id) ? "测试中" : "测试" }}
                  </button>
                </span>
              </span>
            </component>
            <!-- Reflect the saved state after confirmation. -->
            <ToggleSwitch
              :model-value="item.enabled !== false && !providerStopped"
              :disabled="providerStopped || toggling === `${entryType}:${item.id}`"
              :aria-label="`${name} 启用状态`"
              @click.prevent="toggle(entryType, item, item.enabled === false)"
            />
            <div v-if="provider" class="button-row">
              <UiButton
                variant="secondary"
                :disabled="state.saving"
                @click="openEditor('models', item)"
              >
                编辑
              </UiButton>
              <UiButton variant="danger" :disabled="state.saving" @click="removeModel(item)">
                删除
              </UiButton>
            </div>
          </article>
        </div>
        <div v-else ref="results" class="empty-state large">
          {{ showProviders ? "没有匹配的提供商。" : "没有匹配的模型。" }}
        </div>
      </section>
    </div>

    <ModalFrame
      v-if="editor"
      :title="editingModel ? '编辑模型' : editor.type === 'models' ? '添加模型' : '编辑提供商'"
      :description="displayName(editingModel ? editor.draft : provider)"
      :dismissible="!state.saving"
      @dismiss="editor = null"
    >
      <template #default="{ dismiss }">
        <div v-if="editingModel" class="directory-toolbar">
          <div class="heading-copy">
            <small>模型 ID</small>
            <TechnicalId label="模型 ID" :value="editor.draft.id" plain />
          </div>
          <div class="button-row">
            <ResourceReferences :entity-id="editor.draft.id" />
          </div>
        </div>
        <form
          :id="editorFormId"
          novalidate
          @submit.prevent="saveEditor($event.currentTarget, dismiss)"
        >
          <ResourceConfigEditor
            v-model:draft="editor.draft"
            v-model:secret="editor.secret"
            :type="editor.type"
            :creating="!editor.draft.id"
            :entity-id="editor.draft.id"
            provider-locked
          />
        </form>
      </template>
      <template #footer="{ dismiss, closing }">
        <UiButton :disabled="closing || state.saving" @click="dismiss(false)">取消</UiButton>
        <UiButton
          variant="primary"
          type="submit"
          :form="editorFormId"
          :busy="state.saving"
          :disabled="closing"
        >
          保存
        </UiButton>
      </template>
    </ModalFrame>

    <ModalFrame
      v-if="discoveryOpen"
      class="model-discovery-dialog"
      title="探测模型"
      :description="displayName(provider)"
      :dismissible="!state.saving"
      @dismiss="closeDiscovery"
    >
      <div class="directory-section-title">
        <SearchField
          v-model="discoverySearch"
          placeholder="检索模型…"
          aria-label="检索模型"
          autofocus
        />
      </div>
      <div v-if="discovering" class="modal-loading" role="status">正在读取服务商模型列表…</div>
      <div v-else-if="discoveryError" class="empty-state" role="alert">{{ discoveryError }}</div>
      <template v-else-if="discoveryMatches.length">
        <div class="directory-toolbar">
          <label class="button-row">
            <input
              type="checkbox"
              :checked="
                selectableMatches.length > 0 && selectedMatchCount === selectableMatches.length
              "
              :indeterminate.prop="
                selectedMatchCount > 0 && selectedMatchCount < selectableMatches.length
              "
              :disabled="state.saving || !selectableMatches.length"
              @change="selectMatches($event.target.checked)"
            />
            全选当前结果
          </label>
          <span
            >{{ discoveryMatches.length }} 个结果 · {{ selectableMatches.length }} 个可注册</span
          >
        </div>
        <div class="entity-list">
          <article v-for="item in discoveryMatches" :key="item.id" class="entity-row">
            <label class="entity-open">
              <input
                type="checkbox"
                :checked="registered.has(item.id) || selection.has(item.id)"
                :disabled="registered.has(item.id) || state.saving"
                :aria-label="`选择 ${item.id}`"
                @change="selectModel(item.id, $event.target.checked)"
              />
              <span class="entity-symbol">
                <img
                  v-if="item.brand"
                  :src="item.brand.src"
                  :alt="item.brand.name"
                  width="20"
                  height="20"
                />
                <Icon v-else name="resources" />
              </span>
              <span class="entity-main">
                <strong :title="item.name">{{ item.name }}</strong>
                <small v-if="item.name !== item.id" :title="item.id">{{ item.id }}</small>
                <small v-if="item.summary" :title="item.summary">{{ item.summary }}</small>
              </span>
            </label>
            <span v-if="registered.has(item.id)" class="entity-status">已注册</span>
            <SelectControl
              v-else-if="selection.has(item.id)"
              :model-value="selection.get(item.id)"
              :options="modelCategories"
              :disabled="state.saving"
              :aria-label="`${item.id} 的模型类别`"
              @update:model-value="selection.set(item.id, $event)"
            />
          </article>
        </div>
      </template>
      <div v-else class="empty-state compact">没有匹配的模型。</div>
      <template #footer="{ dismiss, closing }">
        <UiButton
          variant="primary"
          :busy="state.saving"
          :disabled="closing || !selected.length"
          @click="registerModels(dismiss)"
        >
          注册 {{ selected.length }} 个模型
        </UiButton>
      </template>
    </ModalFrame>
  </div>
</template>
