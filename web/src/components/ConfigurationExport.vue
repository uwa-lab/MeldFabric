<script setup>
import { computed, ref } from "vue";
import { allRoots, configurationSelection } from "../domain/transfer.js";
import { api, post } from "../api.js";
import { notify } from "../store.js";
import ModalFrame from "./ModalFrame.vue";
import ConfigurationVersions from "./ConfigurationVersions.vue";
import ConfigurationPicker from "./ConfigurationPicker.vue";
import TechnicalId from "./TechnicalId.vue";

defineEmits(["dismiss"]);
const tab = ref("generations");
const generation = ref(null);
const roots = ref([]);
const summary = ref(null);
const status = computed(() => configurationSelection(summary.value, roots.value));
const previewFailed = ref(false);
const adminKey = ref("");
const exporting = ref(false);
const result = ref(null);
let selection = 0;

async function choose(revision, sourceTab) {
  const current = ++selection;
  generation.value = revision;
  tab.value = sourceTab;
  roots.value = [];
  summary.value = null;
  previewFailed.value = false;
  if (!revision) return;
  try {
    const data = await api(`/admin/config/generations/${revision}/summary`);
    if (selection === current) {
      summary.value = data;
      roots.value = allRoots(data);
    }
  } catch (error) {
    if (selection === current) {
      previewFailed.value = true;
      notify(error.message, true);
    }
  }
}

function download() {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob([result.value.package], { type: "application/octet-stream" }),
  );
  link.download = result.value.filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

async function runExport() {
  if (exporting.value || !summary.value || !adminKey.value) return;
  exporting.value = true;
  try {
    result.value = await post("/admin/config/export", {
      generation: summary.value.generation,
      admin_key: adminKey.value,
      selection: roots.value,
    });
    download();
  } catch (error) {
    notify(error.message, true);
  } finally {
    adminKey.value = "";
    exporting.value = false;
  }
}
</script>
<template>
  <ModalFrame
    class="transfer-dialog"
    :title="result ? '保存解密密钥' : '导出配置'"
    :description="
      result
        ? '密钥仅在本次导出时显示，请与配置文件分开保管。'
        : '配置包包含外部服务凭证，不含本系统签发的访问 Key。'
    "
    :dismissible="!exporting"
    :show-close="!exporting"
    @dismiss="$emit('dismiss')"
  >
    <div v-if="result" class="transfer-form">
      <div class="transfer-title">
        <strong>{{ result.filename }}</strong
        ><UiButton variant="ghost" @click="download">重新下载</UiButton>
      </div>
      <TechnicalId label="解密密钥" :value="result.key" />
    </div>
    <form v-else class="transfer-form" id="config-export" @submit.prevent="runExport">
      <div class="transfer-selector">
        <ConfigurationVersions :disabled="exporting" @select="choose" />
        <ConfigurationPicker
          v-if="summary"
          v-model="roots"
          :status="status"
          :disabled="exporting"
        />
        <div v-else class="summary-placeholder" role="status">
          <UiButton v-if="previewFailed" @click="choose(generation, tab)">重新读取</UiButton>
          <UiDescription v-else>{{
            generation ? "正在读取配置…" : "暂无可预览的配置"
          }}</UiDescription>
        </div>
      </div>
      <UiDescription v-if="tab === 'snapshots'"
        >仅导出快照中的配置和外部服务凭证。管理员 Key、端点授权和 HTTP
        启动设置留在本工作空间。</UiDescription
      >
      <label class="transfer-field"
        ><span>管理员 Key<RequiredMark /></span>
        <input
          type="password"
          class="field"
          autocomplete="off"
          v-model="adminKey"
          required
          placeholder="验证身份后下载加密配置包"
        />
      </label>
    </form>
    <template #footer="{ dismiss }">
      <UiButton v-if="result" variant="primary" @click="dismiss()">完成</UiButton>
      <template v-else>
        <UiButton :disabled="exporting" @click="dismiss()">取消</UiButton>
        <UiButton
          variant="primary"
          type="submit"
          form="config-export"
          :busy="exporting"
          :disabled="!summary || !roots.length || !adminKey"
          >导出并下载</UiButton
        >
      </template>
    </template>
  </ModalFrame>
</template>
