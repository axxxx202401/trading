<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import {
  NAlert,
  NButton,
  NCard,
  NDataTable,
  NDatePicker,
  NGi,
  NGrid,
  NInput,
  NPagination,
  NSelect,
  NSpace,
  NStatistic,
  useMessage,
  type DataTableColumns,
} from "naive-ui";
import { fetchJournal, fetchJournalSummary } from "../api/client";

const message = useMessage();
const page = ref(1);
const pageSize = ref(50);
const total = ref(0);
const items = ref<Record<string, unknown>[]>([]);
const strategy = ref("");
const symbolFilter = ref("");
const eventFilter = ref("");
const dateRangeMs = ref<[number, number] | null>(null);
const loading = ref(false);
const summary = ref<Awaited<ReturnType<typeof fetchJournalSummary>> | null>(null);

const stratOptions = [
  { label: "全部", value: "" },
  { label: "turbo（前缀，匹配所有 turbo:合约）", value: "turbo" },
  { label: "swing（前缀）", value: "swing" },
  { label: "scalp（前缀）", value: "scalp" },
];

const eventOptions = [
  { label: "全部事件", value: "" },
  { label: "仅平仓", value: "CLOSE_FULL,CLOSE_PARTIAL" },
  { label: "开仓", value: "OPEN" },
  { label: "仅全平", value: "CLOSE_FULL" },
  { label: "仅部分平", value: "CLOSE_PARTIAL" },
];

const columns: DataTableColumns = [
  { title: "时间(UTC)", key: "time_utc", width: 186 },
  { title: "策略", key: "strategy", width: 140, ellipsis: { tooltip: true } },
  { title: "品种", key: "symbol", width: 100 },
  { title: "方向", key: "side", width: 64 },
  { title: "事件", key: "event", width: 118 },
  { title: "数量", key: "qty", width: 100, ellipsis: { tooltip: true } },
  { title: "PnL(估)", key: "pnl_usdt_est", width: 96 },
  { title: "原因", key: "reason", ellipsis: { tooltip: true }, minWidth: 160 },
  { title: "备注", key: "note", ellipsis: { tooltip: true }, minWidth: 120 },
];

function timeRangeParams(): { from_utc?: string; to_utc?: string } {
  if (!dateRangeMs.value?.[0] || !dateRangeMs.value?.[1]) {
    return {};
  }
  const [a, b] = dateRangeMs.value;
  return {
    from_utc: new Date(a).toISOString(),
    to_utc: new Date(b).toISOString(),
  };
}

async function load() {
  loading.value = true;
  try {
    const tr = timeRangeParams();
    const [r, s] = await Promise.all([
      fetchJournal({
        page: page.value,
        page_size: pageSize.value,
        strategy: strategy.value || undefined,
        symbol: symbolFilter.value.trim() || undefined,
        event: eventFilter.value || undefined,
        ...tr,
      }),
      fetchJournalSummary({
        strategy: strategy.value || undefined,
        symbol: symbolFilter.value.trim() || undefined,
        ...tr,
      }),
    ]);
    total.value = r.total;
    items.value = r.items;
    summary.value = s;
  } catch (e) {
    message.error(String(e));
  } finally {
    loading.value = false;
  }
}

onMounted(load);
watch([page, pageSize], load);
watch([strategy, eventFilter, dateRangeMs], () => {
  page.value = 1;
  load();
});

function onSymbolInput() {
  page.value = 1;
  load();
}

const reasonColumns: DataTableColumns = [
  { title: "原因摘要", key: "reason", ellipsis: { tooltip: true } },
  { title: "次数", key: "count", width: 72 },
];
</script>

<template>
  <n-space vertical size="large">
    <n-alert title="Web 控制台与交易机器人" type="info">
      <p>
        本页数据来自 PostgreSQL 中的 <code>trade_journal_events</code>，与是否重启 Web
        无关。真正下单、写流水的是<strong>交易机器人进程</strong>（独立运行
        <code>main.py</code> 或由 Web 内嵌拉起）：修改策略参数、引擎逻辑后需<strong>重启该机器人进程</strong>才会生效；仅重启
        <code>start_web.sh</code> 只影响面板与 API。
      </p>
    </n-alert>

    <n-card title="平仓汇总（与下方筛选联动；未选时间范围时默认最近 30 天 UTC）">
      <template v-if="summary">
        <n-alert v-if="summary.hint_if_truncated" type="warning" :title="summary.hint_if_truncated" />
        <p class="hint">
          统计截止 {{ summary.as_of_utc }} ·
          <span v-if="summary.default_window_applied">未选时间 → 使用默认 30 天窗口</span>
          <span v-else>窗口 {{ summary.window.from_utc }} — {{ summary.window.to_utc }}</span>
        </p>
        <n-grid :cols="5" :x-gap="12" responsive="screen">
          <n-gi>
            <n-statistic label="平仓笔数" :value="summary.close_trades" />
          </n-gi>
          <n-gi>
            <n-statistic label="胜率 %" :value="summary.win_rate_pct != null ? summary.win_rate_pct : '—'" />
          </n-gi>
          <n-gi>
            <n-statistic label="胜 / 负 / 平" :value="`${summary.wins} / ${summary.losses} / ${summary.breakeven}`" />
          </n-gi>
          <n-gi span="2">
            <n-statistic label="合计 PnL (USDT, 估)" :value="summary.total_pnl_usdt" />
          </n-gi>
        </n-grid>
        <p class="hint mt">平仓原因 Top（便于对照「止损 / 主动管理」等）</p>
        <n-data-table
          v-if="summary.reason_top.length"
          :columns="reasonColumns"
          :data="summary.reason_top"
          :bordered="false"
          size="small"
        />
        <p v-else class="hint">该条件下无平仓记录。</p>
      </template>
    </n-card>

    <n-card title="交易流水明细">
      <n-space vertical>
        <n-space align="center" style="flex-wrap: wrap">
          <n-select
            v-model:value="strategy"
            :options="stratOptions"
            style="width: 220px"
            placeholder="策略"
          />
          <n-input
            v-model:value="symbolFilter"
            placeholder="合约 如 ETHUSDT"
            style="width: 140px"
            clearable
            @keyup.enter="onSymbolInput"
          />
          <n-button secondary size="small" @click="onSymbolInput">按品种筛选</n-button>
          <n-select
            v-model:value="eventFilter"
            :options="eventOptions"
            style="width: 140px"
            placeholder="事件"
          />
          <n-date-picker
            v-model:value="dateRangeMs"
            type="datetimerange"
            clearable
            style="min-width: 320px"
          />
          <n-button :loading="loading" @click="load">刷新</n-button>
        </n-space>
        <p class="hint">
          策略选 <code>turbo</code> 会匹配所有以 <code>turbo:</code> 开头的策略键（按你绑定的合约而定）；无写死某一交易对。
          未选时间时：表格为<strong>全历史分页</strong>，上方汇总仍为默认 30 天平仓。
        </p>
        <n-data-table :columns="columns" :data="items" :bordered="false" :scroll-x="1400" />
        <n-pagination
          v-model:page="page"
          v-model:page-size="pageSize"
          :item-count="total"
          show-size-picker
          :page-sizes="[20, 50, 100, 200]"
        />
      </n-space>
    </n-card>
  </n-space>
</template>

<style scoped>
.hint {
  font-size: 12px;
  color: var(--n-text-color-3);
  margin: 0 0 8px;
}
.hint.mt {
  margin-top: 12px;
}
</style>
