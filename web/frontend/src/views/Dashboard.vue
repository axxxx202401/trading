<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from "vue";
import {
  NCard,
  NGrid,
  NGi,
  NStatistic,
  NDataTable,
  NAlert,
  NButton,
  NSpace,
  NTag,
  useMessage,
  type DataTableColumns,
} from "naive-ui";
import { createChart, type IChartApi, type ISeriesApi, type AreaSeriesPartialOptions } from "lightweight-charts";
import {
  fetchSummary,
  syncJournal,
  fetchEquityCurve,
  fetchKeyMetrics,
  fetchBotStatus,
  fetchTradeReviewStats,
  type DashboardInsightPayload,
  type DashboardSummary,
  type KeyMetrics,
  type EquityPoint,
  type BotStatusResponse,
} from "../api/client";

type TradeReviewAgg = Awaited<ReturnType<typeof fetchTradeReviewStats>>;

const message = useMessage();
const loading = ref(true);
const summary = ref<DashboardSummary | null>(null);
const insight = ref<DashboardInsightPayload | null>(null);
const review24h = ref<TradeReviewAgg | null>(null);
const review7d = ref<TradeReviewAgg | null>(null);
const metrics = ref<KeyMetrics | null>(null);
const equityData = ref<EquityPoint[]>([]);
const botStatus = ref<BotStatusResponse | null>(null);
const chartEl = ref<HTMLElement | null>(null);
let chart: IChartApi | null = null;
let areaSeries: ISeriesApi<"Area"> | null = null;

async function load() {
  loading.value = true;
  try {
    const [s, m, eq, bs, r24, r7] = await Promise.all([
      fetchSummary({ includeInsight: true }),
      fetchKeyMetrics(30).catch(() => null),
      fetchEquityCurve(30).catch(() => ({ data: [] })),
      fetchBotStatus().catch(() => null),
      fetchTradeReviewStats(24).catch(() => null),
      fetchTradeReviewStats(24 * 7).catch(() => null),
    ]);
    summary.value = s;
    insight.value = s.insight ?? null;
    metrics.value = m;
    equityData.value = eq.data;
    botStatus.value = bs;
    review24h.value = r24;
    review7d.value = r7;
    await nextTick();
    renderChart();
  } catch (e) {
    message.error(String(e));
  } finally {
    loading.value = false;
  }
}

function renderChart() {
  if (!chartEl.value) return;
  if (chart) chart.remove();

  chart = createChart(chartEl.value, {
    width: chartEl.value.clientWidth,
    height: 280,
    layout: { background: { color: "transparent" }, textColor: "#aaa" },
    grid: { vertLines: { color: "#333" }, horzLines: { color: "#333" } },
    timeScale: { timeVisible: true },
  });

  const opts: AreaSeriesPartialOptions = {
    lineColor: "#63e2b7",
    topColor: "rgba(99,226,183,0.3)",
    bottomColor: "rgba(99,226,183,0.01)",
  };
  areaSeries = chart.addAreaSeries(opts);

  const points = equityData.value.map((p) => ({
    time: Math.floor(new Date(p.ts).getTime() / 1000) as unknown as import("lightweight-charts").UTCTimestamp,
    value: p.equity,
  }));

  if (points.length) {
    areaSeries.setData(points);
    chart.timeScale().fitContent();
  }
}

async function doSync() {
  try {
    const r = await syncJournal();
    message.success(`同步完成: 新增 ${r.inserted} 跳过 ${r.skipped}`);
    await load();
  } catch (e) {
    message.error(String(e));
  }
}

onMounted(load);
onUnmounted(() => {
  if (chart) chart.remove();
});

const posColumns = [
  { title: "合约", key: "symbol" },
  { title: "仓位", key: "positionAmt" },
  { title: "入场价", key: "entryPrice" },
  { title: "未实现盈亏", key: "unRealizedProfit" },
];

