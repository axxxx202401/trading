<script setup lang="ts">
import { ref, onMounted, computed } from "vue";
import {
  NCard,
  NSpace,
  NForm,
  NFormItem,
  NInputNumber,
  NSwitch,
  NButton,
  NDivider,
  NAlert,
  NText,
  useMessage,
} from "naive-ui";
import { fetchRuntimeSettings, putRuntimeSettings } from "../api/client";

const message = useMessage();
const loading = ref(false);
const saving = ref(false);
const yamlPath = ref("");
const merged = ref<Record<string, unknown>>({});
const patch = ref<Record<string, unknown>>({});
const tgCatalog = ref<Array<{ key: string; label: string; default: boolean }>>([]);

const adapt = computed(() => (merged.value.db_strategy_adaptive || {}) as Record<string, unknown>);
const growth = computed(() => (merged.value.strategy_growth || {}) as Record<string, unknown>);
const hotSec = computed({
  get: () => Number(merged.value.profile_hot_reload_sec ?? 120),
  set: (v: number) => {
    merged.value = { ...merged.value, profile_hot_reload_sec: v } as Record<string, unknown>;
  },
});

async function load() {
  loading.value = true;
  try {
    const d = await fetchRuntimeSettings();
    yamlPath.value = d.yaml_path;
    merged.value = { ...d.merged };
    patch.value = { ...d.database_patch };
    tgCatalog.value = d.telegram_notify_catalog ?? [];
  } catch (e: unknown) {
    message.error(String(e));
  } finally {
    loading.value = false;
  }
}

function setAdaptField(key: string, val: unknown) {
  const a = { ...(adapt.value as object) } as Record<string, unknown>;
  a[key] = val;
  merged.value = { ...merged.value, db_strategy_adaptive: a };
}

function setGrowthField(key: string, val: unknown) {
  const g = { ...(growth.value as object) } as Record<string, unknown>;
  g[key] = val;
  merged.value = { ...merged.value, strategy_growth: g };
}

function notifyEffective(key: string, def: boolean): boolean {
  const tg = merged.value.telegram as Record<string, unknown> | undefined;
  const n = tg?.notify as Record<string, boolean> | undefined;
  if (n && typeof n[key] === "boolean") return n[key];
  return def;
}

function setNotifyField(key: string, def: boolean, val: boolean) {
  const tg = { ...((merged.value.telegram as object) || {}) } as Record<string, unknown>;
  const prev = (tg.notify as Record<string, boolean>) || {};
  tg.notify = { ...prev, [key]: val };
  merged.value = { ...merged.value, telegram: tg };
}

function buildTelegramNotifySnapshot(): Record<string, boolean> {
  const out: Record<string, boolean> = {};
  for (const c of tgCatalog.value) {
    out[c.key] = notifyEffective(c.key, c.default);
  }
  return out;
}

