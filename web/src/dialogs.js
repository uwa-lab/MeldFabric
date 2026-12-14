import { shallowRef } from "vue";
export const activeDialog = shallowRef(null);
const openDialogs = [];

export function registerDialog(element) {
  openDialogs.push(element);
  activeDialog.value = element;
  document.documentElement.classList.add("modal-open");
  return () => {
    openDialogs.splice(openDialogs.indexOf(element), 1);
    activeDialog.value = openDialogs.at(-1) || null;
    document.documentElement.classList.toggle("modal-open", !!activeDialog.value);
  };
}

export const confirmation = shallowRef(null);
let sequence = 0;
export function confirmAction(message, options = {}) {
  if (confirmation.value) confirmation.value.resolve(false);
  return new Promise((resolve) => {
    confirmation.value = {
      id: ++sequence,
      title: "确认操作",
      confirmText: "确认",
      danger: false,
      ...options,
      message,
      resolve,
    };
  });
}
export function settleConfirmation(value) {
  const current = confirmation.value;
  confirmation.value = null;
  current?.resolve(value);
}