const stratColumns: DataTableColumns = [
  { title: "策略", key: "strategy", width: 140 },
  { title: "平仓", key: "closes", width: 72 },
  { title: "胜率%", key: "win_rate_pct", width: 88 },
  { title: "已实现 USDT", key: "total_pnl", width: 120 },
];

const closeColumns: DataTableColumns = [
  { title: "时间(UTC)", key: "time_utc", ellipsis: { tooltip: true }, width: 200 },
  { title: "策略", key: "strategy", width: 120 },
  { title: "合约", key: "symbol", width: 100 },
  { title: "盈亏", key: "pnl_usdt_est", width: 100 },
  { title: "原因", key: "reason", ellipsis: { tooltip: true } },
];

const reviewCatColumns: DataTableColumns = [
  { title: "分类", key: "category", width: 120 },
  { title: "笔数", key: "count", width: 72 },
  { title: "合计PnL", key: "total_pnl", width: 100 },
];

const reviewNotesColumns: DataTableColumns = [
  { title: "备注摘要", key: "notes", ellipsis: { tooltip: true } },
  { title: "次数", key: "count", width: 64 },
];

const reviewStratColumns: DataTableColumns = [
  { title: "策略", key: "strategy", width: 140, ellipsis: { tooltip: true } },
  { title: "胜率%", key: "win_rate_pct", width: 72 },
  { title: "PnL", key: "total_pnl", width: 100 },
  { title: "笔数", key: "closes", width: 56 },
];

const growthDeltaRows = computed(() => {
  const d = insight.value?.growth_state?.deltas;
  if (!d || typeof d !== "object") return [];
  return Object.entries(d).map(([strategy, delta]) => ({ strategy, delta }));
});

const growthDeltaColumns: DataTableColumns = [
  { title: "策略", key: "strategy" },
  { title: "门槛增量 Δ", key: "delta" },
];

const snapshotColumns: DataTableColumns = [
  { title: "快照 UTC", key: "snapshot_at_utc", width: 200, ellipsis: { tooltip: true } },
  { title: "环境", key: "env", width: 80 },
  { title: "策略", key: "strategy_name", width: 120 },
  { title: "窗口", key: "window_label", width: 56 },
  { title: "平仓", key: "close_count", width: 56 },
  { title: "胜率%", key: "win_rate_pct", width: 80 },
  { title: "PnL U", key: "total_pnl_usdt", width: 110 },
  { title: "成长Δ", key: "growth_delta", width: 80 },
];

const lastStatsRows = computed(() => {
  const ls = insight.value?.growth_state?.last_stats;
  if (!ls || typeof ls !== "object") return [];
  return Object.entries(ls).map(([strategy, v]) => ({
    strategy,
    w: v.w,
    l: v.l,
    pnl: v.pnl,
  }));
});

const lastStatsColumns: DataTableColumns = [
  { title: "策略", key: "strategy", width: 140 },
  { title: "胜", key: "w", width: 56 },
  { title: "负", key: "l", width: 56 },
  { title: "合计 PnL", key: "pnl" },
];

const marketContextColumns: DataTableColumns = [
  { title: "快照 UTC", key: "as_of_utc", width: 200, ellipsis: { tooltip: true } },
  { title: "恐惧贪婪", key: "fear_greed", width: 88 },
  { title: "策略门槛摘要", key: "strategies_brief", ellipsis: { tooltip: true } },
  { title: "品种数", key: "symbols_n", width: 72 },
];

const marketContextRows = computed(() => {
  const tail = insight.value?.market_context_tail;
  const recs = tail?.records ?? [];
  return recs.map((r: Record<string, unknown>) => {
    const strategies = Array.isArray(r.strategies) ? r.strategies : [];
    const brief = strategies
      .map((s: Record<string, unknown>) => {
        const n = String(s.name ?? "");
        const et = s.entry_threshold;
        const gd = s.growth_delta;
        return `${n} entry=${et} Δ${gd}`;
      })
      .join(" · ")
      .slice(0, 200);
    const syms = Array.isArray(r.symbols) ? r.symbols.length : 0;
    return {
      as_of_utc: String(r.as_of_utc ?? "—"),
      fear_greed: r.fear_greed_index ?? "—",
      strategies_brief: brief || "—",
      symbols_n: syms,
    };
  });
});
</script>

