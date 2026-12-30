<script setup>
import { computed, ref, watch } from "vue";
import { modelCapabilities, modelCategories } from "../../domain/metadata.js";
import { collection, state } from "../../store.js";
import ChoiceControl from "../ChoiceControl.vue";
import SelectControl from "../SelectControl.vue";
import StructuredSettings from "../StructuredSettings.vue";
import JsonValues from "../json-values/JsonValues.vue";
import { openContainer } from "../../domain/jsonValues.js";

defineProps({ providerLocked: Boolean });
const draft = defineModel("draft", { type: Object, required: true });
const providers = computed(() => collection("model_providers"));
const provider = computed(() =>
  providers.value.find((item) => item.id === draft.value.provider_ref),
);
const providerOptions = computed(() =>
  providers.value
    .filter((item) => item.enabled !== false)
    .map((item) => ({ value: item.id, label: item.display_name || item.name })),
);
const schema = computed(() => {
  const schemas = state.features?.structured_schemas;
  return schemas?.model_parameters?.[provider.value?.adapter] || schemas?.json_object || {};
});
const llm = computed(() => draft.value.category === "llm");
const section = ref("inference");
watch(llm, () => {
  section.value = "inference";
});
const protocols = [
  { value: "chat_completions", label: "Chat Completions API" },
  { value: "responses", label: "Responses API" },
];
const support = [
  { value: null, label: "未知" },
  { value: true, label: "支持" },
  { value: false, label: "不支持" },
];
const inputs = computed(() => [
  { key: "temperature", label: "温度", min: 0, max: 2, placeholder: "默认", range: "0 – 2" },
  { key: "top_p", label: "Top P", min: 0, max: 1, placeholder: "默认", range: "0 – 1" },
  {
    key: "timeout_seconds",
    label: "请求超时（秒）",
    min: 0.1,
    placeholder: provider.value
      ? "继承提供商 · " + provider.value.timeout_seconds + " 秒"
      : "继承提供商",
  },
  { key: "max_retries", label: "最大重试次数", min: 0, step: 1, placeholder: "默认" },
]);

function reveal(event) {
  const panel = event.target.closest("[data-model-section]");
  if (panel) section.value = panel.dataset.modelSection;
}
</script>

<template>
  <section class="model-editor" @reveal-invalid-field="reveal">
    <div class="connection-fields">
      <div v-if="!providerLocked" class="full-field">
        <span>模型服务商<RequiredMark /></span>
        <SelectControl
          v-model="draft.provider_ref"
          aria-label="模型服务商"
          :options="providerOptions"
          required
        />
      </div>
      <label>
        <span>服务商模型 ID<RequiredMark /></span>
        <input
          v-model="draft.model_name"
          required
          class="field"
          spellcheck="false"
          placeholder="与提供商的模型 ID 一致"
        />
      </label>
      <div>
        <span>模型类别</span>
        <SelectControl
          v-model="draft.category"
          aria-label="模型类别"
          :options="modelCategories"
          required
        />
      </div>
    </div>
    <template v-if="llm">
      <div class="editor-tabs" role="tablist" aria-label="模型选项">
        <button
          v-for="[key, text] in [
            ['inference', '推理设置'],
            ['capabilities', '模型能力'],
            ['parameters', '额外参数'],
          ]"
          type="button"
          :key="key"
          role="tab"
          :aria-selected="section === key"
          :class="{ active: section === key }"
          @click="section = key"
        >
          {{ text }}
        </button>
      </div>
      <div v-show="section === 'inference'" class="inference-panel" data-model-section="inference">
        <div class="protocol-choice">
          <span>调用接口</span>
          <ChoiceControl
            :model-value="draft.protocol || 'chat_completions'"
            :options="protocols"
            aria-label="调用接口"
            @update:model-value="draft.protocol = $event"
          />
        </div>
        <div class="connection-fields sampling-fields">
          <label v-for="field in inputs" :key="field.key">
            <span
              >{{ field.label }}<small v-if="field.range">{{ field.range }}</small></span
            >
            <input
              class="field"
              type="number"
              :aria-label="field.label"
              :value="draft[field.key] ?? ''"
              :min="field.min"
              :max="field.max"
              :step="field.step || 'any'"
              :placeholder="field.placeholder"
              @input="
                draft[field.key] = $event.target.value === '' ? null : $event.target.valueAsNumber
              "
            />
          </label>
        </div>
      </div>
      <div
        v-show="section === 'capabilities'"
        data-model-section="capabilities"
        class="model-capabilities"
      >
        <div v-for="[key, label] in modelCapabilities" :key="key">
          <span>{{ label }}</span>
          <ChoiceControl v-model="draft.capabilities[key]" :aria-label="label" :options="support" />
        </div>
      </div>
    </template>
    <div v-show="!llm || section === 'parameters'" data-model-section="parameters">
      <JsonValues
        v-if="openContainer(schema) && !schema.required?.length"
        v-model="draft.parameters"
        title="额外推理参数"
        :headerless="llm"
        description="随模型请求发送，支持嵌套对象和列表。"
        :labels="llm ? schema.properties : undefined"
      >
        <template #empty><div class="connection-empty">未设置额外参数</div></template>
      </JsonValues>
      <StructuredSettings
        v-else
        v-model="draft.parameters"
        title="额外推理参数"
        :headerless="llm"
        :schema="schema"
      />
    </div>
  </section>
</template>
