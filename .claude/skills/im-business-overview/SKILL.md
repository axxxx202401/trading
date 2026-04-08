---
name: im-business-overview
description: IM业务系统全景概览。当需要了解业务架构、项目结构、数据库设计、核心业务流程，或不确定从哪个模块入手时使用。可快速定位到具体业务领域和相关 skill。适用场景：新人了解系统、问题排查定位、跨模块功能开发。
license: Internal Use Only
---

# IM 业务系统全景

## 系统架构概览

```
┌─────────────────────────────────────────────────────────────────┐
│                         客户端层                                  │
│     APP (iOS/Android)  │  Web  │  机器人API  │  管理后台          │
└────────────────────────────────┬────────────────────────────────┘
                                 │
┌────────────────────────────────┴────────────────────────────────┐
│                         网关层                                    │
│              Nginx + Spring Cloud Gateway                        │
└────────────────────────────────┬────────────────────────────────┘
                                 │
┌────────────────────────────────┴────────────────────────────────┐
│                        业务服务层                                 │
├─────────────┬─────────────┬─────────────┬─────────────┬─────────┤
│  im-socket  │  openchat-  │  openchat-  │  openchat-  │   im-   │
│  (IM通讯)   │   wallet    │    trade    │  redpacket  │  robot  │
│             │  (钱包)     │   (交易)    │   (红包)    │ (机器人)│
└─────────────┴──────┬──────┴──────┬──────┴──────┬──────┴─────────┘
                     │             │             │
┌────────────────────┴─────────────┴─────────────┴────────────────┐
│                       外部系统                                    │
│                 ZHOTC (虚拟币钱包)  │  资金系统 (C2C)             │
└─────────────────────────────────────────────────────────────────┘
```

## 项目代码仓库

| 项目 | 路径 | 说明 |
|------|------|------|
| im | `/java/im` | IM核心服务 (Socket/用户/群组/消息) |
| openchat-wallet | `/java/openchat/openchat-wallet` | 钱包服务 |
| openchat-trade | `/java/openchat/openchat-trade` | C2C交易服务 |
| openchat-redpacket | `/java/openchat/openchat-redpacket` | 红包服务 |
| im-robot | `/java/im-robot` | 机器人开放API |
| otc | `/java/otc` | OTC管理后台 |

## 数据库清单

| 库名 | 说明 | 核心表 |
|------|------|--------|
| im_wallet | 钱包库 | user_coin, user_coin_record, base_fee |
| im_user | 用户库 | user, account |
| im_group | 群组库 | groups, group_member |
| im_chat | 聊天库 | chat_message, chat_group_message |
| im_otc | OTC配置库 | global_switch, global_config, t_menu |
| ochat_otc_trade | 交易库 | tr_order, tr_trade |

## 核心业务领域

### 1. 钱包系统 → `im-wallet` skill
- 用户余额管理
- 账变流水记录
- 冻结/解冻/调账
- ZHOTC API 对接

### 2. 交易系统 → `im-trade` skill
- C2C 买卖币
- 广告挂单管理
- 交易状态流转
- 资金系统对接

### 3. 红包系统 → `im-redpacket` skill
- 红包发送/领取/退回
- 拼手气/指定红包
- 红包游戏结算
- 群红包账户

### 4. IM 通讯 → `im-socket` skill
- WebSocket 消息协议
- 私聊/群聊/频道
- 消息推送机制
- 在线状态管理

### 5. 机器人 API → `im-robot-api` skill
- 开放 API 接口
- 签名验证机制
- 三方系统集成

## 资金流转核心链路

```
用户发起操作
    │
    ├─ 发红包 ──→ 冻结余额 ──→ 被领取(调账) / 过期(解冻退回)
    │
    ├─ 买币 ────→ 创建交易 ──→ 付款 ──→ 卖家放币 ──→ 调账到账
    │
    ├─ 卖币 ────→ 冻结币 ──→ 匹配买家 ──→ 确认收款 ──→ 放币调账
    │
    └─ 转账 ────→ 冻结 ──→ 对方收款(调账) / 退回(解冻)
```

## 快速定位指南

| 我想... | 查看 |
|---------|------|
| 了解用户余额相关 | `im-wallet` skill |
| 排查交易订单问题 | `im-trade` skill |
| 开发红包功能 | `im-redpacket` skill |
| 处理消息推送 | `im-socket` skill |
| 对接机器人API | `im-robot-api` skill |
| 查看完整数据库表结构 | [database-schema.md](references/database-schema.md) |
| 查看项目目录结构 | [project-structure.md](references/project-structure.md) |

## 技术栈

- **后端框架**: Spring Boot 3.x + Spring Cloud
- **数据访问**: iBatis (im项目) / MyBatis-Plus (openchat项目)
- **消息队列**: RocketMQ
- **缓存**: Redis + Redisson
- **通讯协议**: WebSocket + Protobuf
- **HTTP客户端**: OkHttp / RestTemplate / Feign
