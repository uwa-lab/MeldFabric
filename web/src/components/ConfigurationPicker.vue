<script setup>
import { computed, ref } from "vue";
import { orchestrationKinds } from "../domain/metadata.js";
import { groupNames } from "../domain/transfer.js";
import Disclosure from "./Disclosure.vue";

const props = defineProps({ status: Object, disabled: Boolean, loading: Boolean });
const inactive = computed(() => !props.status || props.loading || props.disabled);
const roots = defineModel({ type: Array, required: true });
const search = ref("");
const query = computed(() => search.value.trim().toLowerCase());
const visible = computed(() =>
  Object.entries(props.status?.groups || {})
    .map(([key, items]) => {
      const results = items.filter((item) =>
        [item.name, groupNames[key], item.detail, item.id].some((text) =>
          text?.toLowerCase().includes(query.value),
        ),
      );
      return {
        key,
        items: results,
        count: results.filter((item) => props.status.selected.has(item.id)).length,
      };
    })
    .filter((group) => group.items.length),
);

function isRequired(item) {
  return props.status.reasons.has(item.id);
}
function toggle(items, checked) {
  const next = new Set(roots.value);
  for (const item of items) {
    // A group toggle must preserve the item's own selection until its last owner is gone.
    if (isRequired(item)) continue;
    if (checked) next.add(item.id);
    else next.delete(item.id);
  }
  roots.value = [...next];
}
function reason(item) {
  return "由 " + [...props.status.reasons.get(item.id)].join("、") + " 依赖";
}
</script>
<template>
  <section class="transfer-summary transfer-picker" :aria-busy="loading">
    <div class="picker-toolbar">
      <input
        class="field"
        v-model="search"
        type="search"
        :disabled="disabled || !status"
        placeholder="搜索配置项"
        aria-label="搜索配置项"
        @keydown.enter.prevent
      />
      <UiButton variant="ghost" :disabled="inactive" @click="roots = status.all">全选</UiButton>
      <UiButton variant="ghost" :disabled="inactive" @click="roots = []">清空</UiButton>
    </div>
    <div v-if="status" class="summary-groups" :inert="loading">
      <UiDescription v-if="!visible.length">没有匹配的配置</UiDescription>
      <div class="picker-group" v-for="group in visible" :key="group.key">
        <input
          type="checkbox"
          :checked="group.count === group.items.length"
          :indeterminate="group.count > 0 && group.count < group.items.length"
          :aria-label="'选择全部' + groupNames[group.key]"
          :disabled="inactive || group.items.every(isRequired)"
          @change="toggle(group.items, $event.target.checked)"
        />
        <Disclosure :key="!!query" :open="!!query || visible.length === 1">
          <template #title>
            <strong>{{ groupNames[group.key] }}</strong>
            <span class="summary-names"
              >{{
                group.items
                  .slice(0, 2)
                  .map((item) => item.name)
                  .join("、")
              }}{{ group.items.length > 2 ? "…" : "" }}</span
            >
            <span class="summary-count">{{ group.count }} / {{ group.items.length }}</span>
          </template>
          <label
            v-for="item in group.items"
            :key="item.id"
            class="picker-item"
            :class="{ dependent: isRequired(item) }"
          >
            <input
              type="checkbox"
              :checked="status.selected.has(item.id)"
              :disabled="inactive || isRequired(item)"
              :aria-label="item.name"
              @change="toggle([item], $event.target.checked)"
            />
            <span :title="item.name">{{ item.name }}</span>
            <small v-if="isRequired(item)" :title="reason(item)">{{ reason(item) }}</small>
            <small v-else-if="item.detail">{{
              group.key === "orchestrations" ? orchestrationKinds[item.detail] : item.detail
            }}</small>
            <small v-if="item.enabled === false">已禁用</small>
          </label>
        </Disclosure>
      </div>
    </div>
    <div v-else class="summary-placeholder" role="status"><slot name="placeholder" /></div>
    <footer v-if="status" class="summary-footer">
      <span class="picker-note" :title="status.usesDefault ? '默认业务库跟随目标环境' : undefined"
        >已选 {{ status.selected.size }} 项，{{ status.reasons.size }} 项必选</span
      >
      <span v-if="status.usesDefault" class="picker-database">默认业务库跟随目标环境</span>
      <slot name="footer" />
    </footer>
  </section>
</template>
