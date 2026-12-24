<script setup>
import { computed, onMounted, ref } from "vue";
import { api } from "../api.js";
import { state, notify } from "../store.js";
import DatabaseDiagnostics from "../components/DatabaseDiagnostics.vue";
import PageHeadingCopy from "../components/PageHeadingCopy.vue";

const loading = ref(false);
const databases = ref(null);
const status = computed(() => state.configStatus);
const capabilities = computed(() => state.features);

const adapters = computed(() =>
  Object.entries(capabilities.value?.features || {})
    .filter(([key]) => !key.startsWith("database:") && !key.includes(":"))
    .map(([key, item]) => ({ key, ...item })),
);
const issues = computed(() => capabilities.value?.issues || []);
const instances = computed(() => status.value?.instances || []);
const readyInstances = computed(
  () => instances.value.filter((item) => item.status === "ready").length,
);
const availableAdapters = computed(() => adapters.value.filter((item) => item.available).length);
const health = computed(() => {
  if (issues.value.length || databases.value?.unhealthy)
    return { label: "需要处理", tone: "danger" };
  if (status.value?.has_unapplied_changes) return { label: "有配置待应用", tone: "warning" };
  if (!status.value?.fully_applied) return { label: "正在同步", tone: "warning" };
  return { label: "运行正常", tone: "success" };
});
const configSteps = computed(() => {
  const current = status.value;
  return [
    {
      title: "最新配置",
      complete: current && !current.has_unapplied_changes,
      ready: "已应用",
      pending: "待应用",
      description: "最近保存的配置",
    },
    {
      title: "运行配置",
      complete: current?.fully_applied,
      ready: "已同步",
      pending: "同步中",
      description: "各进程应加载的配置",
    },
    {
      title: "当前进程",
      complete: current && current.local_generation === current.active_generation,
      ready: "已更新",
      pending: "待更新",
      description: "本进程已加载的配置",
    },
  ];
});

async function refresh(checkDatabases = false) {
  loading.value = true;
  try {
    const [configStatus, features] = await Promise.all([
      api("/admin/runtime/config-status"),
      api("/admin/runtime/capabilities"),
      checkDatabases && databases.value.checkAll(),
    ]);
    Object.assign(state, { configStatus, features });
  } catch (error) {
    notify(error.message, true);
  } finally {
    loading.value = false;
  }
}
onMounted(() => refresh());
</script>

<template>
  <div class="page diagnostics-page">
    <section class="management-hero diagnostic-hero" :class="health.tone">
      <PageHeadingCopy
        eyebrow="RUNTIME HEALTH"
        :title="health.label"
        :description="`${readyInstances}/${instances.length} 个实例就绪 · ${availableAdapters}/${adapters.length} 项可选能力可用`"
      />
      <UiButton
        variant="secondary"
        :busy="loading"
        :disabled="databases?.busy"
        @click="refresh(true)"
        >重新检查</UiButton
      >
    </section>

    <section class="config-progress" aria-label="配置应用状态">
      <template v-for="(step, index) in configSteps" :key="step.title">
        <i v-if="index" aria-hidden="true">→</i>
        <article>
          <span aria-hidden="true">0{{ index + 1 }}</span>
          <div>
            <small>{{ step.title }}</small>
            <strong :class="!status ? 'unknown' : step.complete ? 'success' : 'warning'">
              {{ !status ? "待检查" : step.complete ? step.ready : step.pending }}
            </strong>
          </div>
          <p>{{ step.description }}</p>
        </article>
      </template>
    </section>

    <DatabaseDiagnostics ref="databases" />

    <div class="diagnostic-grid">
      <section class="runtime-board">
        <header>
          <div>
            <h2>运行实例</h2>
            <UiDescription>共享控制数据库中仍有心跳的进程。</UiDescription>
          </div>
          <span>{{ instances.length }}</span>
        </header>
        <div v-if="instances.length" class="instance-board">
          <article v-for="item in instances" :key="item.instance_id">
            <span class="instance-mark" :class="item.status === 'ready' ? 'on' : 'off'">
              {{ (item.hostname || item.instance_id).slice(0, 1).toUpperCase() }}
            </span>
            <div>
              <strong>{{ item.hostname || item.instance_id }}</strong>
              <small
                >PID {{ item.process_id }} ·
                {{
                  item.config_generation === status?.active_generation ? "配置已同步" : "配置待同步"
                }}</small
              >
            </div>
            <span class="status-word" :class="item.status === 'ready' ? 'on' : 'off'">
              {{ item.status === "ready" ? "就绪" : item.status }}
            </span>
          </article>
        </div>
        <p v-else class="empty-copy">暂时没有运行实例心跳。</p>
      </section>

      <section class="capability-board">
        <header>
          <div>
            <h2>运行能力</h2>
          </div>
        </header>
        <div class="capability-matrix">
          <article
            v-for="item in adapters"
            :key="item.key"
            :class="{ unavailable: !item.available }"
          >
            <span class="state-dot" :class="item.available ? 'on' : 'off'" />
            <div>
              <strong>{{ item.label }}</strong
              ><small>{{ item.available ? "可用" : item.reason }}</small>
            </div>
          </article>
        </div>
      </section>
    </div>

    <section v-if="issues.length" class="issue-board">
      <header>
        <span>!</span>
        <div>
          <h2>需要处理</h2>
        </div>
      </header>
      <div>
        <article v-for="issue in issues" :key="issue.key">
          <div>
            <strong>{{ issue.label }}</strong>
            <p>{{ issue.message }}</p>
          </div>
          <code v-if="issue.extra">pip install "meldfabric[{{ issue.extra }}]"</code>
        </article>
      </div>
    </section>
  </div>
</template>
