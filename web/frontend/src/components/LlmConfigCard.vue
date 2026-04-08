<script setup lang="ts">
import { NCollapse, NCollapseItem, NFormItem, NInput, NInputNumber, NSwitch } from "naive-ui";
import { computed } from "vue";

const llm = defineModel<Record<string, unknown>>({ required: true });

const learning = computed(() => {
  const v = llm.value.learning;
  if (v && typeof v === "object" && !Array.isArray(v)) return v as Record<string, unknown>;
  const o: Record<string, unknown> = {};
  llm.value.learning = o;
  return o;
});

const lora = computed(() => {
  const v = llm.value.lora_automation;
  if (v && typeof v === "object" && !Array.isArray(v)) return v as Record<string, unknown>;
  const o: Record<string, unknown> = {};
  llm.value.lora_automation = o;
  return o;
});

const daily = computed(() => {
  const v = llm.value.daily_autoupdate;
  if (v && typeof v === "object" && !Array.isArray(v)) return v as Record<string, unknown>;
  const o: Record<string, unknown> = {};
  llm.value.daily_autoupdate = o;
  return o;
});

function str(k: string, obj: Record<string, unknown>) {
  const v = obj[k];
  return v === undefined || v === null ? "" : String(v);
}

function setStr(k: string, obj: Record<string, unknown>, v: string) {
  if (!v.trim()) delete obj[k];
  else obj[k] = v;
}

function num(obj: Record<string, unknown>, k: string): number | null {
  const v = obj[k];
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "number" && !Number.isNaN(v)) return v;
  const n = Number(v);
  return Number.isNaN(n) ? null : n;
}

function setNum(obj: Record<string, unknown>, k: string, v: number | null) {
  if (v === null || v === undefined) delete obj[k];
  else obj[k] = v;
}

function bool(obj: Record<string, unknown>, k: string): boolean {
  return !!obj[k];
}

function setBool(obj: Record<string, unknown>, k: string, v: boolean) {
  obj[k] = v;
}
</script>

<template>
  <n-collapse :default-expanded-names="['l0', 'l1', 'l2', 'l3']">
    <n-collapse-item title="推理与 oMLX 连接" name="l0">
      <n-form-item label="引擎信号解说 (commentary)">
        <n-switch :value="bool(llm, 'commentary_enabled')" @update:value="(v: boolean) => setBool(llm, 'commentary_enabled', v)" />
      </n-form-item>
      <n-form-item label="Telegram 通知末尾 oMLX 摘要">
        <n-switch
          :value="bool(llm, 'telegram_digest_enabled')"
          @update:value="(v: boolean) => setBool(llm, 'telegram_digest_enabled', v)"
        />
      </n-form-item>
      <n-form-item label="omlx_base_url">
        <n-input
          :value="str('omlx_base_url', llm)"
          placeholder="http://127.0.0.1:8003/v1"
          style="max-width: 420px"
          @update:value="(v: string) => setStr('omlx_base_url', llm, v)"
        />
      </n-form-item>
      <n-form-item label="omlx_origin (可选，覆盖管理后台根地址)">
        <n-input
          :value="str('omlx_origin', llm)"
          placeholder="留空则从 base_url 推导"
          style="max-width: 420px"
          @update:value="(v: string) => setStr('omlx_origin', llm, v)"
        />
      </n-form-item>
      <n-form-item label="omlx_model">
        <n-input
          :value="str('omlx_model', llm)"
          style="max-width: 320px"
          @update:value="(v: string) => setStr('omlx_model', llm, v)"
        />
      </n-form-item>
      <n-form-item label="omlx_api_key (留空不覆盖；界面显示 *** 时请重填再保存)">
        <n-input
          :value="str('omlx_api_key', llm)"
          type="password"
          show-password-on="click"
          placeholder="与 oMLX 后台 API 密钥一致"
          style="max-width: 360px"
          @update:value="(v: string) => setStr('omlx_api_key', llm, v)"
        />
      </n-form-item>
    </n-collapse-item>

    <n-collapse-item title="learning — 样本写入 jsonl" name="l1">
      <n-form-item label="启用持续学习写入">
        <n-switch :value="bool(learning, 'enabled')" @update:value="(v: boolean) => setBool(learning, 'enabled', v)" />
      </n-form-item>
      <n-form-item label="仅测试网写入 (testnet_only)">
        <n-switch :value="bool(learning, 'testnet_only')" @update:value="(v: boolean) => setBool(learning, 'testnet_only', v)" />
      </n-form-item>
      <n-form-item label="jsonl 相对路径">
        <n-input
          :value="str('jsonl_path', learning)"
          style="max-width: 420px"
          @update:value="(v: string) => setStr('jsonl_path', learning, v)"
        />
      </n-form-item>
    </n-collapse-item>

    <n-collapse-item title="lora_automation — 训练流水线参数" name="l2">
      <n-form-item label="无新样本也训练 (force_train_without_new_samples)">
        <n-switch
          :value="bool(lora, 'force_train_without_new_samples')"
          @update:value="(v: boolean) => setBool(lora, 'force_train_without_new_samples', v)"
        />
      </n-form-item>
      <n-form-item label="训练成功后 restart oMLX API">
        <n-switch
          :value="bool(lora, 'omlx_restart_after_train')"
          @update:value="(v: boolean) => setBool(lora, 'omlx_restart_after_train', v)"
        />
      </n-form-item>
      <n-form-item label="训练结束发 Telegram">
        <n-switch :value="bool(lora, 'notify_telegram')" @update:value="(v: boolean) => setBool(lora, 'notify_telegram', v)" />
      </n-form-item>
    </n-collapse-item>

    <n-collapse-item title="daily_autoupdate — main.py 内定时跑 LoRA 日更" name="l3">
      <n-form-item label="启用每日定时">
        <n-switch :value="bool(daily, 'enabled')" @update:value="(v: boolean) => setBool(daily, 'enabled', v)" />
      </n-form-item>
      <n-form-item label="本地时刻 hour">
        <n-input-number
          :value="num(daily, 'hour')"
          :min="0"
          :max="23"
          :step="1"
          style="min-width: 140px"
          @update:value="(v: number | null) => setNum(daily, 'hour', v)"
        />
      </n-form-item>
      <n-form-item label="本地时刻 minute">
        <n-input-number
          :value="num(daily, 'minute')"
          :min="0"
          :max="59"
          :step="1"
          style="min-width: 140px"
          @update:value="(v: number | null) => setNum(daily, 'minute', v)"
        />
      </n-form-item>
      <n-form-item label="无新样本也训练 (写入 daily_autoupdate，可与脚本行为对齐)">
        <n-switch
          :value="bool(daily, 'force_train_without_new_samples')"
          @update:value="(v: boolean) => setBool(daily, 'force_train_without_new_samples', v)"
        />
      </n-form-item>
    </n-collapse-item>
  </n-collapse>
</template>
