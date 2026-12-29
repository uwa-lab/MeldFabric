import { nextTick } from "vue";
import { notify } from "./store.js";

export const toolNamePattern = String.raw`[a-zA-Z0-9_\-]{1,64}`;
const validToolName = new RegExp("^" + toolNamePattern + "$");

export function initialToolName(agent) {
  return validToolName.test(agent.name) ? agent.name : "";
}

export function hasText(value) {
  return typeof value === "string" && value.trim().length > 0;
}

export async function validateFields(root) {
  if (!root) return false;
  const controls =
    root instanceof HTMLFormElement
      ? root.elements
      : root.querySelectorAll("input, textarea, select");
  const invalid = Array.from(controls).find(
    (control) =>
      control.willValidate &&
      !control.closest("[data-validation-inactive='true']") &&
      (!control.validity.valid || (control.required && !hasText(control.value))),
  );
  if (!invalid) return true;

  invalid.dispatchEvent(new Event("reveal-invalid-field", { bubbles: true }));
  await nextTick();
  const target = invalid.dataset.validationFocus
    ? document.getElementById(invalid.dataset.validationFocus)
    : invalid;
  if (target?.getClientRects().length && !target.matches(".validation-proxy")) {
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "nearest" });
  } else if (invalid.parentElement?.getClientRects().length) {
    invalid.parentElement.scrollIntoView({ block: "nearest" });
  }
  if (invalid.required && !hasText(invalid.value)) {
    const label = (
      invalid.dataset.validationLabel ||
      target?.getAttribute("aria-label") ||
      target?.labels?.[0]?.querySelector(":scope > span")?.textContent ||
      target?.labels?.[0]?.textContent
    )?.trim();
    notify(label ? `请填写或选择「${label}」` : "请补全必填配置", true);
  } else if (invalid.validity.patternMismatch && invalid.title) {
    notify(invalid.title, true);
  } else {
    invalid.reportValidity();
  }
  return false;
}
