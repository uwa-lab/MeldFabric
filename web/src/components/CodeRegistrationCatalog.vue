<script setup>
defineProps({
  items: { type: Array, default: () => [] },
  title: { type: String, default: "代码注册项" },
  actionLabel: { type: String, default: "创建配置" },
  actionable: { type: Boolean, default: true },
  usageLabel: { type: String, default: "仅供配置引用" },
  emptyText: { type: String, default: "暂无注册项。请确认启动时已导入注册模块。" },
});

defineEmits(["create"]);

function kindLabel(kind) {
  return (
    {
      tool: "Tool",
      plugin: "Plugin",
      hook: "Hook",
      hook_group: "Hook Group",
      intervention: "Intervention",
      intervention_group: "Intervention Group",
      graph_condition: "Graph Condition",
    }[kind] || kind
  );
}

function memberLabel(item) {
  const members = item.members || [];
  if (!members.length) return "无成员能力";
  const counts = members.reduce((result, member) => {
    result[member.kind] = (result[member.kind] || 0) + 1;
    return result;
  }, {});
  const summary = Object.entries(counts)
    .map(([kind, count]) => `${count} ${kind}`)
    .join(" · ");
  const details = [
    ...new Set(
      members.flatMap((member) =>
        member.kind === "tool" ? [member.name].filter(Boolean) : member.events || [],
      ),
    ),
  ];
  return details.length ? `${summary} · ${details.join(" / ")}` : summary;
}
</script>

<template>
  <section class="code-catalog">
    <header>
      <div>
        <h2>{{ title }}</h2>
      </div>
      <span>{{ items.length }}</span>
    </header>
    <div v-if="items.length" class="code-catalog-list">
      <article v-for="item in items" :key="item.id">
        <span class="code-catalog-mark">&lt;/&gt;</span>
        <div class="code-catalog-copy">
          <strong class="code-catalog-name" :title="item.name">{{ item.name }}</strong>
          <UiDescription :title="item.description">{{ item.description }}</UiDescription>
          <footer>
            <code :title="item.python_path">{{ item.python_path }}</code>
            <small v-if="item.members?.length" :title="memberLabel(item)">{{
              memberLabel(item)
            }}</small>
          </footer>
        </div>
        <div class="code-catalog-actions">
          <span class="code-catalog-kind">{{ kindLabel(item.kind) }}</span>
          <UiButton v-if="actionable" variant="secondary" @click="$emit('create', item)">
            {{ actionLabel }}
          </UiButton>
          <span v-else class="code-catalog-usage">{{ usageLabel }}</span>
        </div>
      </article>
    </div>
    <p v-else class="empty-state">{{ emptyText }}</p>
  </section>
</template>
