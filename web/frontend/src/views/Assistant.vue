<script setup lang="ts">
import { nextTick, onMounted, ref } from "vue";
import {
  NAlert,
  NButton,
  NCard,
  NInput,
  NPopconfirm,
  NScrollbar,
  NSpace,
  NSpin,
  NText,
  useMessage,
} from "naive-ui";
import {
  chatLlmStream,
  deleteLlmConversation,
  fetchLlmConversationMessages,
  fetchLlmConversations,
} from "../api/client";

const message = useMessage();
const input = ref("");
const messages = ref<{ role: string; content: string }[]>([]);
const loading = ref(false);
const loadingHistory = ref(false);
const loadingList = ref(false);
const convId = ref<number | undefined>(undefined);
/** 侧栏选中：新会话尚无 id 时用 'new' */
const selectedKey = ref<number | "new">("new");
const conversations = ref<Array<{ id: number; title: string; created_at: string }>>([]);
const scrollRef = ref<HTMLElement | null>(null);
/** 放在消息列表末尾，用 scrollIntoView 确保滚动容器跟到底部（比只设 scrollTop 更稳） */
const bottomAnchor = ref<HTMLElement | null>(null);
let abortCtl: AbortController | null = null;

function scrollToBottom() {
  nextTick(() => {
    requestAnimationFrame(() => {
      const anchor = bottomAnchor.value;
      if (anchor) {
        anchor.scrollIntoView({ block: "end", behavior: "auto" });
        return;
      }
      const el = scrollRef.value;
      if (el) el.scrollTop = el.scrollHeight;
    });
  });
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    send();
  }
}

function stopStream() {
  abortCtl?.abort();
}

async function loadConversationList() {
  loadingList.value = true;
  try {
    const { items } = await fetchLlmConversations(50);
    conversations.value = items;
  } catch (e) {
    message.error(String(e));
  } finally {
    loadingList.value = false;
  }
}

function newSession() {
  if (loading.value) stopStream();
  selectedKey.value = "new";
  convId.value = undefined;
  messages.value = [];
  input.value = "";
}

async function openConversation(id: number) {
  if (loading.value) stopStream();
  if (selectedKey.value === id && convId.value === id) return;
  loadingHistory.value = true;
  selectedKey.value = id;
  try {
    const data = await fetchLlmConversationMessages(id);
    convId.value = data.conversation_id;
    messages.value = data.items.map((m) => ({ role: m.role, content: m.content }));
  } catch (e) {
    message.error(String(e));
  } finally {
    loadingHistory.value = false;
    scrollToBottom();
  }
}

async function removeConversation(id: number) {
  try {
    await deleteLlmConversation(id);
    message.success("已删除会话");
    if (convId.value === id) {
      newSession();
    }
    await loadConversationList();
  } catch (e) {
    message.error(String(e));
  }
}

onMounted(() => {
  loadConversationList();
});

