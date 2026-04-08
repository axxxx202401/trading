<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import {
  NAlert,
  NButton,
  NCard,
  NCheckbox,
  NInput,
  NInputNumber,
  NSpace,
  useMessage,
} from "naive-ui";
import LlmConfigCard from "../components/LlmConfigCard.vue";
import {
  fetchLoraJob,
  fetchLoraPreflight,
  fetchLoraTrainLog,
  getLlm,
  postLoraBuildDataset,
  postLoraOneClick,
  postLoraRunTrain,
  putLlm,
} from "../api/client";

const message = useMessage();
const llmPath = ref("");
const llmLoading = ref(false);
const llmSaving = ref(false);
const llm = ref<Record<string, unknown>>({});

const loraDays = ref(30);
const loraStepHours = ref(24);
const loraSymbols = ref("BTCUSDT,ETHUSDT,SOLUSDT");
const loraAppendAuto = ref(true);
const loraBuilding = ref(false);
const loraTraining = ref(false);
const loraOneClick = ref(false);
const loraPreflight = ref<{ mlx_python_configured: boolean; mlx_python: string | null; hint: string } | null>(
  null
);
const loraJob = ref<Record<string, unknown>>({});
const loraLog = ref("");
let loraPoll: ReturnType<typeof setInterval> | null = null;

async function refreshLoraJob() {
  try {
    loraJob.value = await fetchLoraJob();
    loraLog.value = (await fetchLoraTrainLog(250)).tail;
  } catch (e) {
    console.error(e);
  }
}

async function buildLoraDataset() {
  loraBuilding.value = true;
  try {
    const syms = loraSymbols.value
      .split(/[,，\s]+/)
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
    await postLoraBuildDataset({
      days: loraDays.value,
      step_hours: loraStepHours.value,
      symbols: syms.length ? syms : undefined,
      append_to_auto: loraAppendAuto.value,
    });
    message.success("已开始生成样本（后台）");
    await refreshLoraJob();
  } catch (e) {
    message.error(String(e));
  } finally {
    loraBuilding.value = false;
  }
}

async function runLoraTrain() {
  loraTraining.value = true;
  try {
    await postLoraRunTrain({ merge_auto: true, run_fuse: true });
    message.success("已开始训练（后台，可能数十分钟）");
    await refreshLoraJob();
  } catch (e) {
    message.error(String(e));
  } finally {
    loraTraining.value = false;
  }
}

async function runLoraOneClick() {
  loraOneClick.value = true;
  try {
    const syms = loraSymbols.value
      .split(/[,，\s]+/)
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
    await postLoraOneClick({
      days: loraDays.value,
      step_hours: loraStepHours.value,
      symbols: syms.length ? syms : undefined,
      append_to_auto: loraAppendAuto.value,
      merge_auto: true,
      run_fuse: true,
    });
    message.success("一键任务已启动：生成样本 → 训练 → fuse（耗时很长，请勿重复点击）");
    await refreshLoraJob();
    loraPreflight.value = await fetchLoraPreflight();
  } catch (e) {
    message.error(String(e));
  } finally {
    loraOneClick.value = false;
  }
}

async function loadPreflight() {
  try {
    loraPreflight.value = await fetchLoraPreflight();
  } catch {
    loraPreflight.value = null;
  }
}

onUnmounted(() => {
  if (loraPoll) clearInterval(loraPoll);
});

function normalizeLlm(raw: Record<string, unknown> | undefined): Record<string, unknown> {
  const r = raw || {};
  const learningIn =
    r.learning && typeof r.learning === "object" && !Array.isArray(r.learning)
      ? (r.learning as Record<string, unknown>)
      : {};
  const loraIn =
    r.lora_automation && typeof r.lora_automation === "object"
      ? (r.lora_automation as Record<string, unknown>)
      : {};
  const dailyIn =
    r.daily_autoupdate && typeof r.daily_autoupdate === "object"
      ? (r.daily_autoupdate as Record<string, unknown>)
      : {};
  return {
    commentary_enabled: r.commentary_enabled ?? false,
    telegram_digest_enabled: r.telegram_digest_enabled ?? false,
    omlx_base_url: r.omlx_base_url ?? "",
    omlx_origin: r.omlx_origin ?? "",
    omlx_model: r.omlx_model ?? "",
    omlx_api_key: r.omlx_api_key ?? "",
    learning: {
      enabled: learningIn.enabled ?? false,
      testnet_only: learningIn.testnet_only ?? false,
      jsonl_path: learningIn.jsonl_path ?? "data/lora/train_auto_append.jsonl",
    },
    lora_automation: {
      force_train_without_new_samples: loraIn.force_train_without_new_samples ?? false,
      omlx_restart_after_train: loraIn.omlx_restart_after_train ?? true,
      notify_telegram: loraIn.notify_telegram ?? true,
    },
    daily_autoupdate: {
      enabled: dailyIn.enabled ?? false,
      hour: dailyIn.hour ?? 3,
      minute: dailyIn.minute ?? 0,
      force_train_without_new_samples: dailyIn.force_train_without_new_samples ?? false,
    },
  };
}

