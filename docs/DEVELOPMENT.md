# 币安自动交易系统 — 开发追踪文档

> 创建时间: 2026-03-27  
> 最后更新: 2026-03-31（v1.6）

---

## 开发阶段总览

| 阶段 | 模块 | 状态 | 说明 |
|------|------|------|------|
| 1 | 币安 SDK | ✅ | `binance/` REST + WebSocket |
| 2 | 技术指标库 | ✅ | `indicators/` |
| 3 | 策略引擎 | ✅ | `strategy/` 多因子 + `profile.py` |
| 4 | 风控模块 | ✅ | `risk/` 仓位 / 止损止盈 / 守卫（含分批计次） |
| 5 | 执行引擎 | ✅ | `engine/` 数据采集、下单、监控、流水、对账、快照 |
| 6 | 主程序 | ✅ | `main.py` → `MultiStrategyBot` + 双策略实例 |
| 7 | 示例与配置 | ✅ | `examples/`、`binance/config.yaml` |
| 8 | 增强数据源 | ✅ | 市场结构、情绪、清算、恐惧贪婪 |
| 9 | 双策略与执行优化 | ✅ | swing/scalp、限价 GTX、最小名义与费后过滤 |
| 10 | 可观测性与对账 | ✅ | **PostgreSQL** 流水为主、可选 CSV；`income` 汇总、持仓/挂单快照 |
| 11 | Telegram 成交通知 | ✅ | `engine/telegram_notifier.py`，开仓/全平/部分平 `sendMessage` |
| 12 | 本地 LLM 辅助（oMLX + LoRA） | ✅ | `docs/LLM_LOCAL.md`、`llm/daily_lora_scheduler.py`、`data/lora/` |
| 13 | 策略成长（流水驱动门槛微调） | ✅ | `strategy/strategy_growth.py`、状态 JSON：`deltas` + 可选 `symbol_deltas`；可选止损占比收紧、按合约子增量；可选 Telegram |
| 14 | 方向过滤（辅周期/DI/趋势动量） | ✅ | `main.py` + `TradingProfile` |
| 15 | Web 控制台 | ✅ | `web/` FastAPI + `web/frontend` Vue3；PG 存流水/LLM 会话；见 `docs/WEB_PANEL_DEV.md` |

---

## 环境与依赖（新克隆 / 换 Python 版本时）

1. 建议使用 **Python 3.12** 虚拟环境（项目根 `python3.12 -m venv .venv`）。  
2. 安装 **`requirements-web.txt`** 即可运行 `scripts/start_web.sh`（含交易引擎 + Web）。  
3. 开发（pytest、ruff）：**`pip install -r requirements-dev.txt`**（已内含 `requirements-web.txt`）。  
4. 若启动报 `No module named 'requests'`，说明未装依赖或用了错误的解释器；`main.py` 会在导入链前给出提示。  
5. 本地 LoRA 训练另见 **`requirements-llm.txt`** 与 `docs/LLM_LOCAL.md`；**`MLX_PYTHON`** 建议指向 3.12 venv。  
6. 环境自检：**`python3 scripts/check_env.py`**（`--strict` 可试连 PostgreSQL，需 `web/.env` 中 `DATABASE_URL`）。  
7. 提交前本地 CI：**`bash scripts/ci_local.sh`**（check_env + pytest + 前端 build）。  
8. 走步实验报告（信号分布 JSON/Markdown，非撮合）：**`python3 scripts/backtest_walk_report.py --help`**，实现见 `backtest/walk_report.py`。  
9. PG 与交易所 income 粗对账：**`python3 scripts/reconcile_pnl_pg_vs_income.py`**；可选 **`--max-abs-diff USDT`** 超限退出码 2（见 `docs/TRADE_JOURNAL_DB.md`）。

---

## 阶段 1: 币安 SDK（`binance/`）

### 核心文件

| 文件 | 说明 |
|------|------|
| `config.py` | API、测试网、自动查找 `config.yaml` |
| `client.py` | REST：账户、订单、行情、K 线、资金费、持仓、**premiumIndex**、**userTrades**、**income**、市场结构类端点等 |
| `websocket_client.py` | K 线、组合流、**全市场清算** `!forceOrder@arr` |

### REST 增量（v1.2 及前后）

