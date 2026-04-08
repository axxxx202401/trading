import { createRouter, createWebHistory } from "vue-router";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "home", component: () => import("../views/Dashboard.vue"), meta: { title: "概览" } },
    { path: "/chart", name: "chart", component: () => import("../views/Chart.vue"), meta: { title: "K 线" } },
    { path: "/stats", name: "stats", component: () => import("../views/Stats.vue"), meta: { title: "统计" } },
    { path: "/journal", name: "journal", component: () => import("../views/Journal.vue"), meta: { title: "交易流水" } },
    { path: "/trading", name: "trading", component: () => import("../views/Trading.vue"), meta: { title: "机器人" } },
    {
      path: "/bot-control",
      name: "bot-control",
      component: () => import("../views/BotControl.vue"),
      meta: { title: "控制中心" },
    },
    {
      path: "/runtime",
      name: "runtime",
      component: () => import("../views/RuntimeSettings.vue"),
      meta: { title: "运行时" },
    },
    {
      path: "/llm-learning",
      name: "llm-learning",
      component: () => import("../views/LlmLearning.vue"),
      meta: { title: "大模型学习" },
    },
    { path: "/config", name: "config", component: () => import("../views/Config.vue"), meta: { title: "配置" } },
    { path: "/assistant", name: "assistant", component: () => import("../views/Assistant.vue"), meta: { title: "大模型" } },
    { path: "/login", name: "login", component: () => import("../views/Login.vue"), meta: { title: "登录" } },
    { path: "/:pathMatch(.*)*", redirect: "/" },
  ],
});

router.beforeEach((to, _from, next) => {
  if (to.name === "login") {
    next();
    return;
  }
  if (!localStorage.getItem("token")) {
    next({ name: "login", query: { redirect: to.fullPath } });
    return;
  }
  next();
});

export default router;
