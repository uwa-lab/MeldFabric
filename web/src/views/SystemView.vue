<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { api, post } from "../api.js";
import { logout, notify, refreshAfterMutation, state } from "../store.js";
import { confirmAction } from "../dialogs.js";
import { validateFields } from "../formValidation.js";
import ConfigurationManagement from "../components/ConfigurationManagement.vue";
import ModalFrame from "../components/ModalFrame.vue";
import TechnicalId from "../components/TechnicalId.vue";
import Icon from "../components/Icon.vue";
import PageHeadingCopy from "../components/PageHeadingCopy.vue";

const keyOpen = ref(false);
const keyBusy = ref(false);
const newAdminKey = ref("");
const confirmAdminKey = ref("");
const savingSystem = ref(false);
const systemForm = ref();
const closingManagement = ref(false);
const startupForm = ref();
const startupSettings = ref(null);
const startupDraft = ref({});
const startupBusy = ref(false);
const startupNeedsReload = ref(false);
const clone = (value) => JSON.parse(JSON.stringify(value));
const router = useRouter();

const systemDraft = reactive({
  workspace: clone(state.config.workspace),
});
const startupPath = "/admin/system/startup-settings";
const startupFields = [
  { key: "host", label: "HOST", type: "text" },
  { key: "port", label: "PORT", type: "number", max: 65535 },
  { key: "workers", label: "WORKERS", type: "number" },
  { key: "management_path", label: "ADMIN PATH", type: "text" },
];
const lockedFields = computed(() => new Set(startupSettings.value?.locked_fields));
const startupPatch = computed(() =>
  Object.fromEntries(
    Object.entries(startupDraft.value).filter(
      ([key, value]) =>
        !lockedFields.value.has(key) && value !== startupSettings.value?.values[key],
    ),
  ),
);
const startupDescription = computed(() => {
  if (!startupSettings.value)
    return startupNeedsReload.value ? "暂时无法读取启动设置，请重试。" : "正在读取启动设置…";
  return startupSettings.value.restart_required
    ? "启动设置已保存，待重启生效。关闭后台仅影响本次运行。"
    : "启动设置重启后生效。关闭后台仅影响本次运行。";
});
async function saveSystem() {
  if (savingSystem.value || !(await validateFields(systemForm.value))) return;
  savingSystem.value = true;
  try {
    const result = await api("/admin/config", {
      method: "PATCH",
      body: JSON.stringify({
        patch: {
          workspace: clone(systemDraft.workspace),
        },
        expected_generation: state.config.config_generation,
        expected_catalog_digest: state.features.code_catalog_digest,
      }),
    });
    state.config.config_generation = result.config_generation;
    await refreshAfterMutation("系统设置已保存");
  } catch (error) {
    notify(error.message, true);
  } finally {
    savingSystem.value = false;
  }
}

function showStartupSettings(settings) {
  startupSettings.value = settings;
  startupDraft.value = { ...settings.values };
  startupNeedsReload.value = false;
}

async function loadStartupSettings() {
  startupBusy.value = true;
  try {
    showStartupSettings(await api(startupPath));
  } catch (error) {
    startupNeedsReload.value = true;
    notify(error.message, true);
  } finally {
    startupBusy.value = false;
  }
}

async function saveStartupSettings() {
  if (
    startupBusy.value ||
    startupNeedsReload.value ||
    !Object.keys(startupPatch.value).length ||
    !(await validateFields(startupForm.value))
  )
    return;
  startupBusy.value = true;
  try {
    showStartupSettings(
      await api(startupPath, {
        method: "PATCH",
        body: JSON.stringify({
          patch: startupPatch.value,
          expected_revision: startupSettings.value.revision,
        }),
      }),
    );
    notify("HTTP 启动设置已保存");
  } catch (error) {
    startupNeedsReload.value = error.status === 409;
    notify(error.message, true);
  } finally {
    startupBusy.value = false;
  }
}

function syncWorkspace(restored) {
  systemDraft.workspace = clone(state.config.workspace);
  if (restored) loadStartupSettings();
}

function openKeyEditor() {
  newAdminKey.value = "";
  confirmAdminKey.value = "";
  keyOpen.value = true;
}

async function updateAdminKey(event) {
  if (keyBusy.value || !(await validateFields(event.currentTarget))) return;
  if (newAdminKey.value.length < 16) {
    notify("管理员 Key 至少需要 16 个字符", true);
    return;
  }
  if (newAdminKey.value !== confirmAdminKey.value) {
    notify("两次输入的管理员 Key 不一致", true);
    return;
  }
  keyBusy.value = true;
  try {
    await api("/admin/security/admin-key", {
      method: "PUT",
      body: JSON.stringify({
        new_key: newAdminKey.value,
        confirm: true,
      }),
    });
    keyOpen.value = false;
    logout();
    await router.replace("/");
  } catch (error) {
    notify(error.message, true);
  } finally {
    keyBusy.value = false;
  }
}