<template>
  <n-space vertical size="large">
    <n-alert type="warning" title="风险提示">
      页面展示不构成投资建议；不保证盈利。「策略成长」为规则层微调，需在配置中开启且样本量足够。
    </n-alert>
    <n-alert
      v-if="insight && insight.testnet === false"
      type="error"
      title="正式网（主网）"
    >
      {{ insight.learning_hints?.mainnet_zh }}
      机器人会按间隔把各策略 24h/7d 聚合写入 PostgreSQL 表
      <code>strategy_metric_snapshots</code> 便于追溯；主网请务必小仓位、先对账再放大。
    </n-alert>
    <n-alert v-else-if="insight?.learning_hints?.testnet_zh" type="info" title="测试网学习">
      {{ insight.learning_hints.testnet_zh }}
    </n-alert>
    <!-- 机器人状态 + 关键指标 -->
    <n-grid :cols="5" :x-gap="16" responsive="screen">
      <n-gi>
        <n-card>
          <n-statistic label="机器人">
            <template #default>
              <n-tag
                :type="botStatus?.running ? 'success' : 'error'"
                size="large"
                round
              >
                {{ botStatus?.running ? "● 运行中" : "○ 已停止" }}
              </n-tag>
            </template>
          </n-statistic>
        </n-card>
      </n-gi>
      <n-gi>
        <n-card>
          <n-statistic
            label="胜率"
            :value="metrics ? `${metrics.win_rate_pct}%` : '—'"
          />
        </n-card>
      </n-gi>
      <n-gi>
        <n-card>
          <n-statistic
            label="盈亏比"
            :value="metrics?.profit_factor != null ? String(metrics.profit_factor) : '—'"
          />
        </n-card>
      </n-gi>
      <n-gi>
        <n-card>
          <n-statistic
            label="最大回撤"
            :value="metrics ? `${metrics.max_drawdown_pct}%` : '—'"
          />
        </n-card>
      </n-gi>
      <n-gi>
        <n-card>
          <n-statistic
            label="30天PnL"
            :value="metrics ? `${metrics.total_pnl >= 0 ? '+' : ''}${metrics.total_pnl.toFixed(2)}` : '—'"
          />
        </n-card>
      </n-gi>
    </n-grid>

    <!-- 权益曲线 -->
    <n-card title="权益曲线（30天）">
      <div ref="chartEl" style="width: 100%; min-height: 280px" />
      <p v-if="!equityData.length" class="hint-text">
        暂无权益数据。机器人运行后会自动写入 equity_snapshots 表。
      </p>
    </n-card>

    <n-space>
      <n-button :loading="loading" @click="load">刷新</n-button>
      <n-button secondary @click="doSync">同步 CSV → 数据库</n-button>
    </n-space>

    <n-grid v-if="summary" :cols="4" :x-gap="16" responsive="screen">
      <n-gi>
        <n-card>
          <n-statistic label="USDT 余额" :value="summary.usdt_balance ?? '—'" />
        </n-card>
      </n-gi>
      <n-gi>
        <n-card>
          <n-statistic label="持仓数" :value="summary.position_count ?? 0" />
        </n-card>
      </n-gi>
      <n-gi>
        <n-card>
          <n-statistic label="数据库流水行数" :value="summary.journal_rows_in_db ?? 0" />
        </n-card>
      </n-gi>
      <n-gi>
        <n-card>
          <n-statistic label="环境" :value="summary.testnet ? '测试网' : '正式网'" />
        </n-card>
      </n-gi>
    </n-grid>

    <n-alert v-if="summary?.error" type="error" :title="String(summary.error)" />

    <template v-if="insight">
      <n-grid :cols="4" :x-gap="16" responsive="screen">
        <n-gi>
          <n-card>
            <n-statistic
              label="近7天已实现 USDT"
              :value="String(insight.pnl_7d?.total_realized_pnl_usdt ?? '—')"
            />
            <div class="sub-stat">
              笔数 {{ insight.pnl_7d?.close_trades ?? 0 }} · 胜 {{ insight.pnl_7d?.wins ?? 0 }} / 负
              {{ insight.pnl_7d?.losses ?? 0 }}
            </div>
          </n-card>
        </n-gi>
        <n-gi>
          <n-card>
            <n-statistic
              label="近30天已实现 USDT"
              :value="String(insight.pnl_30d?.total_realized_pnl_usdt ?? '—')"
            />
            <div class="sub-stat">
              笔数 {{ insight.pnl_30d?.close_trades ?? 0 }} · 胜 {{ insight.pnl_30d?.wins ?? 0 }} / 负
              {{ insight.pnl_30d?.losses ?? 0 }}
            </div>
          </n-card>
        </n-gi>
        <n-gi span="2">
          <n-card title="自适应（合并后）">
            <n-space>
              <n-tag :type="insight.adaptive?.strategy_growth_enabled ? 'success' : 'default'">
                策略成长 {{ insight.adaptive?.strategy_growth_enabled ? "开" : "关" }}
              </n-tag>
              <n-tag :type="insight.adaptive?.db_strategy_adaptive_enabled ? 'success' : 'default'">
                DB 自适应 {{ insight.adaptive?.db_strategy_adaptive_enabled ? "开" : "关" }}
              </n-tag>
              <span v-if="insight.adaptive?.strategy_growth_enabled" class="hint-text">
                间隔 {{ (insight.adaptive?.strategy_growth_interval_sec ?? 0) / 3600 }}h · 最少有效平仓
                {{ insight.adaptive?.strategy_growth_min_close_trades ?? "—" }}
              </span>
            </n-space>
            <n-alert v-if="!insight.adaptive?.strategy_growth_enabled" type="info" class="mt-sm" title="策略成长未启用">
              在 <code>binance/config.yaml</code> 中设置 <code>strategy_growth.enabled: true</code>（或运行时设置里开启）并重启
              <code>main.py</code>，机器人会按流水微调打分门槛。
            </n-alert>
          </n-card>
        </n-gi>
      </n-grid>

      <n-alert v-if="insight.pnl_7d?.hint_if_empty" type="warning" :title="insight.pnl_7d.hint_if_empty" />

      <n-card title="最近行情+策略快照（market_strategy_context.jsonl tail）">
        <p class="hint-text mono">{{ insight.market_context_tail?.path_resolved ?? "—" }}</p>
        <n-alert v-if="insight.market_context_tail?.hint" type="warning" :title="String(insight.market_context_tail.hint)" />
        <n-alert v-else-if="insight.market_context_tail?.error" type="error" :title="String(insight.market_context_tail.error)" />
        <p v-else-if="insight.market_context_tail?.file_exists === false" class="hint-text">
          无快照文件。请启用 <code>llm.market_context_log</code> 并运行主程序写入。
        </p>
        <template v-else>
          <p class="hint-text">
            文件行数 {{ insight.market_context_tail?.total_lines_in_file ?? 0 }}，展示最近
            {{ insight.market_context_tail?.tail_count ?? marketContextRows.length }} 条
          </p>
          <n-data-table
            v-if="marketContextRows.length"
            :columns="marketContextColumns"
            :data="marketContextRows"
            :bordered="false"
            size="small"
          />
          <p v-else class="hint-text">暂无解析行。</p>
        </template>
      </n-card>

      <n-card title="近7天 · 分策略盈亏">
        <n-data-table
          :columns="stratColumns"
          :data="insight.pnl_7d?.strategies ?? []"
          :bordered="false"
          size="small"
        />
        <p
          v-if="(insight.learning_hints?.strategies_win_rate_below_40pct?.length ?? 0) > 0"
          class="hint-text mt-sm"
        >
          近7天胜率 &lt;40% 的策略：
          <span class="mono">{{
            (insight.learning_hints?.strategies_win_rate_below_40pct ?? []).join(", ")
          }}</span>
          — 测试网可继续迭代；主网请收紧参数或降低频率。
        </p>
      </n-card>

      <n-card title="Turbo 复盘（trade_reviews）">
        <p class="hint-text">
          平仓后写入表 <code>trading_web.trade_reviews</code>；以下按策略前缀
          <code>turbo</code> 前缀聚合（各绑定合约的 <code>turbo:…</code> 策略键），与 journal 统计可对照。
        </p>
        <n-grid :cols="2" :x-gap="16" responsive="screen">
          <n-gi>
            <n-card title="近 24 小时" size="small" embedded>
              <template v-if="review24h">
                <n-alert v-if="review24h.hint_if_empty" type="info" :title="review24h.hint_if_empty" />
                <n-space v-else vertical>
                  <div class="review-line">
                    笔数 {{ review24h.closes }} · 胜 {{ review24h.wins }} / 负 {{ review24h.losses }}
                    <span v-if="review24h.breakeven"> · 平 {{ review24h.breakeven }}</span>
                  </div>
                  <div class="review-line">
                    胜率
                    {{
                      review24h.win_rate_pct != null ? `${review24h.win_rate_pct}%` : "—"
                    }}
                    · 均盈亏 {{ review24h.avg_pnl_usdt != null ? review24h.avg_pnl_usdt : "—" }} · 最大连续亏
                    {{ review24h.max_consecutive_losses }} · 合计 PnL {{ review24h.total_pnl_usdt }}
                  </div>
                  <p v-if="review24h.per_strategy?.length" class="hint-text mt-sm">分策略</p>
                  <n-data-table
                    v-if="review24h.per_strategy?.length"
                    :columns="reviewStratColumns"
                    :data="review24h.per_strategy"
                    :bordered="false"
                    size="small"
                  />
                  <p class="hint-text mt-sm">loss_category</p>
                  <n-data-table
                    :columns="reviewCatColumns"
                    :data="review24h.loss_category_breakdown"
                    :bordered="false"
                    size="small"
                  />
                  <p class="hint-text mt-sm">notes 高频（节选）</p>
                  <n-data-table
                    :columns="reviewNotesColumns"
                    :data="review24h.notes_top"
                    :bordered="false"
                    size="small"
                  />
                </n-space>
              </template>
              <p v-else class="hint-text">加载失败或未返回数据。</p>
            </n-card>
          </n-gi>
          <n-gi>
            <n-card title="近 7 天" size="small" embedded>
              <template v-if="review7d">
                <n-alert v-if="review7d.hint_if_empty" type="info" :title="review7d.hint_if_empty" />
                <n-space v-else vertical>
                  <div class="review-line">
                    笔数 {{ review7d.closes }} · 胜 {{ review7d.wins }} / 负 {{ review7d.losses }}
                    <span v-if="review7d.breakeven"> · 平 {{ review7d.breakeven }}</span>
                  </div>
                  <div class="review-line">
                    胜率
                    {{ review7d.win_rate_pct != null ? `${review7d.win_rate_pct}%` : "—" }}
                    · 均盈亏 {{ review7d.avg_pnl_usdt != null ? review7d.avg_pnl_usdt : "—" }} · 最大连续亏
                    {{ review7d.max_consecutive_losses }} · 合计 PnL {{ review7d.total_pnl_usdt }}
                  </div>
                  <p v-if="review7d.per_strategy?.length" class="hint-text mt-sm">分策略</p>
                  <n-data-table
                    v-if="review7d.per_strategy?.length"
                    :columns="reviewStratColumns"
                    :data="review7d.per_strategy"
                    :bordered="false"
                    size="small"
                  />
                  <p class="hint-text mt-sm">loss_category</p>
                  <n-data-table
                    :columns="reviewCatColumns"
                    :data="review7d.loss_category_breakdown"
                    :bordered="false"
                    size="small"
                  />
                  <p class="hint-text mt-sm">notes 高频（节选）</p>
                  <n-data-table
                    :columns="reviewNotesColumns"
                    :data="review7d.notes_top"
                    :bordered="false"
                    size="small"
                  />
                </n-space>
              </template>
              <p v-else class="hint-text">加载失败或未返回数据。</p>
            </n-card>
          </n-gi>
        </n-grid>
      </n-card>

      <n-card title="策略绩效快照（PostgreSQL · 机器人定时写入）">
        <p class="hint-text">
          表 <code>strategy_metric_snapshots</code>：每策略按 24h / 7d 窗口聚合平仓笔数、胜率、PnL，并附带当时成长增量，便于回测与学习。
        </p>
        <n-alert
          v-if="insight.strategy_metric_snapshots_error"
          type="warning"
          :title="String(insight.strategy_metric_snapshots_error)"
        />
        <n-data-table
          v-else-if="(insight.strategy_metric_snapshots?.length ?? 0) > 0"
          :columns="snapshotColumns"
          :data="insight.strategy_metric_snapshots ?? []"
          :bordered="false"
          size="small"
          :scroll-x="920"
        />
        <p v-else class="hint-text">
          尚无快照：需主程序运行满一个写入周期（默认 1h，环境变量
          <code>STRATEGY_METRICS_SNAPSHOT_INTERVAL_SEC</code>），且数据库已执行最新表结构。
        </p>
      </n-card>

      <n-card title="策略成长状态（磁盘）">
        <p class="hint-text mono">{{ insight.growth_state?.path_resolved }}</p>
        <n-alert v-if="insight.growth_state?.error" type="error" :title="insight.growth_state.error" />
        <p v-else-if="!insight.growth_state?.exists" class="hint-text">尚无状态文件；启用策略成长并运行若干平仓后会出现。</p>
        <template v-else>
          <p class="hint-text">更新 UTC：{{ insight.growth_state?.updated_utc ?? "—" }}</p>
          <n-data-table
            v-if="growthDeltaRows.length"
            :columns="growthDeltaColumns"
            :data="growthDeltaRows"
            :bordered="false"
            size="small"
          />
          <p v-if="lastStatsRows.length" class="hint-text mt-sm">上次统计快照（成长模块写入）</p>
          <n-data-table
            v-if="lastStatsRows.length"
            :columns="lastStatsColumns"
            :data="lastStatsRows"
            :bordered="false"
            size="small"
          />
        </template>
      </n-card>

      <n-card title="最近平仓（数据库）">
        <n-data-table
          :columns="closeColumns"
          :data="insight.recent_closes ?? []"
          :bordered="false"
          size="small"
        />
      </n-card>
    </template>

    <n-card v-if="summary?.positions?.length" title="持仓">
      <n-data-table :columns="posColumns" :data="summary.positions as Record<string, string>[]" :bordered="false" />
    </n-card>
  </n-space>
</template>

<style scoped>
.sub-stat {
  margin-top: 8px;
  font-size: 12px;
  color: var(--n-text-color-3);
}
.hint-text {
  font-size: 13px;
  color: var(--n-text-color-2);
}
.mono {
  font-family: ui-monospace, monospace;
  word-break: break-all;
}
.mt-sm {
  margin-top: 12px;
}
.review-line {
  font-size: 13px;
  color: var(--n-text-color-2);
  line-height: 1.5;
}
</style>
