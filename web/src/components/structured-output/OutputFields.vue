<script setup>
import { computed, ref } from "vue";
import Icon from "../Icon.vue";
import { fieldsOf } from "./schema.js";

const props = defineProps({
  schema: { type: Object, required: true },
  editable: Boolean,
  nameLabel: { type: String, default: "字段名" },
});
defineEmits(["edit", "source"]);
const folded = ref(new Set());
const rows = computed(() => {
  const result = [];
  function visit(schema, path, depth, editable) {
    for (const entry of fieldsOf(schema, path)) {
      const id = JSON.stringify([...path, entry.name]);
      const hasChildren = !!Object.keys(entry.child?.properties || {}).length;
      const open = !folded.value.has(id);
      const writable = editable && entry.editable;
      result.push({ ...entry, id, depth, hasChildren, open, writable });
      if (hasChildren && open) visit(entry.child, entry.childPath, depth + 1, writable);
    }
  }
  visit(props.schema, [], 0, props.editable);
  return result;
});
function toggle(entry) {
  if (entry.open) folded.value.add(entry.id);
  else folded.value.delete(entry.id);
}
</script>

<template>
  <div class="output-fields" :class="{ editable }">
    <div class="output-row output-column-names">
      <span>{{ nameLabel }}</span>
      <span>类型</span>
      <span>说明与约束</span>
    </div>
    <div v-for="entry in rows" :key="entry.id" class="output-row" :class="{ nested: entry.depth }">
      <div class="output-key">
        <span
          v-for="i in Math.min(entry.depth, 5)"
          :key="i"
          class="output-indent"
          aria-hidden="true"
        ></span>
        <button
          v-if="entry.hasChildren"
          class="tree-expander"
          type="button"
          :aria-label="(entry.open ? '折叠 ' : '展开 ') + entry.name"
          :aria-expanded="entry.open"
          @click="toggle(entry)"
        >
          <Icon name="chevron" />
        </button>
        <span v-else class="tree-spacer"></span>
        <code :title="entry.name">{{ entry.name }}</code>
        <RequiredMark v-if="entry.required" />
      </div>
      <span class="output-type" :title="entry.type">{{ entry.type }}</span>
      <div v-if="entry.field.description || entry.hint" class="output-detail">
        <span v-if="entry.field.description" :title="entry.field.description">{{
          entry.field.description
        }}</span>
        <small v-if="entry.hint" :title="entry.hint">{{ entry.hint }}</small>
      </div>
      <div v-if="editable" class="output-actions">
        <UiButton
          v-if="entry.writable && entry.child"
          variant="ghost"
          :aria-label="'为 ' + entry.name + ' 添加子字段'"
          title="添加子字段"
          @click="
            folded.delete(entry.id);
            $emit('edit', { path: entry.childPath, parent: entry.name });
          "
          ><Icon name="plus"
        /></UiButton>
        <UiButton
          v-if="entry.writable"
          variant="ghost"
          :aria-label="'编辑字段 ' + entry.name"
          title="编辑字段"
          @click="$emit('edit', entry)"
          ><Icon name="edit"
        /></UiButton>
        <UiButton
          v-else
          variant="ghost"
          aria-label="编辑 Schema"
          title="编辑 JSON Schema"
          @click="$emit('source')"
          ><Icon name="config"
        /></UiButton>
      </div>
    </div>
  </div>
</template>
