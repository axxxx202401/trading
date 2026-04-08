<script setup lang="ts">
import { computed, h, onMounted, ref } from "vue";
import type { DataTableColumns } from "naive-ui";
import {
  NButton,
  NCard,
  NDataTable,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NModal,
  NSelect,
  NSpace,
  NSwitch,
  NTag,
  useMessage,
} from "naive-ui";
import StrategyFormGroups from "./StrategyFormGroups.vue";
import {
  copyStrategyTemplate,
  createStrategyTemplate,
  createSymbolStrategyBinding,
  deleteStrategyTemplate,
  deleteSymbolStrategyBinding,
  fetchBotInstances,
  fetchStrategyTemplates,
  fetchSymbolStrategyBindings,
  pauseBotInstance,
  resumeBotInstance,
  type BotInstanceStatus,
  type StrategyTemplateItem,
  type SymbolStrategyBindingItem,
  updateStrategyTemplate,
  updateSymbolStrategyBinding,
} from "../api/client";

const message = useMessage();

const loading = ref(false);
const templates = ref<StrategyTemplateItem[]>([]);
const bindings = ref<SymbolStrategyBindingItem[]>([]);
const instances = ref<BotInstanceStatus[]>([]);

const tplModal = ref(false);
const tplSaving = ref(false);
const tplEditId = ref<number | null>(null);
const tplName = ref("");
const tplKind = ref<"swing" | "scalp" | "turbo">("swing");
const tplParams = ref<Record<string, unknown>>({ enabled: true });

const bindModal = ref(false);
const bindSaving = ref(false);
const bindEditId = ref<number | null>(null);
const bindSymbol = ref("");
const bindTemplateId = ref<number | null>(null);
const bindCapital = ref<number>(1000);
const bindEnabled = ref(true);
const bindSort = ref(0);

const templateOptions = computed(() =>
  templates.value.map((t) => ({ label: `${t.name} (${t.base_kind})`, value: t.id }))
);

function mergedParamsForBinding(row: SymbolStrategyBindingItem): Record<string, unknown> {
  const tpl = templates.value.find((t) => t.id === row.template_id);
  const base =
    tpl?.params && typeof tpl.params === "object" && !Array.isArray(tpl.params)
      ? { ...(tpl.params as Record<string, unknown>) }
      : {};
  const ex =
    row.extra_params && typeof row.extra_params === "object" && !Array.isArray(row.extra_params)
      ? { ...(row.extra_params as Record<string, unknown>) }
      : {};
  return { ...base, ...ex };
}

function bindingConfigPreview(row: SymbolStrategyBindingItem): { short: string; full: string } {
  try {
    const m = mergedParamsForBinding(row);
    const full = JSON.stringify(m, null, 0);
    const short = full.length > 160 ? `${full.slice(0, 157)}…` : full;
    return { short, full };
  } catch {
    return { short: "—", full: "" };
  }
}

function templateParamsPreview(row: StrategyTemplateItem): { short: string; full: string } {
  try {
    const p = row.params && typeof row.params === "object" ? (row.params as Record<string, unknown>) : {};
    const full = JSON.stringify(p, null, 0);
    const short = full.length > 120 ? `${full.slice(0, 117)}…` : full;
    return { short, full };
  } catch {
    return { short: "—", full: "" };
  }
}

function instanceOf(symbol: string): BotInstanceStatus | undefined {
  return instances.value.find((i) => i.symbol === symbol);
}

async function refresh() {
  loading.value = true;
  try {
    const [t, b, ins] = await Promise.all([
      fetchStrategyTemplates(),
      fetchSymbolStrategyBindings(),
      fetchBotInstances().catch(() => ({ running: false, instances: [] as BotInstanceStatus[] })),
    ]);
    templates.value = t.items;
    bindings.value = b.items;
    instances.value = ins.instances;
  } catch (e) {
    message.error(String(e));
  } finally {
    loading.value = false;
  }
}

async function togglePause(symbol: string, currentlyPaused: boolean) {
  try {
    const r = currentlyPaused ? await resumeBotInstance(symbol) : await pauseBotInstance(symbol);
    if (r.ok) {
      message.success(`${symbol} 已${currentlyPaused ? "恢复" : "暂停"}`);
      await refresh();
    } else {
      message.warning(r.error ?? "操作失败");
    }
  } catch (e) {
    message.error(String(e));
  }
}

