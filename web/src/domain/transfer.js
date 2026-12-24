import { labels } from "./metadata.js";

export const groupNames = {
  ...labels,
  databases: "自定义数据库",
  workspace: "工作空间设置",
  "@workspace": "工作空间设置",
};

function selectableGroups(summary) {
  return {
    ...summary.groups,
    ...(summary.settings
      ? {
          workspace: [
            {
              id: "@workspace",
              name: summary.workspace,
              detail: "名称、时区与维护间隔",
              dependencies: [],
            },
          ],
        }
      : {}),
  };
}

export function allRoots(summary) {
  return Object.values(selectableGroups(summary))
    .flat()
    .map((row) => row.id);
}

// The server validates the complete selection again against the original version.
export function configurationSelection(summary, roots) {
  const groups = selectableGroups(summary);
  const rows = Object.values(groups).flat();
  const byId = new Map(rows.map((item) => [item.id, item]));
  const selected = new Set(roots);
  const reasons = new Map();
  let usesDefault = false;
  for (const id of selected) {
    const item = byId.get(id);
    for (const ref of item?.dependencies || []) {
      if (ref === "db_default") usesDefault = true;
      if (!byId.has(ref)) continue;
      selected.add(ref);
      if (!reasons.has(ref)) reasons.set(ref, new Set());
      reasons.get(ref).add(item.name);
    }
  }
  return { groups, all: [...byId.keys()], selected, reasons, usesDefault };
}

export const conflictActions = { keep: "保留本地", replace: "使用导入", copy: "两者保留" };
export const conflictFields = {
  name: "名称",
  display_name: "显示名称",
  kind: "类型",
  enabled: "启用状态",
  engine: "数据库类型",
  timezone: "时区",
  credentials: "凭证",
  tool_refs: "审批工具",
  mcp_tool_names: "MCP 工具",
  agent_refs: "成员 Agent",
  entry_agent_ref: "入口 Agent",
  coordinator_ref: "协调 Agent",
  agent_ref: "成员 Agent",
  skill_source_ref: "Skill 来源",
  target_type: "目标类型",
  plugin_ref: "插件",
  hook_ref: "Hook",
  intervention_ref: "交互",
  tool_ref: "工具",
  remote_agent_ref: "远程 Agent",
  mcp_ref: "MCP 服务",
  provider_ref: "所属服务商",
  model_name: "模型标识",
  category: "模型类别",
  model_ref: "模型",
  target_ref: "执行目标",
  protocol: "协议",
  protocols: "发布协议",
  timeout_seconds: "超时（秒）",
  temperature: "温度",
  base_url: "服务地址",
  url: "地址",
  headers: "请求头",
  parameters: "请求参数",
  maintenance_interval_seconds: "维护间隔（秒）",
  description: "描述",
  prompt: "Prompt",
  tool_bindings: "工具",
  mcp_bindings: "MCP 服务",
  hook_bindings: "Hook",
  plugin_bindings: "插件",
  intervention_bindings: "交互",
  session_manager: "会话上下文",
  memory_manager: "长期记忆",
  skill_source_refs: "Skill",
  remote_tool_bindings: "远程 Agent",
  config: "实现参数",
  parameter_descriptions: "参数描述",
  registration_id: "注册 ID",
  database_ref: "存储库",
  nodes: "节点",
  members: "成员",
  tasks: "任务",
  edges: "连接",
  package_digest: "Skill 包",
  path: "目录",
  initial_state: "初始状态",
  capabilities: "模型能力",
  max_retries: "重试次数",
};

export function conflictReason(conflict) {
  if (conflict.group === "@workspace") return "工作空间设置不同";
  if (conflict.reason === "name") return "名称相同，ID 不同";
  if (conflict.reason === "identity_and_name") return "ID 与名称分别被占用";
  return conflict.changes.includes("name") ? "ID 相同，名称不同" : "ID 和名称相同，配置不同";
}

export const outcomeLabels = {
  ...conflictActions,
  reuse: "自动复用",
  add: "直接新增",
  import: "按包导入",
  remap: "分配新 ID",
  skipped: "跳过依赖",
  base: "沿用基准",
  remove: "未保留",
};

const reasons = {
  reuse: "ID 和配置一致",
  add: "ID 和名称均未占用",
  import: "覆盖导入",
  remap: "ID 已被其他类型占用",
  skipped: "保留本地后不再依赖",
  base: "来自所选本地版本",
};

// Match by the final identity, which can differ from both the package and the latest version.
export function reviewRows(preview) {
  const deltas = new Map();
  for (const [change, rows] of Object.entries(preview.changes)) {
    for (const row of rows) deltas.set(row.group + ":" + row.id, { ...row, change });
  }
  const conflicts = new Map(preview.conflicts.map((row) => [row.id, row]));
  const results = [];
  for (const [group, items] of Object.entries(selectableGroups(preview.summary))) {
    for (const item of items) {
      if (!Object.hasOwn(preview.outcomes, item.id)) continue;
      const outcome = preview.outcomes[item.id];
      const conflict = conflicts.get(item.id);
      const key = group + ":" + outcome.target_id;
      const delta = outcome.target_id && deltas.get(key);
      if (delta) deltas.delete(key);
      results.push({
        ...item,
        group,
        ...outcome,
        conflict,
        reason: conflict
          ? conflictReason(conflict)
          : group === "workspace" && outcome.action === "reuse"
            ? "工作空间设置一致"
            : reasons[outcome.action],
        change: delta?.change || (outcome.target_id ? "unchanged" : "skipped"),
      });
    }
  }
  // Choosing a historical base or replacing the workspace also changes local-only items.
  for (const row of deltas.values()) {
    const removed = row.change === "removed";
    results.push({
      ...row,
      action: removed ? "remove" : "base",
      reason: !removed
        ? reasons.base
        : preview.base_generation
          ? "所选版本中不存在"
          : "不在导入范围内",
    });
  }
  const order = { removed: 0, updated: 1, added: 2, unchanged: 3, skipped: 4 };
  return results.sort((a, b) => order[a.change] - order[b.change]);
}
