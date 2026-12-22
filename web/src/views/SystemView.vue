<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { api, post } from "../api.js";
import { logout, notify, refreshAfterMutation, state } from "../store.js";
import { confirmAction } from "../dialogs.js";
import { validateFields } from "../formValidation.js";
import StructuredSettings from "../components/StructuredSettings.vue";
import ModalFrame from "../components/ModalFrame.vue";
import SelectControl from "../components/SelectControl.vue";
import SettingRow from "../components/SettingRow.vue";
import TechnicalId from "../components/TechnicalId.vue";
import ConfigurationModes from "../components/ConfigurationModes.vue";
import Icon from "../components/Icon.vue";
import PageHeadingCopy from "../components/PageHeadingCopy.vue";

const snapshots = ref([]);
const label = ref("");
const note = ref("");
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
const backupOpen = ref(false);
const backupBusy = ref(false);
const backupResult = ref(null);
const backupConfigurationMode = ref("basic");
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
    ? "启动设置待重启生效；后台关闭后，重启可恢复访问。"
    : "启动设置重启后生效；后台关闭后，重启可恢复访问。";
});
const backup = reactive({
  engine: "sqlite",
  url: "",
  options: {},
  admin_key: "",
  overwrite: false,
});
const backupOptionsSchema = computed(
  () =>
    state.features?.structured_schemas?.database_options?.[backup.engine] ||
    state.features?.structured_schemas?.json_object ||
    {},
);

async function loadSnapshots() {
  snapshots.value = (await api("/admin/config/snapshots")).items;
}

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

async function createSnapshot() {
  try {
    await post("/admin/config/snapshots", {
      label: label.value || null,
      note: note.value || null,
      expected_generation: state.config.config_generation,
    });
    label.value = "";
    note.value = "";
    notify("配置快照已创建");
    await loadSnapshots();
  } catch (error) {
    notify(error.message, true);
  }
}

async function restore(item) {
  if (
    !(await confirmAction(
      `恢复快照 v${item.version} 后会创建一条新的配置修订记录，管理员 Key 不受影响。`,
      { title: "恢复配置快照？", confirmText: "恢复", danger: true },
    ))
  )
    return;
  try {
    await post(`/admin/config/snapshots/${item.version}/restore`, {
      confirm: true,
      expected_generation: state.config.config_generation,
      expected_catalog_digest: state.features.code_catalog_digest,
    });
    location.reload();
  } catch (error) {
    notify(error.message, true);
  }
}

async function removeSnapshot(item) {
  if (
    !(await confirmAction(`删除配置快照 v${item.version}。此操作无法撤销。`, {
      title: "删除配置快照？",
      confirmText: "删除",
      danger: true,
    }))
  )
    return;
  try {
    await api(`/admin/config/snapshots/${item.version}`, { method: "DELETE" });
    notify(`快照 v${item.version} 已删除`);
    await loadSnapshots();
  } catch (error) {
    notify(error.message, true);
  }
}

function openBackup() {
  Object.assign(backup, {
    engine: "sqlite",
    url: "",
    options: {},
    admin_key: "",
    overwrite: false,
  });
  backupResult.value = null;
  backupConfigurationMode.value = "basic";
  backupOpen.value = true;
}

