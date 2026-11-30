<script setup>
defineProps({
  modelValue: { type: String, default: "basic" },
  basicLabel: { type: String, default: "基本配置" },
  advancedLabel: { type: String, default: "更多设置" },
});
defineEmits(["update:modelValue"]);
</script>

<template>
  <div
    class="configuration-modes"
    @reveal-invalid-field="
      $emit(
        'update:modelValue',
        $event.target.closest('[data-config-mode]')?.dataset.configMode || modelValue,
      )
    "
  >
    <div class="target-switch configuration-mode-switch" role="tablist">
      <button
        type="button"
        role="tab"
        :aria-selected="modelValue === 'basic'"
        :class="{ active: modelValue === 'basic' }"
        @click="$emit('update:modelValue', 'basic')"
      >
        {{ basicLabel }}
      </button>
      <button
        type="button"
        role="tab"
        :aria-selected="modelValue === 'advanced'"
        :class="{ active: modelValue === 'advanced' }"
        @click="$emit('update:modelValue', 'advanced')"
      >
        {{ advancedLabel }}
      </button>
    </div>
    <div class="configuration-mode-content">
      <div v-show="modelValue === 'basic'" data-config-mode="basic"><slot name="basic" /></div>
      <div v-show="modelValue === 'advanced'" data-config-mode="advanced">
        <slot name="advanced" />
      </div>
    </div>
  </div>
</template>
