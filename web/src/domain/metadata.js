export const titles = {
  welcome: "欢迎",
  agents: "Agents",
  orchestrations: "编排",
  endpoints: "发布端点",
  playground: "端点调试",
  resources: "资源",
  extensions: "扩展",
  diagnostics: "运行诊断",
  system: "系统设置",
  developer: "开发指南",
};

export const directoryDescriptions = {
  agents: "配置模型、Prompt、会话记忆与工具能力。",
  orchestrations: "通过 Agent as Tool、Swarm、Graph 或 Workflow 组织多 Agent 协作。",
  endpoints: "每个端点对应一个 Agent 或编排，可独立设置协议和访问 Key。",
  databases: "配置可供会话快照、长期记忆和插件复用的数据库连接。",
  tools: "导入含 @register.tool 的 Python 模块后，可在这里编辑模型看到的工具说明。",
  mcp_servers: "通过 Streamable HTTP 接入 MCP 工具。",
  remote_agents: "通过 Agent Card 发现 A2A 服务，并将其挂载到本地 Agent。",
  skill_sources: "浏览已导入的 Skill，并在 Agent 配置中选择挂载。",
  plugins: "从内置模板或代码注册项创建插件，挂载到 Agent 后启用。",
  hooks: "从已注册的 Hook 创建配置，再挂载到 Agent。",
  interventions: "配置调用前后的放行、拒绝、引导或人工确认规则。",
  graph_conditions: "在 Graph 的路径条件配置中选择条件，并为每条边填写参数。",
};

export const resourceSections = {
  models: { label: "模型", description: "浏览模型和管理提供商" },
  databases: { label: "数据库", description: "为会话、记忆和插件提供存储" },
  tools: { label: "工具", description: "当前进程已导入的代码工具" },
  skill_sources: {
    label: "Skill",
    description: "管理可挂载的 Skill",
  },
  mcp_servers: { label: "MCP 服务", description: "连接并挂载远程工具" },
  remote_agents: { label: "远程 Agent", description: "发现并委派到其他服务" },
};

export const extensionSections = {
  plugins: { label: "插件", description: "组合初始化逻辑、工具与 Hook" },
  hooks: { label: "Hooks", description: "在运行生命周期中执行回调" },
  interventions: {
    label: "Interventions",
    description: "控制工具或模型调用是否继续",
  },
  graph_conditions: {
    label: "Graph 条件",
    description: "控制 Graph 路径是否允许通行",
  },
};

export const labels = {
  agents: "Agent",
  orchestrations: "编排",
  endpoints: "发布端点",
  model_providers: "模型提供商",
  models: "模型",
  databases: "数据库",
  tools: "工具",
  mcp_servers: "MCP 服务",
  remote_agents: "远程 Agent",
  skill_sources: "Skill",
  plugins: "插件",
  hooks: "Hook",
  interventions: "Intervention",
  graph_conditions: "Graph 条件",
};

export const orchestrationKinds = {
  agent_as_tool: "Agent as Tool",
  swarm: "Swarm",
  graph: "Graph",
  workflow: "Workflow",
};

export const modelCapabilities = [
  ["tool_calling", "工具调用"],
  ["image_inputs", "图片输入"],
  ["audio_inputs", "音频输入"],
  ["video_inputs", "视频输入"],
  ["pdf_inputs", "PDF 输入"],
];

export const modelCategories = ["llm", "embedding", "rerank"].map((value) => ({
  value,
  label: value.toUpperCase(),
}));

export function connectionProtocol(resource) {
  if (resource.transport === "streamable_http") return "Streamable HTTP";
  if (resource.adapter === "openai_compatible") return "OpenAI Compatible";
  return resource.transport || resource.adapter;
}

export function createModelDraft(provider, modelName = "") {
  return {
    name: "model",
    enabled: provider?.enabled !== false,
    provider_ref: provider?.id || null,
    model_name: modelName,
    category: "llm",
    protocol: "chat_completions",
    capabilities: {
      tool_calling: null,
      image_inputs: null,
      audio_inputs: null,
      video_inputs: null,
      pdf_inputs: null,
    },
    timeout_seconds: null,
    temperature: null,
    top_p: null,
    max_retries: null,
    parameters: {},
  };
}

export const valueLabel = (value) =>
  ({
    sqlite: "SQLite",
    postgresql: "PostgreSQL",
    mysql: "MySQL",
    agent_as_tool: "Agent as Tool",
    swarm: "Swarm",
    graph: "Graph",
    workflow: "Workflow",
    sliding_window: "滑动窗口",
    summarizing: "摘要压缩",
    none: "不裁剪",
    disabled: "关闭",
    auto: "自动上下文管理",
    agentic: "Agent 主动管理",
  })[value] || value;
