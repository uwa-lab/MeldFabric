<script setup>
defineProps({ impact: { type: Object, required: true } });
</script>

<template>
  <section class="endpoint-impact">
    <strong>发布端点</strong>
    <UiDescription
      >保留 {{ impact.retained }} 个端点及 {{ impact.retained_keys }} 个本地 Key，新增
      {{ impact.added }} 个端点。</UiDescription
    >
    <div v-if="impact.indirect?.length" class="impact-block">
      <strong>下游配置发生变化</strong>
      <div>{{ impact.indirect.join("、") }}</div>
    </div>
    <div v-if="impact.removed.length" class="impact-block destructive">
      <strong>应用后移除</strong>
      <div class="impact-line" v-for="item in impact.removed" :key="item.id">
        <span :title="item.id">{{ item.name }}</span>
        <span>{{ item.keys ? "撤销 " + item.keys + " 个 Key" : "无关联 Key" }}</span>
      </div>
      <UiDescription v-if="impact.removed.some((item) => item.keys)"
        >恢复移除前的工作空间快照可重新启用关联 Key。手动撤销或过期的 Key
        将保持失效。</UiDescription
      >
    </div>
    <div v-if="impact.changed.length" class="impact-block">
      <strong>执行目标变更</strong>
      <div v-for="item in impact.changed" :key="item.id">
        <div class="impact-line">
          <span :title="item.id">{{ item.name }}</span>
          <span>保留 {{ item.keys }} 个 Key</span>
        </div>
        <UiDescription
          >{{ item.before
          }}<template v-if="item.before === item.after"> ({{ item.before_id }})</template> →
          {{ item.after
          }}<template v-if="item.before === item.after">
            ({{ item.after_id }})</template
          ></UiDescription
        >
      </div>
    </div>
  </section>
</template>
