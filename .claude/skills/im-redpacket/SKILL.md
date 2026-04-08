---
name: im-redpacket
description: 红包系统开发指南。当需要处理红包发送、领取、退回、红包游戏结算、群红包账户时使用。涵盖 openchat-redpacket 项目。适用场景：红包功能开发、游戏结算问题、红包状态排查、资金流转调试。
license: Internal Use Only
---

# 红包系统 (openchat-redpacket)

## 红包类型

| red_packet_type | 类型 | 说明 |
|-----------------|------|------|
| 1 | 普通红包 | 固定金额，每人一份 |
| 2 | 拼手气红包 | 随机金额分配 |
| 3 | 指定红包 | 指定用户领取 |
| 4 | 红包游戏 | 雷红包等游戏玩法 |

## 核心数据表

| 表名 | 库 | 说明 |
|------|-----|------|
| red_packet_template | im_wallet | 红包模板 (发送记录) |
| red_packet | im_wallet | 红包领取记录 |
| red_packet_cover | im_wallet | 红包封面 |
| red_packet_limit | im_wallet | 红包限额 |
| game | - | 游戏记录 |
| game_freeze | - | 游戏冻结记录 |

## 红包状态

```
status (red_packet 表):
- 0: 未领取
- 1: 已领取
- 2: 已过期退回
```

## 项目模块

```
openchat-redpacket/
├── openchat-redpacket-api/          # API定义
├── openchat-redpacket-biz/          # 公共业务
├── openchat-redpacket-game-service/ # 红包游戏
└── openchat-redpacket-bomb/         # 炸弹红包
```

## 发红包流程

```
1. 用户发红包请求
2. 检查余额是否充足
3. 调用 ZHOTC 冻结余额 (frozenBalance)
   - 返回 frozeFlowNo
4. 创建 red_packet_template 记录
5. 发送红包消息到群
```

## 领红包流程

```
1. 用户点击领取
2. 检查红包状态 (是否过期/已领完)
3. 计算领取金额 (拼手气随机算法)
4. 调用 ZHOTC 冻结转账 (frozenTransferAmount)
   - 从发送者冻结余额转给领取者
5. 创建 red_packet 记录 (status=1)
6. 更新 template.surplus_count
7. 检查是否领完 → 结束或继续
```

## 红包退回流程

```
1. 定时任务扫描过期红包
2. 找到未领完的 template
3. 计算剩余金额
4. 调用 ZHOTC 解冻 (unfrozenBalance)
5. 创建退回的 red_packet 记录 (status=2)
```

## 红包游戏流程

### 参与游戏 (JoinGameBiz.join)

```
1. 获取分布式锁 (防止重复抢包)
2. 验证游戏状态
3. 验证用户是否已参与
4. 调用钱包冻结用户余额
5. 创建 GameFreeze 记录
6. 抢红包
7. 检查游戏是否结束 → 触发结算
```

### 游戏结算 (GameFinishedSettlement.settle)

```
1. 获取游戏信息和所有冻结记录
2. 计算中雷者和赢家
3. 执行资金转账:
   - 中雷者 → frozenTransferAmount → 赢家
   - 计算并扣除手续费
4. 解冻所有参与者余额
5. 推送结算消息
6. 清理游戏缓存
```

## 核心业务类

| 类 | 位置 | 职责 |
|----|------|------|
| SendRedPacketBiz | game/biz/ | 发送红包 |
| JoinGameBiz | game/biz/ | 参与游戏 |
| GameFinishedSettlement | game/biz/ | 游戏结算 |
| StartGameBiz | game/biz/ | 开始游戏 |
| StatisticsBiz | game/biz/ | 统计业务 |

## MQ 消息

| Publisher | 说明 |
|-----------|------|
| FreezeFailPublisher | 冻结失败重试 |
| RollbackUnfreezeFailPublisher | 解冻回滚重试 |
| GamePublisher | 游戏结果推送 |

## 问题排查

### 红包发送失败
1. 检查用户余额
2. 查 ZHOTC 冻结是否成功
3. 查 zh_otc_error_log 错误日志

### 红包领取失败
1. 检查红包状态 (是否过期)
2. 检查 surplus_count
3. 查 frozenTransferAmount 是否成功

### 游戏结算异常
1. 查 game 表状态
2. 查 game_freeze 所有参与者
3. 检查结算任务是否执行

## 详细参考

- [红包表结构](references/redpacket-tables.md)
- [游戏结算逻辑](references/game-settlement.md)
