# 币安 U 本位合约自动交易系统 — 方案文档

> 创建时间: 2026-03-27
> 版本: v1.3（已移除 OKX 遗留；仅币安）
> 状态: 持续迭代

---

## 1. 项目概述

### 1.1 目标

构建一套基于币安 U 本位永续合约的全自动交易系统，针对 **BTC/USDT、ETH/USDT、SOL/USDT** 三个交易对，通过多因子打分系统判断多空方向，实现自动化开平仓。

### 1.2 关键参数

| 项目 | 参数 |
|------|------|
| 交易所 | 币安 (Binance) |
| 合约类型 | U 本位永续合约 (USDT-M) |
| 交易对 | BTCUSDT, ETHUSDT, SOLUSDT |
| 初始资金 | 1000 USDT |
| 交易模式 | 全自动 |
| 时间周期 | 4H 级别为主信号，1H 辅助确认 |
| 杠杆范围 | 2x - 5x（动态调整） |

### 1.3 交易所范围

本项目**仅集成币安 U 本位合约**（`binance/`）。历史遗留的 OKX 相关代码已移除。

---

## 2. 币安 API 技术规格

### 2.1 REST API

| 项目 | 值 |
|------|-----|
| 实盘 Base URL | `https://fapi.binance.com` |
| 测试网 Base URL | `https://testnet.binancefuture.com` |
| 签名方式 | HMAC SHA256 |
| 认证头 | `X-MBX-APIKEY` |
| 时间戳 | 毫秒级 Unix 时间戳 |

### 2.2 核心 REST 端点

| 功能 | 端点 | 方法 |
|------|------|------|
| 账户余额 | `/fapi/v2/balance` | GET |
| 账户信息 | `/fapi/v2/account` | GET |
| 持仓信息 | `/fapi/v2/positionRisk` | GET |
| 下单 | `/fapi/v1/order` | POST |
| 撤单 | `/fapi/v1/order` | DELETE |
| 查询订单 | `/fapi/v1/order` | GET |
| 当前挂单 | `/fapi/v1/openOrders` | GET |
| 历史订单 | `/fapi/v1/allOrders` | GET |
| K线数据 | `/fapi/v1/klines` | GET |
| 行情价格 | `/fapi/v1/ticker/price` | GET |
| 24h行情 | `/fapi/v1/ticker/24hr` | GET |
| 深度数据 | `/fapi/v1/depth` | GET |
| 资金费率 | `/fapi/v1/fundingRate` | GET |
| 持仓量 | `/fapi/v1/openInterest` | GET |
| 大户多空比 | `/futures/data/topLongShortPositionRatio` | GET |
| 全局多空比 | `/futures/data/globalLongShortAccountRatio` | GET |
| 大户账户多空比 | `/futures/data/topLongShortAccountRatio` | GET |
| 主动买卖量 | `/futures/data/takerlongshortRatio` | GET |
| 持仓量历史 | `/futures/data/openInterestHist` | GET |
| 设置杠杆 | `/fapi/v1/leverage` | POST |
| 设置保证金模式 | `/fapi/v1/marginType` | POST |
| 交易对信息 | `/fapi/v1/exchangeInfo` | GET |

### 2.3 WebSocket

| 项目 | 值 |
|------|-----|
| 实盘行情流 | `wss://fstream.binance.com/ws/<streamName>` |
| 实盘组合流 | `wss://fstream.binance.com/stream?streams=<s1>/<s2>` |
| 测试网 | `wss://stream.binancefuture.com/ws/<streamName>` |
| 心跳 | 服务端每 3 分钟 ping，客户端 10 分钟内须 pong |
| 单连接最大流 | 1024 |

### 2.4 关键 WebSocket 流

| 流名称 | 格式 | 说明 |
|--------|------|------|
| K线 | `<symbol>@kline_<interval>` | 如 `btcusdt@kline_4h` |
| 行情 | `<symbol>@ticker` | 24h 滚动行情 |
| 迷你行情 | `<symbol>@miniTicker` | 精简行情 |
| 深度 | `<symbol>@depth<levels>@<speed>` | 订单簿 |
| 成交 | `<symbol>@aggTrade` | 归集成交 |
| 标记价格 | `<symbol>@markPrice@1s` | 标记价格（含资金费率） |
| 强平 | `<symbol>@forceOrder` | 单币种强制平仓 |
| 全市场清算 | `!forceOrder@arr` | 全市场清算流（级联清算检测） |
| 用户数据 | 通过 listenKey 订阅 | 账户/订单/持仓变化 |

---

## 3. 策略设计

### 3.1 多因子打分体系（5 因子 v1.1）

#### 因子权重分配