async function save() {
  saving.value = true;
  try {
    const cfg: Record<string, unknown> = {
      db_strategy_adaptive: merged.value.db_strategy_adaptive,
      strategy_growth: merged.value.strategy_growth,
      profile_hot_reload_sec: merged.value.profile_hot_reload_sec,
      /** 仅写 notify，避免把 YAML 合并进来的 token 等写入数据库 */
      telegram: { notify: buildTelegramNotifySnapshot() },
    };
    await putRuntimeSettings(cfg);
    message.success(
      "已保存到数据库；机器人约 30s 内拉取（含 Telegram notify 与热重载间隔 profile_hot_reload_sec）",
    );
    await load();
  } catch (e: unknown) {
    message.error(String(e));
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>

<template>
  <n-space vertical size="large">
    <n-alert type="info" title="说明">
      此处配置保存在 PostgreSQL，与 <n-text code>{{ yamlPath }}</n-text> 深度合并（<strong>库覆盖文件</strong>）。
      内嵌机器人会每约 30 秒刷新间隔类参数；按秒从库重载各合约策略参数见「热重载间隔」。
      大模型可用工具 <n-text code>get_runtime_trading_settings</n-text> /
      <n-text code>update_runtime_trading_settings</n-text> 读写同一数据。
    </n-alert>

    <n-card title="运行时策略调参" :loading="loading">
      <n-form label-placement="left" label-width="200">
        <n-form-item label="热重载间隔 (秒)">
          <n-input-number v-model:value="hotSec" :min="0" :max="86400" :step="30" style="width: 200px" />
          <template #feedback>0 表示关闭从库热重载 profile；建议 60–300</template>
        </n-form-item>
        <n-divider>数据库自适应（按流水调 extra_params）</n-divider>
        <n-form-item label="启用">
          <n-switch
            :value="Boolean(adapt.enabled)"
            @update:value="(v: boolean) => setAdaptField('enabled', v)"
          />
        </n-form-item>
        <n-form-item label="执行间隔 (秒)">
          <n-input-number
            :value="Number(adapt.interval_sec ?? 21600)"
            :min="300"
            :max="864000"
            :step="300"
            style="width: 200px"
            @update:value="(v: number | null) => setAdaptField('interval_sec', v ?? 21600)"
          />
        </n-form-item>
        <n-divider>策略成长（打分门槛 JSON）</n-divider>
        <n-form-item label="启用">
          <n-switch
            :value="Boolean(growth.enabled)"
            @update:value="(v: boolean) => setGrowthField('enabled', v)"
          />
        </n-form-item>
        <n-form-item label="执行间隔 (秒)">
          <n-input-number
            :value="Number(growth.interval_sec ?? 21600)"
            :min="300"
            :max="864000"
            :step="300"
            style="width: 200px"
            @update:value="(v: number | null) => setGrowthField('interval_sec', v ?? 21600)"
          />
        </n-form-item>
        <n-form-item label="最少有效平仓（成长）">
          <n-input-number
            :value="Number(growth.min_close_trades ?? 12)"
            :min="3"
            :max="500"
            :step="1"
            style="width: 200px"
            @update:value="(v: number | null) => setGrowthField('min_close_trades', v ?? 12)"
          />
          <template #feedback>与仪表盘「自适应」摘要一致；样本不足时不调整门槛增量</template>
        </n-form-item>
        <n-form-item label="止损类占比额外收紧">
          <n-switch
            :value="Boolean(growth.stop_loss_ratio_trigger_enabled)"
            @update:value="(v: boolean) => setGrowthField('stop_loss_ratio_trigger_enabled', v)"
          />
          <template #feedback
            >默认关。亏损单中 reason 命中止损关键字占比 ≥ 阈值时，在上限内额外提高门槛增量（与胜率逻辑可叠加；胜率放宽时不触发）</template
          >
        </n-form-item>
        <n-form-item label="止损占比阈值 (%)">
          <n-input-number
            :value="Number(growth.stop_loss_share_floor_pct ?? 50)"
            :min="5"
            :max="100"
            :step="1"
            style="width: 200px"
            @update:value="(v: number | null) => setGrowthField('stop_loss_share_floor_pct', v ?? 50)"
          />
        </n-form-item>
        <n-form-item label="额外增量">
          <n-input-number
            :value="Number(growth.stop_loss_extra_bump ?? 0.05)"
            :min="0"
            :max="0.5"
            :step="0.01"
            style="width: 200px"
            @update:value="(v: number | null) => setGrowthField('stop_loss_extra_bump', v ?? 0.05)"
          />
        </n-form-item>
        <n-form-item label="统计止损占比最少亏损笔数">
          <n-input-number
            :value="Number(growth.min_losses_for_sl_ratio ?? 8)"
            :min="3"
            :max="200"
            :step="1"
            style="width: 200px"
            @update:value="(v: number | null) => setGrowthField('min_losses_for_sl_ratio', v ?? 8)"
          />
        </n-form-item>
        <n-divider>Telegram 通知（按事件类型）</n-divider>
        <n-alert type="default" style="margin-bottom: 12px">
          与 <n-text code>binance/config.yaml</n-text> 中 <n-text code>telegram.notify</n-text> 合并（库覆盖文件）。
          内嵌机器人约 30 秒内刷新生效。未列出的事件走代码内置默认。
        </n-alert>
        <n-form-item
          v-for="c in tgCatalog"
          :key="c.key"
          :label="c.key"
          :show-feedback="true"
        >
          <n-space vertical size="small" style="width: 100%">
            <n-switch
              :value="notifyEffective(c.key, c.default)"
              @update:value="(v: boolean) => setNotifyField(c.key, c.default, v)"
            />
            <n-text depth="3" style="font-size: 12px">{{ c.label }}（默认：{{ c.default ? "开" : "关" }}）</n-text>
          </n-space>
        </n-form-item>
        <n-divider>按合约子增量（与策略层相加）</n-divider>
        <n-form-item label="启用品种层成长">
          <n-switch
            :value="Boolean(growth.per_symbol_growth_enabled)"
            @update:value="(v: boolean) => setGrowthField('per_symbol_growth_enabled', v)"
          />
          <template #feedback>默认关；按 (策略, 合约) 统计胜率，在 max_symbol_delta_abs 内单独微调门槛</template>
        </n-form-item>
        <n-form-item label="品种最少有效平仓">
          <n-input-number
            :value="Number(growth.min_close_trades_per_symbol ?? 20)"
            :min="5"
            :max="500"
            :step="1"
            style="width: 200px"
            @update:value="(v: number | null) => setGrowthField('min_close_trades_per_symbol', v ?? 20)"
          />
        </n-form-item>
        <n-form-item>
          <n-space>
            <n-button type="primary" :loading="saving" @click="save">保存到数据库</n-button>
            <n-button quaternary @click="load">刷新</n-button>
          </n-space>
        </n-form-item>
      </n-form>
    </n-card>
  </n-space>
</template>
