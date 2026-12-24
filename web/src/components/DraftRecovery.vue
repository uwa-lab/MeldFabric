<script setup>
import { computed, onMounted, ref } from "vue";
import { api, post } from "../api.js";
import { confirmAction } from "../dialogs.js";
import { load, notify, state } from "../store.js";
import WorkspaceSnapshot from "./WorkspaceSnapshot.vue";
import BrandMark from "./BrandMark.vue";
import SelectControl from "./SelectControl.vue";

defineEmits(["exit"]);

const source = ref("active");
const snapshots = ref([]);
const busy = ref(false);
const snapshot = ref(null);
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

function reload() {
  window.location.reload();
}

async function rebuild() {
  if (busy.value) return;
  if (source.value !== "active") {
    snapshot.value = snapshots.value.find((item) => String(item.version) === source.value);
    return;
  }
  if (!(await confirmAction("用当前生效配置创建一份新草稿？"))) return;
  busy.value = true;
  const status = state.configStatus;
  try {
    await post("/admin/config/rebuild-draft", {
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
        <UiDescription
          >最新草稿无法读取。可用生效配置重建草稿，或恢复并应用工作空间快照。</UiDescription
        >
      </div>
      <p class="form-error" role="alert">{{ state.configStatus.draft_error.message }}</p>
      <SelectControl v-model="source" :options="sources" aria-label="恢复来源" />
      <UiButton type="submit" variant="primary" :busy="busy">{{
        source === "active" ? "创建新草稿" : "预览恢复影响"
      }}</UiButton>
      <UiButton variant="ghost" @click="$emit('exit')">退出</UiButton>
    </form>
    <WorkspaceSnapshot
      v-if="snapshot"
      :snapshot="snapshot"
      restore
      @dismiss="snapshot = null"
      @restored="reload"
    />
  </section>
</template>
