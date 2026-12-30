<script setup>
import { computed, ref } from "vue";
import { parseValues } from "../../domain/jsonValues.js";
import Icon from "../Icon.vue";
import ModalFrame from "../ModalFrame.vue";
import JsonValueTree from "./JsonValueTree.vue";

const props = defineProps({
  title: String,
  kind: String,
  value: { required: true },
  check: Function,
  labels: Object,
});
defineEmits(["dismiss"]);
const file = ref();
const source = ref("");
const error = ref("");
const loading = ref(false);
const preview = ref(null);
const count = computed(() => Object.keys(props.value).length);
async function readFile(event) {
  const selected = event.target.files[0];
  if (!selected) return;
  loading.value = true;
  error.value = "";
  try {
    source.value = await selected.text();
  } catch {
    error.value = "读取文件失败，请重新选择。";
  } finally {
    event.target.value = "";
    loading.value = false;
  }
}
function parse() {
  try {
    const value = parseValues(source.value, props.kind);
    props.check(value);
    preview.value = value;
    error.value = "";
  } catch (e) {
    error.value = e.message;
  }
}
</script>

<template>
  <ModalFrame
    title="导入 JSON"
    :description="title"
    :dismissible="!loading"
    @dismiss="$emit('dismiss', $event)"
  >
    <div v-if="preview === null" class="json-dialog">
      <div class="json-toolbar">
        <strong>{{ kind === "array" ? "JSON 数组" : "JSON 对象" }}</strong>
        <div class="json-tools">
          <UiButton
            v-if="count && !source"
            :disabled="loading"
            variant="ghost"
            @click="
              source = JSON.stringify(value, null, 2);
              error = '';
            "
            >载入当前值</UiButton
          >
          <input ref="file" type="file" accept=".json,application/json" hidden @change="readFile" />
          <UiButton :disabled="loading" @click="file.click()"
            ><Icon name="upload" />选择文件</UiButton
          >
        </div>
      </div>
      <textarea
        class="field json-source"
        v-model="source"
        :readonly="loading"
        aria-label="JSON 数据"
        :placeholder="kind === 'array' ? '在这里粘贴 JSON 数组' : '在这里粘贴 JSON 对象'"
        spellcheck="false"
        @input="error = ''"
      />
      <div v-if="error" role="alert" class="form-error">{{ error }}</div>
    </div>
    <div v-else class="json-dialog">
      <strong
        >识别到 {{ Object.keys(preview).length }} {{ kind === "array" ? "项" : "个字段" }}</strong
      >
      <JsonValueTree v-if="Object.keys(preview).length" :value="preview" :labels="labels" />
      <UiDescription v-if="count"
        >确认后将替换「{{ title }}」的全部内容，保存页面配置后生效。</UiDescription
      >
    </div>
    <template #footer="{ dismiss, closing }">
      <UiButton v-if="preview === null" :disabled="loading || closing" @click="dismiss()"
        >取消</UiButton
      >
      <UiButton v-else :disabled="closing" @click="preview = null">返回编辑</UiButton>
      <UiButton
        v-if="preview === null"
        variant="primary"
        :disabled="loading || closing || !source.trim()"
        @click="parse"
        >校验并预览</UiButton
      >
      <UiButton v-else variant="primary" :disabled="closing" @click="dismiss({ value: preview })">{{
        count ? "确认替换" : "确认导入"
      }}</UiButton>
    </template>
  </ModalFrame>
</template>
