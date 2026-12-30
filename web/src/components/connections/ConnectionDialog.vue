<script setup>
import { ref, useId } from "vue";
import { validateFields } from "../../formValidation.js";
import { saveEntity, state } from "../../store.js";
import ModalFrame from "../ModalFrame.vue";
import ConnectionEditor from "./ConnectionEditor.vue";
import ModelEditor from "./ModelEditor.vue";

const props = defineProps({
  type: { type: String, required: true },
  resource: { type: Object, required: true },
  title: String,
  description: String,
});
const emit = defineEmits(["dismiss", "saved"]);
const draft = ref(JSON.parse(JSON.stringify(props.resource)));
const secret = ref("");
const form = ref();
const formId = useId();

async function validate() {
  return !state.saving && (await validateFields(form.value)) && form.value?.isConnected;
}

async function save(dismiss) {
  if (!(await validate())) return;
  try {
    const saved = await saveEntity(props.type, draft.value, draft.value.id, secret.value);
    if (saved && form.value?.isConnected) {
      emit("saved", saved, Boolean(secret.value));
      dismiss();
    }
  } catch {
    // The store reports the error. Preserve the draft for another attempt.
  }
}
</script>
<template>
  <ModalFrame
    class="connection-dialog"
    :title="title"
    :description="description"
    :dismissible="!state.saving"
    @dismiss="emit('dismiss')"
  >
    <template #default="{ dismiss }">
      <form ref="form" :id="formId" novalidate @submit.prevent="save(dismiss)">
        <ModelEditor v-if="type === 'models'" v-model:draft="draft" provider-locked />
        <ConnectionEditor
          v-else
          v-model:draft="draft"
          v-model:secret="secret"
          :mcp="type === 'mcp_servers'"
        />
      </form>
    </template>
    <template #footer="{ dismiss, closing }">
      <slot name="actions" :draft="draft" :validate="validate" :closing="closing" />
      <UiButton :disabled="closing || state.saving" @click="dismiss()">取消</UiButton>
      <UiButton
        variant="primary"
        type="submit"
        :form="formId"
        :busy="state.saving"
        :disabled="closing"
        >保存</UiButton
      >
    </template>
  </ModalFrame>
</template>
