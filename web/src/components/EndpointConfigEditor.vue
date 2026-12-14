<script setup>
import { computed, onMounted, ref } from "vue";
import { api, post } from "../api.js";
import { collection, notify } from "../store.js";
import SelectControl from "./SelectControl.vue";
import SettingRow from "./SettingRow.vue";
import EndpointKeyDialog from "./EndpointKeyDialog.vue";
import RequiredValue from "./RequiredValue.vue";

const props = defineProps({
  entityId: String,
  creating: Boolean,
});
const draft = defineModel("draft", { type: Object, required: true });
const keys = ref([]);
const revealed = ref(null);
const loadingKeys = ref(false);

const targetItems = computed(() =>
  (draft.value.target_type === "agent" ? collection("agents") : collection("orchestrations"))
    .filter((item) => item.enabled !== false)
    .map((item) => ({ value: item.id, label: item.display_name || item.name })),
);

function changeTargetType(type) {
  if (type === draft.value.target_type) return;
  draft.value.target_type = type;
  changeTarget(targetItems.value[0]?.value || null);
  if (type === "orchestration")
    draft.value.protocols = draft.value.protocols.filter((item) => item !== "a2a");
}

function changeTarget(id) {
  if (id === draft.value.target_ref) return;
  draft.value.target_ref = id;
  if (draft.value.target_type === "agent")
    draft.value.description =
      collection("agents").find((item) => item.id === id)?.description || "";
}

function toggleProtocol(protocol) {
  draft.value.protocols = draft.value.protocols.includes(protocol)
    ? draft.value.protocols.filter((item) => item !== protocol)
    : [...draft.value.protocols, protocol];
}

async function loadKeys() {
  if (props.creating) return;
  loadingKeys.value = true;
  try {
    keys.value = (
      await api(`/admin/endpoints/${props.entityId}/keys?include_inactive=false`)
    ).items;
  } catch (error) {
    notify(error.message, true);
  } finally {
    loadingKeys.value = false;
  }
}

async function createKey(kind) {
  try {
    revealed.value = await post(`/admin/endpoints/${props.entityId}/keys`, {
      kind,
    });
    await loadKeys();
  } catch (error) {
    notify(error.message, true);
  }
}

async function setStatus(key, status) {
  try {
    await api(`/admin/keys/${key.id}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
    notify(status === "revoked" ? "Key 已撤销" : "Key 状态已更新");
    await loadKeys();
  } catch (error) {
    notify(error.message, true);
  }
}

onMounted(loadKeys);
</script>

<template>
  <div class="endpoint-editor">
    <section class="editor-panel">
      <div class="stacked-fields">
        <label
          ><span>名称<RequiredMark /></span
          ><input v-model="draft.name" class="field" required placeholder="public_assistant"
        /></label>
        <label
          >用途备注<textarea
            v-model="draft.description"
            class="field"
            placeholder="说明这个端点面向的调用方和用途。"
          />
        </label>
      </div>
    </section>

    <section class="editor-panel">
      <div class="subsection-heading">
        <div>
          <h3>执行目标</h3>
        </div>
      </div>
      <div class="target-switch">
        <button
          type="button"
          :class="{ active: draft.target_type === 'agent' }"
          @click="changeTargetType('agent')"
        >
          Agent</button
        ><button
          type="button"
          :class="{ active: draft.target_type === 'orchestration' }"
          @click="changeTargetType('orchestration')"
        >
          编排
        </button>
      </div>
      <div class="settings-group">
        <SettingRow title="目标"
          ><SelectControl
            :model-value="draft.target_ref"
            :options="targetItems"
            required
            @update:model-value="changeTarget"
        /></SettingRow>
      </div>
    </section>

    <section class="editor-panel">
      <div class="subsection-heading">
        <div>
          <h3>开放协议</h3>
          <UiDescription>编排支持 REST 和 AG-UI。发布 A2A 时请选择 Agent。</UiDescription>
        </div>
      </div>
      <RequiredValue label="开放协议（至少一项）" :valid="draft.protocols.length > 0" />
      <div class="protocol-grid">
        <label
          v-for="protocol in ['rest', 'ag_ui', 'a2a']"
          :key="protocol"
          :class="{
            selected: draft.protocols.includes(protocol),
            disabled: protocol === 'a2a' && draft.target_type !== 'agent',
          }"
          ><input
            type="checkbox"
            :checked="draft.protocols.includes(protocol)"
            :disabled="protocol === 'a2a' && draft.target_type !== 'agent'"
            @change="toggleProtocol(protocol)"
          /><span
            ><strong>{{
              {
                rest: "REST",
                ag_ui: "AG-UI",
                a2a: "A2A",
              }[protocol]
            }}</strong
            ><small>{{
              {
                rest: "同步调用与结果返回",
                ag_ui: "标准化流式事件",
                a2a: "A2A 0.3 远程协作",
              }[protocol]
            }}</small></span
          ></label
        >
      </div>
    </section>

    <section v-if="!creating" class="editor-panel">
      <div class="collection-heading">
        <div>
          <h3>访问 Key</h3>
        </div>
        <div class="button-row">
          <UiButton variant="secondary" @click="createKey('agent_api')">生成 API Key</UiButton
          ><UiButton
            variant="secondary"
            :disabled="!draft.protocols.includes('a2a')"
            @click="createKey('remote_access')"
            >生成 A2A Key</UiButton
          >
        </div>
      </div>
      <div v-if="keys.length" class="key-list">
        <article v-for="key in keys" :key="key.id">
          <div>
            <code>{{ key.prefix }}…</code
            ><small
              >{{ key.kind === "agent_api" ? "API 调用" : "远程访问" }} ·
              {{ key.scopes.join(", ") }}</small
            >
          </div>
          <span class="state-pill" :class="key.status === 'active' ? 'on' : 'off'">{{
            key.status
          }}</span
          ><UiButton
            v-if="key.status === 'active'"
            variant="danger"
            @click="setStatus(key, 'revoked')"
          >
            撤销
          </UiButton>
        </article>
      </div>
      <p v-else-if="!loadingKeys" class="empty-copy">还没有为这个端点生成访问 Key。</p>
    </section>
  </div>

  <EndpointKeyDialog v-if="revealed" :issued-key="revealed" @dismiss="revealed = null" />
</template>