function openNewTemplate() {
  tplEditId.value = null;
  tplName.value = "";
  tplKind.value = "swing";
  tplParams.value = { enabled: true };
  tplModal.value = true;
}

function openEditTemplate(row: StrategyTemplateItem) {
  tplEditId.value = row.id;
  tplName.value = row.name;
  tplKind.value = row.base_kind;
  tplParams.value = { enabled: true, ...(row.params || {}) };
  tplModal.value = true;
}

async function saveTemplate() {
  const name = tplName.value.trim();
  if (!name) {
    message.warning("请填写模板名称");
    return;
  }
  tplSaving.value = true;
  try {
    if (tplEditId.value == null) {
      await createStrategyTemplate({
        name,
        base_kind: tplKind.value,
        params: { ...tplParams.value },
      });
      message.success("已新增模板");
    } else {
      await updateStrategyTemplate(tplEditId.value, {
        name,
        base_kind: tplKind.value,
        params: { ...tplParams.value },
      });
      message.success("已更新模板");
    }
    tplModal.value = false;
    await refresh();
  } catch (e) {
    message.error(String(e));
  } finally {
    tplSaving.value = false;
  }
}

async function removeTemplate(row: StrategyTemplateItem) {
  if (!confirm(`删除模板「${row.name}」？若有绑定引用将失败。`)) return;
  try {
    await deleteStrategyTemplate(row.id);
    message.success("已删除");
    await refresh();
  } catch (e) {
    message.error(String(e));
  }
}

function openNewBinding() {
  if (!templates.value.length) {
    message.warning("请先创建至少一个策略模板");
    return;
  }
  bindEditId.value = null;
  bindSymbol.value = "";
  bindTemplateId.value = templates.value[0]?.id ?? null;
  bindCapital.value = 1000;
  bindEnabled.value = true;
  bindSort.value = bindings.value.length;
  bindModal.value = true;
}

function openEditBinding(row: SymbolStrategyBindingItem) {
  bindEditId.value = row.id;
  bindSymbol.value = row.symbol;
  bindTemplateId.value = row.template_id;
  bindCapital.value = row.capital_usdt;
  bindEnabled.value = row.enabled;
  bindSort.value = row.sort_order;
  bindModal.value = true;
}

async function saveBinding() {
  const sym = bindSymbol.value.trim().toUpperCase();
  if (!sym || sym.length < 4) {
    message.warning("请填写合约代码（如 BTCUSDT）");
    return;
  }
  if (bindTemplateId.value == null) {
    message.warning("请选择策略模板");
    return;
  }
  bindSaving.value = true;
  try {
    if (bindEditId.value == null) {
      const r = await createSymbolStrategyBinding({
        symbol: sym,
        template_id: bindTemplateId.value,
        capital_usdt: bindCapital.value,
        enabled: bindEnabled.value,
        sort_order: bindSort.value,
      });
      message.success(r.auto_bot?.action === "stop" ? "已新增绑定，机器人已自动停止" : "已新增绑定，机器人已自动应用");
    } else {
      const r = await updateSymbolStrategyBinding(bindEditId.value, {
        template_id: bindTemplateId.value,
        capital_usdt: bindCapital.value,
        enabled: bindEnabled.value,
        sort_order: bindSort.value,
      });
      message.success(r.auto_bot?.action === "stop" ? "已更新绑定，机器人已自动停止" : "已更新绑定，机器人已自动应用");
    }
    bindModal.value = false;
    window.dispatchEvent(new CustomEvent("trading-bot-restarted"));
    await refresh();
  } catch (e) {
    message.error(String(e));
  } finally {
    bindSaving.value = false;
  }
}

async function removeBinding(row: SymbolStrategyBindingItem) {
  if (!confirm(`删除 ${row.symbol} 的绑定？`)) return;
  try {
    const r = await deleteSymbolStrategyBinding(row.id);
    message.success(r.auto_bot?.action === "stop" ? "已删除，机器人已自动停止" : "已删除，机器人已自动应用");
    window.dispatchEvent(new CustomEvent("trading-bot-restarted"));
    await refresh();
  } catch (e) {
    message.error(String(e));
  }
}

