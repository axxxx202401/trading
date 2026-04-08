# 参数实验记录（可选）

用于 [PROJECT_IMPROVEMENT_PLAN.md](../docs/PROJECT_IMPROVEMENT_PLAN.md) **P1-2**：把阈值、ATR 倍数、品种列表等实验矩阵记在版本控制之外或本目录下，便于对比两次回测/实盘阶段的关键指标。

一键生成信号分布报告（JSON/Markdown，需能拉 K 线）：`/Volumes/TRANSCEND/works/objects/py/trading/scripts/backtest_walk_report.py`（见 `backtest/walk_report.py`）。

建议每条实验包含：

- 日期、市场阶段简述（趋势/震荡）
- 修改项（相对 `binance/config.yaml` 或 PG 模板）
- 样本区间与数据来源（PG / 测试网）
- 结论（可量化：胜率、费后净额、最大回撤估计）

可复制下方 YAML 骨架为 `experiments/exp_YYYYMMDD_简述.yaml`（**勿**提交含账户信息或密钥）：

```yaml
experiment_id: exp_20260331_tighten_entry
date_utc: "2026-03-31"
market_note: "震荡偏空，BTC 4h ATR 分位约 60"
config_delta:
  strategy_keys: ["default_eth"]
  entry_threshold: "+0.15"   # 相对原 profile
  strong_threshold: unchanged
data:
  source: testnet_pg
  window_days: 30
metrics:
  walk_report_json: "（粘贴 backtest_walk_report 输出路径或摘要）"
  realized_pnl_usdt: null
  notes: "走步非撮合；signal_scan 含 atr14_ratio_percentile_rank 与 buy_hold 基准"
```

本目录默认空；勿提交含密钥或账户隐私的文件。
