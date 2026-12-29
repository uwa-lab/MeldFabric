<script setup>
import { computed } from "vue";
import Icon from "../Icon.vue";
import { fieldsOf } from "./schema.js";

const props = defineProps({
  schema: { type: Object, required: true },
  path: { type: Array, default: () => [] },
  editable: Boolean,
});
defineEmits(["edit", "source"]);
const fields = computed(() => fieldsOf(props.schema, props.path));
</script>

<template>
  <ul class="output-fields">
    <li v-for="entry of fields" :key="entry.name">
      <div class="output-row">
        <div class="output-key">
          <code :title="entry.name">{{ entry.name }}</code>
          <RequiredMark v-if="entry.required" />
          <span :title="entry.type">{{ entry.type }}</span>
        </div>
        <div v-if="entry.field.description || entry.hint" class="output-detail">
          <span v-if="entry.field.description">{{ entry.field.description }}</span>
          <small v-if="entry.hint">{{ entry.hint }}</small>
        </div>
        <div v-if="editable && entry.editable" class="output-actions">
          <UiButton
            v-if="entry.child"
            variant="ghost"
            :aria-label="'为 ' + entry.name + ' 添加子字段'"
            @click="$emit('edit', { path: entry.childPath, parent: entry.name })"
          >
            <Icon name="plus" />子字段
          </UiButton>
          <UiButton
            variant="ghost"
            :aria-label="'编辑字段 ' + entry.name"
            @click="$emit('edit', entry)"
            >编辑</UiButton
          >
        </div>
        <div v-else-if="editable" class="output-actions">
          <UiButton variant="ghost" @click="$emit('source')">编辑 Schema</UiButton>
        </div>
      </div>
      <OutputFields
        v-if="entry.child && Object.keys(entry.child.properties || {}).length"
        :schema="entry.child"
        :path="entry.childPath"
        :editable="editable && entry.editable"
        @source="$emit('source')"
        @edit="$emit('edit', $event)"
      />
    </li>
  </ul>
</template>