- [x] `GET /fapi/v1/premiumIndex` — 期现溢价（标记价 vs 指数价）
- [x] `GET /fapi/v1/userTrades` — 账户成交明细
- [x] `GET /fapi/v1/income` — 资金流水（已实现盈亏、手续费、资金费等）

---

## 阶段 3: 策略引擎（`strategy/`）

| 文件 | 说明 |
|------|------|
| `factors.py` | 五类因子；情绪含资金费、多空比、恐惧贪婪、大户/散户、**期现溢价**、**资金费率变化** |
| `scorer.py` | 加权打分；`sentiment` 归一化上限 **5.0**；阈值可配置（`TradingProfile`） |
| `profile.py` | `TradingProfile`：swing/scalp 默认、从 YAML 覆盖、`load_profiles` |
| `signal.py` | LONG / SHORT / WAIT / STRONG_* |

---

## 阶段 4: 风控（`risk/`）

| 文件 | 说明 |
|------|------|
| `position.py` | `PositionPlan`（含 `tp1_close_fraction`）；**最小名义**、**TP1 毛利 vs 预估手续费** 过滤 |
| `stop_loss.py` | 分批止盈比例可配置；全平则不再挂移动止损链 |
| `guard.py` | `record_trade(..., counts_for_daily_limit=False)` — 分批止盈段不计入日交易次数上限 |

---

## 阶段 5: 执行引擎（`engine/`）

| 文件 | 说明 |
|------|------|
| `data_feed.py` | 可配置 symbols/intervals；**`fetch_premium_and_funding_trend`**；`get_basis_pct` / `get_funding_trend` |
| `executor.py` | 市价/限价 GTX 开仓；`_place_stop_orders`；`TradeJournal`；部分平仓估算 PnL 并记账 |
| `monitor.py` | 止损/止盈/移动止损；`print_status` → **logger.info**；平仓释放 coordinator |
| `trade_journal.py` / `trade_journal_pg.py` | 流水主存 PostgreSQL；可选 CSV 备份 |
| `account_reporter.py` | 当日 UTC `income` 费后汇总，主循环定时调用 |
| `exchange_snapshot.py` | 全账户持仓 + 全挂单快照 |

---

## 阶段 6: 主程序（`main.py`）

| 组件 | 说明 |
|------|------|
| `PositionCoordinator` | 同 symbol 跨策略占用 |
| `StrategyInstance` | 单 `TradingProfile`：扫描、`scorer`、执行器、监控 |
| `MultiStrategyBot` | 合并周期、共享 `DataFeed`、**启动 7 步**（含启动检查快照）、主循环：`scan`、增强数据、`[周期快照]`、`[API盯盘]` |

### 主周期 / 辅助周期打分一致性（重要）

- `sig_main` 与 `sig_confirm` 均传入相同 REST 侧辅助数据（资金费、结构、情绪、**basis**、**funding_trend** 等）；**仅** `price_change_pct` 按各自主/辅 K 线计算。

---

## 阶段 7: 示例与配置

| 路径 | 说明 |
|------|------|
| `binance/config.yaml` | `strategies.swing` / `strategies.scalp`：`enabled`、`capital` 等 |
| `examples/fetch_trade_history.py` | 命令行拉取 `userTrades` + `income` |

---

## 迭代记录

### v1.6 (2026-03-31) — 策略成长扩展与文档对齐

- **`strategy_growth`**：可选 **止损类 reason 占亏损比例** 额外收紧；可选 **按合约 `symbol_deltas`**（与策略层相加后打分）；状态 JSON 含 `symbol_deltas`；见 `tests/test_strategy_growth_sl_ratio.py`、`tests/test_strategy_growth_symbol.py`。  
- **`scripts/reconcile_pnl_pg_vs_income.py`**：`--max-abs-diff` 与退出码 2。  
- **行情快照 NDJSON**：`strategy_growth_tick` 可含 `symbol_changes`；`market_strategy_context` 策略块含 `symbol_growth_deltas`。  
- **策略绩效快照表** `strategy_metric_snapshots`：机器人默认每小时按策略写入 24h/7d 聚合（`STRATEGY_METRICS_SNAPSHOT_INTERVAL_SEC` / `STRATEGY_METRICS_SNAPSHOT_MAINNET`）；仪表盘展示 + 见 `docs/TRADE_JOURNAL_DB.md` §5.2。  
- **本地 CI**：`bash scripts/ci_local.sh`（pytest + 前端 build）；详见 `PROJECT_IMPROVEMENT_PLAN.md`。

