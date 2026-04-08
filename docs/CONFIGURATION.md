# 配置分层说明（`.env` 与 `config.yaml`）

**路径**：`/Volumes/TRANSCEND/works/objects/py/trading/docs/CONFIGURATION.md`

本项目同时存在两类配置，职责如下，避免重复心智负担：

| 层级 | 载体 | 放什么 |
|------|------|--------|
| **进程与环境** | `web/.env`、项目根 `.env` | 数据库/Redis、Web 监听、面板密钥、**可选**覆盖币安与 oMLX 密钥（环境变量名见下） |
| **交易与业务结构** | `binance/config.yaml` | 策略来源、Telegram 段落（可被 `.env` 覆盖）、`llm:` 段、风控与成长；**可与 PostgreSQL 运行时配置合并** |

加载顺序（代码见 `config/env_bootstrap.py`）：

1. 写入 `web/.env`
2. 再写入项目根 `.env`，**同名键以根目录为准**（部署时常只在服务器上放根 `.env`）

`python main.py` 与 `web.cli.run_web` 均会先调用 `load_project_dotenv()`，再读取 `WebSettings` 与 `BinanceConfig`。

---

## 1. `web/.env` / 根 `.env`（环境变量）

与 `web/settings.py` 及 `web/.env.example` 对齐的核心变量：

| 变量 | 说明 |
|------|------|
| `DATABASE_URL` | PostgreSQL（`postgresql+psycopg2://...`），机器人流水与 Web 共用 |
| `REDIS_URL` | 可选 |
| `WEB_PANEL_SECRET` | 控制台登录密钥 |
| `HOST` / `PORT` | Web 监听 |
| `CORS_ORIGINS` | 前端源，逗号分隔 |
| `TRADING_BOT_AUTOSTART` | 是否在启动 Web 时拉起内嵌机器人 |
| `MLX_PYTHON` | 可选；LoRA 训练用 Python 绝对路径 |
| `TAVILY_API_KEY` | 可选；联网搜索 |

**可选：币安密钥（覆盖 YAML 中同名字段）** — 非空则优先生效：

| 变量 | 说明 |
|------|------|
| `BINANCE_API_KEY` / `BINANCE_SECRET_KEY` | 交易用 API |
| `BINANCE_TESTNET` | `true`/`false` |
| `BINANCE_EXTRA_DATA_MAINNET` | testnet 模式下是否从主网拉行情等 |
| `BINANCE_MAINNET_API_KEY` / `BINANCE_MAINNET_SECRET_KEY` | 主网只读密钥（与测试网交易密钥并存时使用） |
| `BINANCE_DUAL_POSITION` | 是否双向持仓模式 |

**可选：oMLX（若不在 `config.yaml` 的 `llm.omlx_api_key` 中写密钥）**

| 变量 | 说明 |
|------|------|
| `OMLX_BASE_URL` / `OMLX_ORIGIN` / `OMLX_MODEL` / `OMLX_API_KEY` / `OMLX_TIMEOUT_SEC` | 与 `llm/settings.py` 从 YAML 同步到环境的名称一致 |

### Telegram（推荐密钥与开关放在 `.env`）

`load_telegram_notifier` 启动时 **环境变量优先**；`get_merged_config` 中 Telegram 段为 **YAML → DB → 环境变量** 深度合并，**环境变量最后生效**（见 `config/telegram_env.py`）。

| 变量 | 说明 |
|------|------|
| `TELEGRAM_BOT_TOKEN` | Bot token |
| `TELEGRAM_CHAT_ID` | 用户或群组 ID |
| `TELEGRAM_ENABLED` | `true`/`1` 启用成交通知 |
| `TELEGRAM_COMMANDS_ENABLED` | 是否启用 getUpdates 指令线程 |
| `TELEGRAM_LLM_CHAT_ENABLED` | 非指令文字是否走大模型对话 |
| `TELEGRAM_NOTIFY_JSON` | JSON 对象，等价 YAML 的 `telegram.notify` 事件开关 |

**运维告警子块 `telegram.alerts`**（与 `engine/telegram_alerts.py` 一致）：

| 变量 | 说明 |
|------|------|
| `TELEGRAM_ALERTS_ENABLED` | 是否启用 WS/日亏/主循环类告警 |
| `TELEGRAM_ALERTS_WS_DISCONNECT` | WS 断线告警 |
| `TELEGRAM_ALERTS_WS_COOLDOWN_SEC` | 冷却秒数 |
| `TELEGRAM_ALERTS_DAILY_LOSS_THRESHOLD_USDT` | 日亏损阈值（USDT） |
| `TELEGRAM_ALERTS_MAIN_LOOP_ERRORS_BEFORE_NOTIFY` | 主循环异常次数阈值 |
| `TELEGRAM_ALERTS_MAIN_LOOP_ERROR_WINDOW_SEC` | 主循环异常统计窗口（秒） |

---

## 2. `binance/config.yaml`

- **币安**：`binance.api_key` 等与上述 `BINANCE_*` 二选一或混用（**环境变量非空时覆盖文件**）。
- **策略**：`strategy_source`、模板参数、合约绑定等（数据库模式下以库为准，见 `docs/USER_GUIDE.md`）。
- **Telegram / LLM 结构**：`telegram:`、`llm:` 段；**Telegram 与 `telegram.alerts` 可被上表环境变量覆盖**；`llm` 中非空字段会同步到 `OMLX_*` / `LLM_COMMENTARY` 等；**若某 oMLX 密钥仅写在 `.env` 且 YAML 为空，不会清空 `.env`**（见 `llm/settings.py`）。

复制模板：`binance/config.yaml.example` → `binance/config.yaml`。

---

## 3. 推荐实践

- **开发机**：`cp web/.env.example web/.env`，只改 `DATABASE_URL` / `WEB_PANEL_SECRET`；币安密钥可放在 `.env` 或 `config.yaml` 之一，勿两处重复维护真值。
- **服务器**：常用「根目录 `.env` 管密钥 + 仓库内 `config.yaml` 管结构」，避免把 `config.yaml` 拷到多台机器时泄露。

更细安全说明见 [SECURITY.md](SECURITY.md)。
