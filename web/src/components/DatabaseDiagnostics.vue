<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { api, post } from "../api.js";
import { notify } from "../store.js";
import Icon from "./Icon.vue";

const path = "/admin/system/database";
const targets = [
  { key: "system_db", label: "系统库" },
  { key: "agent_db", label: "Agent 存储库" },
];
const engines = { sqlite: "SQLite", postgresql: "PostgreSQL", mysql: "MySQL" };
const settings = ref(null);
const loading = ref(false);
const failed = ref(false);
const checks = reactive({});
const busy = computed(() => loading.value || targets.some(({ key }) => checks[key]?.busy));
const unhealthy = computed(
  () => failed.value || targets.some(({ key }) => checks[key]?.reachable === false),
);

async function load() {
  if (loading.value) return;
  loading.value = true;
  try {
    settings.value = await api(path);
    failed.value = false;
  } catch (error) {
    failed.value = true;
    notify(error.message, true);
  } finally {
    loading.value = false;
  }
}

async function test({ key, label }, silent = false) {
  if (checks[key]?.busy) return;
  checks[key] = { ...checks[key], busy: true };
  try {
    checks[key] = await post(path + "/test", { target: key });
  } catch (error) {
    checks[key] = { reachable: false, error: error.message };
  }
  const result = checks[key];
  if (!silent)
    notify(
      result.reachable ? label + "连接正常" : label + "连接失败（" + result.error + "）",
      !result.reachable,
    );
}

async function checkAll() {
  if (!settings.value) await load();
  if (settings.value) await Promise.all(targets.map((target) => test(target, true)));
}
defineExpose({ checkAll, unhealthy, busy });
onMounted(load);
</script>

<template>
  <section class="database-board" id="database" aria-label="数据库连接">
    <header>
      <h2>数据库连接</h2>
      <div v-if="settings?.service" class="database-service">
        <span>{{ settings.service.engine === "sqlite" ? "状态目录" : "数据库服务" }}</span>
        <code :title="settings.service.address">{{ settings.service.address }}</code>
      </div>
      <UiButton v-if="failed" :busy="loading" @click="load">重新读取</UiButton>
    </header>
    <div v-if="settings" class="database-targets">
      <article v-for="target in targets" :key="target.key" :aria-label="target.label">
        <div class="database-identity">
          <Icon name="database" />
          <strong>{{ target.label }}</strong>
          <small>{{ engines[settings.service?.engine ?? settings[target.key].engine] }}</small>
        </div>
        <div class="database-location">
          <span :title="settings[target.key].name">{{ settings[target.key].name }}</span>
          <small v-if="settings[target.key].address" :title="settings[target.key].address">{{
            settings[target.key].address
          }}</small>
        </div>
        <div class="database-probe">
          <div
            role="status"
            :class="{
              success: checks[target.key]?.reachable,
              danger: checks[target.key]?.reachable === false,
            }"
          >
            <span class="state-dot" />
            <template v-if="!checks[target.key]">未测试</template>
            <template v-else-if="checks[target.key].busy">测试中</template>
            <template v-else-if="checks[target.key].reachable">连接正常</template>
            <template v-else>连接失败</template>
            <small v-if="!checks[target.key]?.busy && checks[target.key]?.latency_ms != null"
              >{{ checks[target.key].latency_ms.toFixed(2) }} ms</small
            >
          </div>
          <UiButton
            :aria-label="'测试' + target.label + '连接'"
            :busy="checks[target.key]?.busy"
            @click="test(target)"
            >测试连接</UiButton
          >
        </div>
        <UiDescription v-if="checks[target.key]?.error" class="probe-error">{{
          checks[target.key].error
        }}</UiDescription>
      </article>
    </div>
    <UiDescription v-else role="status">{{
      failed ? "未能读取数据库连接信息" : "正在读取连接信息…"
    }}</UiDescription>
  </section>
</template>
