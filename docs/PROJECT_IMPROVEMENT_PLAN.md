# 项目完善计划（可执行 backlog）

> **文档日期**：2026-03-31（与仓库 `docs/ROADMAP.md` 并行维护；行情/LLM 数据管线见 §9～§11）  
> **定位**：在 [PRODUCT.md](PRODUCT.md) 边界内，把系统做得**更可验证、更可运维、更易迭代**；**不承诺盈利**，盈利是统计结果而非功能开关。

---

## 1. 原则

| 原则 | 说明 |
|------|------|
| 可验证 | 任何「改进」需对应：PG 流水、交易所 `income`、或回测/走步输出之一 |
| 小步交付 | 优先 P0/P1 中能独立合并的 PR 粒度 |
| 配置显式 | `strategy_growth`、`db_strategy_adaptive`、测试网/主网数据源等必须在文档与 UI 上可读 |
| 安全默认 | 密钥不入库明文展示；Web 默认本机；生产走 HTTPS + 强鉴权 |
| LLM 边界 | 大模型**不**自动改参、**不**直接下单；规则调整见 `strategy_growth` / `db_strategy_adaptive` |

---

## 2. 当前基线（已实现，便于对照后续工作）

| 领域 | 状态 |
|------|------|
| 交易核心 | 币安 U 本位、`MultiStrategyBot`、风控、PG 流水 `trade_journal_events` |
| 可选自适应 | `strategy_growth`（策略层 + 可选 `symbol_deltas` 品种层）、`db_strategy_adaptive`（DB 侧微调），见 `binance/config.yaml` 与运行时合并 |
| Web | FastAPI + Vue3；仪表盘已含 `/dashboard/summary?include_insight=true`（`market_context_tail`、主网警示、`learning_hints`、`strategy_metric_snapshots`）、`/stats/overview`、`/journal/close-markers` 等 |
| 行情+策略快照 | `llm.market_context_log`：**主程序**按间隔写入 `market_strategy_context.jsonl`（NDJSON），见 `llm/market_context_log.py` |
| 历史流水导出 | `scripts/prepare_llm_dataset_from_pg.py`：PG 平仓 → NDJSON，便于与快照时间对齐 |
| 走步报告 | `backtest/walk_report.py` + `scripts/backtest_walk_report.py`；`tests/test_walk_report.py` |
| 对账与复盘 | `scripts/reconcile_pnl_pg_vs_income.py`、`scripts/weekly_journal_review.sh`、`STOP_LOSS_CHECKLIST.md` |
| 告警 | `engine/telegram_alerts.py`（WS 边沿、日亏、主循环异常）；`tests/test_telegram_alerts.py` |
| CI / 本地 | `scripts/ci_local.sh`、`.github/workflows/ci.yml`（pytest + 前端 build） |
| 文档 | `ROADMAP.md`、`PRODUCT.md`、`TRADE_JOURNAL_DB.md`、`SECURITY.md`（含 `web/.env` §1.1）、`LLM_LOCAL.md` 等 |

---

## 3. P0 — 稳健、对账与风险可控

| # | 项 | 具体动作 | 验收 |
|---|-----|----------|------|
| P0-1 | PG 与交易所费后对账 | 脚本：`scripts/reconcile_pnl_pg_vs_income.py`（区间 income 净额 vs PG 平仓合计）；可选 `--max-abs-diff USDT` 超限退出码 2 | 命令行对账；cron 可判退出码 |
| P0-2 | 止损一致性清单 | [STOP_LOSS_CHECKLIST.md](STOP_LOSS_CHECKLIST.md)：两层机制、核对步骤、日志关键字 | 已实现 |
| P0-3 | 复盘常态化 | `scripts/weekly_journal_review.sh` → 透传 `examples/analyze_journal.py` | 已提供 shell 入口 |
| P0-4 | 配置与运行时一致 | 运行时设置页已含 `strategy_growth.min_close_trades`（与仪表盘摘要同源） | DB 合并后机器人按 `runtime_settings_service` 拉取 |

---

## 4. P1 — 研究闭环（回测 / 敏感性 / 成长规则）

