<script setup>
defineProps({
  valid: Boolean,
  label: String,
  focusId: String,
});
</script>

<template>
  <input
    class="validation-proxy"
    type="text"
    tabindex="-1"
    aria-hidden="true"
    :data-validation-label="label"
    :data-validation-focus="focusId"
    :value="valid ? 'valid' : ''"
    required
  />
</template>
