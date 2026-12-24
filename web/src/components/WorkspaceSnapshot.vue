<script setup>
import { computed, onMounted, ref } from "vue";
import { api, post } from "../api.js";
import { labels } from "../domain/metadata.js";
import { logout, notify } from "../store.js";
import ConfigurationSummary from "./ConfigurationSummary.vue";
import Disclosure from "./Disclosure.vue";
import ModalFrame from "./ModalFrame.vue";
import ToggleSwitch from "./ToggleSwitch.vue";

const props = defineProps({ snapshot: Object, restore: Boolean });
const emit = defineEmits(["dismiss", "created", "restored"]);
const creating = !props.snapshot;
const restoring = ref(props.restore);
const preview = ref(null);
const loading = ref(true);
const busy = ref(false);
const before = ref(true);
const restoreAdmin = ref(false);
const currentKey = ref("");
const snapshotKey = ref("");
const label = ref("");
const note = ref("");
const base = "/admin/config/snapshots";
const title = computed(() =>
  creating
    ? "创建备份"
    : (restoring.value ? "恢复备份" : "系统备份") + " v" + props.snapshot.version,
);
const description = computed(() => {
  if (creating) return "记录已应用的配置、端点授权、管理员凭证和已保存的 HTTP 启动设置。";
  if (restoring.value) return "确认后立即应用。会话和长期记忆保持不变。";
  return [
    props.snapshot.label || "未命名备份",
    new Date(props.snapshot.created_at).toLocaleString(),
  ].join(" · ");
});
const kinds = { agent_api: "API Key", remote_access: "A2A Key" };
const actions = {
  enable: "重新启用",
  disable: "停用",
  detach: "随端点移除",
  revoked: "已撤销，保持失效",
  expired: "已过期，保持失效",
};
const edits = { added: "新增", removed: "移除", changed: "修改" };
const summary = computed(() => {
  if (!preview.value) return null;
  const { summary, grants, http } = preview.value;
  const groups = { ...summary.groups };
  for (const [kind, name] of Object.entries(kinds)) {
    const rows = grants
      .filter((grant) => grant.kind === kind)
      .map((grant) => ({
        name: grant.endpoint + " · " + grant.prefix + "…",
        detail: [
          grant.scopes.join(", "),
          grant.expires_at ? "到期 " + new Date(grant.expires_at).toLocaleString() : "长期有效",
        ]
          .filter(Boolean)
          .join(" · "),
        enabled: grant.status === "active",
      }));
    if (rows.length) groups[name] = rows;
  }
  if (http)
    groups["HTTP 启动设置"] = Object.entries(http).map(([key, value]) => ({
      name: key.toUpperCase(),
      detail: String(value),
      enabled: true,
    }));
  return { ...summary, groups };
});
const changes = computed(() => {
  const impact = preview.value.impact;
  const rows = [];
  for (const [group, diff] of Object.entries(impact.resources)) {
    for (const [action, names] of Object.entries(diff)) {
      if (names.length)
        rows.push({
          label: labels[group] || group,
          detail: edits[action] + " " + names.length + " 项",
          names,
        });
    }
  }
  for (const [kind, title] of Object.entries(kinds)) {
    for (const [action, text] of Object.entries(actions)) {
      const names = impact.keys
        .filter((item) => item.kind === kind && item.action === action)
        .map((item) => item.endpoint + " · " + item.prefix + "…");
      if (names.length) rows.push({ label: title, detail: text + " · " + names.length, names });
    }
  }
  return rows;
});

async function readPreview() {
  loading.value = true;
  restoreAdmin.value = false;
  snapshotKey.value = currentKey.value = "";
  try {
    preview.value = await api(base + "/" + (creating ? "preview" : props.snapshot.version));
  } catch (error) {
    preview.value = null;
    notify(error.message, true);
  } finally {
    loading.value = false;
  }
}
async function submit() {
  if (busy.value || loading.value || !preview.value) return;
  busy.value = true;
  const expected = {
    expected_generation: preview.value.latest_generation,
    confirmation: preview.value.confirmation,
  };
  try {
    if (creating) {
      const result = await post(base, {
        ...expected,
        label: label.value.trim() || null,
        note: note.value.trim() || null,
      });
      emit("created", result);
    } else if (restoring.value) {
      const result = await post(base + "/" + props.snapshot.version + "/restore", {
        ...expected,
        confirm: true,
        expected_catalog_digest: preview.value.code_catalog_digest,
        snapshot_before: before.value,
        ...(restoreAdmin.value
          ? {
              restore_admin: true,
              current_admin_key: currentKey.value,
              snapshot_admin_key: snapshotKey.value,
            }
          : {}),
      });
      if (result.admin_restored) logout();
      emit("restored", result);
    }
  } catch (error) {
    notify(error.message, true);
    if (error.status === 409) await readPreview();
  } finally {
    busy.value = false;
  }
}
onMounted(readPreview);
</script>

