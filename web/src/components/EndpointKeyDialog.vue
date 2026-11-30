<script setup>
import { computed } from "vue";
import { notify } from "../store.js";
import CodeExample from "./CodeExample.vue";
import Disclosure from "./Disclosure.vue";
import ModalFrame from "./ModalFrame.vue";
import TechnicalId from "./TechnicalId.vue";

const props = defineProps({ issuedKey: { type: Object, required: true } });
defineEmits(["dismiss"]);

const isA2A = computed(() => props.issuedKey.kind === "remote_access");
const message = { role: "user", content: "你好" };
const protocols = {
  rest: {
    label: "REST",
    body: { thread_id: "demo-thread", messages: [message] },
  },
  ag_ui: {
    label: "AG-UI",
    body: {
      threadId: "demo-thread",
      runId: "run-001",
      messages: [{ id: "message-001", ...message }],
    },
  },
  a2a: {
    label: "A2A JSON-RPC",
    body: {
      jsonrpc: "2.0",
      id: "request-001",
      method: "message/send",
      params: {
        message: {
          kind: "message",
          messageId: "message-001",
          role: "user",
          parts: [{ kind: "text", text: message.content }],
        },
      },
    },
  },
};

function shellQuote(value) {
  return "'" + value.replaceAll("'", "'\\''") + "'";
}

function curlExample({ protocol, url }) {
  return [
    `curl ${protocol === "ag_ui" ? "-sSN" : "-sS"} -X POST ${shellQuote(url)}`,
    "  -H 'Authorization: Bearer <KEY>'",
    "  -H 'Content-Type: application/json'",
    ...(protocol === "a2a" ? [] : ["  -H 'X-User-ID: user-001'"]),
    ...(protocol === "ag_ui" ? ["  -H 'Accept: text/event-stream'"] : []),
    `  -d ${shellQuote(JSON.stringify(protocols[protocol].body))}`,
  ].join(" " + "\\" + "\n");
}

async function copyKey() {
  try {
    await navigator.clipboard.writeText(props.issuedKey.value);
    notify("Key 已复制");
  } catch {
    notify("无法访问剪贴板，请手动复制", true);
  }
}
</script>

<template>
  <ModalFrame
    :title="isA2A ? 'A2A Key 已生成' : 'API Key 已生成'"
    description="请保存完整 Key，关闭后无法再次查看。"
    @dismiss="$emit('dismiss')"
  >
    <div class="generated-key-dialog">
      <code>{{ issuedKey.value }}</code>

      <div v-if="issuedKey.connections.length" class="endpoint-key-connections">
        <UiDescription v-if="isA2A">
          接入远程 Agent 时，填写 Agent Card 地址，并把此 Key 配为 Bearer 凭据。
        </UiDescription>
        <UiDescription v-else>
          请求使用 <code>Authorization: Bearer &lt;API Key&gt;</code>。默认用
          <code>X-User-ID</code> 指定用户。
        </UiDescription>

        <section v-for="connection in issuedKey.connections" :key="connection.protocol">
          <TechnicalId
            v-if="connection.agent_card_url"
            label="Agent Card"
            detail="GET"
            :value="connection.agent_card_url"
            :title="connection.agent_card_url"
          />
          <TechnicalId
            :label="protocols[connection.protocol].label"
            detail="POST"
            :value="connection.url"
            :title="connection.url"
          />
          <UiDescription v-if="!connection.published">
            启用端点并应用协议配置后，即可使用此地址。
          </UiDescription>
        </section>
      </div>
      <UiDescription v-else>为端点开放 REST 或 AG-UI，保存并应用配置后即可调用。</UiDescription>

      <Disclosure v-if="issuedKey.connections.length">
        <template #title>查看 curl 示例</template>
        <div class="endpoint-key-examples">
          <CodeExample
            v-for="connection in issuedKey.connections"
            :key="connection.protocol"
            :title="protocols[connection.protocol].label"
            language="sh"
            :code="curlExample(connection)"
          />
        </div>
      </Disclosure>
    </div>
    <template #footer>
      <UiButton variant="primary" @click="copyKey">复制 Key</UiButton>
    </template>
  </ModalFrame>
</template>
