<script setup>
import { computed } from "vue";
import CopyCodeButton from "../CopyCodeButton.vue";
import { highlight } from "./highlight.js";

const props = defineProps({ code: String, language: String, streaming: Boolean });
const markup = computed(() => (props.streaming ? null : highlight(props.code, props.language)));
</script>

<template>
  <section class="reply-code">
    <header>
      <span>{{ language || "代码" }}</span>
      <CopyCodeButton :code="code" />
    </header>
    <pre
      tabindex="0"
    ><code v-if="markup === null">{{code}}</code><code v-else v-html="markup"></code></pre>
  </section>
</template>