function formatTime(iso: string) {
  try {
    const d = new Date(iso);
    const now = new Date();
    const sameDay =
      d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
    if (sameDay) {
      return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    }
    return d.toLocaleString(undefined, { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
  } catch {
    return iso;
  }
}

async function send() {
  const t = input.value.trim();
  if (!t || loading.value) return;
  loading.value = true;
  abortCtl = new AbortController();
  messages.value.push({ role: "user", content: t });
  input.value = "";
  messages.value.push({ role: "assistant", content: "" });
  const assistantIdx = messages.value.length - 1;
  const payload = messages.value.slice(0, -1);
  scrollToBottom();

  try {
    const { conversation_id } = await chatLlmStream(
      payload,
      convId.value,
      (text) => {
        messages.value[assistantIdx]!.content += text;
        scrollToBottom();
      },
      abortCtl.signal
    );
    convId.value = conversation_id;
    selectedKey.value = conversation_id;
    await loadConversationList();
  } catch (e) {
    const aborted =
      (typeof e === "object" &&
        e !== null &&
        (e as { name?: string }).name === "AbortError") ||
      (e instanceof Error && e.name === "AbortError");
    if (aborted) {
      if (messages.value[assistantIdx]!.content.trim()) {
        messages.value[assistantIdx]!.content += "\n\n（已停止）";
      } else {
        messages.value[assistantIdx]!.content = "（已停止）";
      }
    } else {
      const err = e instanceof Error ? e.message : String(e);
      message.error(err);
      if (!messages.value[assistantIdx]!.content) {
        messages.value[assistantIdx]!.content = `请求失败：${err}`;
      }
    }
  } finally {
    loading.value = false;
    abortCtl = null;
    scrollToBottom();
  }
}
</script>

<template>
  <div class="assistant-page">
    <n-alert type="info" show-icon class="assistant-disclaimer" title="免责声明">
      以下为模型辅助分析，不构成投资建议；实盘以程序规则为准。请确保 oMLX 已启动且
      <code>binance/config.yaml</code> 中 llm 配置正确。
    </n-alert>

    <div class="assistant-workspace">
      <aside class="session-panel">
        <n-button
          block
          type="primary"
          secondary
          class="session-new-btn"
          :class="{ 'session-new-btn--active': selectedKey === 'new' }"
          @click="newSession"
        >
          新会话
        </n-button>
        <div class="session-list-label">历史会话</div>
        <n-scrollbar class="session-scroll" trigger="hover">
          <n-spin v-if="loadingList" size="small" class="session-loading" />
          <div
            v-for="c in conversations"
            :key="c.id"
            class="session-item"
            :class="{ 'session-item--active': selectedKey === c.id }"
            @click="openConversation(c.id)"
          >
            <div class="session-item-main">
              <div class="session-item-title">{{ c.title || `会话 #${c.id}` }}</div>
              <div class="session-item-time">{{ formatTime(c.created_at) }}</div>
            </div>
            <n-popconfirm
              positive-text="删除"
              negative-text="取消"
              @positive-click="removeConversation(c.id)"
            >
              <template #trigger>
                <n-button
                  class="session-item-del"
                  size="tiny"
                  quaternary
                  circle
                  title="删除会话"
                  @click.stop
                >
                  ×
                </n-button>
              </template>
              确定删除此会话？记录将不可恢复。
            </n-popconfirm>
          </div>
          <div v-if="!loadingList && conversations.length === 0" class="session-empty">暂无记录，发送消息后自动保存</div>
        </n-scrollbar>
      </aside>

      <div class="assistant-main">
        <n-card
          class="assistant-card"
          :bordered="false"
          size="large"
          :content-style="{
            flex: '1 1 0',
            display: 'flex',
            flexDirection: 'column',
            minHeight: 0,
            overflow: 'hidden',
          }"
        >
          <template #header>
            <div class="card-header">
              <span class="card-title">交易助手</span>
              <span class="card-sub">流式输出 · 账户/流水由模型按需调用工具 API · 不预附带全文</span>
            </div>
          </template>

          <div class="assistant-body">
            <div ref="scrollRef" class="chat-scroll">
              <n-spin v-if="loadingHistory" class="chat-loading" description="加载会话…" />
              <div v-else class="chat-inner">
                <div v-if="messages.length === 0" class="chat-empty">
                  <p>输入问题开始对话，回复将逐字流式显示。</p>
                  <p class="chat-empty-hint">左侧可新建会话或打开历史记录。</p>
                </div>
                <div
                  v-for="(m, i) in messages"
                  :key="i"
                  class="msg-row"
                  :class="m.role === 'user' ? 'msg-row--user' : 'msg-row--assistant'"
                >
                  <div class="msg-meta">
                    <span class="msg-avatar" :class="m.role === 'user' ? 'msg-avatar--user' : 'msg-avatar--bot'">{{
                      m.role === "user" ? "我" : "AI"
                    }}</span>
                  </div>
                  <div class="msg-bubble">
                    <div class="msg-text">{{ m.content }}</div>
                    <n-spin
                      v-if="loading && i === messages.length - 1 && m.role === 'assistant' && !m.content"
                      size="small"
                      class="msg-typing"
                    />
                  </div>
                </div>
                <div ref="bottomAnchor" class="chat-scroll-anchor" aria-hidden="true" />
              </div>
            </div>

            <div class="composer">
              <n-text depth="3" class="ctx-hint">
                数据通过 tools 拉取：<code>get_trading_strategy_config</code> / <code>update_trading_strategy_config</code>（读/写策略 YAML，改后须重启主程序）、<code>get_account_snapshot</code>（余额/持仓）、<code>get_binance_futures_transaction_flow</code>（币安资金流水）、<code>get_journal_recent</code>（本机日志）、<code>get_futures_market_snapshot</code>（行情/K 线）、<code>web_search</code>（互联网摘要）。
              </n-text>
              <div class="composer-row">
                <n-input
                  v-model:value="input"
                  type="textarea"
                  placeholder="输入问题…（Enter 发送，Shift+Enter 换行）"
                  :autosize="{ minRows: 3, maxRows: 8 }"
                  class="composer-input"
                  :disabled="loading || loadingHistory"
                  @keydown="onKeydown"
                />
                <n-space vertical class="composer-actions">
                  <n-button type="primary" :loading="loading" :disabled="loading || loadingHistory" @click="send"
                    >发送</n-button
                  >
                  <n-button v-if="loading" secondary @click="stopStream">停止</n-button>
                </n-space>
              </div>
            </div>
          </div>
        </n-card>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 侧栏 + 主区占满可视高度，主区内仅消息区滚动，输入栏贴底 */
.assistant-page {
  display: flex;
  flex-direction: column;
  height: calc(100dvh - 96px);
  min-height: 420px;
  max-width: 1200px;
  margin: 0 auto;
  box-sizing: border-box;
}

.assistant-disclaimer {
  border-radius: 12px;
  margin-bottom: 16px;
  flex-shrink: 0;
}

.assistant-disclaimer :deep(.n-alert-body__content) {
  line-height: 1.65;
  font-size: 13px;
}

.assistant-workspace {
  flex: 1 1 0;
  min-height: 0;
  display: flex;
  flex-direction: row;
  gap: 16px;
  align-items: stretch;
}

.session-panel {
  width: 240px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
  padding: 12px;
  border-radius: 14px;
  background: linear-gradient(165deg, rgba(38, 42, 48, 0.92) 0%, rgba(24, 26, 30, 0.96) 100%);
  border: 1px solid rgba(255, 255, 255, 0.06);
}

.session-new-btn {
  margin-bottom: 12px;
}

.session-new-btn--active {
  box-shadow: 0 0 0 1px rgba(99, 226, 183, 0.45);
}

.session-list-label {
  font-size: 12px;
  color: rgba(255, 255, 255, 0.45);
  margin-bottom: 8px;
}

.session-scroll {
  flex: 1;
  min-height: 120px;
  height: 0;
}

.session-scroll :deep(.n-scrollbar) {
  max-height: 100%;
}

.session-loading {
  padding: 16px;
  display: flex;
  justify-content: center;
}

.session-item {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  padding: 8px 6px 8px 10px;
  margin-bottom: 6px;
  border-radius: 10px;
  cursor: pointer;
  border: 1px solid transparent;
  transition: background 0.15s, border-color 0.15s;
}

.session-item-main {
  flex: 1 1 0;
  min-width: 0;
}

.session-item-del {
  flex-shrink: 0;
  margin-top: -2px;
  color: rgba(255, 255, 255, 0.35) !important;
  font-size: 18px;
  line-height: 1;
}

.session-item-del:hover {
  color: rgba(255, 200, 120, 0.95) !important;
}

.session-item:hover {
  background: rgba(255, 255, 255, 0.06);
}

.session-item--active {
  background: rgba(99, 226, 183, 0.1);
  border-color: rgba(99, 226, 183, 0.28);
}

.session-item-title {
  font-size: 13px;
  font-weight: 500;
  color: rgba(255, 255, 255, 0.9);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-item-time {
  font-size: 11px;
  color: rgba(255, 255, 255, 0.38);
  margin-top: 4px;
}

.session-empty {
  font-size: 12px;
  color: rgba(255, 255, 255, 0.35);
  padding: 8px 4px;
  line-height: 1.5;
}

.assistant-main {
  flex: 1 1 0;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-self: stretch;
}

.assistant-card {
  border-radius: 16px;
  background: linear-gradient(165deg, rgba(38, 42, 48, 0.95) 0%, rgba(24, 26, 30, 0.98) 100%);
  border: 1px solid rgba(255, 255, 255, 0.06);
  box-shadow: 0 12px 40px rgba(0, 0, 0, 0.35);
  flex: 1 1 0;
  min-height: 0;
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.assistant-card :deep(.n-card-header) {
  flex-shrink: 0;
}

.assistant-card :deep(.n-card__content) {
  flex: 1 1 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  box-sizing: border-box;
}

/* 网格：首行占满剩余高度并单独滚动，末行输入区始终贴在卡片底部 */
.assistant-body {
  flex: 1 1 0;
  min-height: 0;
  display: grid;
  grid-template-rows: minmax(0, 1fr) auto;
  grid-template-columns: 100%;
  overflow: hidden;
}

.card-header {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.card-title {
  font-size: 17px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.card-sub {
  font-size: 12px;
  color: rgba(255, 255, 255, 0.45);
  font-weight: 400;
}

.chat-scroll {
  grid-row: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding-right: 8px;
  position: relative;
  -webkit-overflow-scrolling: touch;
}

.chat-loading {
  padding: 48px;
  display: flex;
  justify-content: center;
  align-items: center;
}

.chat-inner {
  padding: 8px 4px 16px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.chat-scroll-anchor {
  flex-shrink: 0;
  height: 1px;
  width: 100%;
  pointer-events: none;
}

.chat-empty {
  text-align: center;
  color: rgba(255, 255, 255, 0.4);
  font-size: 14px;
  padding: 32px 16px 48px;
}

.chat-empty-hint {
  margin-top: 12px;
  font-size: 13px;
  color: rgba(255, 255, 255, 0.28);
}

.msg-row {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}

.msg-row--user {
  flex-direction: row-reverse;
}

.msg-row--assistant {
  flex-direction: row;
}

.msg-meta {
  flex-shrink: 0;
  padding-top: 2px;
}

.msg-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 10px;
  font-size: 12px;
  font-weight: 700;
}

.msg-avatar--user {
  background: rgba(99, 226, 183, 0.2);
  color: #7fe7c4;
  border: 1px solid rgba(99, 226, 183, 0.35);
}

.msg-avatar--bot {
  background: rgba(100, 108, 255, 0.15);
  color: #a8b4ff;
  border: 1px solid rgba(140, 150, 255, 0.25);
}

.msg-bubble {
  max-width: min(88%, 720px);
  padding: 12px 16px;
  border-radius: 14px;
  position: relative;
}

.msg-row--user .msg-bubble {
  background: linear-gradient(135deg, rgba(99, 226, 183, 0.14) 0%, rgba(45, 90, 75, 0.25) 100%);
  border: 1px solid rgba(99, 226, 183, 0.22);
  border-bottom-right-radius: 4px;
}

.msg-row--assistant .msg-bubble {
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-bottom-left-radius: 4px;
}

.msg-text {
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 14px;
  line-height: 1.7;
  color: rgba(255, 255, 255, 0.92);
}

.msg-typing {
  margin-top: 8px;
}

.composer {
  grid-row: 2;
  flex-shrink: 0;
  border-top: 1px solid rgba(255, 255, 255, 0.06);
  padding-top: 16px;
  padding-bottom: 2px;
  background: rgba(24, 26, 30, 0.98);
  box-shadow: 0 -8px 24px rgba(0, 0, 0, 0.35);
}

.ctx-hint {
  display: block;
  margin-bottom: 10px;
  font-size: 12px;
  line-height: 1.5;
}

.ctx-hint code {
  font-size: 11px;
}

.composer-row {
  display: flex;
  gap: 12px;
  align-items: flex-end;
}

.composer-input {
  flex: 1;
}

.composer-input :deep(.n-input__textarea-el) {
  font-size: 14px;
  line-height: 1.55;
}

.composer-actions {
  flex-shrink: 0;
}

@media (max-width: 768px) {
  .assistant-workspace {
    flex-direction: column;
  }

  .session-panel {
    width: 100%;
    max-height: 200px;
  }
}
</style>
