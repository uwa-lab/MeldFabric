<script setup>
import logoUrl from "../assets/meldfabric-logo.svg?inline";

defineProps({ large: Boolean });
</script>

<template>
  <img
    :src="logoUrl"
    alt="MeldFabric"
    class="brand-mark"
    :class="{ large }"
    width="30"
    height="30"
  />
</template>
