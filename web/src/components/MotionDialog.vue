<script setup>
import { onMounted, onBeforeUnmount, ref } from "vue";
import { registerDialog } from "../dialogs.js";
import { useMotion } from "../motion.js";
defineProps({
  labelledby: String,
  dismissible: { type: Boolean, default: true },
});
const emit = defineEmits(["dismiss"]);
const dialog = ref(),
  shade = ref(),
  surface = ref(),
  closing = ref(false);
const previous = document.activeElement;
const { play } = useMotion();
let unregister;

onMounted(() => {
  dialog.value.showModal();
  unregister = registerDialog(dialog.value);
  play(shade.value, [{ opacity: 0 }, { opacity: 1 }], "dialogEnter");
  play(
    surface.value,
    [
      { opacity: 0, transform: "translateY(8px) scale(.99)" },
      { opacity: 1, transform: "none" },
    ],
    "dialogEnter",
  );
});
async function dismiss(value = false) {
  if (closing.value) return;
  closing.value = true;
  const { opacity, transform } = getComputedStyle(surface.value);
  await Promise.all([
    play(
      shade.value,
      [{ opacity: getComputedStyle(shade.value).opacity }, { opacity: 0 }],
      "dialogExit",
    ),
    play(
      surface.value,
      [
        { opacity, transform },
        { opacity: 0, transform: "translateY(4px)" },
      ],
      "dialogExit",
    ),
  ]);
  emit("dismiss", value);
}
onBeforeUnmount(() => {
  dialog.value?.close();
  unregister?.();
  if (previous?.isConnected && !previous.closest("[inert]"))
    previous.focus({ preventScroll: true });
  else
    document
      .querySelector(".editor-head h2, .section-head h2, #pageTitle")
      ?.focus({ preventScroll: true });
});
</script>
<template>
  <dialog
    ref="dialog"
    :aria-labelledby="labelledby"
    :aria-busy="closing"
    @cancel.prevent="dismissible && dismiss()"
    @click="
      (event) => {
        if (dismissible && event.target === dialog) dismiss();
      }
    "
  >
    <div ref="shade" class="dialog-shade" aria-hidden="true" />
    <div ref="surface" class="dialog-surface" :inert="closing">
      <slot :dismiss="dismiss" :closing="closing" />
    </div>
  </dialog>
</template>
