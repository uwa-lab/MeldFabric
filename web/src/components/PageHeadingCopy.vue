<script setup>
defineProps({
  eyebrow: { type: String, required: true },
  title: { type: String, required: true },
  description: { type: String, required: true },
});
</script>

<template>
  <div class="heading-copy">
    <p class="eyebrow">{{ eyebrow }}</p>
    <h1 :title="title">{{ title }}</h1>
    <UiDescription>{{ description }}</UiDescription>
  </div>
</template>
