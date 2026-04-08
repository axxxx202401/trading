<script setup lang="ts">
import {
  NConfigProvider,
  NLayout,
  NLayoutHeader,
  NLayoutSider,
  NLayoutContent,
  NMenu,
  NMessageProvider,
  darkTheme,
  type MenuOption,
} from "naive-ui";
import { h, computed } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";

const route = useRoute();
const router = useRouter();

const menuOptions: MenuOption[] = [
  { label: () => h(RouterLink, { to: "/" }, { default: () => "概览" }), key: "/" },
  { label: () => h(RouterLink, { to: "/chart" }, { default: () => "K 线" }), key: "/chart" },
  { label: () => h(RouterLink, { to: "/stats" }, { default: () => "统计" }), key: "/stats" },
  { label: () => h(RouterLink, { to: "/journal" }, { default: () => "交易流水" }), key: "/journal" },
  { label: () => h(RouterLink, { to: "/trading" }, { default: () => "机器人" }), key: "/trading" },
  { label: () => h(RouterLink, { to: "/bot-control" }, { default: () => "控制中心" }), key: "/bot-control" },
  { label: () => h(RouterLink, { to: "/runtime" }, { default: () => "运行时" }), key: "/runtime" },
  { label: () => h(RouterLink, { to: "/llm-learning" }, { default: () => "大模型学习" }), key: "/llm-learning" },
  { label: () => h(RouterLink, { to: "/config" }, { default: () => "配置" }), key: "/config" },
  { label: () => h(RouterLink, { to: "/assistant" }, { default: () => "大模型" }), key: "/assistant" },
];

const activeKey = computed(() => route.path);

function logout() {
  localStorage.removeItem("token");
  router.push("/login");
}
</script>

<template>
  <n-config-provider :theme="darkTheme">
    <n-message-provider>
    <n-layout has-sider style="min-height: 100vh">
      <n-layout-sider
        v-if="route.name !== 'login'"
        bordered
        show-trigger
        collapse-mode="width"
        :collapsed-width="64"
        :width="200"
        content-style="padding: 12px;"
      >
        <div style="padding: 12px; font-weight: 700; color: #63e2b7">Trading</div>
        <n-menu :value="activeKey" :options="menuOptions" />
        <div style="padding: 12px">
          <n-button size="small" tertiary @click="logout">退出</n-button>
        </div>
      </n-layout-sider>
      <n-layout>
        <n-layout-header v-if="route.name !== 'login'" bordered style="padding: 12px 20px; font-size: 16px">
          {{ route.meta.title || "控制台" }}
        </n-layout-header>
        <n-layout-content content-style="padding: 20px">
          <RouterView />
        </n-layout-content>
      </n-layout>
    </n-layout>
    </n-message-provider>
  </n-config-provider>
</template>
