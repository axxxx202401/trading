# 后续迭代计划

> 优先级会随实盘反馈调整；**不承诺**时间节点。  
> **可执行任务与验收标准**见 [PROJECT_IMPROVEMENT_PLAN.md](PROJECT_IMPROVEMENT_PLAN.md)（与本文互补：本文偏方向，该文档偏 backlog）。

## P0 — 稳健与验证

| 项 | 说明 |
|----|------|
| 小资金实盘 / 测试网长周期 | 费后盈亏、最大回撤、与 PG `trade_journal_events` / 交易所 income 对账 |
| 止损一致性 | 交易所条件单与程序 `PositionMonitor` 行为对齐检查清单 |
| 复盘常态化 | `analyze_journal.py` + 可选 `strategy_growth`；按策略/品种/原因拆账 |

## P1 — 研究与闭环

| 项 | 说明 |
|----|------|
| 回测 / 走步框架 | 雏形：`examples/signal_scan.py`（历史 K 线 + 同 `scorer` 分布统计）；完整资金曲线与样本外划分待办 |
| 参数敏感性 | 阈值、ATR 倍数、品种列表的 OAT 实验记录 |
| 策略成长规则扩展 | 可选已实现：`per_symbol_growth_enabled`、`stop_loss_ratio_trigger_enabled` 等（见 `strategy/strategy_growth.py`、默认关闭） |

## P2 — 体验与运维

| 项 | 说明 |
|----|------|
| Web 控制台深化 | 已有 FastAPI + Vue 面板；持续迭代见 [WEB_PANEL_DEV.md](WEB_PANEL_DEV.md)（K 线、统计、策略库、PG/Redis、页面大模型） |
| 持久化 | 流水**以 PG 为主**；可选 CSV 备份与历史补录（见 [TRADE_JOURNAL_DB.md](TRADE_JOURNAL_DB.md)） |
| 告警 | Telegram 扩展：日亏阈值、断线、API 错误率 |

## P3 — 长期

| 项 | 说明 |
|----|------|
| 多账户 / 子策略分配 | 资金与风险隔离 |
| 统一交易所抽象 | **仅在**币安策略稳定后评估；当前已删除 OKX 代码以降低维护面 |

---

## 与「赚钱」目标的关系

路线图优先 **可验证、可复盘、可控回撤**；盈利是结果指标，通过 **统计与迭代** 逼近，而非单次功能堆砌。
