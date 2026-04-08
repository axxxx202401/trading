# 使用说明（币安 U 本位自动交易）

## 1. 环境要求

- Python 3.10+（推荐 3.11）
- 网络可访问币安 REST / WebSocket（正式网或测试网）

```bash
pip install -r /Volumes/TRANSCEND/works/objects/py/trading/requirements-dev.txt
```

（与 CI 一致；若仅运行不需 pytest/ruff，可改用 `requirements-web.txt`。配置分层见 [CONFIGURATION.md](CONFIGURATION.md)。）

可选 LLM 训练链：

```bash
pip install -r /Volumes/TRANSCEND/works/objects/py/trading/requirements-llm.txt
```

---

## 2. 配置文件

**`.env` 与 `config.yaml` 谁管什么**：见 [CONFIGURATION.md](CONFIGURATION.md)。

主配置路径（程序默认查找）：

`/Volumes/TRANSCEND/works/objects/py/trading/binance/config.yaml`

关键段落：

| 段落 | 作用 |
|------|------|
| `binance` | API、测试网开关、`extra_data_from_mainnet`、双向持仓 |
| **`strategy_source`** | **`yaml`**：读本文件内策略；**`database`**：仅从 PostgreSQL 策略库加载（无启用绑定时**不会**跑任何策略）；**`auto`**：优先 DB，失败回退 yaml。可用环境变量 `TRADING_STRATEGY_SOURCE` 覆盖 |
| `strategies.swing` / `strategies.scalp` | 仅 `yaml`/`auto` 且 DB 不可用时生效；模板级默认参数（`database` 模式下在 Web 里维护模板，资金等在「合约绑定」上覆盖） |
| `strategy_growth` | 是否根据本地流水自动微调打分门槛（默认关） |
| `telegram` | 成交通知、指令轮询、与成长调整通知 |
| `llm` | 信号解说、学习样本路径、每日 LoRA 定时任务 |

**切勿**将含真实密钥的 `config.yaml` 提交到公开仓库。

参考模板：`/Volumes/TRANSCEND/works/objects/py/trading/binance/config.yaml.example`

---

## 3. 启动与停止

推荐在项目根执行：

```bash
cd /Volumes/TRANSCEND/works/objects/py/trading
pip install -r requirements-web.txt
# 配置 web/.env（DATABASE_URL、WEB_PANEL_SECRET 等）后：
bash scripts/start_web.sh
```

若需**无 Web、仅命令行跑机器人**（调试），可设 `TRADING_STANDALONE_BOT=1` 再执行 `python3 main.py`（勿与上面进程同时跑两套机器人）。

- 标准日志：`/Volumes/TRANSCEND/works/objects/py/trading/trading.log`
- FAPI 请求日志：`/Volumes/TRANSCEND/works/objects/py/trading/data/fapi_trace.log`

`Ctrl+C` 优雅退出；退出前会打快照日志（内嵌机器人会随 Web 进程一并停止）。

---

## 4. 复盘与统计

交易流水**主存储**为 PostgreSQL 表 `trading_web.trade_journal_events`（需 `web/.env` 中 `DATABASE_URL`）。可选环境变量：`TRADE_JOURNAL_WRITE_CSV=true` 时额外备份到 `data/trades_journal.csv`。

详见 `/Volumes/TRANSCEND/works/objects/py/trading/docs/TRADE_JOURNAL_DB.md`。

```bash
python3 /Volumes/TRANSCEND/works/objects/py/trading/examples/analyze_journal.py --by-symbol --by-reason
```

（默认从数据库读；`--csv /path/to/file.csv` 可仅分析离线 CSV。）

建议定期与交易所 **已实现盈亏 / 资金流水** 对账；脚本内 PnL 为估算快照，非精确结算。

---

## 5. 策略成长（可选）

在 `config.yaml` 顶层设置 `strategy_growth.enabled: true` 后：

- 按间隔从 **PostgreSQL** 平仓记录统计（不再依赖 CSV）；
- 在配置的安全边界内微调 **运行时** 打分门槛（不改 yaml 原文）；
- 状态文件：`/Volumes/TRANSCEND/works/objects/py/trading/data/strategy_growth_state.json`；
- 若开启 `telegram_on_adjust` 且 Telegram 已配置，在**实际发生调整**时推送。

样本过少时不会乱调；详见 `strategy/strategy_growth.py`。

---

## 6. 本地 LLM（可选）

见 `/Volumes/TRANSCEND/works/objects/py/trading/docs/LLM_LOCAL.md`（oMLX、LoRA 合并、admin 热重载、`daily_lora_update`）。

---

## 7. 风险与故障排查

