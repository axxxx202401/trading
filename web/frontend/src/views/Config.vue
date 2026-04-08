<script setup lang="ts">
import { onMounted, ref } from "vue";
import { NCard, NInput, NButton, NSpace, NAlert, useMessage } from "naive-ui";
import { getConfig, putConfig } from "../api/client";

const message = useMessage();
const text = ref("");
const path = ref("");
const loading = ref(false);

async function load() {
  loading.value = true;
  try {
    const r = await getConfig();
    path.value = r.path;
    text.value = JSON.stringify(r.data, null, 2);
  } catch (e) {
    message.error(String(e));
  } finally {
    loading.value = false;
  }
}

async function save() {
  try {
    const data = JSON.parse(text.value) as Record<string, unknown>;
    const r = await putConfig(data);
    message.success(`已保存${r.backup ? "，备份: " + r.backup : ""}；请重启 main.py 使交易进程生效`);
    await load();
  } catch (e) {
    message.error("JSON 无效或保存失败: " + String(e));
  }
}

onMounted(load);
</script>

<template>
  <n-space vertical>
    <n-alert type="warning" title="注意">保存使用 ruamel 尽量保留 YAML 结构；敏感字段留空表示不覆盖。修改后请重启交易进程。</n-alert>
    <n-card :title="'配置: ' + path">
      <n-space vertical style="width: 100%">
        <n-input v-model:value="text" type="textarea" :rows="28" placeholder="加载中..." style="font-family: monospace" />
        <n-space>
          <n-button :loading="loading" @click="load">重新加载</n-button>
          <n-button type="primary" @click="save">保存</n-button>
        </n-space>
      </n-space>
    </n-card>
  </n-space>
</template>