async function runBackup(event) {
  if (backupBusy.value || !(await validateFields(event.currentTarget))) return;
  backupBusy.value = true;
  try {
    backupResult.value = await post("/admin/system/backups", backup);
    backup.admin_key = "";
    notify("数据库导出完成");
  } catch (error) {
    notify(error.message, true);
  } finally {
    backupBusy.value = false;
  }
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

const databasePath = "/admin/system/database";
const databaseTargets = [
  { key: "system_db", label: "系统库" },
  { key: "agent_db", label: "Agent 存储库" },
];
const databaseSettings = ref(null);
const databaseBusy = ref("");

async function loadDatabase() {
  databaseBusy.value = "load";
  try {
    databaseSettings.value = await api(databasePath);
  } catch (error) {
    notify(error.message, true);
  } finally {
    databaseBusy.value = "";
  }
}

async function testDatabaseConnection({ key, label }) {
  if (databaseBusy.value) return;
  databaseBusy.value = key;
  try {
    const result = await post(`${databasePath}/test`, { target: key });
    notify(
      result.reachable ? `${label}连接正常` : `${label}连接失败（${result.error}）`,
      !result.reachable,
    );
  } catch (error) {
    notify(error.message, true);
  } finally {
    databaseBusy.value = "";
  }
}

onMounted(async () => {
  try {
    await Promise.all([loadSnapshots(), loadStartupSettings(), loadDatabase()]);
  } catch (error) {
    notify(error.message, true);
  }
});
</script>

<template>
  <div class="route-view">
    <div class="page system-page">
      <section class="management-hero">
        <PageHeadingCopy
          eyebrow="SYSTEM CONTROL"
          :title="systemDraft.workspace.name"
          description="管理工作空间、服务启动设置、配置快照与数据库导出。"
        />
        <UiButton variant="primary" :busy="savingSystem" @click="saveSystem">保存工作空间</UiButton>
      </section>

      <div class="system-config-grid">
        <form ref="systemForm" class="workspace-card" novalidate @submit.prevent="saveSystem">
          <header>
            <div>
              <h2>工作空间</h2>
            </div>
          </header>
          <div class="workspace-fields">
            <TechnicalId label="Workspace ID" :value="systemDraft.workspace.id" />
            <label
              ><span>工作空间名称<RequiredMark /></span
              ><input v-model="systemDraft.workspace.name" class="field" required
            /></label>
            <label
              >时区<input v-model="systemDraft.workspace.timezone" class="field" required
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
                  :readonly="lockedFields.has(field.key)"
                  :disabled="startupBusy"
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

      <section id="database" class="workspace-card">
        <header>
          <div>
            <h2>数据库</h2>
            <UiDescription>连接由部署配置指定，修改后重启生效。</UiDescription>
          </div>
        </header>
        <div v-if="databaseSettings" class="workspace-fields">
          <div class="settings-group">
            <SettingRow
              v-if="databaseSettings.service"
              :title="databaseSettings.service.engine === 'sqlite' ? '状态目录' : '数据库服务'"
            >
              <code>{{ databaseSettings.service.address }}</code>
            </SettingRow>
            <SettingRow
              v-for="target in databaseTargets"
              :key="target.key"
              :title="target.label"
              :description="databaseSettings[target.key].address"
            >
              <code>{{ databaseSettings[target.key].name }}</code>
            </SettingRow>
          </div>
          <div class="action-strip">
            <UiButton
              v-for="target in databaseTargets"
              :key="target.key"
              type="button"
              variant="secondary"
              :busy="databaseBusy === target.key"
              :disabled="Boolean(databaseBusy)"
              @click="testDatabaseConnection(target)"
              >测试{{ target.label }}连接</UiButton
            >
          </div>
        </div>
        <UiButton v-else variant="secondary" :busy="databaseBusy === 'load'" @click="loadDatabase"
          >读取数据库设置</UiButton
        >
      </section>

      <section class="snapshot-workbench">
        <header>
          <div>
            <p class="eyebrow">CONFIG HISTORY</p>
            <h2>配置快照</h2>
            <UiDescription>创建快照时分配版本号，保存配置时版本号不变。</UiDescription>
          </div>
          <div class="snapshot-composer">
            <input v-model="label" class="field" placeholder="快照名称" />
            <input v-model="note" class="field" placeholder="备注（可选）" />
            <UiButton variant="secondary" @click="createSnapshot">创建快照</UiButton>
          </div>
        </header>
        <div v-if="snapshots.length" class="snapshot-timeline">
          <article v-for="item in snapshots" :key="item.version">
            <div class="timeline-node">
              <span>v{{ item.version }}</span>
            </div>
            <div class="snapshot-copy">
              <strong>{{ item.label || "未命名快照" }}</strong>
              <small>{{ item.note || "没有备注" }}</small>
            </div>
            <time>{{ new Date(item.created_at).toLocaleString() }}</time>
            <div class="button-row">
              <UiButton variant="secondary" @click="restore(item)">恢复</UiButton
              ><UiButton variant="danger" @click="removeSnapshot(item)">删除</UiButton>
            </div>
          </article>
        </div>
        <p v-else class="empty-copy">还没有配置快照。</p>
      </section>

      <section class="system-actions">
        <article class="backup-action">
          <div>
            <h3>数据库导出</h3>
            <UiDescription>将配置历史、快照和加密凭据等系统数据导出到另一个数据库。</UiDescription>
          </div>
          <UiButton variant="secondary" @click="openBackup">导出数据库</UiButton>
        </article>
        <article class="key-action">
          <div>
            <h3>管理员 Key</h3>
          </div>
          <UiButton variant="danger" @click="openKeyEditor">修改 Key</UiButton>
        </article>
      </section>
    </div>

    <ModalFrame
      v-if="backupOpen"
      title="导出到其他数据库"
      description="填写目标数据库的连接信息。导出后，服务仍使用当前系统库。"
      @dismiss="backupOpen = false"
    >
      <form class="backup-form" novalidate @submit.prevent="runBackup">
        <ConfigurationModes v-model="backupConfigurationMode" advanced-label="连接选项">
          <template #basic>
            <SettingRow title="数据库类型"
              ><SelectControl
                v-model="backup.engine"
                :options="[
                  { value: 'sqlite', label: 'SQLite' },
                  { value: 'postgresql', label: 'PostgreSQL' },
                  { value: 'mysql', label: 'MySQL' },
                ]"
            /></SettingRow>
            <SettingRow title="连接 URL" required
              ><input
                v-model="backup.url"
                class="field control-wide"
                type="password"
                autocomplete="off"
                required
            /></SettingRow>
          </template>
          <template #advanced>
            <StructuredSettings
              v-model="backup.options"
              :schema="backupOptionsSchema"
              layout="dialog"
              headerless
            />
          </template>
        </ConfigurationModes>
        <SettingRow title="管理员 Key" required
          ><input
            v-model="backup.admin_key"
            class="field control-wide"
            type="password"
            autocomplete="current-password"
            required
        /></SettingRow>
        <SettingRow title="覆盖目标库中此工作空间的已有数据"
          ><ToggleSwitch v-model="backup.overwrite"
        /></SettingRow>
        <div v-if="backupResult" class="operation-result">
          <strong>导出数据已通过校验</strong>
          <dl>
            <dt>导出 ID</dt>
            <dd>{{ backupResult.backup_id }}</dd>
          </dl>
        </div>
        <div class="dialog-actions">
          <UiButton variant="secondary" @click="backupOpen = false">关闭</UiButton
          ><UiButton variant="primary" type="submit" :busy="backupBusy">开始导出</UiButton>
        </div>
      </form>
    </ModalFrame>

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