### v1.5 (2026-04-02) — 验证雏形与运维

- **`scripts/check_env.py`**：一键检查 Python、核心 pip 包、`binance/config.yaml`、`web/.env`、`DATABASE_URL`；`--strict` 时 `SELECT 1` 测 PostgreSQL。
- **`examples/signal_scan.py`** + **`backtest/kline_fetch.py`**：历史 K 线与 **`MultiFactorScorer`** 信号分布（ROADMAP P1 回测雏形，非资金曲线）。
- **`GET /api/v1/health`**：响应中增加 **`database`** 连通性字段。

### v1.4 (2026-04-02) — 工程化补齐

- **`requirements-dev.txt`**：改为基于 **`requirements-web.txt`**，避免只装 dev 却缺 Web 依赖。
- **`main.py`**：在导入 `binance`/`engine` 前检查 **`requests`**，缺失时打印明确 `pip install` 提示。
- **本文档 / QUICKSTART**：同步 Python 3.12 与单条 `requirements-web.txt` 安装说明；修正「后续迭代」中与现状不符项。

### v1.3 (2026-03-30) — 策略成长与仓库整理

- **策略成长**：`strategy_growth` 读 PG `trade_journal_events`，按胜率微调打分门槛；可选 **Telegram** 在调整时通知
- **per-strategy symbols**：scalp 可排除 BTC 等；**OKX 遗留代码已删除**，文档以币安为中心

### v1.2 (2026-03-28) — 双策略、执行与可观测性

- **Telegram**：`binance/config.yaml` 中 `telegram.enabled` + `bot_token` + `chat_id`（或环境变量 `TELEGRAM_*`）；成交时推送
- **MultiStrategyBot**：中线 swing + 短线 scalp；`PositionCoordinator`；`TradingProfile` + YAML
- **执行**：限价 GTX 入场；`tp1_close_fraction`；最小名义与 TP1 相对手续费过滤
- **策略**：辅助周期与主周期因子输入对齐；**期现溢价** + **资金费率变化** 并入情绪因子
- **风控**：部分平仓 `record_trade` 不计日交易次数；`TradeJournal` → PG
- **对账**：`account_reporter` 定时 `income` 费后汇总；`exchange_snapshot` 启动/周期/退出持仓+挂单
- **SDK**：`premiumIndex`、`userTrades`、`income`

### v1.1 (2026-03-28) — 增强数据源

- 5 因子 + 市场结构；6 类增强数据；清算流；恐惧贪婪；主循环定时刷新

### v1.0 (2026-03-27) — 初始版本

- SDK、指标、策略、风控、执行、单策略主循环

---

## 后续迭代方向

详见 [ROADMAP.md](ROADMAP.md)。摘要：

| 方向 | 状态 |
|------|------|
| 回测 / 走步验证（历史 K 线） | 雏形：`examples/signal_scan.py`、`backtest/walk_report.py`、`scripts/backtest_walk_report.py` |
| Web 控制台（K 线、统计、策略库、LLM 等） | **已有**，持续迭代见 [WEB_PANEL_DEV.md](WEB_PANEL_DEV.md) |
| 参数网格与样本外评估 | 待办 |
| 成交持久化 | **PostgreSQL `trade_journal_events`** 为主（见 [TRADE_JOURNAL_DB.md](TRADE_JOURNAL_DB.md)） |
| 实盘小资金长周期验证费后收益 | **建议优先** |
| 交易所挂单与程序兜底止损一致性（实盘） | 建议 |

---

## 止盈止损实现说明（与 PLAN 4.4 一致）

1. **逻辑上**每笔开仓在 `PositionSizer` 中均有 **止损价、止盈价（及分批比例）**。  
2. **交易所**侧在 `executor._place_stop_orders` 中**尝试**挂止损/止盈；**测试网或部分设置可能失败**，以日志为准。  
3. **程序**侧 `StopLossManager` + `PositionMonitor` **始终**按价格监控止损、止盈、移动止损、超时，作为兜底。  
4. **是否“都要设置好”**：目标价位**始终有**；**挂单成功**取决于交易所与账户设置，**不能**保证 100% 仅依赖交易所挂单；故采用**双轨**。
