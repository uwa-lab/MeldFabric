<script setup>
import { computed, ref } from "vue";
import { toolNamePattern } from "../../formValidation.js";
import ModalFrame from "../ModalFrame.vue";
import ToggleSwitch from "../ToggleSwitch.vue";
import OutputFields from "./OutputFields.vue";
import { objectRule, parseOutput } from "./schema.js";

const props = defineProps({ mode: String, schema: Object, name: String });
defineEmits(["dismiss"]);
const raw = props.mode === "schema";
const samples = {
  example: JSON.stringify(
    { order_id: "A-120", items: [{ product: "机械键盘", quantity: 2 }], paid: true },
    null,
    2,
  ),
  python: [
    "from pydantic import BaseModel, Field",
    "",
    "class Item(BaseModel):",
    '    product: str = Field(description="商品名称")',
    '    quantity: int = Field(ge=1, description="购买数量")',
    "",
    "class Order(BaseModel):",
    '    """从用户消息提取订单信息"""',
    "    order_id: str",
    "    items: list[Item]",
    "    paid: bool = False",
  ].join("\n"),
};
const mode = ref(props.mode);
const drafts = ref({ schema: JSON.stringify(props.schema, null, 2), example: "", python: "" });
const preview = ref(null),
  busy = ref(false),
  error = ref(""),
  useTitle = ref(false);
const suggestedName = computed(() => {
  const title = preview.value?.title;
  return title && title !== props.name && new RegExp("^" + toolNamePattern + "$").test(title)
    ? title
    : null;
});
const hints = {
  python:
    "只解析声明，最后一个 BaseModel 作为输出。各类默认仅允许已定义字段，可用 model_config = ConfigDict(extra='allow') 放开。",
  example: "按示例推断字段和类型，各层对象默认仅允许已定义字段。示例值不会成为默认值。",
  schema: "根节点使用 object，在 properties 中定义返回字段。",
};
async function generate() {
  busy.value = true;
  error.value = "";
  try {
    preview.value = await parseOutput(mode.value, drafts.value[mode.value]);
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <ModalFrame
    class="output-import"
    :title="raw ? '编辑 JSON Schema' : '快速生成返回字段'"
    :dismissible="!busy"
    @dismiss="$emit('dismiss', $event)"
  >
    <div v-if="!preview" class="output-source">
      <div v-if="!raw" class="output-source-head">
        <div class="target-switch">
          <button
            v-for="(label, key) in { example: 'JSON 示例', python: 'Python · Pydantic' }"
            :key="key"
            type="button"
            :class="{ active: mode === key }"
            :aria-pressed="mode === key"
            :disabled="busy"
            @click="
              mode = key;
              error = '';
            "
          >
            {{ label }}
          </button>
        </div>
        <UiButton
          v-if="!drafts[mode]"
          variant="ghost"
          :disabled="busy"
          @click="drafts[mode] = samples[mode]"
          >填入示例</UiButton
        >
      </div>
      <UiDescription>{{ hints[mode] }}</UiDescription>
      <textarea
        v-model="drafts[mode]"
        class="field output-code"
        aria-label="结构定义"
        :placeholder="samples[mode]"
        :readonly="busy"
        spellcheck="false"
        @input="error = ''"
      />
      <div v-if="error" class="form-error" role="alert">{{ error }}</div>
    </div>
    <div v-else class="output-source">
      <div class="output-source-head">
        <div>
          <strong>字段预览</strong>
          <UiDescription v-if="objectRule(preview)"
            >顶层对象 · {{ objectRule(preview) }}</UiDescription
          >
        </div>
        <ToggleSwitch
          v-if="suggestedName"
          v-model="useTitle"
          :label="'使用类型名 ' + suggestedName"
        />
      </div>
      <UiDescription v-if="preview.description">{{ preview.description }}</UiDescription>
      <OutputFields :schema="preview" />
      <UiDescription v-if="Object.keys(schema.properties || {}).length"
        >确认后替换草稿中的完整 JSON Schema。保存 Agent 并应用更新后用于推理。</UiDescription
      >
    </div>
    <template #footer="{ dismiss, closing }">
      <UiButton
        v-if="preview"
        :disabled="closing"
        @click="
          preview = null;
          useTitle = false;
        "
        >返回编辑</UiButton
      >
      <UiButton v-else :disabled="busy || closing" @click="dismiss()">取消</UiButton>
      <UiButton
        v-if="preview"
        variant="primary"
        :disabled="closing"
        @click="dismiss({ schema: preview, name: useTitle && suggestedName })"
        >使用此结构</UiButton
      >
      <UiButton
        v-else
        variant="primary"
        :disabled="closing || !drafts[mode].trim()"
        :busy="busy"
        @click="generate"
        >校验并预览</UiButton
      >
    </template>
  </ModalFrame>
</template>
