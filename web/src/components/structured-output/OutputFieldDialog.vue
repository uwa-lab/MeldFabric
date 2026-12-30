<script setup>
import { computed, reactive, ref } from "vue";
import { confirmAction } from "../../dialogs.js";
import { parseValues } from "../../domain/jsonValues.js";
import JsonValues from "../json-values/JsonValues.vue";
import ModalFrame from "../ModalFrame.vue";
import SelectControl from "../SelectControl.vue";
import ToggleSwitch from "../ToggleSwitch.vue";
import {
  changeField,
  emptyObject,
  types,
  itemTypes,
  limits,
  nullableField,
  parseOutput,
} from "./schema.js";

const props = defineProps({ target: Object, schema: Object });
defineEmits(["dismiss"]);
const old = props.target.field || {};
function emptyDefault(type) {
  if (type === "object") return {};
  if (type === "array") return [];
  return "";
}
const form = reactive({
  name: props.target.name ?? "",
  description: old.description ?? "",
  type: old.type || "string",
  itemType: old.items?.type || (old.type === "array" ? "any" : "string"),
  nullable: !!props.target.nullable,
  useNull: old.default === null,
  required: props.target.required ?? true,
  lower: "",
  upper: "",
  pattern: old.pattern || "",
  choices: old.enum?.join("\n") ?? "",
  hasDefault: Object.hasOwn(old, "default"),
  fallback: old.default ?? emptyDefault(old.type),
});
const bounds = computed(() => limits[form.type]);
const numeric = computed(() => ["number", "integer"].includes(form.type));
// Keep the two possible object drafts separate. Editing or cancelling must not mutate the source.
const objectDrafts = reactive({
  object: old.type === "object" ? { ...old } : emptyObject(),
  array: old.items?.type === "object" ? { ...old.items } : emptyObject(),
});
const objectDraft = computed(() =>
  form.type === "object" || (form.type === "array" && form.itemType === "object")
    ? objectDrafts[form.type]
    : null,
);
const error = ref(""),
  busy = ref(false);
