import axios from "axios";

const api = axios.create({
  baseURL: "/api/v1",
  timeout: 120000,
});

api.interceptors.request.use((config) => {
  const t = localStorage.getItem("token");
  if (t) {
    config.headers.Authorization = `Bearer ${t}`;
  }
  return config;
});

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err?.response?.status === 401) {
      localStorage.removeItem("token");
      if (window.location.pathname !== "/login") {
        window.location.href = "/login?redirect=" + encodeURIComponent(window.location.pathname);
      }
    }
    return Promise.reject(err);
  },
);

export async function login(password: string) {
  const { data } = await api.post("/auth/login", { password });
  return data as { token: string };
}

export async function fetchKlines(symbol: string, interval: string, limit = 300) {
  const { data } = await api.get("/klines", { params: { symbol, interval, limit } });
  return data as { candles: Array<{ time: number; open: number; high: number; low: number; close: number; volume: number }> };
}

export type JournalListParams = {
  page: number;
  page_size: number;
  strategy?: string;
  symbol?: string;
  /** 逗号分隔，如 CLOSE_FULL,CLOSE_PARTIAL */
  event?: string;
  from_utc?: string;
  to_utc?: string;
};

export async function fetchJournal(params: JournalListParams) {
  const { data } = await api.get("/journal", {
    params: {
      page: params.page,
      page_size: params.page_size,
      strategy: params.strategy,
      symbol: params.symbol,
      event: params.event,
      from_utc: params.from_utc,
      to_utc: params.to_utc,
    },
  });
  return data as {
    total: number;
    page: number;
    page_size: number;
    items: Array<{
      id: number;
      time_utc: string;
      strategy: string;
      symbol: string;
      side: string;
      event: string;
      qty: string;
      pnl_usdt_est: string | null;
      reason: string;
      note: string;
    }>;
  };
}

/** 平仓汇总：胜率、合计 PnL、原因分布（默认最近 30 天 UTC，可传 from/to） */
export async function fetchJournalSummary(params?: {
  strategy?: string;
  symbol?: string;
  from_utc?: string;
  to_utc?: string;
}) {
  const { data } = await api.get("/journal/summary", {
    params: {
      strategy: params?.strategy,
      symbol: params?.symbol,
      from_utc: params?.from_utc,
      to_utc: params?.to_utc,
    },
  });
  return data as {
    as_of_utc: string;
    default_window_applied: boolean;
    window: { from_utc: string | null; to_utc: string | null };
    close_trades: number;
    wins: number;
    losses: number;
    breakeven: number;
    win_rate_pct: number | null;
    total_pnl_usdt: number;
    reason_top: Array<{ reason: string; count: number }>;
    truncated: boolean;
    hint_if_truncated: string | null;
  };
}

/** K 线页：某合约最近平仓时间点（只读标注） */
export async function fetchJournalCloseMarkers(symbol: string, limit = 80) {
  const { data } = await api.get("/journal/close-markers", { params: { symbol, limit } });
  return data as {
    symbol: string;
    count: number;
    markers: Array<{
      time: number;
      time_utc: string;
      strategy: string;
      label: string;
      pnl_usdt_est: string | null;
      reason: string;
    }>;
  };
}

export async function fetchStatsOverview(days: number) {
  const { data } = await api.get("/stats/overview", { params: { days } });
  return data as {
    strategies: Array<{
      strategy: string;
      closes: number;
      wins: number;
      losses: number;
      win_rate_pct: number | null;
      total_pnl: number;
    }>;
    days: number;
    cutoff_utc?: string;
    as_of_utc?: string;
    close_events_in_window?: number;
    hint_if_empty?: string | null;
  };
}

/** trade_reviews 表：按策略前缀与时间窗的复盘统计（胜率、连续亏、分类/备注分布） */
export async function fetchTradeReviewStats(
  hours: number,
  opts?: { strategyPrefix?: string; symbol?: string },
) {
  const { data } = await api.get("/stats/trade-reviews", {
    params: {
      hours,
      strategy_prefix: opts?.strategyPrefix ?? "turbo",
      symbol: opts?.symbol,
    },
  });
  return data as {
    hours: number;
    strategy_prefix: string;
    symbol_filter: string | null;
    cutoff_utc: string;
    as_of_utc: string;
    hint_if_empty: string | null;
    closes: number;
    wins: number;
    losses: number;
    breakeven: number;
    win_rate_pct: number | null;
    total_pnl_usdt: number;
    avg_pnl_usdt: number | null;
    max_consecutive_losses: number;
    loss_category_breakdown: Array<{ category: string; count: number; total_pnl: number }>;
    notes_top: Array<{ notes: string; count: number }>;
    per_strategy: Array<{
      strategy: string;
      closes: number;
      wins: number;
      losses: number;
      win_rate_pct: number | null;
      total_pnl: number;
    }>;
  };
}