| # | 项 | 具体动作 | 验收 |
|---|-----|----------|------|
| P1-1 | 回测 / 走步 | `backtest/walk_report.py` + `scripts/backtest_walk_report.py`：统一 JSON/Markdown；可选 `--oos-days`；`signal_scan` 输出含 `atr14_*` 与 `buy_hold_return_from_first_scored_bar_pct`（基准非策略收益） | 非撮合；完整撮合资金曲线仍为长期项 |
| P1-2 | 参数敏感性 | `experiments/README.md`：实验记录模板 | 目录已建，内容按需追加 |
| P1-3 | `strategy_growth` 扩展（可选） | **止损类 reason 占比**：`stop_loss_ratio_trigger_enabled`；**按合约子增量**：`per_symbol_growth_enabled` + 状态 JSON `symbol_deltas`（与策略层相加后打分） | 默认关；`tests/test_strategy_growth_sl_ratio.py`、`tests/test_strategy_growth_symbol.py` |

---

## 5. P2 — Web 与运维体验

| # | 项 | 具体动作 | 验收 |
|---|-----|----------|------|
| P2-1 | 仪表盘聚合 | `GET /dashboard/summary?include_insight=true` 一次返回账户摘要 + `insight`（含 `market_context_tail`） | 首屏 1 次请求 |
| P2-2 | 统计页与仪表盘一致性 | `/stats/overview` 返回 `hint_if_empty`、`cutoff_utc`；Stats 页风险提示与 UTC 说明 | 已实现 |
| P2-3 | K 线与标注 | `GET /journal/close-markers` + Chart 页「标注平仓」开关 | 仅展示 PG 平仓时间，不含成交价 |
| P2-4 | 告警 | `telegram.alerts`：`engine/telegram_alerts.py`（WS 断/恢复、日亏阈值、主循环异常堆积） | `config.yaml.example` 注释 |

---

## 6. P3 — 长期架构

| # | 项 | 说明 |
|---|-----|------|
| P3-1 | 多账户 / 资金隔离 | 见 `ROADMAP.md` |
| P3-2 | 统一交易所抽象 | **仅**在币安策略稳定后评估 |

---

## 7. 工程质量（横切）

| # | 项 | 说明 |
|---|-----|------|
| Q-1 | 自动化测试 | 核心：`scorer`、风控边界、`strategy_growth`、走步报告、Telegram 告警、`atr_ratio_percentile_rank`；Web：`tests/test_web_routes_smoke.py`（仅路由）；`tests/test_web_health_integration.py`（需 `RUN_WEB_INTEGRATION_TESTS=1` + 可连 PG，默认跳过） |
| Q-2 | CI | `scripts/ci_local.sh`；GitHub Actions：`.github/workflows/ci.yml` |
| Q-3 | 依赖与启动 | `docs/DEVELOPMENT.md` 已列 `check_env.py`、`ci_local.sh`、`backtest_walk_report.py` |
| Q-4 | 密钥与 `.env` | `SECURITY.md` §1.1 与 `web/.env.example` 对齐；禁止将真实密钥提交仓库 |

---

## 8. LLM / 学习链（与规则引擎解耦）

| 项 | 说明 |
|------|------|
| 在线 chat 样本 | 信号解说、日终复盘：`train_auto_append.jsonl` → `run_lora_pipeline.sh` → `fused_model` |
| 行情+策略 NDJSON | `market_strategy_context.jsonl`：**非** chat 格式，用于关联「当时市场状态 + 当时门槛参数」 |
| 历史平仓 NDJSON | `prepare_llm_dataset_from_pg.py` 导出 PG，可与上者按 `as_of_utc` / `time_utc` 窗口做离线 join |
| 页面助手 | 工具调用与 PG/账户上下文对齐；免责声明常驻 |

详见 [LLM_LOCAL.md](LLM_LOCAL.md) §7.1b / §7.1c。§9～§11 为行情/数据/训练路径专节。

---

## 9. 行情驱动的策略调整（分层）

| 层级 | 机制 | 说明 |
|------|------|------|
| **规则层（实时/准实时）** | `strategy_growth`、`db_strategy_adaptive`、热重载 profile | 依据流水与配置边界改门槛或 DB 参数；**不依赖**大模型推理延迟 |
| **观测层（新增）** | `market_context_log` | 按间隔落盘价、资金费、恐惧贪婪、各策略 `entry_threshold`、`growth_delta` 与 `symbol_growth_deltas`，便于验证「当时行情 ↔ 当时参数」 |
| **模型层** | oMLX + LoRA | 学习**表述与归纳**；训练数据来自 chat 样本 + 可选「快照+流水」构造的监督对；**禁止**直接输出改 `config.yaml` 或下单 |

