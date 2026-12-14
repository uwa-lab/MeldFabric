<script setup>
import { ref } from "vue";
import { useRouter } from "vue-router";
import { notify, references } from "../store.js";
import ModalFrame from "./ModalFrame.vue";

const props = defineProps({ entityId: { type: String, required: true } });
const router = useRouter();
const referenceData = ref(null);

async function showReferences() {
  try {
    referenceData.value = await references(props.entityId);
  } catch (error) {
    notify(error.message, true);
  }
}
</script>

<template>
  <UiButton variant="secondary" @click="showReferences">查看引用</UiButton>
  <ModalFrame v-if="referenceData" title="资源引用" @dismiss="referenceData = null">
    <div v-if="referenceData.total" class="reference-groups">
      <section v-for="group in referenceData.groups" :key="group.module">
        <h3>{{ group.label }}</h3>
        <button
          v-for="item in group.items"
          :key="item.owner_id + item.usage"
          type="button"
          @click="
            referenceData = null;
            router.push(item.href);
          "
        >
          <span
            ><strong>{{ item.owner_name }}</strong
            ><small>{{ item.usage }}</small></span
          ><span>前往 →</span>
        </button>
      </section>
    </div>
    <p v-else class="empty-state">当前没有其他配置引用此项。</p>
  </ModalFrame>
</template>
