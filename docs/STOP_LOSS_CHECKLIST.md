# 止损与兜底：检查清单

> 与 [PRODUCT.md](PRODUCT.md)、[PLAN.md](PLAN.md) 风控章节一致：**交易所条件单**与**程序内监控**可能并存，需理解两条路径。

---

## 1. 两层机制

| 层级 | 组件 | 作用 |
|------|------|------|
| 交易所 | `OrderExecutor` / `place_stop_loss` 等 → `STOP_MARKET`、`TAKE_PROFIT_MARKET` 等 | 触发后由交易所撮合；测试网可能对部分组合返回 **400**，以日志为准 |
| 程序内 | `StopLossManager` + `PositionMonitor.check_positions` | 按标记价与 ATR 逻辑检查；可触发 `close_position`，理由如「止损触发」「移动止损触发」 |

**结论**：逻辑上每笔开仓都计算了止损/止盈；**交易所挂单为尽力而为**，`PositionMonitor` 为**兜底**。

---

## 2. 建议核对步骤（实盘 / 测试网）

1. **开仓后**：在币安合约界面或 `GET /fapi/v1/openOrders` 查看是否有对应止损/止盈（Algo）；程序日志中应有 `[周期快照]` / 持仓摘要。
2. **若交易所未挂上**：检查 `trading.log` 是否出现下单失败（测试网常见）；此时仍依赖程序轮询 `check_positions`。
3. **平仓原因**：流水 `reason` 与 `trade_journal_events` 应对齐；若为「止损触发」多为程序侧平仓。
4. **双向持仓 / 单向**：与 `dual_position_mode`、币安网页设置一致后再跑机器人。

---

## 3. 日志关键字（排查时 `grep`）

| 关键字 | 含义 |
|--------|------|
| `止损触发` | 程序内 `StopLossManager` 判定触发并平仓 |
| `移动止损` | 保本或移动止损逻辑 |
| `超时` / `timeout` | **历史流水**：旧版引擎曾支持按 `max_hold_minutes` 强平，**当前已移除**；复盘若见此类 reason 为历史记录 |
| `place_stop` / `STOP_MARKET` | 交易所侧下单尝试 |
| `行情流断开` | WebSocket；见 `telegram.alerts` 可选告警 |
| `[周期快照]` | `log_exchange_snapshot` 持仓与挂单 |

---

## 4. 测试网注意

- 条件单 API 行为与主网可能不一致；**以日志与 openOrders 为准**。
- 若仅程序兜底生效，费后与网页仍有小差异属正常（见 `TRADE_JOURNAL_DB.md`）。

---

## 5. 相关代码路径（仓库内）

- `engine/monitor.py` — `PositionMonitor`
- `risk/stop_loss.py` — `StopLossManager`
- `engine/executor.py` — 下单与条件单
- `engine/exchange_snapshot.py` — 周期快照