async function loadLlm() {
  llmLoading.value = true;
  try {
    const r = await getLlm();
    llmPath.value = r.path;
    llm.value = normalizeLlm(r.llm);
  } catch (e) {
    message.error(String(e));
  } finally {
    llmLoading.value = false;
  }
}

async function saveLlm() {
  llmSaving.value = true;
  try {
    const r = await putLlm({ ...llm.value });
    message.success(`已写入 llm${r.backup ? "，备份: " + r.backup : ""}；重启交易进程后 load_llm_section 生效`);
    await loadLlm();
  } catch (e) {
    message.error(String(e));
  } finally {
    llmSaving.value = false;
  }
}

onMounted(() => {
  void loadLlm();
  void refreshLoraJob();
  void loadPreflight();
  loraPoll = setInterval(() => {
    void refreshLoraJob();
  }, 3000);
});
</script>

<template>
  <n-space vertical size="large">
    <n-alert type="info" title="说明">
      对应项目根目录 <code>binance/config.yaml</code> 中的根键 <code>llm:</code>。密钥显示为
      <code>***</code> 时若不修改请勿覆盖为空。<code>learning</code> 写训练样本路径、<code>lora_automation</code> 与训练脚本共用、<code>daily_autoupdate</code> 为
      main.py 内定时任务。
    </n-alert>

    <n-card title="行情样本生成与 LoRA 训练（本机）">
      <n-alert type="warning" title="注意" style="margin-bottom: 12px">
        从币安<strong>主网</strong>拉取 K 线（与 K 线图一致），按时间锚点生成多周期摘要，并用规则合成 assistant JSON（弱监督，非实盘盈亏标签）。
        训练需本机已安装 <code>pip install 'mlx-lm[train]'</code>，且耗时与机器性能相关。详见项目 <code>docs/LLM_LOCAL.md</code>。
      </n-alert>
      <n-alert
        v-if="loraPreflight"
        :type="loraPreflight.mlx_python_configured ? 'success' : 'error'"
        title="MLX 训练环境"
        style="margin-bottom: 12px"
      >
        {{ loraPreflight.hint }}
        <template v-if="loraPreflight.mlx_python">当前：<code>{{ loraPreflight.mlx_python }}</code></template>
        <template v-else> 请在 <code>web/.env</code> 中设置 <code>MLX_PYTHON</code> 为 3.12 venv 的 python 路径后重启 Web。</template>
      </n-alert>
      <n-space vertical size="medium">
        <div>
          回溯天数
          <n-input-number v-model:value="loraDays" :min="1" :max="90" style="width: 140px; margin-left: 8px" />
          采样步长（小时）
          <n-input-number
            v-model:value="loraStepHours"
            :min="1"
            :max="168"
            style="width: 120px; margin-left: 8px"
          />
        </div>
        <div>
          品种（逗号分隔）
          <n-input v-model:value="loraSymbols" placeholder="BTCUSDT,ETHUSDT,SOLUSDT" style="max-width: 420px; margin-left: 8px" />
        </div>
        <n-checkbox v-model:checked="loraAppendAuto">同时写入 train_auto_append.jsonl（便于与机器人自动样本合并）</n-checkbox>
        <n-space align="center" style="flex-wrap: wrap">
          <n-button
            type="success"
            size="large"
            :loading="loraOneClick"
            :disabled="loraBuilding || loraTraining"
            @click="runLoraOneClick"
          >
            一键：生成样本并训练（merge + fuse）
          </n-button>
        </n-space>
        <div style="font-size: 12px; color: #888; margin: -4px 0 8px 0">
          推荐日常使用上面一键；以下为分步操作（调试或只补样本时用）。
        </div>
        <n-space>
          <n-button type="primary" :loading="loraBuilding" :disabled="loraOneClick" @click="buildLoraDataset">仅生成样本</n-button>
          <n-button type="warning" :loading="loraTraining" :disabled="loraOneClick" @click="runLoraTrain">仅训练 + fuse</n-button>
          <n-button @click="refreshLoraJob(); loadPreflight()">刷新状态 / 日志</n-button>
        </n-space>
        <div style="font-size: 12px; color: #aaa">
          输出：<code>data/lora/train_web_generated.jsonl</code>；训练日志：<code>data/lora/web_training.log</code>
        </div>
        <pre style="max-height: 160px; overflow: auto; font-size: 12px; background: #111; padding: 8px; border-radius: 6px">{{
          JSON.stringify(loraJob, null, 2)
        }}</pre>
        <pre style="max-height: 200px; overflow: auto; font-size: 11px; background: #0a0a0a; padding: 8px; border-radius: 6px">{{
          loraLog || "（无 web_training.log 或尚未训练）"
        }}</pre>
      </n-space>
    </n-card>

    <n-card :title="'大模型 / LoRA / 学习 — ' + llmPath">
      <LlmConfigCard v-model="llm" />
      <n-space style="margin-top: 16px">
        <n-button :loading="llmLoading" @click="loadLlm">重新加载</n-button>
        <n-button type="primary" :loading="llmSaving" @click="saveLlm">保存</n-button>
      </n-space>
    </n-card>
  </n-space>
</template>