<template>
  <ModalFrame
    class="transfer-dialog"
    :title="title"
    :description="description"
    :dismissible="!busy"
    @dismiss="$emit('dismiss')"
  >
    <form id="snapshot-form" class="transfer-form" :aria-busy="loading" @submit.prevent="submit">
      <div v-if="creating" class="snapshot-fields">
        <label class="transfer-field"
          >备份名称<input
            class="field"
            v-model="label"
            maxlength="256"
            placeholder="例如，发布前的稳定版本"
        /></label>
        <label class="transfer-field"
          >备注<input class="field" v-model="note" maxlength="4000" placeholder="可选"
        /></label>
      </div>
      <UiDescription v-else-if="!restoring && snapshot.note" class="snapshot-note">{{
        snapshot.note
      }}</UiDescription>
      <div
        class="snapshot-notices"
        v-if="
          preview &&
          (preview.legacy ||
            preview.registration_issues ||
            ((creating || restoring) && preview.active_generation !== preview.latest_generation))
        "
      >
        <div v-if="preview.legacy">旧版备份只记录了配置。不会恢复历史 Key 或 HTTP 启动设置。</div>
        <div v-if="preview.registration_issues">
          当前代码与备份有 {{ preview.registration_issues }} 项差异，失效的注册项不会加载。
        </div>
        <div
          v-if="(creating || restoring) && preview.active_generation !== preview.latest_generation"
        >
          <template v-if="creating"
            >最新配置 #{{ preview.latest_generation }} 尚未应用，本次只保存运行配置 #{{
              preview.active_generation
            }}。</template
          >
          <template v-else
            >未应用的配置 #{{ preview.latest_generation }} 将被覆盖，可先导出。</template
          >
        </div>
      </div>
      <Disclosure v-if="restoring" class="snapshot-target">
        <template #title>
          <strong>备份明细</strong>
          <span>{{ snapshot.label || summary?.workspace }}</span>
          <span>配置 #{{ snapshot.source_generation }}</span>
        </template>
        <ConfigurationSummary v-if="summary" :summary="summary" />
      </Disclosure>
      <ConfigurationSummary v-else :summary="summary" class="backup-details">
        <div class="summary-placeholder" role="status">
          <UiDescription v-if="loading">正在读取备份信息…</UiDescription>
          <UiButton v-else @click="readPreview">重新读取</UiButton>
        </div>
        <template #footer>
          <span v-if="preview.has_admin">含管理员凭证</span>
          <span v-if="preview.version">MeldFabric {{ preview.version }}</span>
        </template>
      </ConfigurationSummary>
      <template v-if="restoring">
        <section class="snapshot-impact">
          <strong>恢复影响</strong>
          <UiDescription v-if="!preview && loading" role="status">正在读取恢复影响…</UiDescription>
          <UiButton v-else-if="!preview" @click="readPreview">重新读取</UiButton>
          <template v-else>
            <UiDescription
              v-if="
                !changes.length &&
                !preview.impact.workspace_changed &&
                !preview.impact.runtime_changed
              "
              >工作空间、资源及端点授权无变化。</UiDescription
            >
            <UiDescription v-if="preview.impact.workspace_changed"
              >工作空间名称或时区将恢复为备份中的设置。</UiDescription
            >
            <UiDescription v-if="preview.impact.runtime_changed"
              >运行时设置将恢复为备份中的值。</UiDescription
            >
            <Disclosure v-for="row in changes" :key="row.label + row.detail">
              <template #title
                ><span>{{ row.label }}</span
                ><span>{{ row.detail }}</span></template
              >
              <ul class="summary-items">
                <li v-for="(name, index) in row.names" :key="index">{{ name }}</li>
              </ul>
            </Disclosure>
            <UiDescription v-if="preview.impact.http_changed"
              >HTTP 启动设置将在重启后生效，代码指定的参数仍然优先。</UiDescription
            >
          </template>
        </section>
        <ToggleSwitch
          v-model="before"
          :disabled="busy || !preview"
          label="恢复前备份当前运行配置"
        />
        <template v-if="preview?.impact.admin_changed">
          <ToggleSwitch v-model="restoreAdmin" :disabled="busy" label="同时恢复管理员 Key" />
          <div v-if="restoreAdmin" class="snapshot-fields">
            <label class="transfer-field"
              ><span>当前管理员 Key<RequiredMark /></span>
              <input v-model="currentKey" class="field" type="password" required autocomplete="off"
            /></label>
            <label class="transfer-field"
              ><span>备份时的管理员 Key<RequiredMark /></span>
              <input
                v-model="snapshotKey"
                class="field"
                type="password"
                required
                autocomplete="off"
            /></label>
          </div>
          <UiDescription v-if="restoreAdmin"
            >恢复后将退出登录，请使用备份时的管理员 Key 重新登录。</UiDescription
          >
        </template>
      </template>
    </form>
    <template #footer="{ dismiss }">
      <UiButton :disabled="busy" @click="dismiss()">取消</UiButton>
      <UiButton
        v-if="creating || restoring"
        form="snapshot-form"
        type="submit"
        :variant="restoring ? 'danger' : 'primary'"
        :busy="busy"
        :disabled="loading || !preview || (restoreAdmin && (!currentKey || !snapshotKey))"
        >{{ creating ? "创建备份" : "确认恢复并应用" }}</UiButton
      >
      <UiButton v-else variant="primary" :disabled="loading || !preview" @click="restoring = true"
        >恢复此备份</UiButton
      >
    </template>
  </ModalFrame>
</template>