if (bounds.value) {
  form.lower = old[bounds.value[0]] ?? "";
  form.upper = old[bounds.value[1]] ?? "";
}
function changeType(type) {
  if (type === form.type) return;
  Object.assign(form, {
    type,
    lower: "",
    upper: "",
    choices: "",
    pattern: "",
    hasDefault: false,
    useNull: false,
    fallback: emptyDefault(type),
  });
}
function definition() {
  const { type, itemType } = form;
  const field =
    type === "object" ? { ...objectDrafts.object } : type === old.type ? { ...old } : { type };
  if (form.description) field.description = form.description;
  else delete field.description;
  if (type === "array") {
    if (itemType === "object") field.items = objectDrafts.array;
    else if ((old.items?.type || "any") !== itemType)
      field.items = itemType === "any" ? {} : { type: itemType };
  }
  if (bounds.value) {
    for (const [index, value] of [form.lower, form.upper].entries()) {
      const key = bounds.value[index];
      if (value === "") delete field[key];
      else field[key] = Number(value);
    }
  }
  if (type === "string") {
    if (form.pattern) field.pattern = form.pattern;
    else delete field.pattern;
  }
  if (type === "string" || numeric.value) {
    const items = form.choices.split("\n").filter((value) => value !== "");
    if (items.length)
      field.enum = items.map((item) => {
        if (!numeric.value) return item;
        const value = JSON.parse(item);
        if (
          typeof value !== "number" ||
          !Number.isFinite(value) ||
          (type === "integer" && !Number.isInteger(value))
        )
          throw new Error("枚举值必须符合所选数字类型");
        return value;
      });
    else delete field.enum;
  }
  if (form.hasDefault && !form.required) {
    if (form.fallback === "" && type !== "string" && !(form.nullable && form.useNull))
      throw new Error("请填写默认值，或关闭缺失时使用默认值。");
    field.default =
      form.nullable && form.useNull
        ? null
        : numeric.value
          ? parseValues(String(form.fallback), "number")
          : form.fallback;
  } else if (!props.target.required || !form.required) delete field.default;
  return form.nullable ? nullableField(field, props.target) : field;
}
async function save(dismiss, remove = false) {
  error.value = "";
  try {
    if (
      remove &&
      !(await confirmAction("删除字段「" + props.target.name + "」及其子字段？", {
        title: "删除字段",
        danger: true,
        confirmText: "删除",
      }))
    )
      return;
    const update = remove
      ? null
      : { name: form.name, required: form.required, field: definition() };
    if (
      update &&
      props.target.child &&
      Object.keys(props.target.child.properties || {}).length &&
      (form.type !== old.type || (form.type === "array" && form.itemType !== "object")) &&
      !(await confirmAction("更换类型会移除已有的子字段。", {
        title: "更换字段类型",
        danger: true,
        confirmText: "更换类型",
      }))
    )
      return;
    const schema = changeField(props.schema, props.target, update);
    busy.value = true;
    if (Object.keys(schema.properties).length) await parseOutput("schema", JSON.stringify(schema));
    dismiss({ schema });
  } catch (e) {
    error.value = e instanceof SyntaxError ? "请检查枚举值或默认值是否符合所选类型。" : e.message;
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <ModalFrame
    class="output-field-dialog"
    :title="target.name ? '编辑字段' : target.parent ? '添加子字段' : '添加字段'"
    :description="target.parent ? '所属对象 · ' + target.parent : ''"
    :dismissible="!busy"
    @dismiss="$emit('dismiss', $event)"
  >
    <div class="output-form">
      <div class="output-columns">
        <label
          ><span>字段名<RequiredMark /></span
          ><input v-model="form.name" class="field" placeholder="例如 quantity" required
        /></label>
        <div class="output-control">
          类型<SelectControl
            :model-value="form.type"
            :options="types"
            aria-label="字段类型"
            @update:model-value="changeType"
          />
        </div>
        <div v-if="form.type === 'array'" class="output-control">
          元素类型<SelectControl
            v-model="form.itemType"
            aria-label="元素类型"
            :options="itemTypes"
          />
        </div>
      </div>
      <label
        ><span>字段描述</span
        ><textarea
          v-model="form.description"
          class="field"
          rows="2"
          placeholder="告诉模型这个字段的含义、单位或提取规则"
        />
      </label>
      <div class="output-options">
        <ToggleSwitch v-model="form.required" label="必填字段" />
        <ToggleSwitch v-model="form.nullable" label="允许 null" />
        <ToggleSwitch
          v-if="objectDraft"
          :model-value="objectDraft.additionalProperties !== false"
          :label="form.type === 'array' ? '允许数组元素包含未定义的字段' : '允许包含未定义的字段'"
          @update:model-value="objectDraft.additionalProperties = $event"
        />
        <ToggleSwitch v-if="!form.required" v-model="form.hasDefault" label="缺失时使用默认值" />
        <ToggleSwitch
          v-if="!form.required && form.hasDefault && form.nullable"
          v-model="form.useNull"
          label="默认值为 null"
        />
      </div>
      <template v-if="!form.required && form.hasDefault && !(form.nullable && form.useNull)">
        <JsonValues
          v-if="form.type === 'array' || form.type === 'object'"
          v-model="form.fallback"
          title="默认值"
          :kind="form.type"
          :items="form.itemType === 'any' ? undefined : { type: form.itemType }"
          :description="
            form.type === 'array' ? '未添加条目时使用空列表。' : '未添加字段时使用空对象。'
          "
        />
        <div v-else class="output-control">
          默认值
          <SelectControl
            v-if="form.type === 'boolean'"
            v-model="form.fallback"
            :options="[
              { value: true, label: 'true' },
              { value: false, label: 'false' },
            ]"
            aria-label="默认值"
          />
          <input
            v-else
            v-model="form.fallback"
            aria-label="默认值"
            class="field"
            :type="numeric ? 'number' : 'text'"
            :placeholder="form.type === 'string' ? '可留空字符串' : '输入数字'"
          />
        </div>
      </template>
      <Disclosure
        v-if="bounds"
        :open="!!(form.pattern || form.choices || form.lower !== '' || form.upper !== '')"
      >
        <template #title>取值约束</template>
        <div class="output-form">
          <div class="output-columns">
            <label v-for="(key, i) in ['lower', 'upper']" :key="key"
              ><span>{{ bounds[i + 2] }}</span
              ><input
                v-model="form[key]"
                class="field"
                type="number"
                :step="form.type === 'number' ? 'any' : 1"
                :min="numeric ? undefined : 0"
                placeholder="不限"
            /></label>
          </div>
          <label v-if="form.type === 'string'"
            ><span>正则表达式</span
            ><input v-model="form.pattern" class="field" placeholder="例如 ^[A-Z]{2}$"
          /></label>
          <label v-if="numeric || form.type === 'string'"
            ><span>枚举值</span
            ><textarea
              v-model="form.choices"
              class="field"
              placeholder="每行一个允许的值，留空不限"
            />
          </label>
        </div>
      </Disclosure>
      <div v-if="error" class="form-error" role="alert">{{ error }}</div>
    </div>
    <template #footer="{ dismiss, closing }">
      <UiButton
        v-if="target.name"
        class="output-delete"
        variant="danger"
        :disabled="busy || closing"
        @click="save(dismiss, true)"
        >删除字段</UiButton
      >
      <UiButton :disabled="busy || closing" @click="dismiss()">取消</UiButton>
      <UiButton
        variant="primary"
        :busy="busy"
        :disabled="!form.name.trim() || closing"
        @click="save(dismiss)"
        >{{ target.name ? "完成" : "添加" }}</UiButton
      >
    </template>
  </ModalFrame>
</template>
