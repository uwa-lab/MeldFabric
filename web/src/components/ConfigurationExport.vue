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
const generation = ref(null);
const roots = ref([]);
const summary = ref(null);
const status = computed(() => summary.value && configurationSelection(summary.value, roots.value));
const preview = ref("loading");
const adminKey = ref("");
const exporting = ref(false);
const result = ref(null);
const canExport = computed(
  () => preview.value === "ready" && roots.value.length > 0 && !!adminKey.value,
);
let selection = 0;

async function choose(revision) {
  if (revision && revision === generation.value && preview.value !== "error") return;
  const current = ++selection;
  generation.value = revision;
  if (!revision) {
    preview.value = "empty";
    summary.value = null;
    roots.value = [];
    return;
  }
  preview.value = "loading";
  try {
    const data = await api(`/admin/config/generations/${revision}/summary`);
    if (selection === current) {
      summary.value = data;
      roots.value = allRoots(data);
      preview.value = "ready";
    }
  } catch (error) {
    if (selection === current) {
      preview.value = "error";
      summary.value = null;
      roots.value = [];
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
  if (exporting.value || !canExport.value) return;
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
    :class="{ 'transfer-wide': !result }"
    :title="result ? '保存解密密钥' : '导出配置'"
    :description="
      result
        ? '密钥仅在本次导出时显示，请与配置文件分开保管。'
        : '配置包包含外部服务凭证，不含管理员 Key、端点授权和 HTTP 启动设置。'
    "
    :dismissible="!exporting"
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
          v-model="roots"
          :status="status"
          :loading="preview === 'loading'"
          :disabled="exporting"
        >
          <template #placeholder>
            <UiButton v-if="preview === 'error'" @click="choose(generation)">重新读取</UiButton>
            <UiDescription v-else>{{
              preview === "loading" ? "正在读取配置…" : "暂无可预览的配置"
            }}</UiDescription>
          </template>
        </ConfigurationPicker>
      </div>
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
          :disabled="!canExport"
          >导出并下载</UiButton
        >
      </template>
    </template>
  </ModalFrame>
</template>
