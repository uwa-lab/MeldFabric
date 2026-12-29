<script setup>
import { computed, ref, useId, watch } from "vue";
import { post } from "../api.js";
import { notify, state } from "../store.js";
import { allRoots, configurationSelection } from "../domain/transfer.js";
import ImportFlow from "./ImportFlow.vue";
import Icon from "./Icon.vue";
import ModalFrame from "./ModalFrame.vue";
import ConfigurationVersions from "./ConfigurationVersions.vue";
import ConfigurationPicker from "./ConfigurationPicker.vue";
import TransferConflicts from "./TransferConflicts.vue";
import EndpointImpact from "./EndpointImpact.vue";
import ToggleSwitch from "./ToggleSwitch.vue";
import ImportReview from "./ImportReview.vue";

const emit = defineEmits(["dismiss", "imported"]);
const file = ref(null),
  key = ref(""),
  preview = ref(null),
  busy = ref("");
const step = ref("file"),
  strategy = ref("merge"),
  base = ref(null);
const roots = ref([]),
  resolutions = ref({});
const snapshot = ref(true),
  confirmed = ref(false);
const generation = state.config.config_generation;
const digest = state.features.code_catalog_digest;
let payload = null;

const modes = { merge: "合并导入", replace: "覆盖导入" };
const flowId = useId();
const status = computed(() => configurationSelection(preview.value.summary, roots.value));
const exportedAt = computed(() => new Date(preview.value.exported_at));
const subtitles = { conflicts: "处理冲突", review: "确认变更" };
const previous = computed(
  () =>
    ({
      select: "file",
      conflicts: "select",
      review: preview.value?.conflicts.length ? "conflicts" : "select",
    })[step.value],
);
const canReview = computed(
  () => roots.value.length && (strategy.value === "replace" || base.value),
);
watch([strategy, base, roots], () => {
  resolutions.value = {};
  if (preview.value) preview.value.issues = [];
});
function request() {
  return {
    ...payload,
    strategy: strategy.value,
    base_generation: strategy.value === "merge" ? base.value : null,
    selection: roots.value,
    resolutions: resolutions.value,
  };
}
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
    strategy.value = "merge";
    base.value = null;
    roots.value = allRoots(preview.value.summary);
    step.value = "select";
  } catch (error) {
    notify(error.message, true);
  } finally {
    busy.value = "";
  }
}
async function review() {
  if (busy.value || !canReview.value) return;
  const missing = preview.value.conflicts.find((item) => {
    const name = resolutions.value[item.id]?.name;
    return name !== undefined && !name.trim();
  });
  if (missing) {
    step.value = "conflicts";
    notify(`请为「${missing.incoming.name}」填写新名称`, true);
    return;
  }
  busy.value = "review";
  try {
    preview.value = await post("/admin/config/import/preview", request());
    confirmed.value = false;
    step.value = preview.value.ready
      ? "review"
      : preview.value.conflicts.length
        ? "conflicts"
        : "select";
  } catch (error) {
    notify(error.message, true);
  } finally {
    busy.value = "";
  }
}
async function save(apply) {
  if (busy.value || !preview.value.ready) return;
  busy.value = apply ? "apply" : "save";
  try {
    const result = await post("/admin/config/import", {
      ...request(),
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
    :class="{ 'transfer-wide': step !== 'file' }"
    title="导入配置"
    :description="subtitles[step]"
    :dismissible="!busy"
    @dismiss="$emit('dismiss')"
  >
    <form
      v-show="step === 'file'"
      class="transfer-form"
      id="config-import"
      @submit.prevent="inspectFile"
    >
      <label class="transfer-field"
        ><span>配置文件<RequiredMark /></span>
        <input
          type="file"
          required
          accept=".mfc"
          :disabled="!!busy"
          @change="file = $event.target.files[0]"
        />
      </label>
      <label class="transfer-field"
        ><span>解密密钥<RequiredMark /></span>
        <input
          type="password"
          class="field"
          required
          autocomplete="off"
          v-model="key"
          :disabled="!!busy"
          placeholder="输入导出时生成的密钥"
        />
      </label>
    </form>
    <template v-if="preview && step !== 'file'">
      <div class="transfer-form import-builder" v-show="step === 'select'">
        <div class="import-options" role="group" aria-label="导入方式">
          <button
            v-for="(name, id) in modes"
            :key="id"
            type="button"
            class="import-option"
            :disabled="!!busy"
            :aria-pressed="strategy === id"
            :aria-label="name"
            :aria-describedby="flowId + id"
            @click="strategy = id"
          >
            <strong>{{ name }}</strong>
            <ImportFlow
              :id="flowId + id"
              :strategy="id"
              :base="base"
              :count="status.selected.size"
              :next="generation + 1"
            />
          </button>
        </div>
        <div :class="{ 'transfer-selector': strategy === 'merge' }">
          <section v-show="strategy === 'merge'" class="import-input import-base">
            <h3><Icon name="resources" />本地版本</h3>
            <ConfigurationVersions
              :initial="generation"
              :disabled="!!busy"
              @select="(value) => (base = value)"
            />
          </section>
          <section class="import-input">
            <h3>
              <Icon name="package" />导入包<small :title="file.name">{{ file.name }}</small>
            </h3>
            <ConfigurationPicker v-model="roots" :status="status" :disabled="!!busy">
              <template #footer>
                <span
                  v-if="preview.summary.settings"
                  class="picker-workspace"
                  :title="preview.summary.workspace"
                  >{{ preview.summary.workspace }}</span
                >
                <span class="picker-origin" :title="'导出于 ' + exportedAt.toLocaleString()">
                  <span>配置 </span>#{{ preview.summary.generation }} · <span>导出于 </span>
                  <time :datetime="preview.exported_at">{{
                    exportedAt.toLocaleString("zh-CN", { dateStyle: "short", timeStyle: "short" })
                  }}</time>
                </span>
              </template>
            </ConfigurationPicker>
          </section>
        </div>
      </div>
      <div v-if="step !== 'select'" class="import-recap">
        <strong>{{ modes[strategy] }}</strong>
        <ImportFlow
          :strategy="strategy"
          :base="base"
          :count="preview.selected.length"
          :next="generation + 1"
        />
      </div>
      <TransferConflicts
        v-if="step === 'conflicts'"
        v-model="resolutions"
        :conflicts="preview.conflicts"
        :disabled="!!busy"
      />
      <div v-if="step !== 'review' && preview.issues.length" class="snapshot-notices" role="alert">
        <span v-for="issue in preview.issues" :key="issue">{{ issue }}</span>
      </div>
      <div v-if="step === 'review'" class="transfer-form">
        <ImportReview :preview="preview" :generation="generation" />
        <EndpointImpact :impact="preview.impact" />
        <div
          v-if="preview.has_draft && (base !== generation || strategy === 'replace')"
          class="snapshot-notices"
        >
          未应用的修改可能不再出现在新版本中，仍可从历史版本导出。
        </div>
        <ToggleSwitch v-model="snapshot" label="导入前备份当前运行配置" :disabled="!!busy" />
        <ToggleSwitch
          v-if="preview.impact.confirmation"
          v-model="confirmed"
          label="我已了解应用更新对端点和 Key 的影响"
          :disabled="!!busy"
        />
      </div>
    </template>
    <template #footer="{ dismiss }">
      <UiButton v-if="step === 'file'" :disabled="!!busy" @click="dismiss()">取消</UiButton>
      <UiButton v-else variant="ghost" :disabled="!!busy" @click="step = previous">上一步</UiButton>
      <UiButton
        v-if="step === 'file'"
        type="submit"
        form="config-import"
        variant="primary"
        :busy="!!busy"
        :disabled="!file || !key.trim()"
        >预览配置</UiButton
      >
      <template v-else-if="step === 'review'">
        <UiButton :busy="busy === 'save'" :disabled="!!busy" @click="save(false)">仅保存</UiButton>
        <UiButton
          variant="primary"
          :busy="busy === 'apply'"
          :disabled="!!busy || (!!preview.impact.confirmation && !confirmed)"
          @click="save(true)"
          >导入并应用</UiButton
        >
      </template>
      <UiButton v-else variant="primary" :busy="!!busy" :disabled="!canReview" @click="review">{{
        step === "conflicts" ? "检查结果" : "下一步"
      }}</UiButton>
    </template>
  </ModalFrame>
</template>