async function toggleBindingEnabled(row: SymbolStrategyBindingItem, enabled: boolean) {
  try {
    const r = await updateSymbolStrategyBinding(row.id, { enabled });
    row.enabled = enabled;
    message.success(
      r.auto_bot?.action === "stop"
        ? "已关闭，机器人自动停止"
        : "已启用，机器人自动应用"
    );
    window.dispatchEvent(new CustomEvent("trading-bot-restarted"));
  } catch (e) {
    message.error(String(e));
    await refresh();
  }
}

async function duplicateTemplate(row: StrategyTemplateItem) {
  try {
    const r = await copyStrategyTemplate(row.id);
    message.success(`已复制为「${r.item.name}」，可在下表编辑参数`);
    await refresh();
  } catch (e) {
    message.error(String(e));
  }
}

const tplColumns: DataTableColumns<StrategyTemplateItem> = [
  { title: "ID", key: "id", width: 64 },
  { title: "名称", key: "name", ellipsis: { tooltip: true } },
  {
    title: "类型",
    key: "base_kind",
    width: 88,
    render(row) {
      const tagType = row.base_kind === "swing" ? "success" : row.base_kind === "turbo" ? "error" : "warning";
      return h(NTag, { size: "small", type: tagType }, () => row.base_kind);
    },
  },
  {
    title: "参数预览",
    key: "params_preview",
    ellipsis: { tooltip: true },
    render(row) {
      const { short, full } = templateParamsPreview(row);
      return h(
        "span",
        { style: "font-size: 12px; color: #a8a8a8; cursor: default", title: full || undefined },
        short
      );
    },
  },
  {
    title: "操作",
    key: "actions",
    width: 220,
    render(row) {
      return h(
        "div",
        { style: "display:flex;gap:8px;flex-wrap:wrap" },
        [
          h(NButton, { size: "small", onClick: () => openEditTemplate(row) }, () => "编辑"),
          h(NButton, { size: "small", secondary: true, onClick: () => duplicateTemplate(row) }, () => "复制"),
          h(NButton, { size: "small", tertiary: true, type: "error", onClick: () => removeTemplate(row) }, () => "删除"),
        ]
      );
    },
  },
];

const bindColumns: DataTableColumns<SymbolStrategyBindingItem> = [
  { title: "绑定ID", key: "id", width: 76 },
  { title: "合约", key: "symbol", width: 110 },
  { title: "模板", key: "template_name", ellipsis: { tooltip: true } },
  { title: "模板ID", key: "template_id", width: 76 },
  {
    title: "类型",
    key: "base_kind",
    width: 80,
    render(row) {
      return row.base_kind || "—";
    },
  },
  {
    title: "资金 USDT",
    key: "capital_usdt",
    width: 110,
    render(row) {
      return String(row.capital_usdt);
    },
  },
  {
    title: "配置（模板+覆盖）",
    key: "config_merged",
    ellipsis: { tooltip: true },
    render(row) {
      const { short, full } = bindingConfigPreview(row);
      return h(
        "span",
        { style: "font-size: 12px; color: #a8a8a8; cursor: default", title: full || undefined },
        short
      );
    },
  },
  {
    title: "启用",
    key: "enabled",
    width: 72,
    render(row) {
      return h(NSwitch, {
        size: "small",
        value: row.enabled,
        onUpdateValue: (v: boolean) => {
          void toggleBindingEnabled(row, v);
        },
      });
    },
  },
  { title: "排序", key: "sort_order", width: 64 },
  {
    title: "运行状态",
    key: "run_status",
    width: 100,
    render(row) {
      const inst = instanceOf(row.symbol);
      if (!inst) return h(NTag, { size: "small", type: "default" }, () => "未运行");
      if (inst.paused) return h(NTag, { size: "small", type: "warning" }, () => "已暂停");
      return h(NTag, { size: "small", type: "success" }, () => `运行中`);
    },
  },
  {
    title: "操作",
    key: "actions",
    width: 220,
    render(row) {
      const inst = instanceOf(row.symbol);
      const pauseBtn = inst
        ? h(
            NButton,
            {
              size: "small",
              secondary: true,
              type: inst.paused ? "success" : "warning",
              onClick: () => togglePause(row.symbol, inst.paused),
            },
            () => (inst.paused ? "恢复" : "暂停"),
          )
        : null;
      return h(
        "div",
        { style: "display:flex;gap:6px;flex-wrap:wrap" },
        [
          pauseBtn,
          h(NButton, { size: "small", onClick: () => openEditBinding(row) }, () => "编辑"),
          h(NButton, { size: "small", secondary: true, type: "error", onClick: () => removeBinding(row) }, () => "删除"),
        ].filter(Boolean),
      );
    },
  },
];

