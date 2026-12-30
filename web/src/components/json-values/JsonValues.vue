<script setup>
import { computed, ref, shallowRef } from "vue";
import { confirmAction } from "../../dialogs.js";
import { arrayItems, changeValue, checkField } from "../../domain/jsonValues.js";
import Icon from "../Icon.vue";
import JsonEntryDialog from "./JsonEntryDialog.vue";
import JsonImportDialog from "./JsonImportDialog.vue";
import JsonValueTree from "./JsonValueTree.vue";

const props = defineProps({
  title: String,
  description: String,
  kind: { type: String, default: "object" },
  items: [Object, Boolean],
  additionalProperties: Object,
  validate: Function,
  headerless: Boolean,
  labels: Object,
  reserved: Object,
  required: Boolean,
  canUnset: Boolean,
});
const model = defineModel();
defineEmits(["unset"]);
const array = computed(() => props.kind === "array");
const data = computed(() => model.value ?? (array.value ? [] : {}));
const count = computed(() => Object.keys(data.value).length);
const target = shallowRef(null);
const importing = ref(false);
const revision = ref(0);

function check(value, editing) {
  for (const [key, item] of Object.entries(value)) {
    if (Object.hasOwn(props.reserved || {}, key))
      throw new Error("请在上方的固定字段中设置「" + key + "」。");
    checkField(
      array.value ? props.items : (props.labels?.[key] ?? props.additionalProperties),
      item,
      array.value ? "[" + key + "]" : key,
    );
  }
  props.validate?.(value, editing);
}
function entry(path = [], key) {
  const parent = path.reduce((node, k) => node[k], data.value);
  const items =
    path.length === 0
      ? props.items
      : path.length === 1
        ? arrayItems(props.labels?.[path[0]])
        : null;
  target.value = {
    parent,
    path,
    key,
    items,
    additionalProperties: path.length ? null : props.additionalProperties,
    caption: [props.title, ...path].join(" / "),
  };
}
function finishEntry(result) {
  if (result) {
    const { path, key } = target.value;
    const { name, value } = result;
    model.value = changeValue(data.value, path, (parent) => {
      if (Array.isArray(parent)) parent[key ?? parent.length] = value;
      else if (key !== undefined && key !== name) {
        return Object.fromEntries(
          Object.entries(parent).map(([k, v]) => (k === key ? [name, value] : [k, v])),
        );
      } else parent[name] = value;
    });
  }
  target.value = null;
}
function replace(result) {
  if (result) {
    model.value = result.value;
    revision.value++;
  }
  importing.value = false;
}
async function remove(row) {
  if (
    row.size &&
    !(await confirmAction("同时删除「" + row.name + "」中的全部内容？", {
      title: "删除字段",
      danger: true,
      confirmText: "删除",
    }))
  )
    return;
  model.value = changeValue(data.value, row.path.slice(0, -1), (parent) => {
    if (row.array) parent.splice(Number(row.key), 1);
    else delete parent[row.key];
  });
}
function move(row, offset) {
  model.value = changeValue(data.value, row.path.slice(0, -1), (parent) => {
    const index = Number(row.key);
    parent.splice(index + offset, 0, ...parent.splice(index, 1));
  });
}
</script>
<template>
  <section class="json-values">
    <header class="json-toolbar">
      <div>
        <h3 v-if="!headerless">{{ title }}<RequiredMark v-if="required" /></h3>
        <UiDescription v-if="description">{{ description }}</UiDescription>
      </div>
      <div class="json-tools">
        <UiButton v-if="canUnset" variant="ghost" @click="$emit('unset')">重置</UiButton>
        <UiButton v-if="required && model === undefined" variant="ghost" @click="model = data">{{
          array ? "设置空列表" : "设置空对象"
        }}</UiButton>
        <UiButton variant="ghost" @click="importing = true"
          ><Icon name="upload" />导入 JSON</UiButton
        >
        <UiButton :aria-label="title + (array ? ' · 添加条目' : ' · 添加字段')" @click="entry()"
          ><Icon name="plus" />{{ array ? "添加条目" : "添加字段" }}</UiButton
        >
      </div>
    </header>
    <JsonValueTree
      v-if="count"
      :key="revision"
      :value="data"
      :labels="labels"
      editable
      @add="entry($event.path)"
      @edit="entry($event.path.slice(0, -1), $event.key)"
      @remove="remove"
      @move="move"
    />
    <slot v-else name="empty" />
    <JsonImportDialog
      v-if="importing"
      :title="title"
      :kind="kind"
      :value="data"
      :check="check"
      :labels="labels"
      @dismiss="replace"
    />
    <JsonEntryDialog
      v-if="target"
      :target="target"
      :labels="target.path.length ? null : labels"
      :check="check"
      @dismiss="finishEntry"
    />
  </section>
</template>