**待办（迭代）**

| # | 项 | 验收 |
|---|-----|------|
| M-1 | `strategy_growth` 本轮**确有调整**（策略层或品种层）时，在 `market_context_log` 已启用的 jsonl 中**额外**写一行 `kind=strategy_growth_tick`（`regime_tag`、`changes`、`symbol_changes`） | 已实现；见 `llm/market_context_log.py` |
| M-2 | Web 只读展示最近 N 条 `market_strategy_context` 摘要 | 已实现：仪表盘卡片 + `insight.market_context_tail` |
| M-3 | 脚本：`merge_context_to_training_pairs.py`（`--dry-run` / `--append-to-auto`+`CONFIRM_APPEND=1`）；入口 `scripts/self_improve_iteration.sh` | 已实现；对齐后需人工审阅再训练 |

---

## 10. 数据记录管线（给大模型「学」什么）

| 数据源 | 路径 / 表 | 用途 |
|--------|-----------|------|
| 引擎信号 + 解说 | `llm/learning_log.py` → `train_auto_append.jsonl` | LoRA chat 格式，与现有流水线一致 |
| 日终复盘 | `scripts/daily_trade_review_to_jsonl.py` | 调用 oMLX 生成复盘 JSON，追加同一 jsonl |
| 行情+策略快照 | `llm.market_context_log` → `market_strategy_context.jsonl` | 离线关联、特征工程、**未来**监督样本构造 |
| 历史平仓 | `scripts/prepare_llm_dataset_from_pg.py` | 无模型调用，纯导出 |
| Web 生成 K 线样本 | `lora_web_training` | 弱监督，见 `LLM_LOCAL.md` §7.2 |

**原则**：多源数据进训练前，需在文档中区分 **强标签（真实盈亏/原因）** 与 **弱标签（规则合成）**，避免混洗后误判模型能力。

---

## 11. 历史行情与交易数据的训练路径

1. **短期（已实现）**：PG 平仓导出 + 周期性行情快照分别落盘；人工或脚本按时间窗口 join。  
2. **中期（已实现）**：`scripts/merge_context_to_training_pairs.py`：两路 NDJSON 或 `--from-pg`，输出 `messages` 行；`scripts/self_improve_iteration.sh` 一键导出+对齐。  
3. **长期**：在 [P1-1] 回测框架中导出「历史 K 线窗口 + 信号 + 事后盈亏」，与 LoRA 训练解耦存储，仅用于研究与回测报告。

---

## 12. 文档维护约定

- **路线图优先级**：以 [ROADMAP.md](ROADMAP.md) 为准；本文件补充**可执行任务**与验收标准。  
- **产品边界**：以 [PRODUCT.md](PRODUCT.md) 为准。  
- **大改动**：同步 [USER_GUIDE.md](USER_GUIDE.md) / [DEVELOPMENT.md](DEVELOPMENT.md) 中的启动与配置段落。

---

## 13. 建议的近期顺序（3～5 个迭代）

1. **实盘/测试网观察**：`market_strategy_context.jsonl`、同文件中的 `strategy_growth_tick` 行、`strategy_growth` 与仪表盘摘要是否一致；按需调 `market_context_log` 间隔。  
2. **对账与复盘常态化**：`reconcile_pnl_pg_vs_income` 可加 `--max-abs-diff`；按周跑 `weekly_journal_review`。  
3. **P1-3**：止损占比 / 品种子增量等已在代码中可选开启；调参后观察 `symbol_deltas` 与胜率是否一致。  
4. **P1-1 长期**：撮合级资金曲线仍待单独设计；当前走步已含 ATR 分位与买入持有基准字段。  
5. **Q-1**：无 DB 时已有 `tests/test_web_routes_smoke.py`；有 PG 时可跑 `RUN_WEB_INTEGRATION_TESTS=1 pytest tests/test_web_health_integration.py`。

---

*本计划随实盘与开发反馈更新；不承诺时间节点。*
