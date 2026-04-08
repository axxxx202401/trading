<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from "vue";
import { createChart, ColorType } from "lightweight-charts";
import type { SeriesMarker, UTCTimestamp } from "lightweight-charts";
import { NCard, NSelect, NSpace, NButton, NSwitch, NText, useMessage } from "naive-ui";
import { fetchJournalCloseMarkers, fetchKlines } from "../api/client";

const message = useMessage();
const symbol = ref("BTCUSDT");
const interval = ref("1h");
const showCloseMarkers = ref(true);
const chartEl = ref<HTMLElement | null>(null);
let chart: ReturnType<typeof createChart> | null = null;
let series: ReturnType<ReturnType<typeof createChart>["addCandlestickSeries"]> | null = null;

const symbolOptions = [
  { label: "BTCUSDT", value: "BTCUSDT" },
  { label: "ETHUSDT", value: "ETHUSDT" },
  { label: "SOLUSDT", value: "SOLUSDT" },
];
const intervalOptions = [
  { label: "15m", value: "15m" },
  { label: "1h", value: "1h" },
  { label: "4h", value: "4h" },
  { label: "1d", value: "1d" },
];

async function render() {
  if (!chartEl.value) return;
  const { candles } = await fetchKlines(symbol.value, interval.value, 400);
  const data = candles.map((c) => ({
    time: Math.floor(c.time / 1000) as UTCTimestamp,
    open: c.open,
    high: c.high,
    low: c.low,
    close: c.close,
  }));
  if (!chart) {
    chart = createChart(chartEl.value, {
      layout: { background: { type: ColorType.Solid, color: "#1a1a1a" }, textColor: "#d1d1d1" },
      grid: { vertLines: { color: "#333" }, horzLines: { color: "#333" } },
      width: chartEl.value.clientWidth,
      height: 500,
    });
    series = chart.addCandlestickSeries({
      upColor: "#26a69a",
      downColor: "#ef5350",
      borderVisible: false,
      wickUpColor: "#26a69a",
      wickDownColor: "#ef5350",
    });
  }
  series?.setData(data);

  let markers: SeriesMarker<UTCTimestamp>[] = [];
  if (showCloseMarkers.value && series) {
    try {
      const j = await fetchJournalCloseMarkers(symbol.value, 120);
      const minT = data.length ? Number(data[0].time) : 0;
      const maxT = data.length ? Number(data[data.length - 1].time) : 0;
      markers = j.markers
        .filter((m) => m.time >= minT && m.time <= maxT)
        .map((m) => ({
          time: m.time as UTCTimestamp,
          position: "aboveBar" as const,
          color: "#ab47bc",
          shape: "circle" as const,
          text: m.label,
        }));
    } catch {
      markers = [];
    }
  }
  series?.setMarkers(markers);

  chart?.timeScale().fitContent();
}

onMounted(async () => {
  try {
    await render();
  } catch (e) {
    message.error(String(e));
  }
});

watch([symbol, interval, showCloseMarkers], async () => {
  try {
    await render();
  } catch (e) {
    message.error(String(e));
  }
});

onUnmounted(() => {
  chart?.remove();
  chart = null;
  series = null;
});
</script>

<template>
  <n-card title="K 线（币安 U 本位，后端代理）">
    <n-space vertical size="small">
      <n-text depth="3">
        平仓标注来自数据库流水（仅展示，不影响实盘）；无数据时不显示标记。
      </n-text>
      <n-space style="margin-bottom: 4px" align="center">
        <n-select v-model:value="symbol" :options="symbolOptions" style="width: 140px" />
        <n-select v-model:value="interval" :options="intervalOptions" style="width: 100px" />
        <n-switch v-model:value="showCloseMarkers">标注平仓</n-switch>
        <n-button @click="render">刷新</n-button>
      </n-space>
    </n-space>
    <div ref="chartEl" class="chart-wrap" />
  </n-card>
</template>
