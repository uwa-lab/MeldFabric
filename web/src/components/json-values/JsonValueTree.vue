<script setup>
import { computed, ref } from "vue";
import { jsonKind } from "../../domain/jsonValues.js";
import Icon from "../Icon.vue";

const props = defineProps({ value: { required: true }, editable: Boolean, labels: Object });
defineEmits(["edit", "add", "remove", "move"]);
const collapsed = ref(new Set());

const rows = computed(() => {
  const result = [];
  function collect(parent, path) {
    const array = Array.isArray(parent);
    for (const [key, value] of Object.entries(parent)) {
      const next = [...path, key];
      const id = JSON.stringify(next);
      const kind = jsonKind(value);
      const group = kind === "object" || kind === "array";
      const size = group ? Object.keys(value).length : 0;
      const open = !collapsed.value.has(id);
      const name = array ? "[" + key + "]" : key;
      const label =
        !path.length && Object.hasOwn(props.labels || {}, key) ? props.labels[key].title : "";
      result.push({
        key,
        value,
        group,
        id,
        open,
        kind,
        size,
        name,
        path: next,
        label,
        array,
        last: array && Number(key) === parent.length - 1,
      });
      if (size && open) collect(value, next);
    }
  }
  collect(props.value, []);
  return result;
});
function toggle(row) {
  if (row.open) collapsed.value.add(row.id);
  else collapsed.value.delete(row.id);
}
</script>

<template>
  <div class="json-tree" :class="{ 'json-readonly': !editable }">
    <div v-for="row in rows" :key="row.id" class="json-line">
      <div class="json-indent" aria-hidden="true">
        <span v-for="level in Math.min(row.path.length - 1, 8)" :key="level" />
      </div>
      <button
        v-if="row.size"
        type="button"
        class="tree-expander"
        :aria-expanded="row.open"
        :aria-label="(row.open ? '折叠 ' : '展开 ') + row.name"
        @click="toggle(row)"
      >
        <Icon name="chevron" />
      </button>
      <span v-else class="tree-spacer"></span>
      <button
        type="button"
        class="json-pair"
        :disabled="!editable && !row.size"
        :aria-label="(editable ? '编辑 ' : '') + row.name"
        @click="editable ? $emit('edit', row) : toggle(row)"
      >
        <span class="json-key" :title="row.name">{{ row.name }}</span>
        <span class="json-separator">:</span>
        <span v-if="row.group" class="json-container-label"
          >{{ row.kind === "array" ? "[" : "{" }}
          {{ row.size ? row.size + (row.kind === "array" ? " 项" : " 个字段") : "" }}
          {{ row.kind === "array" ? "]" : "}" }}</span
        >
        <span
          v-else
          class="json-literal"
          :class="'json-' + row.kind"
          :title="JSON.stringify(row.value)"
          >{{ JSON.stringify(row.value) }}</span
        >
        <span v-if="row.label" class="json-label">{{ row.label }}</span>
      </button>
      <div v-if="editable" class="json-actions">
        <UiButton
          v-if="row.array"
          variant="ghost"
          :disabled="row.key === '0'"
          :aria-label="'上移 ' + row.name"
          @click="$emit('move', row, -1)"
          ><Icon name="up"
        /></UiButton>
        <UiButton
          v-if="row.array"
          variant="ghost"
          :disabled="row.last"
          :aria-label="'下移 ' + row.name"
          @click="$emit('move', row, 1)"
          ><Icon name="down"
        /></UiButton>
        <UiButton
          v-if="row.group"
          variant="ghost"
          :aria-label="'为 ' + row.name + (row.kind === 'array' ? ' 添加条目' : ' 添加字段')"
          title="添加内容"
          @click="
            collapsed.delete(row.id);
            $emit('add', row);
          "
          ><Icon name="plus"
        /></UiButton>
        <UiButton
          variant="ghost"
          :aria-label="'修改 ' + row.name"
          title="编辑"
          @click="$emit('edit', row)"
          ><Icon name="edit"
        /></UiButton>
        <UiButton
          variant="danger"
          :aria-label="'删除 ' + row.name"
          title="删除"
          @click="$emit('remove', row)"
          ><Icon name="trash"
        /></UiButton>
      </div>
    </div>
  </div>
</template>
