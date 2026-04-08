<script setup lang="ts">
import {
  NButton,
  NCard,
  NDataTable,
  NGrid,
  NGridItem,
  NSpace,
  NStatistic,
  NTag,
  useMessage,
} from "naive-ui";
import { computed, onMounted, onUnmounted, ref } from "vue";
import {
  botRestart,
  botStart,
  botStop,
  fetchBotPositions,
  fetchBotRisk,
  fetchBotSignals,
  fetchBotStatus,
  type BotPosition,
  type BotSignal,
  type BotStatusResponse,
} from "@/api/client";

const msg = useMessage();

const status = ref<BotStatusResponse | null>(null);
const positions = ref<BotPosition[]>([]);
const signals = ref<BotSignal[]>([]);
const riskData = ref<Array<Record<string, unknown>>>([]);
const loading = ref(false);
const actionLoading = ref(false);

let timer: ReturnType<typeof setInterval> | null = null;

const isRunning = computed(() => status.value?.running ?? false);
const uptimeFormatted = computed(() => {
  const s = status.value?.uptime_seconds ?? 0;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return `${h}h ${m}m`;
});

const totalUnrealizedPnl = computed(() =>
  positions.value.reduce((sum, p) => sum + p.unrealized_pnl, 0),
);

const positionColumns = [
  { title: "品种", key: "symbol", width: 120 },
  { title: "方向", key: "side", width: 80 },
  { title: "数量", key: "qty", width: 100 },
  { title: "入场价", key: "entry_price", width: 120 },
  { title: "标记价", key: "mark_price", width: 120 },
  {
    title: "浮动盈亏",
    key: "unrealized_pnl",
    width: 120,
    render: (row: BotPosition) => {
      const v = row.unrealized_pnl;
      return `${v >= 0 ? "+" : ""}${v.toFixed(2)}`;
    },
  },
  { title: "杠杆", key: "leverage", width: 80 },
];

const signalColumns = [
  { title: "策略", key: "strategy", width: 140 },
  { title: "品种", key: "symbol", width: 120 },
  { title: "信号", key: "signal_type", width: 120 },
  {
    title: "得分",
    key: "score",
    width: 80,
    render: (row: BotSignal) => row.score.toFixed(2),
  },
  {
    title: "价格",
    key: "price",
    width: 120,
    render: (row: BotSignal) => row.price.toFixed(4),
  },
  { title: "原因", key: "reason", ellipsis: { tooltip: true } },
];

async function refresh() {
  loading.value = true;
  try {
    const [s, p, sig, r] = await Promise.all([
      fetchBotStatus(),
      fetchBotPositions(),
      fetchBotSignals(),
      fetchBotRisk(),
    ]);
    status.value = s;
    positions.value = p.positions;
    signals.value = sig.signals;
    riskData.value = r.risk;
  } catch (e) {
    msg.error("数据加载失败: " + String(e));
  } finally {
    loading.value = false;
  }
}

async function handleStart() {
  actionLoading.value = true;
  try {
    const r = await botStart();
    if (r.ok) msg.success("机器人已启动");
    else msg.warning(r.error ?? "启动失败");
    await refresh();
  } finally {
    actionLoading.value = false;
  }
}

async function handleStop() {
  actionLoading.value = true;
  try {
    const r = await botStop();
    if (r.ok) msg.success("机器人已停止");
    else msg.warning(r.error ?? "停止失败");
    await refresh();
  } finally {
    actionLoading.value = false;
  }
}

async function handleRestart() {
  actionLoading.value = true;
  try {
    const r = await botRestart();
    if (r.ok) msg.success("机器人已重启");
    else msg.warning(r.error ?? "重启失败");
    await refresh();
  } finally {
    actionLoading.value = false;
  }
}

onMounted(() => {
  refresh();
  timer = setInterval(refresh, 10000);
});

onUnmounted(() => {
  if (timer) clearInterval(timer);
});
</script>

<template>
  <n-space vertical size="large">
    <!-- 状态卡片 -->
    <n-grid :cols="4" :x-gap="16">
      <n-grid-item>
        <n-card>
          <n-statistic label="运行状态">
            <template #default>
              <n-tag :type="isRunning ? 'success' : 'error'" size="large">
                {{ isRunning ? "运行中" : "已停止" }}
              </n-tag>
            </template>
          </n-statistic>
        </n-card>
      </n-grid-item>
      <n-grid-item>
        <n-card>
          <n-statistic label="运行时长" :value="uptimeFormatted" />
        </n-card>
      </n-grid-item>
      <n-grid-item>
        <n-card>
          <n-statistic label="活跃持仓" :value="positions.length" />
        </n-card>
      </n-grid-item>
      <n-grid-item>
        <n-card>
          <n-statistic label="浮动盈亏">
            <template #default>
              <span :style="{ color: totalUnrealizedPnl >= 0 ? '#63e2b7' : '#e88080' }">
                {{ totalUnrealizedPnl >= 0 ? "+" : "" }}{{ totalUnrealizedPnl.toFixed(2) }} USDT
              </span>
            </template>
          </n-statistic>
        </n-card>
      </n-grid-item>
    </n-grid>

    <!-- 控制按钮 -->
    <n-space>
      <n-button type="success" :loading="actionLoading" :disabled="isRunning" @click="handleStart">
        启动
      </n-button>
      <n-button type="error" :loading="actionLoading" :disabled="!isRunning" @click="handleStop">
        停止
      </n-button>
      <n-button type="warning" :loading="actionLoading" @click="handleRestart">
        重启
      </n-button>
      <n-button :loading="loading" @click="refresh">
        刷新
      </n-button>
    </n-space>

    <!-- 实时持仓 -->
    <n-card title="实时持仓">
      <n-data-table
        :columns="positionColumns"
        :data="positions"
        :bordered="false"
        size="small"
        :row-key="(row: BotPosition) => row.symbol"
      />
    </n-card>

    <!-- 风控状态 -->
    <n-card title="风控状态">
      <n-grid :cols="3" :x-gap="12" :y-gap="12">
        <n-grid-item v-for="(r, i) in riskData" :key="i">
          <n-card size="small" :title="String(r.strategy || '---')">
            <n-space vertical size="small">
              <div>今日交易: {{ r.daily_trades ?? 0 }} / {{ r.daily_max_trades ?? "∞" }}</div>
              <div>今日PnL: {{ Number(r.daily_pnl ?? 0).toFixed(2) }} USDT</div>
              <div>连续亏损: {{ r.consecutive_losses ?? 0 }}</div>
              <div>
                回撤:
                <span :style="{ color: Number(r.drawdown_pct ?? 0) > 5 ? '#e88080' : '#63e2b7' }">
                  {{ Number(r.drawdown_pct ?? 0).toFixed(1) }}%
                </span>
              </div>
              <div>风控系数: {{ Number(r.risk_multiplier ?? 1).toFixed(3) }}</div>
            </n-space>
          </n-card>
        </n-grid-item>
      </n-grid>
    </n-card>

    <!-- 最近信号 -->
    <n-card title="最近信号">
      <n-data-table
        :columns="signalColumns"
        :data="signals"
        :bordered="false"
        size="small"
        :row-key="(row: BotSignal) => `${row.strategy}-${row.symbol}`"
      />
    </n-card>
  </n-space>
</template>
