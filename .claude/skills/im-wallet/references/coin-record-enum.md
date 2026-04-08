# 账变类型枚举

## CoinRecordEnum (账变类型)

| 值 | 名称 | 说明 |
|----|------|------|
| 1 | RECHARGE | 充值 |
| 2 | WITHDRAW | 提现 |
| 3 | TRANSFER_OUT | 转账出 |
| 4 | TRANSFER_IN | 转账入 |
| 5 | RED_PACKET_SEND | 红包发送 |
| 6 | RED_PACKET_RECEIVE | 红包领取 |
| 7 | RED_PACKET_RETURN | 红包退回 |
| 8 | FREEZE | 冻结 |
| 9 | UNFREEZE | 解冻 |
| 10 | FEE | 手续费 |
| 11 | ACTIVITY_REWARD | 活动奖励 |
| 12 | TRADE_BUY | 交易买入 |
| 13 | TRADE_SELL | 交易卖出 |

## WalletOperateEnum (钱包操作类型)

| 枚举值 | 说明 |
|--------|------|
| RECHARGE | 充值 |
| WITHDRAW | 提现 |
| TRANSFER | 转账 |
| RED_PACKET | 红包 |
| TRADE | 交易 |
| GAME | 游戏 |
| ACTIVITY | 活动 |

## FreezeWalletOperateEnum (冻结操作类型)

| 枚举值 | 说明 |
|--------|------|
| RED_PACKET | 红包冻结 |
| TRANSFER | 转账冻结 |
| TRADE | 交易冻结 |
| GAME | 游戏冻结 |

## UnfreezeWalletOperateEnum (解冻操作类型)

| 枚举值 | 说明 |
|--------|------|
| RED_PACKET_RETURN | 红包退回解冻 |
| TRANSFER_RETURN | 转账退回解冻 |
| TRADE_CANCEL | 交易取消解冻 |
| GAME_EXIT | 游戏退出解冻 |

## AdjustWalletOperateEnum (调账操作类型)

| 枚举值 | 说明 |
|--------|------|
| RED_PACKET_RECEIVE | 红包领取调账 |
| TRANSFER_RECEIVE | 转账收款调账 |
| TRADE_COMPLETE | 交易完成调账 |
| GAME_WIN | 游戏赢钱调账 |
| GAME_LOSE | 游戏输钱调账 |
| ACTIVITY_REWARD | 活动发奖调账 |

## ZhOtcOperateType (ZHOTC操作类型)

```java
public enum ZhOtcOperateType {
    ORDER,          // 普通订单
    RED_PACKET,     // 红包
    TRANSFER,       // 转账
    GAME,           // 游戏
    ACTIVITY,       // 活动
    EXCHANGE;       // 汇兑
    
    // 每种类型对应不同的 ZHOTC 流水类型
    AccountFlowTypeEnum getFrozeFlowTypeEnum();
    AccountFlowTypeEnum getUnFrozeFlowTypeEnum();
    AccountFlowTypeEnum getReceiveTypeEnum();
}
```

## BaseFeeTradeSceneEnum (手续费场景)

| 值 | 场景 | 说明 |
|----|------|------|
| 15 | TRADE_AREA_BUY | 交易区买币 |
| 80 | OTC_BUY | OTC买币 |
| 81 | OTC_SELL | OTC卖币 |
| 82 | RED_PACKET | 红包 |
| 83 | TRANSFER | 转账 |
| 180 | TRADE_AREA_AD | 交易区广告 |
