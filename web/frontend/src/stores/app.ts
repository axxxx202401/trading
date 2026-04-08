import { defineStore } from "pinia";
import { ref, computed } from "vue";

export interface BotStatus {
  running: boolean;
  uptime_seconds: number;
  active_positions: number;
}

export const useAppStore = defineStore("app", () => {
  const token = ref<string | null>(localStorage.getItem("token"));
  const botStatus = ref<BotStatus | null>(null);

  const isAuthenticated = computed(() => !!token.value);

  function setToken(t: string | null) {
    token.value = t;
    if (t) {
      localStorage.setItem("token", t);
    } else {
      localStorage.removeItem("token");
    }
  }

  function setBotStatus(status: BotStatus | null) {
    botStatus.value = status;
  }

  return { token, botStatus, isAuthenticated, setToken, setBotStatus };
});