| 类别 | 权重 | 包含因子 |
|------|------|----------|
| 趋势因子 | 25% | EMA 排列、价格与 EMA99 关系、ADX |
| 动量因子 | 20% | RSI(14)、MACD 金叉/死叉 |
| 市场结构 | 25% | 主动买卖量比、持仓量变化、清算不对称性 |
| 市场情绪 | 15% | 资金费率、多空比、恐惧贪婪指数、大户/散户背离 |
| 量价因子 | 15% | 成交量与 MA20 比较 |

#### 因子评分规则

**趋势因子（-3 ~ +3 分）：**

| 条件 | 分数 |
|------|------|
| EMA7 > EMA25 > EMA99（多头排列） | +2 |
| EMA7 < EMA25 < EMA99（空头排列） | -2 |
| 价格在 EMA99 上方 | +0.5 |
| 价格在 EMA99 下方 | -0.5 |
| ADX > 25（趋势明确） | +0.5（方向同上） |
| ADX < 20（无趋势） | 0（不交易信号） |

**动量因子（-2 ~ +2 分）：**

| 条件 | 分数 |
|------|------|
| RSI 上穿 50 | +1 |
| RSI 下穿 50 | -1 |
| RSI > 70（超买） | -0.5 |
| RSI < 30（超卖） | +0.5 |
| MACD 金叉（DIF 上穿 DEA） | +1 |
| MACD 死叉（DIF 下穿 DEA） | -1 |

**市场结构因子（-3 ~ +3 分）：**

| 条件 | 分数 |
|------|------|
| 主动买卖比 > 1.3（多头攻击） | +1.5 |
| 主动买卖比 < 0.7（空头攻击） | -1.5 |
| OI↑ + 价格↑ = 新多入场 | +1 |
| OI↑ + 价格↓ = 新空入场 | -1 |
| OI↓ + 价格↑ = 空平推涨（动能不足） | -0.5 |
| OI↓ + 价格↓ = 多头投降（可能见底） | +0.5 |
| 多头清算 >> 空头清算（空头力竭） | +0.5 |
| 空头清算 >> 多头清算（多头力竭） | -0.5 |

**市场情绪因子（-4 ~ +4 分）：**

| 条件 | 分数 |
|------|------|
| 资金费率 > 0.05%（多头拥挤） | -1 |
| 资金费率 < -0.05%（空头拥挤） | +1 |
| 资金费率正常（±0.05%） | 0 |
| 多空比极端偏多（>2.0） | -1 |
| 多空比极端偏空（<0.5） | +1 |
| 恐惧贪婪指数 < 20（极度恐惧） | +1（反向做多） |
| 恐惧贪婪指数 > 80（极度贪婪） | -1（反向做空） |
| 大户做多 + 散户做空 | +1（跟聪明钱） |
| 大户做空 + 散户做多 | -1（跟聪明钱） |
| 期现溢价 > ~0.04%（永续相对指数偏贵） | -0.5（拥挤倾向） |
| 期现溢价 < ~-0.04%（永续相对指数偏便宜） | +0.5 |
| 资金费率较上期上行（多头付费加剧） | -0.3 |
| 资金费率较上期下行 | +0.3 |

> 情绪因子理论最大绝对分随子项略增，打分归一化时 `MAX_SCORES.sentiment = 5.0`（见 `strategy/scorer.py`）。期现溢价来自 `GET /fapi/v1/premiumIndex`；资金费率变化来自最近两期 `fundingRate` 差分。

**量价因子（-1 ~ +1 分）：**

| 条件 | 分数 |
|------|------|
| 成交量 > 1.5x MA20 且价格上涨 | +1 |
| 成交量 > 1.5x MA20 且价格下跌 | -1 |
| 成交量 < 0.5x MA20 | 0（信号无效） |

#### 总分决策

| 总分范围 | 决策 |
|----------|------|
| ≥ +4 分 | 做多 |
| ≤ -4 分 | 做空 |
| -4 ~ +4 | 观望，不交易 |

### 3.2 多时间框架确认

```
4H K线 → 计算所有指标 → 生成主信号（方向 + 强度）
                ↓
1H K线 → 确认入场时机（要求 1H 方向与 4H 一致）
                ↓
         满足条件 → 执行交易
```

### 3.3 币种特殊处理

| 币种 | 杠杆上限 | 信号阈值 | 仓位上限（占总资金） |
|------|----------|----------|----------------------|
| BTC | 5x | ±4 分 | 40% |
| ETH | 5x | ±4 分 | 35% |
| SOL | 3x | ±5 分（更严格） | 25% |

### 3.4 双策略并行（swing / scalp）

| 模式 | 典型主/辅周期 | 说明 |
|------|----------------|------|
| swing（中线） | 如 4h / 1h | 扫描间隔较长，阈值较高 |
| scalp（短线） | 如 15m / 5m | 扫描更密，参数见 `strategy/profile.py` |

