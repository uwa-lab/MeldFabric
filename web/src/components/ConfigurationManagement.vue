<script setup>
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api } from "../api.js";
import { confirmAction } from "../dialogs.js";
import { notify, refreshAfterMutation, state } from "../store.js";
import ConfigurationExport from "./ConfigurationExport.vue";
import ConfigurationImport from "./ConfigurationImport.vue";
import Icon from "./Icon.vue";
import WorkspaceSnapshot from "./WorkspaceSnapshot.vue";

const emit = defineEmits(["changed"]);
const router = useRouter();
const path = "/admin/config/snapshots";
const backups = ref([]);
const loading = ref(false);
const failed = ref(false);
const dialog = ref(null);
const actions = computed(() => [
  {
    id: "backup",
    icon: "backup",
    title: "创建备份",
    detail: `运行配置 #${state.configStatus.active_generation} 与授权`,
  },
  { id: "import", icon: "upload", title: "导入配置", detail: "合并或覆盖本地配置" },
  { id: "export", icon: "download", title: "导出配置", detail: "选取配置，下载加密文件" },
]);

async function loadBackups() {
  loading.value = true;
  try {
    backups.value = (await api(path)).items;
    failed.value = false;
  } catch (error) {
    failed.value = true;
    notify(error.message, true);
  } finally {
    loading.value = false;
  }
}

async function created(item) {
  dialog.value = null;
  notify(`已为运行配置 #${item.source_generation} 创建备份 v${item.version}`);
  await loadBackups();
}

async function changed(result) {
  const restored = dialog.value.id === "backup";
  dialog.value = null;
  if (result.admin_restored) {
    await router.replace("/");
    return;
  }
  await refreshAfterMutation(
    restored ? "备份已恢复并应用" : result.applied ? "配置已导入并应用" : "配置已导入并保存",
  );
  if (result.apply_error) notify("应用更新失败，已保留导入的配置。\n" + result.apply_error, true);
  emit("changed", restored);
  await loadBackups();
}

async function remove(item) {
  const confirmed = await confirmAction(
    `将删除备份 v${item.version}${item.label ? "「" + item.label + "」" : ""}，此操作无法撤销。`,
    { title: "删除备份？", confirmText: "删除", danger: true },
  );
  if (!confirmed) return;
  try {
    await api(`${path}/${item.version}`, { method: "DELETE" });
    notify(`备份 v${item.version} 已删除`);
    await loadBackups();
  } catch (error) {
    notify(error.message, true);
  }
}
onMounted(loadBackups);
</script>

<template>
  <section class="configuration-management" aria-label="系统配置管理">
    <h2>系统配置管理</h2>
    <div class="configuration-actions">
      <button
        v-for="action in actions"
        :key="action.id"
        type="button"
        :aria-label="action.title"
        @click="dialog = { id: action.id }"
      >
        <Icon :name="action.icon" />
        <span>
          <strong>{{ action.title }}</strong>
          <small>{{ action.detail }}</small>
        </span>
        <Icon name="arrowRight" />
      </button>
    </div>
    <section class="backup-history" :aria-busy="loading" aria-label="备份记录">
      <header>
        <h3>备份记录</h3>
        <span v-if="!failed && backups.length">{{ backups.length }}</span>
        <UiButton v-if="failed" :busy="loading" @click="loadBackups">重新读取</UiButton>
      </header>
      <div v-if="backups.length" class="backup-list">
        <article v-for="item in backups" :key="item.version">
          <span class="backup-version">v{{ item.version }}</span>
          <div class="backup-name">
            <strong :title="item.label">{{ item.label || "未命名备份" }}</strong>
            <small v-if="item.note" :title="item.note">{{ item.note }}</small>
          </div>
          <span class="backup-source"
            >配置 #{{ item.source_generation }}{{ item.legacy ? " · 旧版" : "" }}</span
          >
          <time :datetime="item.created_at" :title="new Date(item.created_at).toLocaleString()">{{
            new Date(item.created_at).toLocaleString("zh-CN", {
              dateStyle: "short",
              timeStyle: "short",
            })
          }}</time>
          <div class="button-row">
            <UiButton variant="ghost" @click="dialog = { id: 'backup', item }">查看</UiButton>
            <UiButton @click="dialog = { id: 'backup', item, restore: true }">恢复</UiButton>
            <UiButton variant="danger" @click="remove(item)">删除</UiButton>
          </div>
        </article>
      </div>
      <UiDescription v-else role="status">{{
        loading ? "正在读取备份…" : failed ? "未能读取备份记录" : "暂无备份"
      }}</UiDescription>
    </section>
  </section>

  <WorkspaceSnapshot
    v-if="dialog?.id === 'backup'"
    :snapshot="dialog.item"
    :restore="dialog.restore"
    @dismiss="dialog = null"
    @created="created"
    @restored="changed"
  />
  <ConfigurationExport v-if="dialog?.id === 'export'" @dismiss="dialog = null" />
  <ConfigurationImport
    v-if="dialog?.id === 'import'"
    @dismiss="dialog = null"
    @imported="changed"
  />
</template>
