# 示例脚本（币安）

本目录仅保留与 **当前主程序（币安）** 相关的示例。

| 文件 | 说明 |
|------|------|
| `binance_basic.py` | REST 基础调用 |
| `binance_strategy.py` | 策略相关示例 |
| `fetch_trade_history.py` | 拉取 `userTrades` / `income` |
| `analyze_journal.py` | 默认从 **PostgreSQL** 分析流水；`--csv` 可离线分析 CSV |
| `signal_scan.py` | 历史 K 线 + `MultiFactorScorer` 信号分布（**非**资金曲线；见 ROADMAP 回测雏形） |
| `test_place_sl_tp.py` | 止损止盈下单测试（谨慎，实盘环境） |
| `test_telegram_pnl.py` | Telegram 推送测试 |
| `omlx_explain_signal.py` | 本地 oMLX 解说示例 |

已删除的历史 **OKX** 示例（`basic_usage`、`futures_trading` 等）不再维护。
