<script setup>
import { computed, onMounted, ref } from "vue";
import { api, post } from "../api.js";
import { confirmAction } from "../dialogs.js";
import { load, notify, state } from "../store.js";
import BrandMark from "./BrandMark.vue";
import SelectControl from "./SelectControl.vue";

defineEmits(["exit"]);

const source = ref("active");
const snapshots = ref([]);
const busy = ref(false);
const sources = computed(() => [
  { value: "active", label: "当前生效配置" },
  ...snapshots.value.map((item) => ({
    value: String(item.version),
    label: item.label ? `${item.label} · 快照 ${item.version}` : `快照 ${item.version}`,
  })),
]);

onMounted(async () => {
  try {
    snapshots.value = (await api("/admin/config/snapshots")).items;
  } catch (error) {
    notify(error.message, true);
  }
});

async function rebuild() {
  if (busy.value || !(await confirmAction("用所选配置创建一份新草稿？"))) return;
  busy.value = true;
  const status = state.configStatus;
  try {
    const path =
      source.value === "active"
        ? "/admin/config/rebuild-draft"
        : `/admin/config/snapshots/${source.value}/restore`;
    await post(path, {
      confirm: true,
      expected_generation: status.latest_generation,
      expected_catalog_digest: status.code_catalog_digest,
    });
    await load();
    notify("已创建新草稿，检查后可应用");
  } catch (error) {
    notify(error.message, true);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="login-screen">
    <form class="login-card" @submit.prevent="rebuild">
      <BrandMark large />
      <div class="login-heading">
        <h1>恢复配置草稿</h1>
        <UiDescription>最新草稿无法读取。选择有效配置创建一份新草稿。</UiDescription>
      </div>
      <p class="form-error" role="alert">{{ state.configStatus.draft_error.message }}</p>
      <SelectControl v-model="source" :options="sources" aria-label="恢复来源" />
      <UiButton type="submit" variant="primary" :busy="busy">创建新草稿</UiButton>
      <UiButton variant="ghost" @click="$emit('exit')">退出</UiButton>
    </form>
  </section>
</template>
