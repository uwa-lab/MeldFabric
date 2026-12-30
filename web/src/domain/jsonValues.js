import { visit } from "jsonc-parser";
import { FORBIDDEN_KEYS, JSON_TYPES, valueType } from "./structuredData.js";

const unrestricted = (schema) =>
  schema === true || (schema && typeof schema === "object" && !Object.keys(schema).length);

export function openContainer(schema) {
  if (schema.type === "object" && unrestricted(schema.additionalProperties)) return "object";
  if (schema.type === "array" && !schema.prefixItems) {
    const item = schema.items ?? true;
    if (unrestricted(item)) return "array";
    if (item.type === "object" && !item.properties && unrestricted(item.additionalProperties))
      return "array";
  }
  return null;
}

export function jsonKind(value) {
  const kind = valueType(value);
  return kind === "integer" ? "number" : kind;
}

export function checkKey(name) {
  if (!name.trim()) throw new Error("字段名称不能为空。");
  if (FORBIDDEN_KEYS.has(name)) throw new Error("字段名「" + name + "」不能用于 JSON 配置。");
}

// Offer the adapter's primitive types in the editor. The server validates the full schema.
export function fieldTypes(schema) {
  const rules = schema?.oneOf ?? schema?.anyOf ?? [schema];
  if (rules.some((rule) => !rule?.type)) return JSON_TYPES;
  const allowed = rules.flatMap((rule) => rule.type);
  return JSON_TYPES.filter(
    ({ value }) => allowed.includes(value) || (value === "number" && allowed.includes("integer")),
  );
}

export function checkField(schema, value, name) {
  if (!schema) return;
  const choices = fieldTypes(schema);
  if (!choices.some((choice) => choice.value === jsonKind(value)))
    throw new Error("「" + name + "」应为" + choices.map((c) => c.label).join("或") + "。");
  if (schema.type === "integer" && !Number.isInteger(value))
    throw new Error("「" + name + "」应为整数。");
  if (typeof value === "number") {
    if (value < schema.minimum)
      throw new Error("「" + name + "」不能小于 " + schema.minimum + "。");
    if (value > schema.maximum)
      throw new Error("「" + name + "」不能大于 " + schema.maximum + "。");
  }
  if (Array.isArray(value)) {
    const spec = arrayItems(schema);
    if (spec) value.forEach((item, index) => checkField(spec, item, name + "[" + index + "]"));
  }
}

export function arrayItems(schema) {
  return (schema?.oneOf ?? schema?.anyOf ?? [schema]).find((rule) => rule?.type === "array")?.items;
}

// JSON.parse alone discards repeated properties and silently rounds large integers.
export function parseValues(text, kind) {
  const objects = [];
  visit(
    text,
    {
      onObjectBegin() {
        objects.push(new Set());
      },
      onObjectEnd() {
        objects.pop();
      },
      onObjectProperty(name, _offset, _length, line) {
        checkKey(name);
        const keys = objects.at(-1);
        if (keys.has(name)) throw new Error("第 " + (line + 1) + " 行的字段「" + name + "」重复。");
        keys.add(name);
      },
      onLiteralValue(value, _offset, _length, line) {
        if (
          typeof value === "number" &&
          (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value)))
        )
          throw new Error("第 " + (line + 1) + " 行的数字超出安全范围，请使用字符串。");
      },
      onError(_code, _offset, _length, line, column) {
        throw new Error(
          "JSON 格式有误，请检查第 " + (line + 1) + " 行第 " + (column + 1) + " 列。",
        );
      },
    },
    { disallowComments: true, allowTrailingComma: false },
  );
  const value = JSON.parse(text);
  if (kind && jsonKind(value) !== kind)
    throw new Error(
      {
        object: "请使用 JSON 对象 { … }。",
        array: "请使用 JSON 数组 [ … ]。",
        number: "请填写有效的数字。",
      }[kind],
    );
  return value;
}

export function changeValue(root, path, change) {
  const copy = Array.isArray(root) ? [...root] : { ...root };
  if (!path.length) return change(copy) ?? copy;
  const [key, ...rest] = path;
  copy[key] = changeValue(root[key], rest, change);
  return copy;
}
