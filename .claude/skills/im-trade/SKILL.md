---
name: im-trade
description: C2C交易系统开发指南。当需要处理买卖币订单、广告挂单管理、交易状态流转、资金系统对接、支付回调处理时使用。涵盖 openchat-trade 项目。适用场景：交易订单问题排查、状态流转开发、对账问题、资金系统集成。
license: Internal Use Only
---

# 交易系统 (openchat-trade)

## 核心概念

### 双表模型

```
tr_order (广告单/挂单)
    │
    ├── 一个卖家发布一个广告
    │
    └── 可被多个买家匹配，产生多条 tr_trade

tr_trade (交易单/子单)
    │
    └── 一笔实际的买卖交易
```

## 核心数据表

| 表名 | 说明 | 主键 |
|------|------|------|
| tr_order | 广告订单(挂单) | order_id |
| tr_trade | 交易记录(子单) | trade_id |
| tr_order_payment | 订单支付方式 | - |

## 订单状态流转

### 广告订单 (order_status)

```
10:已上架 ──┬──→ 20:已下架 ──→ 30:已关闭
            │
            └──→ 35:已完成(部分成交)
            │
            └──→ 40:已完成(全部成交)
```

### 交易订单 (trade_status)

```
0:已提交 → 7:待确认 → 30:待付款 → 40:已付款 → 50:待放币 → 55:放币中 → 90:已完成
                │                      │                        │
                └──→ 80:已取消 ←───────┴───────→ 60:申诉中 ←────┘
```

## 核心业务类

| 类名 | 位置 | 职责 |
|------|------|------|
| CreateBuyOrderBiz | biz/ | 创建买单 |
| CreateSellOrderBiz | biz/ | 创建卖单 |
| BuyOrderBiz | biz/ | 买单业务处理 |
| SellOrderBiz | biz/ | 卖单业务处理 |
| BuyTradeSucHandler | service/ephandle/buy/ | 买单成功处理 |
| SellTradeCancelHandler | service/ephandle/sell/ | 卖单取消处理 |

## 买币流程

```
1. 买家浏览卖家广告 (tr_order)
2. 买家下单 → CreateBuyOrderBiz.create()
   - 创建 tr_trade 记录
   - 状态: 0(已提交) → 7(待确认) → 30(待付款)
3. 买家付款 → 上传凭证 → trade_status = 40(已付款)
4. 卖家确认收款 → 放币 → trade_status = 50(待放币)
5. 资金系统回调 → BuyTradeSucHandler
   - trade_status = 90(已完成)
   - 调用钱包调账
```

## 卖币流程

```
1. 卖家发布广告 → CreateSellOrderBiz.create()
   - 创建 tr_order 记录
   - 冻结卖家币
   - order_status = 10(已上架)
2. 买家匹配下单 → 创建 tr_trade
3. 买家付款 → 卖家确认 → 放币
4. 交易完成 → 更新 tr_order 剩余数量
```

## 资金系统对接

### 关键字段

```java
// Trade 表中的资金系统字段
String epOrderNo;         // 资金系统订单号
Integer epRefMchId;       // 资金关联商户ID
String epRefMchOrderNo;   // 资金关联商户订单号
Integer epTradeStatus;    // 资金交易状态
LocalDateTime epCompletionTime; // 资金完成时间
```

### 资金交易状态 (epTradeStatus)

**存款状态**:
- 0: 创建
- 1: 支付中
- 2: 支付成功
- 3: 支付失败
- 4: 存方待确认
- 5: 存方已确认
- 6: 冻结中
- 7: 被锁定
- 8: 取消

**取款状态**:
- 0: 创建
- 1: 出款中
- 2: 出款成功
- 3: 出款失败
- 4: 待出款方确认
- 5: 已确认
- 6: 冻结中
- 7: 被锁定
- 8: 取消

## 支付方式

| account_type | 说明 |
|--------------|------|
| 1 | 银行卡 |
| 2 | 微信 |
| 3 | 支付宝 |
| 10 | QQ支付 |
| 11 | 数字人民币 |

## 支付回调处理

### 回调入口

```
CallbackController → PaymentCallbackInterceptor → 具体Handler
```

### Handler 清单

| Handler | 场景 |
|---------|------|
| BuyTradeSucHandler | 买单成功 |
| BuyTradeAppealHandler | 买单申诉 |
| SellTradeCancelHandler | 卖单取消 |
| SellTradeAppealHandler | 卖单申诉 |
| MatchSellOrderHandler | 匹配卖单 |

## 问题排查

### 订单状态不对
1. 查 tr_trade.trade_status 当前状态
2. 查 tr_trade.ep_trade_status 资金状态
3. 对比两边状态是否一致

### 资金未到账
1. 检查资金回调是否成功
2. 查看 ephandle 日志
3. 检查钱包调账是否成功

### 广告数量不对
1. tr_order.amount (总数量)
2. tr_order.traded_amount (已成交)
3. tr_order.trading_amount (交易中)
4. tr_order.remain_trade_amount (剩余)

## 详细参考

- [交易状态流转详解](references/trade-status-flow.md)
- [实体字段说明](references/entity-fields.md)
