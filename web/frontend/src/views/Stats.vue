<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { NAlert, NCard, NDataTable, NSlider, NSpace, NTag, useMessage } from "naive-ui";
import { fetchStatsOverview, fetchStatsReasons, fetchStatsSymbols } from "../api/client";

const message = useMessage();
const days = ref(45);
const overview = ref<Awaited<ReturnType<typeof fetchStatsOverview>> | null>(null);
const reasons = ref<{ items: unknown[] } | null>(null);
const symbols = ref<{ items: unknown[] } | null>(null);

async function load() {
  try {
    overview.value = await fetchStatsOverview(days.value);
    reasons.value = await fetchStatsReasons(days.value);
    symbols.value = await fetchStatsSymbols(days.value);
  } catch (e) {
    message.error(String(e));
  }
}

const loading = ref(false);
let _debounceTimer: ReturnType<typeof setTimeout> | null = null;

async function loadWithLoading() {
  loading.value = true;
  try {
    await load();
  } finally {
    loading.value = false;
  }
}

onMounted(loadWithLoading);
onUnmounted(() => { if (_debounceTimer) clearTimeout(_debounceTimer); });
watch(days, () => {
  if (_debounceTimer) clearTimeout(_debounceTimer);
  _debounceTimer = setTimeout(loadWithLoading, 500);
});

const overviewMeta = computed(() => {
  const o = overview.value;
  if (!o) return "";
  const parts: string[] = [];
  if (o.cutoff_utc) parts.push(`窗口起算 UTC: ${o.cutoff_utc}`);
  if (typeof o.close_events_in_window === "number") parts.push(`平仓事件数: ${o.close_events_in_window}`);
  return parts.join(" · ");
});

const stratCols = [
  { title: "策略", key: "strategy" },
  { title: "平仓笔数", key: "closes" },
  { title: "胜率%", key: "win_rate_pct" },
  { title: "合计PnL(U)", key: "total_pnl" },
];
const reasonCols = [
  { title: "原因", key: "reason" },
  { title: "笔数", key: "count" },
  { title: "合计PnL", key: "total_pnl" },
];
const symCols = [
  { title: "品种", key: "symbol" },
  { title: "平仓", key: "closes" },
  {
    title: "盈/亏",
    key: "wins",
    render: (row: Record<string, number>) => `${row.wins}/${row.losses}`,
  },
  { title: "PnL", key: "total_pnl" },
];
</script>

<template>
  <n-space vertical size="large">
    <n-alert type="warning" title="说明">
      统计来自 PostgreSQL <code>trade_journal_events</code>，时间均为 <strong>UTC</strong>，与仪表盘「近7/30天盈亏」同源；不构成投资建议。
    </n-alert>
    <n-card title="统计范围（天）">
      <n-slider v-model:value="days" :min="7" :max="180" :step="1" style="max-width: 400px" />
      <n-space style="margin-top: 12px">
        <n-tag>最近 {{ days }} 天</n-tag>
        <a href="#" @click.prevent="load">刷新</a>
      </n-space>
      <p v-if="overviewMeta" class="meta-line">{{ overviewMeta }}</p>
    </n-card>
    <n-alert v-if="overview?.hint_if_empty" type="info" :title="overview.hint_if_empty" />
    <n-card title="按策略">
      <n-data-table v-if="overview?.strategies?.length" :columns="stratCols" :data="overview.strategies as Record<string, unknown>[]" />
      <p v-else-if="overview && !overview.hint_if_empty" class="meta-line">暂无分策略数据。</p>
    </n-card>
    <n-card title="按平仓原因">
      <n-data-table
        v-if="reasons?.items?.length"
        :columns="reasonCols"
        :data="reasons.items as Record<string, unknown>[]"
      />
      <p v-else class="meta-line">无数据。</p>
    </n-card>
    <n-card title="按品种">
      <n-data-table
        v-if="symbols?.items?.length"
        :columns="symCols"
        :data="symbols.items as Record<string, unknown>[]"
      />
      <p v-else class="meta-line">无数据。</p>
    </n-card>
  </n-space>
</template>

<style scoped>
.meta-line {
  margin-top: 10px;
  font-size: 12px;
  color: var(--n-text-color-3);
}
</style>