/** 最近 N 天已实现盈亏（平仓汇总），与助手工具 get_pnl_summary 同源 */
export async function fetchStatsPnlWindow(days: number) {
  const { data } = await api.get("/stats/pnl-window", { params: { days } });
  return data as {
    days: number;
    cutoff_utc: string;
    as_of_utc: string;
    close_trades: number;
    wins: number;
    losses: number;
    total_realized_pnl_usdt: number;
    sum_winning_pnl_usdt: number;
    sum_losing_pnl_usdt: number;
    strategies: Array<{
      strategy: string;
      closes: number;
      wins: number;
      losses: number;
      win_rate_pct: number | null;
      total_pnl: number;
    }>;
    hint_if_empty: string | null;
  };
}

/** 与后端 ``build_dashboard_insight`` 一致，供仪表盘一次加载 */
export type DashboardInsightPayload = {
  testnet: boolean;
  learning_hints: {
    environment: string;
    strategies_win_rate_below_40pct: string[];
    testnet_zh: string | null;
    mainnet_zh: string | null;
  };
  strategy_metric_snapshots: Array<{
    snapshot_at_utc: string;
    testnet: boolean;
    env: string;
    strategy_name: string;
    window_label: string;
    period_start_utc: string;
    period_end_utc: string;
    close_count: number;
    win_count: number;
    loss_count: number;
    win_rate_pct: number | null;
    total_pnl_usdt: number;
    growth_delta: number | null;
    symbol_deltas: Record<string, number> | null;
  }>;
  strategy_metric_snapshots_error: string | null;
  pnl_7d: Awaited<ReturnType<typeof fetchStatsPnlWindow>>;
  pnl_30d: Awaited<ReturnType<typeof fetchStatsPnlWindow>>;
  adaptive: {
    strategy_growth_enabled: boolean;
    strategy_growth_interval_sec: number;
    strategy_growth_min_close_trades: number;
    db_strategy_adaptive_enabled: boolean;
  };
  growth_state: {
    path_resolved: string;
    exists: boolean;
    deltas: Record<string, number>;
    updated_utc?: string | null;
    last_stats: Record<string, { w: number; l: number; pnl: number }>;
    error?: string;
  };
  recent_closes: Array<{
    time_utc: string;
    strategy: string;
    symbol: string;
    side: string;
    event: string;
    pnl_usdt_est: string | null;
    reason: string;
  }>;
  market_context_tail?: {
    file_exists: boolean;
    path_resolved: string;
    records: Array<Record<string, unknown>>;
    total_lines_in_file?: number;
    tail_count?: number;
    hint?: string;
    error?: string;
  };
};

/** 概览：7/30 天盈亏、策略成长状态、最近平仓、自适应开关、行情快照 tail */
export async function fetchDashboardInsight() {
  const { data } = await api.get("/dashboard/insight");
  return data as DashboardInsightPayload;
}

export type DashboardSummary = {
  usdt_balance: number | null;
  positions: Array<Record<string, string | number | undefined>>;
  position_count: number;
  journal_rows_in_db: number;
  testnet: boolean;
  error: string | null;
  insight?: DashboardInsightPayload;
};

export async function fetchSummary(opts?: { includeInsight?: boolean }) {
  const { data } = await api.get("/dashboard/summary", {
    params: opts?.includeInsight ? { include_insight: true } : {},
  });
  return data as DashboardSummary;
}

export async function fetchStatsReasons(days: number) {
  const { data } = await api.get("/stats/reasons", { params: { days } });
  return data;
}

export async function fetchStatsSymbols(days: number) {
  const { data } = await api.get("/stats/symbols", { params: { days } });
  return data;
}

export async function syncJournal() {
  const { data } = await api.post("/sync/journal");
  return data;
}

export async function getConfig() {
  const { data } = await api.get("/config");
  return data as { path: string; data: Record<string, unknown> };
}

