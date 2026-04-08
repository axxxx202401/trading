# Turbo DCA 均值回归策略

> 极速短线 + 智能补仓 + 双向对冲，通过多次补仓降低持仓成本，在小幅回弹中实现盈利。

## 1. 策略定位

| 维度 | Swing (中线) | Scalp (短线) | **Turbo (极速)** |
|------|-------------|-------------|-----------------|
| 主时间框架 | 4h | 30m | **5m** |
| 确认框架 | 1h | 15m | **1m** |
| 扫描间隔 | 75s | 45s | **15s** |
| 持仓时间 | 数小时~数天 | 1~6小时 | **5~120分钟** |
| 止盈风格 | 多档梯度 | 1~2档快出 | **均价+费用感知** |
| 补仓层数 | 0~2 | 0~2 | **0~4 (总5层)** |
| 日交易上限 | 5 | 8 | **35** |
| 核心逻辑 | 趋势跟踪 | 动量捕捉 | **均值回归+DCA** |

## 2. 核心原理

### 2.1 为什么补仓 + 微利能赚钱

传统止盈需要价格移动 1~5× ATR；turbo 通过多次补仓将均价拉向当前价，
只需**极小幅回弹**即可覆盖手续费并盈利：

```
层级  价格     数量   累计量   均价      回本需涨(占均价)
───────────────────────────────────────────────────────
1层   69,000   0.010  0.010   69,000.0  +0.100% ($69)
2层   68,960   0.010  0.020   68,980.0  +0.050% ($35)
3层   68,900   0.015  0.035   68,937.1  +0.035% ($24)
4层   68,820   0.020  0.055   68,887.3  +0.025% ($17)
5层   68,720   0.025  0.080   68,845.0  +0.020% ($14)
```

> 补到第 5 层后，价格只需反弹 **0.18%**（约 $125，一根 5m K 线波幅）
> 即可覆盖 3× 手续费盈利退出。

### 2.2 双向对冲

账户已开启**双向持仓模式** (`dual_position_mode: true`)：
- 可同时持有 BTCUSDT LONG + BTCUSDT SHORT
- 多头补仓亏损时，空头可能正在盈利 → 降低组合净风险
- 每个方向独立管理 SL/TP

### 2.3 手续费结构

| 费率类型 | Maker (挂单) | Taker (吃单) | BNB 折后 Taker |
|---------|-------------|-------------|---------------|
| 单边 | 0.020% | 0.050% | 0.045% |
| **一个来回** | **0.040%** | **0.100%** | **0.090%** |

策略假设使用 Taker 来回 **0.10%**（保守），`fee_assume_round_trip_pct: 0.0010`。

## 3. 参数一览

### 3.1 入场与时间框架

| 参数 | 值 | 说明 |
|------|-----|------|
| `main_interval` | `5m` | 主打分周期 |
| `confirm_interval` | `1m` | 确认周期 |
| `scan_interval` | `15` | 扫描间隔(秒) |
| `entry_threshold` | `2.2` | 入场分数门槛（低门槛，更多交易机会） |
| `strong_threshold` | `3.5` | 强信号门槛 |
| `strategy_style` | `turbo` | 策略风格标识 |

### 3.2 因子权重（重动量 + 量价）

| 因子 | 权重 | 说明 |
|------|------|------|
| trend | 0.08 | 趋势参考但不主导 |
| **momentum** | **0.35** | 核心：捕捉短期动量爆发 |
| **volume** | **0.28** | 核心：量价配合确认 |
| volatility | 0.15 | 波动率辅助 |
| structure | 0.08 | 市场结构参考 |
| sentiment | 0.06 | 情绪面轻度参考 |

### 3.3 技术指标参数（极快）

| 指标组 | 参数 | 说明 |
|--------|------|------|
| trend | `ema_fast=3, ema_mid=8, ema_slow=21, adx_period=7` | 3/8/21 极快 EMA |
| momentum | `rsi_period=5, macd_fast=5, macd_slow=8, macd_signal=3` | 5 周期 RSI |
| volume | `vol_ma_period=7, divergence_lookback=2` | 7 周期量均线 |
| volatility | `atr_period=5` | 5 周期 ATR |

### 3.4 补仓（DCA）参数

| 参数 | 值 | 说明 |
|------|-----|------|
| `use_position_averaging` | `true` | 启用补仓 |
| `averaging_max_adds` | `4` | 最多补 4 次（总 5 层） |
| `averaging_trigger_atr_mult` | `0.5` | 浮亏达 0.5×ATR 时考虑补仓 |
| `averaging_qty_fraction` | `0.50` | 每次补仓 = 首笔 × 此系数（递增） |
| `averaging_min_interval_sec` | `30` | 补仓最短间隔 30 秒 |
| `averaging_require_signal_strength` | `false` | 不要求信号强度（DCA 核心在摊薄） |

### 3.5 止损止盈

