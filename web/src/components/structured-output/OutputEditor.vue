<script setup>
import { computed, defineAsyncComponent, ref } from "vue";
import { toolNamePattern } from "../../formValidation.js";
import RequiredValue from "../RequiredValue.vue";
import ToggleSwitch from "../ToggleSwitch.vue";
import Icon from "../Icon.vue";
import OutputFields from "./OutputFields.vue";
import { canDesign, emptyObject } from "./schema.js";

const OutputFieldDialog = defineAsyncComponent(() => import("./OutputFieldDialog.vue"));
const OutputSourceDialog = defineAsyncComponent(() => import("./OutputSourceDialog.vue"));
const output = defineModel({ type: Object, required: true });
const schema = computed(() =>
  Object.keys(output.value.json_schema).length ? output.value.json_schema : emptyObject(),
);
const count = computed(() => Object.keys(schema.value.properties || {}).length);
const visual = computed(() => canDesign(schema.value));
const editing = ref(null),
  source = ref("");
function closeDialog(value) {
  if (value) {
    output.value.json_schema = value.schema;
    if (value.name) output.value.name = value.name;
  }
  editing.value = null;
  source.value = "";
}
</script>
<template>
  <div class="subsection-heading">
    <div>
      <h3>结构化输出</h3>
      <UiDescription>定义模型返回的 JSON 字段，需要模型支持工具调用。</UiDescription>
    </div>
    <ToggleSwitch v-model="output.enabled" aria-label="结构化输出" />
  </div>
  <div v-if="output.enabled" class="output-designer">
    <div class="output-metadata">
      <label
        ><span>输出类型名称<RequiredMark /></span>
        <input
          v-model="output.name"
          class="field"
          required
          :pattern="toolNamePattern"
          title="类型名限 1–64 个英文字母、数字、下划线或连字符"
        />
      </label>
      <label
        ><span>输出描述</span>
        <input
          v-model="output.description"
          class="field"
          :placeholder="schema.description || '向模型说明这个结果的用途，例如提取订单明细'"
        />
      </label>
    </div>
    <section class="output-contract">
      <RequiredValue v-if="visual" :valid="count > 0" label="返回字段" />
      <header>
        <strong
          >返回字段 <span v-if="count" class="output-count">{{ count }}</span></strong
        >
        <div class="output-actions">
          <UiButton variant="ghost" @click="source = 'schema'"
            ><Icon name="config" /> JSON Schema</UiButton
          >
          <UiButton @click="source = 'example'">快速生成</UiButton>
          <UiButton v-if="visual" variant="primary" @click="editing = { path: [] }"
            ><Icon name="plus" />添加字段</UiButton
          >
        </div>
      </header>
      <OutputFields
        v-if="count"
        :schema="schema"
        :editable="visual"
        @source="source = 'schema'"
        @edit="editing = $event"
      />
      <div v-else-if="visual" class="output-empty">
        <strong>还没有定义返回字段</strong>
        <UiDescription>逐个添加字段，或通过 JSON 示例、Pydantic 类快速生成。</UiDescription>
      </div>
      <footer v-if="visual && count">
        <span><RequiredMark /> 必填字段</span>
        <ToggleSwitch
          :model-value="schema.additionalProperties !== false"
          label="允许顶层额外字段"
          @update:model-value="output.json_schema = { ...schema, additionalProperties: $event }"
        />
      </footer>
      <footer v-else-if="!visual">此结构包含引用或复合规则，请在 JSON Schema 中编辑。</footer>
    </section>
    <Disclosure :open="!!output.prompt">
      <template #title>格式纠正提示词</template>
      <label>
        <UiDescription>模型只返回普通文本时，用这段提示让它按已定义的字段重新输出。</UiDescription>
        <textarea
          v-model="output.prompt"
          class="field"
          aria-label="格式纠正提示词"
          placeholder="留空使用默认提示词"
        />
      </label>
    </Disclosure>
    <OutputFieldDialog v-if="editing" :target="editing" :schema="schema" @dismiss="closeDialog" />
    <OutputSourceDialog
      v-if="source"
      :mode="source"
      :schema="schema"
      :name="output.name"
      @dismiss="closeDialog"
    />
  </div>
</template>