export async function putConfig(patch: Record<string, unknown>) {
  const { data } = await api.put("/config", { data: patch });
  return data;
}

export async function getGrowth() {
  const { data } = await api.get("/growth/state");
  return data;
}

/** 助手对话：默认仅 tools 按需查账户/流水，不预附带全文 */
export async function chatLlm(
  messages: { role: string; content: string }[],
  conversationId?: number,
  opts?: { includeContext?: boolean; includeAccount?: boolean; contextHours?: number; useTools?: boolean }
) {
  // 须与后端 oMLX 读超时同量级：工具多轮 + 本地推理可能数分钟
  const { data } = await api.post(
    "/llm/chat",
    {
      messages,
      include_context: opts?.includeContext ?? false,
      conversation_id: conversationId,
      include_account: opts?.includeAccount ?? false,
      context_hours: opts?.contextHours ?? 24,
      use_tools: opts?.useTools ?? true,
    },
    { timeout: 600000 }
  );
  return data as { reply: string; conversation_id: number };
}

/** SSE 流式对话；onChunk 收到每一段文本 */
export async function chatLlmStream(
  messages: { role: string; content: string }[],
  conversationId: number | undefined,
  onChunk: (text: string) => void,
  signal?: AbortSignal,
  opts?: { includeContext?: boolean; includeAccount?: boolean; contextHours?: number; useTools?: boolean }
): Promise<{ conversation_id: number }> {
  const token = localStorage.getItem("token");
  const res = await fetch(`${api.defaults.baseURL}/llm/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      messages,
      include_context: opts?.includeContext ?? false,
      conversation_id: conversationId,
      include_account: opts?.includeAccount ?? false,
      context_hours: opts?.contextHours ?? 24,
      use_tools: opts?.useTools ?? true,
    }),
    signal,
  });
  if (!res.ok) {
    const t = await res.text();
    throw new Error(t || res.statusText);
  }
  const reader = res.body!.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let convId = conversationId ?? 0;

  function consumeLine(line: string) {
    const trimmed = line.replace(/\r$/, "");
    if (!trimmed.startsWith("data: ")) return;
    const raw = trimmed.slice(6);
    let data: { text?: string; done?: boolean; conversation_id?: number; error?: string };
    try {
      data = JSON.parse(raw);
    } catch {
      return;
    }
    if (data.error) throw new Error(data.error);
    if (data.text) onChunk(data.text);
    if (data.done && data.conversation_id != null) convId = data.conversation_id;
  }

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split("\n");
    buf = lines.pop() ?? "";
    for (const line of lines) consumeLine(line);
  }
  if (buf.trim()) {
    for (const line of buf.split("\n")) consumeLine(line);
  }
  return { conversation_id: convId };
}

export async function fetchLlmConversations(limit = 50) {
  const { data } = await api.get("/llm/conversations", { params: { limit } });
  return data as { items: Array<{ id: number; title: string; created_at: string }> };
}

export async function fetchLlmConversationMessages(conversationId: number) {
  const { data } = await api.get(`/llm/conversations/${conversationId}/messages`);
  return data as {
    conversation_id: number;
    title: string;
    items: Array<{ role: string; content: string; created_at: string }>;
  };
}

export async function deleteLlmConversation(conversationId: number) {
  await api.delete(`/llm/conversations/${conversationId}`);
}

export async function fetchTradingStatus() {
  const { data } = await api.get("/trading/status");
  return data as {
    running: boolean;
    starting: boolean;
    thread_alive: boolean;
    /** null=从未在 Web 点过启停；true/false=上次保存的期望状态（重启时优先于仅环境变量） */
    last_desired_running: boolean | null;
  };
}

export async function startTrading() {
  const { data } = await api.post("/trading/start");
  return data as { ok: boolean; error?: string; running?: boolean; starting?: boolean; thread_alive?: boolean };
}

export async function stopTrading() {
  const { data } = await api.post("/trading/stop");
  return data as { ok: boolean; error?: string; running?: boolean; starting?: boolean; thread_alive?: boolean };
}

/** 内嵌机器人：先停再起，重新 load_bot_runtime（策略/DB/YAML 变更后同进程生效） */
export async function restartTrading() {
  const { data } = await api.post("/trading/restart");
  return data as { ok: boolean; error?: string; running?: boolean; starting?: boolean; thread_alive?: boolean };
}

export async function getStrategies() {
  const { data } = await api.get("/trading/strategies");
  return data as {
    path: string;
    strategies: Record<string, unknown>;
    /** yaml | database | auto */
    strategy_source?: string;
  };
}

export async function putStrategies(strategies: Record<string, unknown>) {
  const { data } = await api.put("/trading/strategies", { data: strategies });
  return data as { ok: boolean; backup?: string };
}

/** PostgreSQL 策略模板（CRUD + 与 config.yaml 互相同步） */
export type StrategyTemplateItem = {
  id: number;
  name: string;
  base_kind: "swing" | "scalp" | "turbo";
  params: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
};

export type SymbolStrategyBindingItem = {
  id: number;
  symbol: string;
  template_id: number;
  capital_usdt: number;
  enabled: boolean;
  sort_order: number;
  extra_params: Record<string, unknown> | null;
  template_name: string | null;
  base_kind: string | null;
};

export async function fetchStrategyTemplates() {
  const { data } = await api.get("/strategy-db/templates");
  return data as { items: StrategyTemplateItem[] };
}

export async function createStrategyTemplate(body: {
  name: string;
  base_kind: "swing" | "scalp" | "turbo";
  params?: Record<string, unknown>;
}) {
  const { data } = await api.post("/strategy-db/templates", body);
  return data as { ok: boolean; item: StrategyTemplateItem };
}

/** 将 swing/scalp/turbo 模板补齐 strategy/profile.py 默认参数（仅补缺失键） */
export async function fillDefaultTemplateParams() {
  const { data } = await api.post("/strategy-db/templates/fill-default-params");
  return data as { ok: boolean; updated: number; templates: number };
}

export async function updateStrategyTemplate(
  id: number,
  body: Partial<{ name: string; base_kind: "swing" | "scalp" | "turbo"; params: Record<string, unknown> }>
) {
  const { data } = await api.put(`/strategy-db/templates/${id}`, body);
  return data as { ok: boolean; item: StrategyTemplateItem };
}

export async function deleteStrategyTemplate(id: number) {
  const { data } = await api.delete(`/strategy-db/templates/${id}`);
  return data as { ok: boolean };
}

/** 复制策略模板（名称默认「原名（副本）」，重名自动加序号） */
export async function copyStrategyTemplate(id: number, name?: string) {
  const { data } = await api.post(`/strategy-db/templates/${id}/copy`, name?.trim() ? { name: name.trim() } : {});
  return data as { ok: boolean; item: StrategyTemplateItem };
}

export async function fetchSymbolStrategyBindings() {
  const { data } = await api.get("/strategy-db/bindings");
  return data as { items: SymbolStrategyBindingItem[] };
}

export async function createSymbolStrategyBinding(body: {
  symbol: string;
  template_id: number;
  capital_usdt: number;
  enabled?: boolean;
  sort_order?: number;
  extra_params?: Record<string, unknown> | null;
}) {
  const { data } = await api.post("/strategy-db/bindings", body);
  return data as {
    ok: boolean;
    item: SymbolStrategyBindingItem;
    auto_bot?: { action?: "restart" | "stop"; enabled_bindings?: number; result?: Record<string, unknown> };
  };
}

export async function updateSymbolStrategyBinding(
  id: number,
  body: Partial<{
    template_id: number;
    capital_usdt: number;
    enabled: boolean;
    sort_order: number;
    extra_params: Record<string, unknown> | null;
  }>
) {
  const { data } = await api.put(`/strategy-db/bindings/${id}`, body);
  return data as {
    ok: boolean;
    item: SymbolStrategyBindingItem;
    auto_bot?: { action?: "restart" | "stop"; enabled_bindings?: number; result?: Record<string, unknown> };
  };
}

export async function deleteSymbolStrategyBinding(id: number) {
  const { data } = await api.delete(`/strategy-db/bindings/${id}`);
  return data as {
    ok: boolean;
    auto_bot?: { action?: "restart" | "stop"; enabled_bindings?: number; result?: Record<string, unknown> };
  };
}

export async function applyStrategyDbToYaml() {
  const { data } = await api.post("/strategy-db/apply-to-yaml");
  return data as {
    ok: boolean;
    backup?: string;
    warnings?: string[];
    path?: string;
  };
}

/** 写 YAML（非 database 模式）并重启内嵌机器人；database 模式仅重启 */
export async function applyStrategyDbAndRestart() {
  const { data } = await api.post("/strategy-db/apply-and-restart");
  return data as {
    ok: boolean;
    strategy_source?: string;
    note?: string;
    restart?: Record<string, unknown>;
  };
}

export async function importStrategyDbFromYaml() {
  const { data } = await api.post("/strategy-db/import-from-yaml");
  return data as { ok: boolean; templates?: number; bindings?: number };
}

/** 设置 strategy_source: database，可选先导入 YAML 再删除 YAML 内策略相关键 */
export async function activateStrategyDatabaseSource(opts?: {
  import_from_yaml_first?: boolean;
  strip_yaml_keys?: boolean;
}) {
  const { data } = await api.post("/strategy-db/activate-database-source", {
    import_from_yaml_first: opts?.import_from_yaml_first ?? true,
    strip_yaml_keys: opts?.strip_yaml_keys ?? true,
  });
  return data as {
    ok: boolean;
    backup?: string;
    path?: string;
    stripped_strategy_keys?: boolean;
    imported_from_yaml_first?: boolean;
  };
}

/** 一键迁移：YAML -> DB（可选）+ strategy_source=database + 删除 YAML 策略键 + 重载机器人 */
export async function migrateToDatabaseAndRestart(opts?: {
  import_from_yaml_first?: boolean;
  strip_yaml_keys?: boolean;
}) {
  const { data } = await api.post("/strategy-db/migrate-to-database-and-restart", {
    import_from_yaml_first: opts?.import_from_yaml_first ?? true,
    strip_yaml_keys: opts?.strip_yaml_keys ?? true,
  });
  return data as {
    ok: boolean;
    migrate?: Record<string, unknown>;
    restart?: Record<string, unknown>;
  };
}

export async function getLlm() {
  const { data } = await api.get("/trading/llm");
  return data as { path: string; llm: Record<string, unknown> };
}

export async function putLlm(patch: Record<string, unknown>) {
  const { data } = await api.put("/trading/llm", { data: patch });
  return data as { ok: boolean; backup?: string };
}

/** 币安合约资金流水（/fapi/v1/income 汇总 + 明细），与助手工具 get_binance_futures_transaction_flow 同源 */
export async function fetchBinanceIncomeFlow(opts: {
  period?: string;
  income_type?: string;
  symbol?: string;
  max_detail_rows?: number;
}) {
  const { data } = await api.get("/binance-futures/income-flow", { params: opts });
  return data as Record<string, unknown>;
}

/** 仅资金费用 FUNDING_FEE，与助手 get_binance_futures_funding_fee_history 同源 */
export async function fetchBinanceFundingFees(opts: {
  period?: string;
  symbol?: string;
  max_detail_rows?: number;
}) {
  const { data } = await api.get("/binance-futures/funding-fees", { params: opts });
  return data as Record<string, unknown>;
}

/** PostgreSQL 运行时配置（与 YAML 合并）；见 Web「运行时」页 */
export async function fetchRuntimeSettings() {
  const { data } = await api.get("/runtime-settings");
  return data as {
    merged: Record<string, unknown>;
    database_patch: Record<string, unknown>;
    yaml_path: string;
    telegram_notify_catalog?: Array<{ key: string; label: string; default: boolean }>;
  };
}

export async function putRuntimeSettings(config: Record<string, unknown>) {
  const { data } = await api.put("/runtime-settings", { config });
  return data as { ok: boolean; merged: Record<string, unknown> };
}

/** 拉主网历史 K 线生成 LoRA 样本（后台任务） */
export async function postLoraBuildDataset(body: {
  days?: number;
  symbols?: string[];
  step_hours?: number;
  append_to_auto?: boolean;
  /** 已有任务时强制重开 */
  force?: boolean;
}) {
  const { data } = await api.post("/lora-training/build-dataset", body);
  return data as { ok: boolean; message: string };
}

/** 合并 auto_append 并训练 / fuse（后台，耗时长） */
export async function postLoraRunTrain(body: {
  merge_auto?: boolean;
  run_fuse?: boolean;
  force?: boolean;
}) {
  const { data } = await api.post("/lora-training/run-train", body);
  return data as { ok: boolean; message: string };
}

/** 一键：生成样本 → merge → train → fuse */
export async function postLoraOneClick(body: {
  days?: number;
  symbols?: string[];
  step_hours?: number;
  append_to_auto?: boolean;
  merge_auto?: boolean;
  run_fuse?: boolean;
  force?: boolean;
}) {
  const { data } = await api.post("/lora-training/one-click", body);
  return data as { ok: boolean; message: string };
}

/** 清除 LoRA 任务状态（解除 409；不保证停止后台线程） */
export async function deleteLoraJobState() {
  const { data } = await api.delete("/lora-training/job-state");
  return data as { ok: boolean; message: string };
}

export async function fetchLoraPreflight() {
  const { data } = await api.get("/lora-training/preflight");
  return data as {
    mlx_python_configured: boolean;
    mlx_python: string | null;
    hint: string;
  };
}

export async function fetchLoraJob() {
  const { data } = await api.get("/lora-training/job");
  return data as Record<string, unknown>;
}

export async function fetchLoraTrainLog(tail = 200) {
  const { data } = await api.get("/lora-training/log", { params: { tail } });
  return data as { tail: string };
}

// ─── Bot Control ───────────────────────────────────────────

export interface BotStatusResponse {
  running: boolean;
  starting: boolean;
  thread_alive: boolean;
  uptime_seconds: number;
  testnet: boolean;
  active_positions: number;
  occupied_symbols: Record<string, string>;
  strategies: Array<{
    strategy_key: string;
    symbols: string[];
    capital: number;
    name: string;
  }>;
  last_desired_running: boolean | null;
}

export async function fetchBotStatus() {
  const { data } = await api.get("/bot/status");
  return data as BotStatusResponse;
}

export async function botStart() {
  const { data } = await api.post("/bot/start");
  return data as { ok: boolean; error?: string };
}

export async function botStop() {
  const { data } = await api.post("/bot/stop");
  return data as { ok: boolean; error?: string };
}

export async function botRestart() {
  const { data } = await api.post("/bot/restart");
  return data as { ok: boolean; error?: string };
}

export interface BotPosition {
  symbol: string;
  side: string;
  qty: number;
  entry_price: number;
  mark_price: number;
  unrealized_pnl: number;
  leverage: number;
  margin_type: string;
}

export async function fetchBotPositions() {
  const { data } = await api.get("/bot/positions");
  return data as { running: boolean; positions: BotPosition[] };
}

export interface BotSignal {
  strategy: string;
  symbol: string;
  signal_type: string;
  score: number;
  price: number;
  timestamp: number;
  reason: string;
}

export async function fetchBotSignals() {
  const { data } = await api.get("/bot/signals");
  return data as { running: boolean; signals: BotSignal[] };
}

export async function fetchBotRisk() {
  const { data } = await api.get("/bot/risk");
  return data as { running: boolean; risk: Array<Record<string, unknown>> };
}

export interface BotInstanceStatus {
  symbol: string;
  strategy: string;
  style: string;
  paused: boolean;
  scan_interval: number;
  last_scan_ago: number;
}

export async function fetchBotInstances() {
  const { data } = await api.get("/bot/instances");
  return data as { running: boolean; instances: BotInstanceStatus[] };
}

export async function pauseBotInstance(symbol: string) {
  const { data } = await api.post(`/bot/instances/${symbol}/pause`);
  return data as { ok: boolean; error?: string; symbol?: string; paused?: boolean };
}

export async function resumeBotInstance(symbol: string) {
  const { data } = await api.post(`/bot/instances/${symbol}/resume`);
  return data as { ok: boolean; error?: string; symbol?: string; paused?: boolean };
}

// ─── Equity & Metrics ──────────────────────────────────────

export interface EquityPoint {
  ts: string;
  equity: number;
  wallet_balance: number;
  unrealized_pnl: number;
  open_positions: number;
}

export async function fetchEquityCurve(days = 30) {
  const { data } = await api.get("/stats/equity-curve", { params: { days } });
  return data as { days: number; count: number; data: EquityPoint[] };
}

export interface KeyMetrics {
  days: number;
  total_trades: number;
  wins: number;
  losses: number;
  win_rate_pct: number;
  profit_factor: number | null;
  avg_win: number;
  avg_loss: number;
  total_pnl: number;
  max_drawdown_pct: number;
}

export async function fetchKeyMetrics(days = 30) {
  const { data } = await api.get("/stats/key-metrics", { params: { days } });
  return data as KeyMetrics;
}
