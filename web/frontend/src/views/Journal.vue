<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { NCard, NDataTable, NPagination, NSelect, useMessage } from "naive-ui";
import { fetchJournal } from "../api/client";

const message = useMessage();
const page = ref(1);
const pageSize = ref(50);
const total = ref(0);
const items = ref<Record<string, unknown>[]>([]);
const strategy = ref<string | null>(null);

const stratOptions = [
  { label: "全部", value: null },
  { label: "swing", value: "swing" },
  { label: "scalp", value: "scalp" },
  { label: "turbo", value: "turbo" },
];

const columns = [
  { title: "时间(UTC)", key: "time_utc", width: 180 },
  { title: "策略", key: "strategy", width: 80 },
  { title: "品种", key: "symbol", width: 100 },
  { title: "方向", key: "side", width: 70 },
  { title: "事件", key: "event", width: 110 },
  { title: "PnL", key: "pnl_usdt_est", width: 100 },
  { title: "原因", key: "reason", ellipsis: { tooltip: true } },
];

async function load() {
  try {
    const r = await fetchJournal(page.value, pageSize.value, strategy.value || undefined);
    total.value = r.total;
    items.value = r.items;
  } catch (e) {
    message.error(String(e));
  }
}

onMounted(load);
watch([page, pageSize, strategy], load);
</script>

<template>
  <n-card title="本地流水（PostgreSQL）">
    <n-select v-model:value="strategy" :options="stratOptions" style="width: 140px; margin-bottom: 12px" />
    <n-data-table :columns="columns" :data="items" :bordered="false" scroll-x="1200" />
    <n-pagination
      v-model:page="page"
      v-model:page-size="pageSize"
      :item-count="total"
      show-size-picker
      :page-sizes="[20, 50, 100]"
    />
  </n-card>
</template>