onMounted(() => {
  void refresh();
});

defineExpose({ refresh });
</script>

<template>
  <n-card title="策略库">
    <p style="font-size: 13px; color: #a0a0a0; margin: 0 0 12px">
      每个合约独立控制：启用/禁用会增量同步（不重启其他合约），暂停/恢复可临时暂停扫描。
    </p>
    <n-space style="margin-bottom: 16px" wrap>
      <n-button :loading="loading" secondary @click="refresh">刷新</n-button>
      <n-button secondary @click="openNewBinding">新增合约</n-button>
      <n-button secondary @click="openNewTemplate">新增模板</n-button>
    </n-space>

    <h4 style="margin: 12px 0 8px">① 合约运行配置（币种 + 资金 + 选用策略）</h4>
    <n-data-table
      :columns="bindColumns"
      :data="bindings"
      :loading="loading"
      :bordered="false"
      :scroll-x="1100"
      size="small"
    />

    <h4 style="margin: 20px 0 8px">② 策略模板（可「复制」后改名改参）</h4>
    <n-data-table
      :columns="tplColumns"
      :data="templates"
      :loading="loading"
      :bordered="false"
      :scroll-x="900"
      size="small"
    />

    <n-modal
      v-model:show="tplModal"
      preset="card"
      :title="tplEditId == null ? '新增策略模板' : '编辑策略模板'"
      style="width: min(920px, 96vw); max-height: 92vh"
      :segmented="{ content: true, footer: 'soft' }"
    >
      <n-form label-placement="left" label-width="100">
        <n-form-item label="名称">
          <n-input v-model:value="tplName" placeholder="如 Swing 中线 A" style="max-width: 360px" />
        </n-form-item>
        <n-form-item label="基础类型">
          <n-select
            v-model:value="tplKind"
            :options="[
              { label: 'swing（中线）', value: 'swing' },
              { label: 'scalp（短线）', value: 'scalp' },
              { label: 'turbo（极速DCA）', value: 'turbo' },
            ]"
            style="max-width: 240px"
          />
        </n-form-item>
      </n-form>
      <n-form label-placement="left" label-width="180">
        <StrategyFormGroups v-model="tplParams" />
      </n-form>
      <template #footer>
        <n-space justify="end">
          <n-button @click="tplModal = false">取消</n-button>
          <n-button type="primary" :loading="tplSaving" @click="saveTemplate">保存</n-button>
        </n-space>
      </template>
    </n-modal>

    <n-modal
      v-model:show="bindModal"
      preset="card"
      :title="bindEditId == null ? '新增合约运行配置' : '编辑合约运行配置'"
      style="width: 480px"
    >
      <n-form label-placement="left" label-width="120">
        <n-form-item v-if="bindEditId != null" label="绑定ID">
          <span style="font-size: 13px; color: #a0a0a0">{{ bindEditId }}</span>
        </n-form-item>
        <n-form-item label="合约">
          <n-input
            v-model:value="bindSymbol"
            placeholder="BTCUSDT"
            :disabled="bindEditId != null"
            style="max-width: 280px"
          />
        </n-form-item>
        <n-form-item label="策略模板">
          <n-select v-model:value="bindTemplateId" :options="templateOptions" placeholder="选择模板" style="width: 100%" />
        </n-form-item>
        <n-form-item label="资金 USDT">
          <n-input-number v-model:value="bindCapital" :min="0.01" :step="100" style="width: 200px" />
        </n-form-item>
        <n-form-item label="启用">
          <n-switch v-model:value="bindEnabled" />
        </n-form-item>
        <n-form-item label="排序">
          <n-input-number v-model:value="bindSort" :min="0" :step="1" style="width: 120px" />
        </n-form-item>
      </n-form>
      <template #footer>
        <n-space justify="end">
          <n-button @click="bindModal = false">取消</n-button>
          <n-button type="primary" :loading="bindSaving" @click="saveBinding">保存</n-button>
        </n-space>
      </template>
    </n-modal>
  </n-card>
</template>
