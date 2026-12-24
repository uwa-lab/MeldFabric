<script setup>
import { ref } from "vue";
import { post } from "../api.js";
import { notify, state } from "../store.js";
import ModalFrame from "./ModalFrame.vue";
import ConfigurationSummary from "./ConfigurationSummary.vue";
import EndpointImpact from "./EndpointImpact.vue";
import ToggleSwitch from "./ToggleSwitch.vue";

const emit = defineEmits(["dismiss", "imported"]);
const file = ref(null);
const key = ref("");
const preview = ref(null);
const busy = ref("");
const snapshot = ref(true);
const confirmed = ref(false);
const generation = state.config.config_generation;
const digest = state.features.code_catalog_digest;
let payload = null;

async function inspectFile() {
  if (busy.value || !file.value || !key.value.trim()) return;
  busy.value = "preview";
  try {
    payload = {
      package: await file.value.text(),
      key: key.value.trim(),
      expected_generation: generation,
    };
    preview.value = await post("/admin/config/import/preview", payload);
    confirmed.value = false;
  } catch (error) {
    notify(error.message, true);
  } finally {
    busy.value = "";
  }
}

async function save(apply) {
  if (busy.value) return;
  busy.value = apply ? "apply" : "save";
  try {
    const result = await post("/admin/config/import", {
      ...payload,
      expected_catalog_digest: digest,
      snapshot_before: snapshot.value,
      apply,
      confirmation: apply ? preview.value.impact.confirmation : null,
    });
    emit("imported", result);
  } catch (error) {
    const updated = error.body?.error?.details?.impact;
    if (updated) {
      preview.value.impact = updated;
      confirmed.value = false;
    }
    notify(error.message, true);
  } finally {
    busy.value = "";
  }
}
</script>

<template>
  <ModalFrame
    class="transfer-dialog"
    title="导入配置"
    :description="
      preview
        ? '导入会整体替换最新配置。仅保存时，线上服务与访问 Key 保持不变。'
        : '选择加密配置包，解密后可预览资源和发布端点的变化。'
    "
    :dismissible="!busy"
    :show-close="!busy"
    @dismiss="$emit('dismiss')"
  >
    <form v-show="!preview" class="transfer-form" id="config-import" @submit.prevent="inspectFile">
      <label class="transfer-field"
        ><span>配置文件<RequiredMark /></span>
        <input type="file" required accept=".mfc" @change="file = $event.target.files[0]" />
      </label>
      <label class="transfer-field"
        ><span>解密密钥<RequiredMark /></span>
        <input
          type="password"
          class="field"
          required
          autocomplete="off"
          v-model="key"
          placeholder="输入导出时生成的密钥"
        />
      </label>
    </form>
    <div v-if="preview" class="transfer-form">
      <ConfigurationSummary :summary="preview.summary">
        <template #footer>
          <span>MeldFabric {{ preview.version }}</span>
          <time :datetime="preview.exported_at">
            导出于 {{ new Date(preview.exported_at).toLocaleString() }}
          </time>
        </template>
      </ConfigurationSummary>
      <EndpointImpact :impact="preview.impact" />
      <div v-if="preview.has_draft" class="snapshot-notices">
        导入将覆盖未应用的修改，运行配置快照不包含这些修改。如需保留，请先导出。
      </div>
      <ToggleSwitch v-model="snapshot" label="导入前为当前运行配置创建快照" :disabled="!!busy" />
      <ToggleSwitch
        v-if="preview.impact.confirmation"
        v-model="confirmed"
        label="我已了解应用更新对端点和 Key 的影响"
        :disabled="!!busy"
      />
    </div>
    <template #footer="{ dismiss }">
      <template v-if="preview">
        <UiButton variant="ghost" :disabled="!!busy" @click="preview = null">上一步</UiButton>
        <UiButton :busy="busy === 'save'" :disabled="!!busy" @click="save(false)">仅保存</UiButton>
        <UiButton
          variant="primary"
          :busy="busy === 'apply'"
          :disabled="!!busy || (!!preview.impact.confirmation && !confirmed)"
          @click="save(true)"
          >导入并应用</UiButton
        >
      </template>
      <template v-else>
        <UiButton :disabled="!!busy" @click="dismiss()">取消</UiButton>
        <UiButton
          type="submit"
          form="config-import"
          variant="primary"
          :busy="!!busy"
          :disabled="!file || !key.trim()"
          >预览配置</UiButton
        >
      </template>
    </template>
  </ModalFrame>
</template>
