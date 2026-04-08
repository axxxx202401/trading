<script setup lang="ts">
import { ref } from "vue";
import { useRouter, useRoute } from "vue-router";
import { NCard, NForm, NFormItem, NInput, NButton, NSpace, useMessage } from "naive-ui";
import { login } from "../api/client";

const router = useRouter();
const route = useRoute();
const message = useMessage();
const password = ref("");
const loading = ref(false);

async function submit() {
  loading.value = true;
  try {
    const { token } = await login(password.value);
    localStorage.setItem("token", token);
    message.success("登录成功");
    const raw = (route.query.redirect as string) || "/";
    const r = raw.startsWith("/") && !raw.startsWith("//") ? raw : "/";
    router.replace(r);
  } catch {
    message.error("登录失败");
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div style="max-width: 400px; margin: 80px auto">
    <n-card title="Trading 控制台登录">
      <n-form @submit.prevent="submit">
        <n-form-item label="密码">
          <n-input v-model:value="password" type="password" show-password-on="click" placeholder="与 WEB_PANEL_SECRET 一致" />
        </n-form-item>
        <n-space>
          <n-button type="primary" attr-type="submit" :loading="loading" @click="submit">进入</n-button>
        </n-space>
      </n-form>
    </n-card>
  </div>
</template>