| 参数 | 值 | 说明 |
|------|-----|------|
| `stop_loss_atr_mult` | `1.8` | 止损距离 = 1.8×ATR |
| `tp_ratio` | `1.2` | 止盈距离 = 1.2× 止损距离 |
| `tp1_close_fraction` | `1.0` | 一次全出（不分档） |
| `fee_assume_round_trip_pct` | `0.0010` | 来回手续费 0.10% |
| `min_tp1_profit_fee_mult` | `2.5` | 最低利润 = 2.5× 手续费 |

### 3.6 风控

| 参数 | 值 | 说明 |
|------|-----|------|
| `leverage_max` | `10` | 最大杠杆（放大小波动收益） |
| `risk_per_trade` | `0.004` | 单笔风险 0.4% |
| `max_risk_pct_of_capital` | `0.008` | 单笔最大风险上限 |
| `max_risk_usdt_per_trade` | `12.0` | 单笔绝对风险上限 |
| `max_daily_trades` | `35` | 日交易上限 |
| `daily_loss_limit` | `0.03` | 日亏损熔断 3% |
| `max_daily_loss_usdt` | `40.0` | 日亏损绝对上限 |
| `max_consecutive_losses` | `3` | 连亏 3 笔进入冷静期 |
| `cooldown_seconds` | `300` | 冷静 5 分钟（快速恢复） |
| `max_total_allocation` | `0.35` | 单品种最大保证金比例 |

### 3.7 过滤器（宽松 — 更多交易机会）

| 参数 | 值 | 说明 |
|------|-----|------|
| `use_trend_alignment` | `false` | 不要求顺势（均值回归可逆势） |
| `min_adx_for_entry` | `0.0` | 不限 ADX |
| `require_trend_momentum_same_sign` | `false` | 允许趋势/动量不一致 |
| `require_confirm_not_wait` | `false` | 确认周期可 WAIT |
| `only_strong_entry` | `false` | 不限强信号 |

## 4. 智能补仓条件

补仓**不是**无脑 DCA，需满足以下条件：

1. **浮亏阈值**：当前价距离均价 ≥ `averaging_trigger_atr_mult × ATR`
2. **间隔冷却**：距上次补仓 ≥ `averaging_min_interval_sec`
3. **仓位上限**：补仓后保证金 ≤ `max_total_allocation × 资金`
4. **层数上限**：已补次数 < `averaging_max_adds`
5. **动态参数**：ADX 高时（强趋势）收紧补仓触发距离，避免逆势追加

> 强趋势 (ADX > 35) 时补仓触发距离自动放大，减少逆势补仓概率。

## 5. 止盈策略 — 均价感知

turbo 的止盈不同于 swing/scalp 的「入场价 + N×ATR」模式：

```
TP 目标 = 均价 + (手续费覆盖 × 倍数)

手续费覆盖 = 累计名义 × fee_round_trip_pct / 累计数量
倍数随层数递减: 1层=3.0, 2层=2.5, 3层=2.2, 4层=2.0, 5层=1.8

示例 (5层补仓后):
  均价 = $68,845
  累计名义 ≈ $5,508 (0.08 BTC × $68,845)
  累计手续费 ≈ $5.51 (0.10% 来回 × 5次入场)
  手续费覆盖/qty = $5.51 / 0.08 = $68.9
  TP = $68,845 + $68.9 × 1.8 = $68,969
  只需反弹 0.18% 即可盈利!
```

## 6. 双向对冲

turbo 策略可绑定同一品种的**两个实例**（一个做多信号、一个做空信号），
通过 `PositionCoordinator` 的方向感知锁定实现：

- `turbo:BTCUSDT:LONG` 和 `turbo:BTCUSDT:SHORT` 互不冲突
- 市场上涨时多头直接盈利、空头触发 DCA 等回弹
- 市场下跌时反之
- 极端行情时双向止损，总损失受 `daily_loss_limit` 约束

## 7. 风险提示

1. **手续费累积**：35 笔/天 × 0.10% = 3.5% 日手续费，必须有足够胜率覆盖
2. **DCA 失败风险**：强趋势市场中补仓可能越补越亏，通过 ADX 过滤减轻
3. **资金占用**：5 层补仓占用保证金较多，需严格遵守仓位上限
4. **测试网差异**：测试网流动性和延迟与主网不同，收益率不可直接外推

## 8. 实现文件清单

| 文件 | 改动 |
|------|------|
| `strategy/profile.py` | 新增 `turbo()` 工厂方法 |
| `strategy/dynamic_tp.py` | 新增 turbo 止盈模板 |
| `web/services/strategy_seed.py` | 种子 turbo 模板 |
| `web/frontend/src/config/strategyFormFields.ts` | turbo 参数表单 |
| `engine/position_coordinator.py` | 方向感知锁定 |
| `docs/TURBO_STRATEGY.md` | 本文档 |
