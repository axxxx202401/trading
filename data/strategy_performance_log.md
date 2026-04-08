# 中线 (swing) / 短线 (scalp) 战绩归档

用于后续调参对比。**当前分析以 PostgreSQL `trade_journal_events` 为准**；历史归档条目可能来自 `data/trades_journal.csv` 备份（机器人平仓时写入的估算 PnL，与交易所精确结算可能有偏差，可与 `income` / `account_reporter` 对账）。

## 如何更新快照

```bash
# 当前流水全量，并追加到本文件
python3 /Volumes/TRANSCEND/works/objects/py/trading/examples/analyze_journal.py --append-log

# 最近 2 天 (UTC)
python3 /Volumes/TRANSCEND/works/objects/py/trading/examples/analyze_journal.py --recent-days 2 --append-log

# 指定 UTC 日期闭区间（例如「这两天」）
python3 /Volumes/TRANSCEND/works/objects/py/trading/examples/analyze_journal.py --date-from 2026-03-29 --date-to 2026-03-30 --append-log

# 指定备份流水
python3 /Volumes/TRANSCEND/works/objects/py/trading/examples/analyze_journal.py \
  --csv /Volumes/TRANSCEND/works/objects/py/trading/data/archive/trades_journal_before_20260330T015252Z.csv \
  --append-log
```

## 说明（2026-03-30）

- **2026-03-30** 曾清空当前 `trades_journal.csv` 做验证起点；**此前**的完整流水见备份：  
  `/Volumes/TRANSCEND/works/objects/py/trading/data/archive/trades_journal_before_20260330T015252Z.csv`
- 下方自动快照由 `analyze_journal.py --append-log` 追加（默认读 PG）；**swing 与 scalp 以流水中的 `strategy` 列区分**（历史 CSV 快照同理）。

---


## 快照 `2026-03-30T02:46:25Z`

- **CSV**: `/Volumes/TRANSCEND/works/objects/py/trading/data/archive/trades_journal_before_20260330T015252Z.csv`
- **筛选**: （全量）
- **行数**: 41

```text
========================================================================
本地流水策略统计（平仓 PnL 为当时未实现盈亏估算，非精确结算）
文件: /Volumes/TRANSCEND/works/objects/py/trading/data/archive/trades_journal_before_20260330T015252Z.csv
行数: 41
========================================================================
策略                 开仓     平仓笔数     合计PnL(U)      胜率*     盈     亏    平
---------------------------------------------------------------------
scalp              31       10     -97.7950    30.0%     3     7    0
---------------------------------------------------------------------
* 胜率 = 盈利平仓笔数 / (盈+亏)，不含打平；部分止盈会拆成多笔 CLOSE_PARTIAL。
建议: 若某策略合计 PnL 长期为负但币安 income 费后更差，说明手续费/滑点侵蚀大，应提高阈值、降 scan、或拉长周期；若 swing 明显优于 scalp，可暂时降低 scalp 资金占比。
```


## 快照 `2026-03-30T02:46:25Z`

- **CSV**: `/Volumes/TRANSCEND/works/objects/py/trading/data/archive/trades_journal_before_20260330T015252Z.csv`
- **筛选**: UTC 日期 [2026-03-29 ~ 2026-03-30]
- **行数**: 28

```text
========================================================================
本地流水策略统计（平仓 PnL 为当时未实现盈亏估算，非精确结算）
筛选: UTC 日期 [2026-03-29 ~ 2026-03-30]
文件: /Volumes/TRANSCEND/works/objects/py/trading/data/archive/trades_journal_before_20260330T015252Z.csv
行数: 28
========================================================================
策略                 开仓     平仓笔数     合计PnL(U)      胜率*     盈     亏    平
---------------------------------------------------------------------
scalp              19        9     -97.2619    33.3%     3     6    0
---------------------------------------------------------------------
* 胜率 = 盈利平仓笔数 / (盈+亏)，不含打平；部分止盈会拆成多笔 CLOSE_PARTIAL。
建议: 若某策略合计 PnL 长期为负但币安 income 费后更差，说明手续费/滑点侵蚀大，应提高阈值、降 scan、或拉长周期；若 swing 明显优于 scalp，可暂时降低 scalp 资金占比。
```
