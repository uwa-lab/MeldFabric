<script setup>
import { computed, ref } from "vue";
import { connectionProtocol } from "../../domain/metadata.js";
import ConfigurationModes from "../ConfigurationModes.vue";
import JsonValues from "../json-values/JsonValues.vue";

const props = defineProps({ mcp: Boolean, creating: Boolean });
const draft = defineModel("draft", { type: Object, required: true });
const secret = defineModel("secret", { type: String, default: "" });
const mode = ref("basic");
const address = computed(() => (props.mcp ? "url" : "base_url"));
const credential = computed(() =>
  props.mcp ? draft.value.credential_secret_ref : draft.value.api_key_secret_ref,
);
function validateHeaders(values, editing) {
  const names = new Set();
  if (editing) {
    for (const key of Object.keys(editing.parent)) {
      if (key !== editing.key) names.add(key.toLowerCase());
    }
  }
  for (const [name, value] of Object.entries(values)) {
    if (!/^[!#$%&'*+.^_`|~0-9A-Za-z-]+$/.test(name))
      throw new Error("Header 名称含有无效字符或空格。");
    if (names.has(name.toLowerCase())) throw new Error(`Header「${name}」重复，名称不区分大小写。`);
    if (/[\r\n]/.test(value)) throw new Error(`Header「${name}」的值不能换行。`);
    names.add(name.toLowerCase());
  }
}
</script>

<template>
  <section class="connection-panel">
    <header v-if="creating" class="connection-heading">
      <h2>连接配置</h2>
      <span>{{ connectionProtocol(draft) }}</span>
    </header>
    <ConfigurationModes v-model="mode" advanced-label="自定义 Header">
      <template #basic>
        <div class="connection-fields">
          <label>
            <span>名称<RequiredMark /></span>
            <input v-model="draft.name" class="field" aria-label="名称" required />
          </label>
          <label>
            <span>请求超时（秒）</span>
            <input
              v-model.number="draft.timeout_seconds"
              class="field"
              type="number"
              min="0"
              step="any"
              required
            />
          </label>
          <label class="full-field">
            <span>服务地址<RequiredMark /></span>
            <input
              v-model="draft[address]"
              class="field"
              type="url"
              required
              spellcheck="false"
              :placeholder="mcp ? 'https://example.com/mcp' : 'https://example.com/v1'"
            />
          </label>
          <label class="full-field">
            <span>{{ mcp ? "认证凭据" : "API Key" }}<small v-if="credential">已配置</small></span>
            <input
              v-model="secret"
              class="field"
              type="password"
              autocomplete="new-password"
              :placeholder="credential ? '留空沿用已保存的凭据' : '未设置'"
            />
          </label>
          <template v-if="mcp && (secret || credential)">
            <label>
              <span>认证 Header</span>
              <input
                v-model="draft.credential_header"
                class="field"
                required
                placeholder="Authorization"
                spellcheck="false"
              />
            </label>
            <label>
              <span>凭据前缀</span>
              <input
                v-model="draft.credential_scheme"
                class="field"
                placeholder="不加前缀"
                spellcheck="false"
              />
            </label>
          </template>
        </div>
      </template>
      <template #advanced>
        <JsonValues
          v-model="draft.headers"
          title="自定义 Header"
          headerless
          description="每个请求头的值均为文本。"
          :additional-properties="{ type: 'string' }"
          :validate="validateHeaders"
        >
          <template #empty><div class="connection-empty">未添加自定义 Header</div></template>
        </JsonValues>
      </template>
    </ConfigurationModes>
  </section>
</template>
