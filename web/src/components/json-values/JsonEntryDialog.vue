<script setup>
import { computed, ref, reactive, watch } from "vue";
import {
  checkField,
  checkKey,
  fieldTypes,
  jsonKind,
  parseValues,
} from "../../domain/jsonValues.js";
import ModalFrame from "../ModalFrame.vue";
import SelectControl from "../SelectControl.vue";
import ChoiceControl from "../ChoiceControl.vue";

const props = defineProps({ target: Object, labels: Object, check: Function });
defineEmits(["dismiss"]);
const { parent, key, path } = props.target;
const isArray = Array.isArray(parent);
const editing = key !== undefined;
const title = (editing ? "编辑" : "添加") + (isArray ? "条目" : "字段");
const name = ref(isArray ? "" : (key ?? ""));
const initial = editing ? parent[key] : "";
const kind = ref(jsonKind(initial));
const values = reactive({
  string: "",
  number: "",
  boolean: false,
  null: null,
  object: "{}",
  array: "[]",
});
if (editing)
  values[kind.value] = ["object", "array"].includes(kind.value)
    ? JSON.stringify(initial, null, 2)
    : initial;
const error = ref("");
const presets = computed(() =>
  Object.entries(props.labels || {}).filter(([field]) => !Object.hasOwn(parent, field)),
);
const spec = computed(() => {
  if (isArray) return props.target.items;
  return Object.hasOwn(props.labels || {}, name.value)
    ? props.labels[name.value]
    : props.target.additionalProperties;
});
const types = computed(() => fieldTypes(spec.value));
const numberHint = computed(() => {
  const { type, minimum, maximum } = spec.value ?? {};
  const label = type === "integer" ? "整数" : "数字";
  if (minimum != null && maximum != null) return label + "，范围 " + minimum + " 至 " + maximum;
  if (minimum != null) return label + "，最小值 " + minimum;
  if (maximum != null) return label + "，最大值 " + maximum;
  return "输入" + label;
});
watch(
  types,
  (options) => {
    if (!options.some((option) => option.value === kind.value)) kind.value = options[0].value;
    error.value = "";
  },
  { immediate: true },
);
function submit(dismiss) {
  try {
    if (!isArray) {
      checkKey(name.value);
      if (name.value !== key && Object.hasOwn(parent, name.value))
        throw new Error("字段「" + name.value + "」已经存在。");
    }
    const raw = values[kind.value];
    if (kind.value === "number" && raw === "") throw new Error("请填写数字值。");
    const value = ["array", "object", "number"].includes(kind.value)
      ? parseValues(String(raw), kind.value)
      : raw;
    if (isArray) checkField(spec.value, value, "条目");
    else if (!path.length) props.check({ [name.value]: value }, { parent, key });
    dismiss({ name: name.value, value });
  } catch (e) {
    error.value = e.message;
  }
}
</script>
<template>
  <ModalFrame :title="title" :description="target.caption" @dismiss="$emit('dismiss', $event)">
    <div class="json-dialog" @input="error = ''">
      <div v-if="!editing && presets.length" class="json-presets">
        <span>常用参数</span>
        <UiButton
          v-for="[field, schema] in presets"
          :key="field"
          :title="field"
          :class="{ chosen: field === name }"
          @click="name = field"
          >{{ schema.title || field }}</UiButton
        >
      </div>
      <div v-if="!isArray || types.length > 1" :class="{ 'json-key-type': types.length > 1 }">
        <label v-if="!isArray"
          ><span>字段名<RequiredMark /></span>
          <input v-model="name" class="field" aria-label="字段名" required autocomplete="off" />
        </label>
        <div v-if="types.length > 1" class="json-control">
          <span>值类型</span>
          <SelectControl
            v-model="kind"
            aria-label="值类型"
            :options="types"
            @update:model-value="error = ''"
          />
        </div>
      </div>
      <div class="json-control">
        <span
          >{{ isArray ? "条目值" : "字段值"
          }}<small v-if="spec?.title">{{ spec.title }}</small></span
        >
        <textarea
          v-if="kind === 'string'"
          class="field"
          aria-label="文本值"
          v-model="values.string"
          rows="3"
          placeholder="可留空字符串"
        />
        <input
          v-else-if="kind === 'number'"
          class="field"
          aria-label="数字值"
          type="number"
          :step="spec?.type === 'integer' ? 1 : 'any'"
          :min="spec?.minimum"
          :max="spec?.maximum"
          :placeholder="numberHint"
          :value="values.number"
          @input="values.number = $event.target.value"
        />
        <ChoiceControl
          v-else-if="kind === 'boolean'"
          v-model="values.boolean"
          aria-label="布尔值"
          :options="[
            { label: 'true', value: true },
            { label: 'false', value: false },
          ]"
        />
        <code v-else-if="kind === 'null'">null</code>
        <textarea
          v-else
          class="field json-source"
          v-model="values[kind]"
          aria-label="JSON 值"
          rows="6"
          spellcheck="false"
        />
      </div>
      <div v-if="error" class="form-error" role="alert">{{ error }}</div>
    </div>
    <template #footer="{ dismiss, closing }">
      <UiButton :disabled="closing" @click="dismiss()">取消</UiButton>
      <UiButton variant="primary" :disabled="closing" @click="submit(dismiss)">{{
        editing ? "完成" : "添加"
      }}</UiButton>
    </template>
  </ModalFrame>
</template>
