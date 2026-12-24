<script setup>
import { onMounted, ref, computed } from "vue";
import { api, post } from "../api.js";
import { notify } from "../store.js";
import ModalFrame from "./ModalFrame.vue";
import ConfigurationSummary from "./ConfigurationSummary.vue";
import TechnicalId from "./TechnicalId.vue";

defineEmits(["dismiss"]);
const tab = ref("generations");
const history = ref(null);
const snapshots = ref([]);
const loading = ref(false);
const selected = ref(null);
const summary = ref(null);
const previewFailed = ref(false);
const adminKey = ref("");
const exporting = ref(false);
const result = ref(null);
const versions = computed(() =>
  tab.value === "snapshots" ? snapshots.value : history.value?.items || [],
);
let selection = 0;

async function choose(item) {
  const current = ++selection;
  selected.value = item;
  summary.value = null;
  previewFailed.value = false;
  if (!item) return;
  try {
    const revision = item.source_generation ?? item.generation;
    const data = await api(`/admin/config/generations/${revision}/summary`);
    if (selection === current) summary.value = data;
  } catch (error) {
    if (selection === current) {
      previewFailed.value = true;
      notify(error.message, true);
    }
  }
}

function switchTab(next) {
  tab.value = next;
  const current = versions.value.find(
    (item) => item.generation === history.value?.active_generation,
  );
  choose(current || versions.value[0]);
}

async function loadVersions(more = false) {
  loading.value = true;
  try {
    if (more) {
      const page = await api(
        `/admin/config/generations?before=${history.value.items.at(-1).generation}`,
      );
      history.value.items.push(...page.items);
      history.value.has_more = page.has_more;
    } else {
      const [generations, saved] = await Promise.all([
        api("/admin/config/generations"),
        api("/admin/config/snapshots"),
      ]);
      history.value = generations;
      snapshots.value = saved.items;
      switchTab("generations");
    }
  } catch (error) {
    notify(error.message, true);
  } finally {
    loading.value = false;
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
    });
    download();
  } catch (error) {
    notify(error.message, true);
  } finally {
    adminKey.value = "";
    exporting.value = false;
  }
}

onMounted(() => loadVersions());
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
        <div>
          <div class="target-switch">
            <button
              type="button"
              v-for="(name, key) in { generations: '配置版本', snapshots: '工作空间快照' }"
              :key="key"
              :class="{ active: tab === key }"
              :aria-pressed="tab === key"
              :disabled="!history || exporting"
              @click="switchTab(key)"
            >
              {{ name }}
            </button>
          </div>
          <div class="transfer-versions">
            <button
              v-for="item in versions"
              type="button"
              :key="item.id || item.generation"
              :aria-pressed="selected === item"
              :disabled="exporting"
              @click="choose(item)"
            >
              <span v-if="item.version" :title="item.label"
                >v{{ item.version }} · {{ item.label || "未命名快照" }}</span
              >
              <span v-else
                >#{{ item.generation }}
                <small v-if="item.generation === history.active_generation" class="live"
                  >运行中</small
                >
                <small v-if="item.generation === history.latest_generation">最新</small>
              </span>
              <time>{{ new Date(item.created_at).toLocaleString() }}</time>
            </button>
            <UiButton
              v-if="tab === 'generations' && history?.has_more"
              variant="ghost"
              :busy="loading"
              @click="loadVersions(true)"
              >加载更早版本</UiButton
            >
            <UiDescription v-if="!versions.length">{{
              loading ? "正在读取…" : "暂无工作空间快照"
            }}</UiDescription>
          </div>
        </div>
        <ConfigurationSummary :summary="summary">
          <div class="summary-placeholder" role="status">
            <UiButton
              v-if="previewFailed || (!history && !loading)"
              @click="previewFailed ? choose(selected) : loadVersions()"
              >重新读取</UiButton
            >
            <UiDescription v-else>{{
              selected || loading ? "正在读取配置…" : "暂无可预览的配置"
            }}</UiDescription>
          </div>
        </ConfigurationSummary>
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
          :disabled="!summary || !adminKey"
          >导出并下载</UiButton
        >
      </template>
    </template>
  </ModalFrame>
</template>
