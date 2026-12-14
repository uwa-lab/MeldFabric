<script setup>
import { computed } from "vue";
import { missingRequiredField } from "../domain/structuredData.js";
import RequiredValue from "./RequiredValue.vue";
import StructuredField from "./StructuredField.vue";

const props = defineProps({
  modelValue: { default: () => ({}) },
  schema: { type: Object, default: () => ({}) },
  optionSources: { type: Object, default: () => ({}) },
  label: String,
  description: String,
  emptyText: { type: String, default: "没有需要配置的字段。" },
  layout: { type: String, default: "standard" },
});
defineEmits(["update:modelValue"]);
const missingField = computed(() => missingRequiredField(props.modelValue, props.schema));
</script>

<template>
  <div class="structured-data-editor">
    <StructuredField
      :model-value="modelValue"
      :schema="schema"
      :root-schema="schema"
      :option-sources="optionSources"
      :label="label"
      :description="description"
      :layout="layout"
      path="$"
      root
      @update:model-value="$emit('update:modelValue', $event)"
    />
    <RequiredValue v-if="missingField" :label="missingField" />
    <p
      v-if="
        schema.type === 'object' &&
        schema.additionalProperties === false &&
        !Object.keys(schema.properties || {}).length
      "
      class="structured-empty"
    >
      {{ emptyText }}
    </p>
  </div>
</template>
