import { computed, reactive } from "vue";
import { api, credentials, post } from "./api.js";
import { confirmAction } from "./dialogs.js";
import { randomUUID } from "./domain/uuidGenerator.js";

export const state = reactive({
  config: null,
  schema: null,
  features: null,
  configStatus: null,
  reconciliation: null,
  overview: null,
  toolCatalog: [],
  loading: false,
  saving: false,
  applying: false,
  managementDisabled: false,
  editorDirty: false,
  notifications: [],
});

export const dirty = computed(() => state.editorDirty);
const notificationTimers = new Map();

export function notify(message, bad = false) {
  const id = randomUUID();
  state.notifications.push({ id, message, bad });
  while (state.notifications.length > 5) dismissNotification(state.notifications[0].id);
  notificationTimers.set(
    id,
    setTimeout(() => dismissNotification(id), 8000),
  );
  return id;
}

export function dismissNotification(id) {
  if (!id) return;
  clearTimeout(notificationTimers.get(id));
  notificationTimers.delete(id);
  state.notifications = state.notifications.filter((item) => item.id !== id);
}

function clearNotifications() {
  for (const timer of notificationTimers.values()) clearTimeout(timer);
  notificationTimers.clear();
  state.notifications = [];
}

export function setEditorDirty(value) {
  state.editorDirty = Boolean(value);
}

export async function load(key = credentials.get()) {
  state.loading = true;
  try {
    const configStatus = await api("/admin/runtime/config-status", { key });
    if (configStatus.draft_error) {
      Object.assign(state, {
        config: null,
        configStatus,
        reconciliation: null,
        editorDirty: false,
      });
      return null;
    }
    const [config, schema, features, reconciliation, overview, tools] = await Promise.all(
      [
        "/admin/config",
        "/admin/config-schema",
        "/admin/runtime/capabilities",
        "/admin/runtime/reconciliation",
        "/admin/overview",
        "/admin/resources/tools",
      ].map((path) => api(path, { key })),
    );
    Object.assign(state, {
      config,
      schema,
      features,
      configStatus,
      reconciliation,
      overview,
      toolCatalog: tools.items || [],
      editorDirty: false,
    });
    return config;
  } finally {
    state.loading = false;
  }
}

export function logout() {
  credentials.set("");
  clearNotifications();
  Object.assign(state, {
    config: null,
    schema: null,
    features: null,
    configStatus: null,
    reconciliation: null,
    overview: null,
    toolCatalog: [],
    managementDisabled: false,
    editorDirty: false,
  });
}

export function storageOptions() {
  return [
    { value: state.config.default_database_ref, label: "默认业务数据库" },
    ...collection("databases")
      .filter((item) => item.enabled)
      .map((item) => ({ value: item.id, label: item.display_name || item.name })),
  ];
}

export function collection(type) {
  if (type === "agents") return state.config?.agents || [];
  if (type === "orchestrations") return state.config?.orchestrations || [];
  if (type === "endpoints") return state.config?.endpoints || [];
  if (type === "tools") {
    return state.toolCatalog;
  }
  return state.config?.resources?.[type] || [];
}

function entityPath(type, id = null) {
  const root = ["agents", "orchestrations", "endpoints"].includes(type)
    ? `/admin/${type}`
    : `/admin/resources/${type}`;
  return id ? `${root}/${encodeURIComponent(id)}` : root;
}

export async function refreshAfterMutation(message) {
  try {
    await load();
    notify(message);
  } catch (error) {
    notify(`${message}；刷新页面数据失败：\n${error.message}`, true);
  }
}

async function mutateAndRefresh(operation, message, { reportError = true } = {}) {
  if (state.saving) return null;
  state.saving = true;
  try {
    const result = await operation();
    state.config.config_generation = result.config_generation;
    await refreshAfterMutation(message);
    return result;
  } catch (error) {
    if (reportError) notify(error.message, true);
    throw error;
  } finally {
    state.saving = false;
  }
}

function rememberEntity(type, result) {
  const { config_generation, ...entity } = result;
  state.config.config_generation = config_generation;
  const items = collection(type);
  const index = items.findIndex((item) => item.id === entity.id);
  if (index === -1) items.push(entity);
  else items.splice(index, 1, entity);
}

