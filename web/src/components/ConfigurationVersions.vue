<script setup>
import { ref, computed, onMounted } from "vue";
import { api } from "../api.js";
import { notify } from "../store.js";
const props = defineProps({ initial: Number, disabled: Boolean });
const emit = defineEmits(["select"]);
function choose(item) {
  selected.value[tab.value] = item;
  emit("select", item?.source_generation ?? item?.generation);
}
const tab = ref("generations");
const history = ref(null);
const snapshots = ref([]);
const loading = ref(false);
const selected = ref({});
const versions = computed(() =>
  tab.value === "snapshots" ? snapshots.value : history.value?.items || [],
);
function switchTab(next) {
  tab.value = next;
  const current =
    selected.value[next] ||
    versions.value.find(
      (item) => item.generation === (props.initial || history.value?.active_generation),
    );
  choose(current || versions.value[0]);
}

async function loadVersions(more = false) {
  loading.value = true;
  try {
    if (more) {
      const page = await api(
        `/admin/config/generations?before=${history.value.items.at(-1).generation}`,
      );
      history.value.items.push(...page.items);
      history.value.has_more = page.has_more;
    } else {
      const [generations, saved] = await Promise.all([
        api("/admin/config/generations"),
        api("/admin/config/snapshots"),
      ]);
      history.value = generations;
      snapshots.value = saved.items;
      switchTab("generations");
    }
  } catch (error) {
    if (!more) emit("select", null);
    notify(error.message, true);
  } finally {
    loading.value = false;
  }
}

onMounted(() => loadVersions());
</script>
<template>
  <div class="version-source">
    <div class="target-switch">
      <button
        type="button"
        v-for="(name, key) in { generations: '配置版本', snapshots: '备份' }"
        :key="key"
        :class="{ active: tab === key }"
        :aria-pressed="tab === key"
        :disabled="!history || disabled"
        @click="switchTab(key)"
      >
        {{ name }}
      </button>
    </div>
    <div class="transfer-versions">
      <UiButton v-if="!loading && !history" @click="loadVersions()">重新读取</UiButton>
      <button
        v-for="item in versions"
        type="button"
        :key="item.id || item.generation"
        :aria-pressed="selected[tab] === item"
        :disabled="disabled"
        @click="choose(item)"
      >
        <span v-if="item.version" :title="item.label"
          >v{{ item.version }} · {{ item.label || "未命名备份" }}</span
        >
        <span v-else
          >#{{ item.generation }}
          <small v-if="item.generation === history.active_generation" class="live">运行中</small>
          <small v-if="item.generation === history.latest_generation">最新</small>
        </span>
        <time :datetime="item.created_at" :title="new Date(item.created_at).toLocaleString()"
          ><template v-if="item.version">#{{ item.source_generation }} · </template
          >{{
            new Date(item.created_at).toLocaleString("zh-CN", {
              dateStyle: "short",
              timeStyle: "short",
            })
          }}</time
        >
      </button>
      <UiButton
        v-if="tab === 'generations' && history?.has_more"
        variant="ghost"
        :busy="loading"
        @click="loadVersions(true)"
        >加载更早版本</UiButton
      >
      <UiDescription v-if="!versions.length && (loading || history)">{{
        loading ? "正在读取…" : "暂无备份"
      }}</UiDescription>
    </div>
  </div>
</template>
