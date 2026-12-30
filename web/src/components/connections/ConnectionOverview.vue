<script setup>
import { computed } from "vue";
import { connectionProtocol } from "../../domain/metadata.js";
import { providerBrand } from "../../domain/modelBrands.js";
import { state } from "../../store.js";
import Icon from "../Icon.vue";
import TechnicalId from "../TechnicalId.vue";

const props = defineProps({ resource: { type: Object, required: true }, mcp: Boolean });
defineEmits(["edit"]);
const brand = computed(() => (props.mcp ? null : providerBrand(props.resource.base_url)));
const credential = computed(() =>
  props.mcp ? props.resource.credential_secret_ref : props.resource.api_key_secret_ref,
);
</script>

<template>
  <section class="connection-overview" aria-label="连接概览">
    <header>
      <span class="entity-symbol">
        <img v-if="brand" :src="brand.src" :alt="brand.name" width="20" height="20" />
        <Icon v-else :name="mcp ? 'extensions' : 'resources'" />
      </span>
      <TechnicalId label="服务地址" :value="mcp ? resource.url : resource.base_url" plain />
      <UiButton
        :aria-label="mcp ? '编辑连接' : '编辑提供商'"
        :disabled="state.saving"
        @click="$emit('edit')"
      >
        <Icon name="edit" /><span>编辑连接</span>
      </UiButton>
    </header>
    <dl>
      <div>
        <dt>{{ mcp ? "传输协议" : "协议适配器" }}</dt>
        <dd>{{ connectionProtocol(resource) }}</dd>
      </div>
      <div>
        <dt>{{ mcp ? "认证凭据" : "API Key" }}</dt>
        <dd>{{ credential ? "已配置" : "未配置" }}</dd>
      </div>
      <div>
        <dt>请求超时</dt>
        <dd>{{ resource.timeout_seconds }} 秒</dd>
      </div>
      <slot>
        <div>
          <dt>自定义 Header</dt>
          <dd>{{ Object.keys(resource.headers).length }} 项</dd>
        </div>
      </slot>
    </dl>
  </section>
</template>
