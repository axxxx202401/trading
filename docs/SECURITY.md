# 安全与密钥

面向自建部署：降低密钥泄露与误操作风险。

## 1. 密钥与配置

完整分层（`.env` 放什么、`config.yaml` 放什么、谁覆盖谁）见 [CONFIGURATION.md](CONFIGURATION.md)。

| 项 | 位置 | 要求 |
|----|------|------|
| 币安 API | `binance/config.yaml` 与/或 `BINANCE_*` 环境变量（`.env`） | **勿**提交仓库；**勿**开启提现权限；测试网与主网密钥分开 |
| Web / 数据库 | `web/.env`、项目根 `.env` | `WEB_PANEL_SECRET`、`DATABASE_URL` 等仅本机或受控环境（**变量清单见下文 §1.1**） |
| Telegram | `binance/config.yaml` 的 `telegram` 段；**或**仅用 `web/.env` / 根 `.env` 中 `TELEGRAM_*`、`TELEGRAM_ALERTS_*`（见 [CONFIGURATION.md](CONFIGURATION.md)） | Bot token 等同密码，勿截图进公开渠道 |

将 `config.yaml`、`web/.env`、`*.pem` 等列入 `.gitignore`（若尚未忽略，请本地补充）。

### 1.1 `web/.env` 变量（与 `web/.env.example` 对齐）

| 变量 | 说明 |
|------|------|
| `DATABASE_URL` | PostgreSQL 连接串（`postgresql+psycopg2://...`），机器人与 Web 共用流水 |
| `REDIS_URL` | 可选；缓存等 |
| `WEB_PANEL_SECRET` | 登录 Web 控制台用密钥，须改为强随机 |
| `MLX_PYTHON` | 可选；LoRA 训练用 Python 绝对路径（Apple Silicon / 多版本时） |
| `LORA_TRAINING_WRITE_JSONL` / `LORA_TRAINING_WRITE_DB` | 可选；学习样本写入开关 |
| `TRADING_ROOT` | 可选；显式指定项目根 |
| `TRADING_BOT_AUTOSTART` | 可选；是否在启动 Web 时内嵌拉起交易机器人 |
| `HOST` / `PORT` | 可选；覆盖默认 `127.0.0.1:8765`（对应 `web/settings.py`） |
| `CORS_ORIGINS` | 可选；逗号分隔前端源 |
| `TAVILY_API_KEY` | 可选；助手联网搜索（未设则用 DuckDuckGo） |

复制示例：`cp web/.env.example web/.env` 后编辑；**勿**将含真实口令的 `.env` 提交仓库。

## 2. 运行环境

- **正式网**：先小资金、短周期验证；核对持仓与交易所条件单是否一致（见 [USER_GUIDE.md](USER_GUIDE.md) / [PLAN.md](PLAN.md) 风控说明）。
- **测试网**：行为与深度、费率与主网不同，回测与实盘结论不可直接外推。
- **自动化**：定时任务、脚本中的路径与 conda/venv 与线上一致，避免「终端能跑、launchd 不能跑」。

## 3. 报告问题

若发现依赖漏洞或密钥误提交历史，应轮换密钥并从不安全历史中移除敏感提交（必要时使用 `git filter-repo` 等专业工具，并通知所有协作者）。