- 配置：`binance/config.yaml` 中 `strategies.swing` / `strategies.scalp`（`enabled`、`capital` 等）。
- 编排：`MultiStrategyBot`（`main.py`）同时运行多个 `StrategyInstance`，共享 API 与行情。
- 协调：`PositionCoordinator` 避免不同策略在同一 `symbol` 上同时占用仓位（防对锁）。

### 3.5 多周期确认（实现要点）

- **主周期**与**辅助周期**均调用同一套 `MultiFactorScorer.score(...)`，并传入**相同**的资金费率、市场结构、情绪、期现溢价、资金费率变化等辅助数据；辅助周期仅 K 线序列与「上一根 K 涨跌幅」按**辅周期**计算。
- 主、辅方向不一致且辅周期非 `WAIT` 时，**不新开仓**（减少噪声与反手）。

---

## 4. 风控体系

### 4.1 仓位管理

| 规则 | 参数 |
|------|------|
| 单笔风险 | ≤ 1% 总资金（10U） |
| 最大同时持仓 | 2 个币种 |
| 总仓位上限 | 总资金的 30% |
| 杠杆范围 | 2x - 5x（ATR 动态调整） |

### 4.2 止损止盈

| 规则 | 参数 |
|------|------|
| 止损方式 | 2x ATR(14) 动态止损 |
| 止盈第一目标 | 1.5x 止损距离（1:1.5 盈亏比） |
| 止盈第二目标 | 移动止损（回撤 1x ATR 平仓） |
| 分批止盈 | 可配置比例；scalp 默认首笔全平（`tp1_close_fraction=1.0`）以降低手续费占比 |

### 4.3 手续费与最小名义（费后可持续）

| 规则 | 说明 |
|------|------|
| 最小名义 | `TradingProfile.min_order_notional_usdt`，过小则不开仓 |
| TP1 与手续费 | 预期首笔止盈毛利须 ≥ `min_tp1_profit_fee_mult ×` 预估往返手续费（`fee_assume_round_trip_pct`） |
| 限价入场 | 可选 `use_limit_entry` + GTX，未成交超时可转市价 |

### 4.4 止盈止损：交易所挂单 vs 程序监控

| 层级 | 行为 |
|------|------|
| **计划价格** | `PositionSizer` 按 ATR 与 `tp_ratio` 计算 `stop_loss_price`、`take_profit_price` |
| **交易所** | 开仓后 `OrderExecutor._place_stop_orders` 尝试下 STOP_MARKET / TAKE_PROFIT_MARKET；**测试网可能对部分组合返回 400**，需以日志为准 |
| **程序内** | `StopLossManager` + `PositionMonitor` 按价格与 ATR **持续检查**止损、分批止盈、移动止损；**即使交易所挂单失败，仍有软件风控**（已不再按持仓时长强制平仓） |

**结论**：逻辑上每笔开仓都对应**计算好的止损与止盈（及分批规则）**；交易所侧挂单为**尽力而为**，实盘应核对订单列表；程序侧为**兜底**。

### 4.5 安全机制

| 规则 | 参数 |
|------|------|
| 每日最大亏损 | 5% 总资金（50U），触及停止当日交易 |
| 连续亏损 | 连续 3 笔亏损后冷静 2 小时 |
| 单日最大交易次数 | 10 次 |
| API 异常处理 | 断线自动重连，超过 3 次重连失败则平仓 |
| 极端行情保护 | 5 分钟内波动 > 5% 暂停新开仓 |

---

## 5. 系统架构

```
trading/
├── main.py                # 主程序入口
├── binance/               # 币安模块
│   ├── __init__.py
│   ├── config.py          # 币安配置管理
│   ├── client.py          # 币安 REST API 客户端
│   ├── websocket_client.py # 币安 WebSocket 客户端
│   └── utils.py           # 币安工具函数（签名等）
│
├── indicators/            # 【新增】技术指标库
│   ├── __init__.py
│   ├── moving_average.py  # EMA / SMA
│   ├── oscillators.py     # RSI / MACD
│   ├── trend.py           # ADX / ATR
│   └── volume.py          # 成交量指标
│
├── strategy/              # 【新增】策略引擎
│   ├── __init__.py
│   ├── factors.py         # 因子计算
│   ├── scorer.py          # 多因子打分系统
│   ├── profile.py         # TradingProfile（swing/scalp 参数）
│   └── signal.py          # 信号生成
│
├── risk/                  # 【新增】风控模块
│   ├── __init__.py
│   ├── position.py        # 仓位管理
│   ├── stop_loss.py       # 止损止盈
│   └── guard.py           # 安全守卫（每日限额等）
│
├── engine/                # 【新增】执行引擎
│   ├── __init__.py
│   ├── data_feed.py       # 数据采集（含期现溢价、资金费率变化）
│   ├── executor.py        # 订单执行（市价/限价 GTX、止损止盈挂单）
│   ├── monitor.py         # 持仓监控（logger 输出组合摘要）
│   ├── trade_journal.py   # 交易流水（主存 PostgreSQL，可选 CSV 备份）
│   ├── account_reporter.py # 拉取 income 费后汇总
│   └── exchange_snapshot.py # 持仓+挂单快照日志
│
├── main.py                # 【新增】主程序入口
│
├── docs/                  # 【新增】文档
│   ├── PLAN.md            # 方案文档（本文件）
│   └── DEVELOPMENT.md     # 开发追踪文档
│
└── examples/              # 现有示例目录
    └── ...
```