export async function saveEntity(type, draft, id = null, secret = null) {
  return mutateAndRefresh(
    async () => {
      let result = await api(entityPath(type, id), {
        method: id ? "PUT" : "POST",
        body: JSON.stringify({
          resource: draft,
          expected_generation: state.config.config_generation,
          expected_catalog_digest: state.features.code_catalog_digest,
        }),
      });
      rememberEntity(type, result);
      if (secret) {
        try {
          const saved = await saveSecret(type, result.id, secret);
          result = { ...saved.resource, config_generation: saved.config_generation };
          rememberEntity(type, result);
        } catch (error) {
          error.savedEntity = result;
          error.message = `Configuration saved, but credentials could not be saved:\n${error.message}`;
          throw error;
        }
      }
      return result;
    },
    secret ? "配置与凭据已保存" : "配置已保存",
  );
}

export async function importModels(providerId, models) {
  return mutateAndRefresh(async () => {
    const result = await post(
      `/admin/resources/model-providers/${encodeURIComponent(providerId)}/models`,
      {
        models,
        expected_generation: state.config.config_generation,
        expected_catalog_digest: state.features.code_catalog_digest,
      },
    );
    for (const model of result.items) {
      rememberEntity("models", { ...model, config_generation: result.config_generation });
    }
    return result;
  }, `已注册 ${models.length} 个模型`);
}

export async function importSkills(form) {
  return mutateAndRefresh(
    async () => {
      const params = new URLSearchParams({
        expected_generation: state.config.config_generation,
        expected_catalog_digest: state.features.code_catalog_digest,
      });
      const result = await api(`/admin/resources/skill-sources/import?${params}`, {
        method: "POST",
        body: form,
      });
      for (const skill of result.items) {
        rememberEntity("skill_sources", { ...skill, config_generation: result.config_generation });
      }
      return result;
    },
    "Skill 已导入",
    { reportError: false },
  );
}

export async function saveTool(id, patch) {
  return mutateAndRefresh(async () => {
    const result = await api(`/admin/resources/tools/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify({
        ...patch,
        expected_generation: state.config.config_generation,
        expected_catalog_digest: state.features.code_catalog_digest,
      }),
    });
    rememberEntity("tools", result);
    return result;
  }, "工具配置已保存");
}

export async function setEntityEnabled(type, item, enabled) {
  const draft = JSON.parse(JSON.stringify({ ...item, enabled }));
  if (type === "tools")
    return saveTool(item.id, {
      enabled,
      display_name: item.display_name,
      description: item.description_overridden ? item.description : "",
      parameter_descriptions: item.parameter_descriptions,
    });
  return saveEntity(type, draft, item.id);
}

export async function deleteEntity(type, id) {
  return mutateAndRefresh(async () => {
    const result = await api(
      `${entityPath(type, id)}?expected_generation=${state.config.config_generation}&expected_catalog_digest=${encodeURIComponent(state.features.code_catalog_digest)}`,
      { method: "DELETE" },
    );
    const items = collection(type);
    const index = items.findIndex((item) => item.id === id);
    if (index !== -1) items.splice(index, 1);
    const removedEndpoints = new Set(result.removed_endpoint_ids);
    state.config.endpoints = state.config.endpoints.filter(
      (item) => !removedEndpoints.has(item.id),
    );
    return result;
  }, "配置已删除，相关挂载已解除");
}

async function saveSecret(type, id, value) {
  const path =
    type === "model_providers"
      ? `/admin/resources/model-providers/${encodeURIComponent(id)}/secret`
      : `/admin/resources/${type}/${encodeURIComponent(id)}/secret`;
  return api(path, {
    method: "PUT",
    body: JSON.stringify({
      value,
      expected_generation: state.config.config_generation,
      expected_catalog_digest: state.features.code_catalog_digest,
    }),
  });
}

export async function refreshConfigStatus() {
  state.configStatus = await api("/admin/runtime/config-status");
  return state.configStatus;
}

export async function applyLatestConfig() {
  if (state.applying || state.editorDirty) return false;
  state.applying = true;
  try {
    const expected_generation = state.configStatus.latest_generation;
    const impact = await api(
      `/admin/runtime/apply-impact?expected_generation=${expected_generation}`,
    );
    if (
      impact.confirmation &&
      !(await confirmAction("请确认以下服务变更。", {
        title: "应用更新？",
        confirmText: "确认应用",
        danger: impact.removed.length > 0,
        impact,
      }))
    )
      return false;
    state.configStatus = await post("/admin/runtime/apply", {
      expected_generation,
      expected_catalog_digest: state.features.code_catalog_digest,
      confirmation: impact.confirmation,
    });
    notify("最新配置已应用");
    return true;
  } catch (error) {
    notify(error.message, true);
    await refreshConfigStatus().catch(() => {});
    return false;
  } finally {
    state.applying = false;
  }
}

export async function references(id) {
  return api(`/admin/resource-references/${encodeURIComponent(id)}`);
}
