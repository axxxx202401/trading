# 交易流水：PostgreSQL 为唯一主存储

## 1. 目标

- **不再依赖 `data/trades_journal.csv` 作为分析来源**；策略成长、DB 自适应、日终复盘、统计脚本均以 **PostgreSQL** 为准。
- **可选 CSV**：仅作备份或一次性迁移（历史 CSV → PG），默认关闭写入。

## 2. 表结构（权威）

- **表**：`trading_web.trade_journal_events`（见 `/Volumes/TRANSCEND/works/objects/py/trading/web/models.py` 中 `TradeJournalEvent`）
- **字段语义**：与原先 CSV 列一致：`time_utc`、`strategy`、`symbol`、`side`、`event`、`qty`、`pnl_usdt_est`、`reason`、`note`；`source_hash` 用于去重（与 `engine/journal_hash.py` 一致）。

## 3. 环境变量

| 变量 | 默认 | 说明 |
|------|------|------|
| `DATABASE_URL` | （无） | **必须**配置，机器人与 Web 共用；未配置则 PG 写入/查询失败。 |
| `TRADE_JOURNAL_WRITE_PG` | `true` | 是否写入 PG。 |
| `TRADE_JOURNAL_WRITE_CSV` | `false` | 是否**额外**写 CSV 备份；生产建议 `false`。 |

## 4. 写入路径

- `engine/trade_journal.py`：`TradeJournal.append()` → `engine/trade_journal_pg.try_insert_trade_journal_row()`。
- 若 PG 写入失败，仅打日志；**请监控日志并确保 `DATABASE_URL` 可达**。

## 5. 读取路径（统一查询）

- `engine/trade_journal_pg.py` 提供：
  - `fetch_journal_rows_for_analytics(recent_days)`：供 **策略成长**、**db_adaptive**、**analyze_journal（DB 模式）** 使用。
  - `fetch_close_rows_for_utc_date(day_utc)`：供 **日终复盘 / LoRA 样本** 使用。

行格式为与 CSV 兼容的 `dict`（`time_utc` 为 ISO 字符串），便于复用原有统计逻辑。

### 5.1 与交易所 income 对账（可选）

- 脚本：`/Volumes/TRANSCEND/works/objects/py/trading/scripts/reconcile_pnl_pg_vs_income.py`  
- 对比同一 UTC 窗口内 PG 平仓 `pnl_usdt_est` 合计与 `GET /fapi/v1/income` 中 REALIZED+COMMISSION+FUNDING 净额；口径不完全一致，用于发现**数量级**异常。  
- 可选：`--max-abs-diff 50` 表示当 `|income_net - pg_sum|` 超过 50 USDT 时**退出码 2**（便于 cron/告警）。

### 5.2 策略绩效快照 `strategy_metric_snapshots`（可选追溯）

- **表**：`trading_web.strategy_metric_snapshots`（见 `/Volumes/TRANSCEND/works/objects/py/trading/web/models.py` 中 `StrategyMetricSnapshot`）。
- **写入**：`MultiStrategyBot` 主循环按间隔调用（默认 **3600 秒**，环境变量 `STRATEGY_METRICS_SNAPSHOT_INTERVAL_SEC`；设为 `0` 关闭）。每个策略写入 **24h** 与 **7d** 两个时间窗的聚合行（平仓笔数、胜/负、胜率、已实现 PnL 估算、当时 `growth_delta` 与 `symbol_deltas` 快照）。
- **主网**：默认仍写入以便审计；若不想在主网落库，设 **`STRATEGY_METRICS_SNAPSHOT_MAINNET=0`**。
- **读取**：仪表盘「策略绩效快照」卡片；亦可直接 SQL 按 `strategy_name`、`window_label` 做学习曲线分析。

## 6. 历史 CSV 迁移

- **Web**：`POST /api/v1/sync/journal`（见 `web/routers/sync.py`）将指定 CSV **增量**导入 PG（按 `source_hash` 去重）。
- 迁移完成后可关闭 CSV 写入，仅保留 PG。

## 7. 配置项中的 `journal_path`

- `binance/config.yaml` 内 `strategy_growth.journal_path`、`db_strategy_adaptive.journal_path` 为**历史字段**，分析逻辑已改为读 PG；保留仅为兼容旧配置，**可不修改**。

## 8. 运维检查清单

1. `web/.env` 中 `DATABASE_URL` 正确，且机器人进程能加载（项目根在 `PYTHONPATH` / 通过 `main.py` 启动）。
2. `TRADE_JOURNAL_WRITE_PG=true`（默认）。
3. 面板或 SQL 可见 `trade_journal_events` 随交易增长。
4. 策略成长 / DB 自适应在「有平仓样本 + 阈值满足」时应有日志；若长期无数据，先查 PG 是否有 `CLOSE_FULL` / `CLOSE_PARTIAL` 行。

## 9. 与「更聪明策略」的关系

- 流水进 PG 后，便于按 **策略 / 合约 / 时间窗** 做统计与面板（已有 `stats_service`、`llm_context` 等）。
- **规则层成长**（`strategy_growth` / `db_adaptive`）仍只在**安全边界**内调参；**不**因本迁移而自动改为大模型直接改参数。