---

## 6. 数据流

```
    币安 WebSocket                     币安 REST API
   (实时K线/行情)                    (历史K线/资金费率/多空比)
        │                                   │
        ▼                                   ▼
  ┌──────────────────────────────────────────────┐
  │              DataFeed 数据采集层               │
  │  - 维护 BTC/ETH/SOL 的 4H + 1H K线缓存       │
  │  - 每 8 小时更新资金费率                       │
  │  - 定时获取多空比数据                          │
  └───────────────────┬──────────────────────────┘
                      │
                      ▼
  ┌──────────────────────────────────────────────┐
  │            Indicators 指标计算层               │
  │  - 收到新K线 → 增量更新所有指标                │
  │  - EMA(7,25,99) / RSI(14) / MACD / ADX / ATR │
  └───────────────────┬──────────────────────────┘
                      │
                      ▼
  ┌──────────────────────────────────────────────┐
  │           Strategy 策略引擎层                  │
  │  - 各因子独立打分                              │
  │  - 加权汇总 → 生成信号 (LONG / SHORT / WAIT)  │
  │  - 多周期确认 (4H 主 + 1H 辅)                 │
  └───────────────────┬──────────────────────────┘
                      │
                      ▼
  ┌──────────────────────────────────────────────┐
  │             Risk 风控层                        │
  │  - 检查每日亏损限额                            │
  │  - 检查最大持仓数                              │
  │  - 计算仓位大小 (基于 ATR 止损)                │
  │  - 设定止损/止盈价格                           │
  └───────────────────┬──────────────────────────┘
                      │
                      ▼
  ┌──────────────────────────────────────────────┐
  │           Executor 执行层                      │
  │  - 限价单优先，超时未成交转市价单               │
  │  - 自动挂止损止盈单                            │
  │  - 移动止损跟踪                                │
  └───────────────────┬──────────────────────────┘
                      │
                      ▼
  ┌──────────────────────────────────────────────┐
  │           Monitor 监控层                       │
  │  - 持仓状态实时监控                            │
  │  - 交易日志记录                                │
  │  - PnL 统计                                   │
  │  - 异常告警                                    │
  └──────────────────────────────────────────────┘
```

---

## 7. 运行模式

### 7.1 测试网模式（推荐先运行 2 周）

```bash
# 使用币安测试网
BINANCE_TESTNET=true python main.py
```

### 7.2 实盘模式

```bash
# 小资金实盘
BINANCE_TESTNET=false python main.py
```

---

## 8. 可观测性与对账（v1.2）

| 能力 | 位置 / 说明 |
|------|----------------|
| 本地成交流水 | PostgreSQL `trade_journal_events`（主）；可选 `data/trades_journal.csv` 备份（开仓/全平/部分平，含策略名与估算 PnL） |
| 交易所费后盈亏 | `engine/account_reporter.py`：主循环定时拉 `GET /fapi/v1/income`，汇总 REALIZED_PNL + COMMISSION + FUNDING_FEE |
| 成交与流水查询脚本 | `examples/fetch_trade_history.py`（`userTrades` + `income`） |
| 持仓与挂单快照 | `engine/exchange_snapshot.py`：启动 `[启动检查]`、周期 `[周期快照]`（默认 60s）、退出 `[退出检查]` |
| API 扩展 | `get_user_trades`、`get_income_history`、`get_premium_index`（见 `binance/client.py`） |
| Telegram | `engine/telegram_notifier.py`：开仓（市价/限价）、全平、部分平仓时 `sendMessage`（需在 `config.yaml` 配置 Bot） |

---

## 9. 风险声明

- 本系统仅供学习和研究使用
- 加密货币交易存在极高风险，可能导致全部本金亏损
- 历史回测结果不代表未来收益
- 作者不对使用本系统造成的任何损失负责
- 请在充分了解风险后，使用自己能承受损失的资金进行交易