| 现象 | 建议 |
|------|------|
| 无增强数据 | `testnet=true` 时确认 `extra_data_from_mainnet: true` 且已填主网只读密钥 |
| 挂单失败 | 查看日志；程序侧仍有止损/超时等兜底，但以交易所实际挂单为准 |
| 亏损过大 | 降低杠杆、`max_risk_usdt_per_trade`、缩小 `strategies.scalp.symbols`、先停实盘 |
| **`Telegram getUpdates HTTP 409`** | 同一 `bot_token` 只能有一个长轮询客户端；请避免重复启动控制台或多套机器人进程抢更新。只保留一个实例 |
| **重复回复 / 重启后狂刷旧命令** | 程序会将 `getUpdates` 的 `offset` 持久化到 `data/telegram_getupdates_offset_<chat_id>.txt`；若仍有异常，先确认没有第二个进程在轮询同一 Bot |
| **`strategy_source: database` 但关了绑定还在跑** | 升级后：数据库**无启用绑定**时不会回退到 yaml 默认策略；请拉最新代码并确认 `config.yaml` 中已为 `database` |

---

## 8. Web 控制台（Vue + FastAPI + PostgreSQL + Redis）

设计与表结构见：`/Volumes/TRANSCEND/works/objects/py/trading/docs/WEB_PANEL_DEV.md`。

### 8.1 准备数据库

1. 在 PostgreSQL 中创建数据库（示例名 `trading`）。
2. 复制环境变量：`cp /Volumes/TRANSCEND/works/objects/py/trading/web/.env.example /Volumes/TRANSCEND/works/objects/py/trading/web/.env`  
   填写 `DATABASE_URL`、`WEB_PANEL_SECRET`；`REDIS_URL` 可选。
3. 安装依赖：`pip install -r /Volumes/TRANSCEND/works/objects/py/trading/requirements-web.txt`
4. 构建前端：`cd /Volumes/TRANSCEND/works/objects/py/trading/web/frontend && npm install && npm run build`

### 8.2 启动

与 §3 相同：配置好环境变量后执行 `bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/start_web.sh`。端口以 `web/.env` 的 `HOST`/`PORT` 为准。

浏览器访问 `http://127.0.0.1:8765/` ，使用 `WEB_PANEL_SECRET` 作为登录密码。

- API 文档：`http://127.0.0.1:8765/docs`
- 开发模式：`frontend` 目录 `npm run dev`（Vite 代理 `/api` 到 8765）

### 8.3 功能摘要

| 页面 | 说明 |
|------|------|
| 概览 | 余额、持仓、同步 CSV→PostgreSQL |
| K 线 | 币安 U 本位 K 线（后端代理） |
| 统计 | 按策略/原因/品种的胜率与 PnL |
| 流水 | 数据库分页 |
| 配置 | 编辑 YAML（掩码密钥；`***` 不覆盖原值） |
| **交易（`/trading`）** | **策略库**：PostgreSQL 中的**策略模板**与**合约绑定**（启用、排序、资金等）。表格展示绑定 ID、模板 ID 及「模板参数 + 绑定覆盖」合并预览 |
| 大模型 | 调用 oMLX，可选附带流水上下文；见 `docs/LLM_LOCAL.md` 中「策略库工具」 |

**数据库策略模式（推荐）**：在 `binance/config.yaml` 顶层设置 `strategy_source: database`（并配置好 `web/.env` 的 `DATABASE_URL`）。此时：

- 机器人**只**根据库中**已启用**的合约绑定跑策略；**没有任何启用绑定时，不会加载任何策略**（不回退 yaml 里的 swing/scalp 列表）。
- 在 **Web「交易」页** 新增/编辑/删除合约绑定，或切换「启用」开关后，后端会**自动**尝试重启内嵌交易进程（有启用绑定时）或**停止**进程（无启用绑定时），**无需**再手动点「应用并重载」之类操作。
- 大模型侧应使用 **策略库专用工具**（见 `docs/LLM_LOCAL.md`），不要用「改整份 YAML 策略」的工具去改数据库模式下的配置。

控制台进程（`scripts/start_web.sh`）常驻且 Telegram 已配置时，可在 `binance/config.yaml` 中开启 `telegram.llm_chat_enabled: true`，**直接发文字**即可与模型对话（与 Web 助手同源）；`/help`、`/持仓`、`账户` 等仍走只读指令。需已配置 `web/.env` 中 `DATABASE_URL` 并安装 `requirements-web.txt` 依赖。

更细说明：`/Volumes/TRANSCEND/works/objects/py/trading/web/README.md`。

---

## 9. 相关脚本（绝对路径）

| 脚本 | 说明 |
|------|------|
| `/Volumes/TRANSCEND/works/objects/py/trading/scripts/daily_lora_update.sh` | 合并样本 / 训练 / 融合 / 热重载 |
| `/Volumes/TRANSCEND/works/objects/py/trading/scripts/restart_omlx.sh` | 重启本地 oMLX（可选） |
