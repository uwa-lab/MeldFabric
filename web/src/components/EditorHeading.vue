<script setup>
import TechnicalId from "./TechnicalId.vue";

defineProps({ label: String, title: String, entityId: String });
</script>

<template>
  <header class="editor-heading">
    <slot name="navigation" />
    <div class="editor-title-row">
      <div>
        <p class="eyebrow">{{ label.toUpperCase() }}</p>
        <h1 :title="title">{{ title }}</h1>
        <TechnicalId v-if="entityId" :label="label + ' ID'" :value="entityId" />
      </div>
      <div class="heading-actions"><slot /></div>
    </div>
  </header>
</template>
