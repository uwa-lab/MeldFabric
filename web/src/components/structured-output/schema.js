import { post } from "../../api.js";

const typeNames = {
  string: "文本",
  integer: "整数",
  number: "数值",
  boolean: "布尔值",
  object: "对象",
  array: "数组",
};
export const types = Object.entries(typeNames).map(([value, label]) => ({ value, label }));
export const itemTypes = [
  ...types.filter(({ value }) => value !== "array"),
  { value: "any", label: "不限类型" },
];
export const limits = {
  string: ["minLength", "maxLength", "最短长度", "最长长度"],
  integer: ["minimum", "maximum", "最小值", "最大值"],
  number: ["minimum", "maximum", "最小值", "最大值"],
  array: ["minItems", "maxItems", "最少元素", "最多元素"],
};
export function emptyObject() {
  return { type: "object", properties: {}, additionalProperties: false };
}

export function objectRule(schema) {
  if (schema?.type !== "object") return "";
  if (typeof schema.additionalProperties === "object")
    return "动态字段值 · " + typeLabel(schema.additionalProperties);
  if (!canDesign(schema)) return "";
  return schema.additionalProperties === false ? "仅限已定义字段" : "允许未定义字段";
}

export async function parseOutput(kind, source) {
  const data = await post("/admin/agents/structured-output/preview", { kind, source });
  return data.json_schema;
}

function typeLabel(schema) {
  if (Array.isArray(schema?.type))
    return schema.type.map((type) => typeLabel({ type })).join(" / ");
  if (schema?.type === "array")
    return schema.items?.type ? typeLabel(schema.items) + "数组" : "数组";
  if (schema?.anyOf) return schema.anyOf.map(typeLabel).join(" / ");
  if (schema?.type === "null") return "null";
  if (schema?.$ref) return schema.$ref.split("/").at(-1);
  return typeNames[schema?.type] || schema?.type || "自定义";
}

function hint(schema, required) {
  const hints = [];
  if (!required && Object.hasOwn(schema, "default"))
    hints.push("默认 " + JSON.stringify(schema.default));
  if (schema.enum)
    hints.push(
      schema.enum
        .map((item) => (typeof item === "string" ? item : JSON.stringify(item)))
        .join(" · "),
    );
  const [low, high] = limits[schema.type] || [];
  if (low && (low in schema || high in schema)) {
    const unit = { string: " 字符", array: " 项" }[schema.type] || "";
    hints.push(
      (low in schema && high in schema
        ? schema[low] + " – " + schema[high]
        : low in schema
          ? "≥ " + schema[low]
          : "≤ " + schema[high]) + unit,
    );
  }
  if (Object.hasOwn(schema, "const")) hints.push("固定值 " + JSON.stringify(schema.const));
  if (schema.pattern) hints.push(schema.pattern);
  return hints.join("  ·  ");
}

const annotations = ["title", "description", "default", "examples"];

// A default inside one anyOf branch only describes that branch. It cannot fill a missing field.
export function nullableField(field, target) {
  const source = target.nullable ? target.original : null;
  const branch = source?.anyOf.find((item) => item.type !== "null");
  const previous = branch?.type === field.type ? branch : {};
  const inner = { ...field };
  const wrapper = {
    anyOf: source
      ? source.anyOf.map((item) => (item.type === "null" ? item : inner))
      : [inner, { type: "null" }],
  };
  for (const key of annotations) {
    if (source && key !== "default" && Object.hasOwn(previous, key) && !Object.hasOwn(source, key))
      continue;
    if (Object.hasOwn(inner, key)) wrapper[key] = inner[key];
    if (Object.hasOwn(previous, key)) inner[key] = previous[key];
    else delete inner[key];
  }
  return wrapper;
}

export function fieldsOf(schema, path = []) {
  return Object.entries(schema.properties || {}).map(([name, original]) => {
    const variants = original.anyOf;
    const nullable =
      variants?.length === 2 &&
      variants.some((item) => item.type === "null" && Object.keys(item).length === 1) &&
      variants.some((item) => item.type !== "null" && !item.anyOf) &&
      Object.keys(original).every((key) => key === "anyOf" || annotations.includes(key));
    const index = nullable ? variants.findIndex((item) => item.type !== "null") : -1;
    const field = nullable
      ? { ...variants[index], ...original }
      : typeof original === "boolean"
        ? {}
        : original;
    if (nullable) {
      delete field.anyOf;
      if (!Object.hasOwn(original, "default")) delete field.default;
    }
    const object = field.type === "array" ? field.items : field;
    const required = schema.required?.includes(name) ?? false;
    return {
      name,
      original,
      field,
      path,
      nullable,
      editable: canDesign(field),
      required,
      type: typeLabel(field) + (nullable ? " 或 null" : ""),
      hint: [hint(field, required), objectRule(object)].filter(Boolean).join(" · "),
      child: object?.type === "object" ? object : null,
      childPath: [
        ...path,
        "properties",
        name,
        ...(nullable ? ["anyOf", index] : []),
        ...(field.type === "array" ? ["items"] : []),
      ],
    };
  });
}

// Leave references, unions and conditional rules intact in the source editor.
export function canDesign(schema) {
  if (
    [
      "$ref",
      "allOf",
      "anyOf",
      "oneOf",
      "if",
      "not",
      "dependentRequired",
      "dependentSchemas",
      "patternProperties",
      "prefixItems",
      "propertyNames",
      "unevaluatedProperties",
      "unevaluatedItems",
    ].some((key) => key in schema)
  )
    return false;
  if (schema.type === "object") return typeof schema.additionalProperties !== "object";
  if (Array.isArray(schema.type)) return false;
  if (schema.type === "array")
    return (
      schema.items === undefined ||
      (typeof schema.items === "object" &&
        (!Object.keys(schema.items).length ||
          (schema.items.type !== "array" && canDesign(schema.items))))
    );
  if (schema.enum) {
    if (schema.type === "string")
      return schema.enum.every((v) => typeof v === "string" && v && !/[\r\n]/.test(v));
    if (["number", "integer"].includes(schema.type))
      return schema.enum.every((v) => typeof v === "number");
  }
  return Object.hasOwn(typeNames, schema.type);
}

export function changeField(schema, target, update) {
  const draft = JSON.parse(JSON.stringify(schema));
  const owner = target.path.reduce((node, key) => node[key], draft);
  const entries = Object.entries(owner.properties || {});
  const index = entries.findIndex(([key]) => key === target.name);
  if (update && entries.some(([key], i) => i !== index && key === update.name))
    throw new Error("同级字段中已经存在「" + update.name + "」");
  const required = (owner.required || []).flatMap((key) =>
    key !== target.name ? [key] : update?.required ? [update.name] : [],
  );
  if (update?.required && !required.includes(update.name)) required.push(update.name);
  if (required.length) owner.required = required;
  else delete owner.required;
  if (!update) entries.splice(index, 1);
  else if (index === -1) entries.push([update.name, update.field]);
  else entries[index] = [update.name, update.field];
  owner.properties = Object.fromEntries(entries);
  return draft;
}