async function disableManagement() {
  if (closingManagement.value) return;
  const confirmed = await confirmAction(
    "本次运行的管理入口将关闭。下次启动时按 management_enabled 参数重新设置。",
    {
      title: "关闭管理后台？",
      confirmText: "关闭后台",
      danger: true,
    },
  );
  if (!confirmed) return;
  closingManagement.value = true;
  try {
    await post("/admin/runtime/management/disable");
    state.managementDisabled = true;
  } catch (error) {
    notify(error.message, true);
  } finally {
    closingManagement.value = false;
  }
}

onMounted(loadStartupSettings);
</script>

<template>
  <div class="route-view">
    <div class="page system-page">
      <section class="management-hero">
        <PageHeadingCopy
          eyebrow="SYSTEM CONTROL"
          :title="systemDraft.workspace.name"
          description="保存工作空间后，点击「应用更新」使更改生效。"
        />
        <UiButton @click="openKeyEditor">修改管理员 Key</UiButton>
      </section>

      <div class="system-config-grid">
        <form ref="systemForm" class="workspace-card" novalidate @submit.prevent="saveSystem">
          <header class="subsection-heading">
            <h2>工作空间</h2>
            <UiButton type="submit" variant="primary" :busy="savingSystem">保存工作空间</UiButton>
          </header>
          <div class="workspace-fields">
            <TechnicalId label="Workspace ID" :value="systemDraft.workspace.id" />
            <label
              ><span>工作空间名称<RequiredMark /></span
              ><input v-model="systemDraft.workspace.name" class="field" required
            /></label>
            <label
              >时区<RequiredMark /><input
                v-model="systemDraft.workspace.timezone"
                class="field"
                required
            /></label>
          </div>
        </form>

        <form
          ref="startupForm"
          class="runtime-console"
          novalidate
          @submit.prevent="saveStartupSettings"
        >
          <header>
            <div>
              <span class="console-dot" /><span class="console-dot" /><span class="console-dot" />
            </div>
            <small>HTTP 启动设置</small>
          </header>
          <div v-if="startupSettings" class="console-grid">
            <label v-for="field in startupFields" :key="field.key">
              <span class="console-label">{{ field.label }}</span>
              <span class="console-field" :class="{ locked: lockedFields.has(field.key) }">
                <input
                  v-model="startupDraft[field.key]"
                  class="console-input"
                  :aria-label="field.label"
                  :aria-description="
                    lockedFields.has(field.key) ? '由启动代码指定，无法在后台修改' : undefined
                  "
                  :title="lockedFields.has(field.key) ? '由启动代码指定' : undefined"
                  :type="field.type"
                  :min="field.type === 'number' ? 1 : undefined"
                  :max="field.max"
                  :disabled="startupBusy || lockedFields.has(field.key)"
                  required
                />
                <Icon v-if="lockedFields.has(field.key)" name="lock" />
              </span>
            </label>
          </div>
          <footer class="subsection-heading">
            <div class="heading-copy">
              <strong>管理后台</strong>
              <UiDescription role="status">{{ startupDescription }}</UiDescription>
            </div>
            <div class="button-row console-actions">
              <UiButton v-if="startupNeedsReload" :busy="startupBusy" @click="loadStartupSettings">
                重新读取
              </UiButton>
              <UiButton
                v-else
                type="submit"
                :busy="startupBusy"
                :disabled="!startupSettings || !Object.keys(startupPatch).length"
              >
                保存配置
              </UiButton>
              <UiButton variant="danger" :busy="closingManagement" @click="disableManagement">
                关闭后台
              </UiButton>
            </div>
          </footer>
        </form>
      </div>

      <ConfigurationManagement @changed="syncWorkspace" />
    </div>

    <ModalFrame
      v-if="keyOpen"
      title="修改管理员 Key"
      description="保存后旧 Key 立即失效，当前工作台会退出登录。"
      @dismiss="keyOpen = false"
    >
      <form class="admin-key-form" novalidate @submit.prevent="updateAdminKey">
        <label
          ><span>新的管理员 Key<RequiredMark /></span>
          <input
            v-model="newAdminKey"
            class="field"
            type="password"
            minlength="16"
            autocomplete="new-password"
            required
          />
          <small>至少 16 个字符</small>
        </label>
        <label
          ><span>再次输入<RequiredMark /></span>
          <input
            v-model="confirmAdminKey"
            class="field"
            type="password"
            minlength="16"
            autocomplete="new-password"
            required
          />
        </label>
        <div class="dialog-actions">
          <UiButton variant="secondary" @click="keyOpen = false">取消</UiButton>
          <UiButton variant="danger" type="submit" :busy="keyBusy">保存并退出</UiButton>
        </div>
      </form>
    </ModalFrame>
  </div>
</template>
