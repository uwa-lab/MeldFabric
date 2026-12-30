<script setup>
import CopyCodeButton from "./CopyCodeButton.vue";

defineProps({
  title: { type: String, required: true },
  description: String,
  code: { type: String, required: true },
  language: { type: String, default: "python" },
});
</script>

<template>
  <article class="code-example">
    <header>
      <div>
        <h3>{{ title }}</h3>
        <UiDescription v-if="description">{{ description }}</UiDescription>
      </div>
      <CopyCodeButton :code="code" />
    </header>
    <div class="code-window">
      <span>{{ language }}</span>
      <pre><code>{{ code }}</code></pre>
    </div>
  </article>
</template>
