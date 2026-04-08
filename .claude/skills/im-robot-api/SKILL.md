---
name: im-robot-api
description: 机器人开放API开发指南。当需要开发机器人接口、对接三方系统调用、处理签名验证、开发钱包/红包/用户/群组API时使用。涵盖 im-robot 项目。适用场景：机器人功能开发、API接口调试、签名问题排查、三方集成。
license: Internal Use Only
---

# 机器人 API (im-robot)

## 项目结构

```
im-robot/
├── im-robot-api/        # API服务
├── im-robot-common/     # 公共模块
└── im-robot-share/      # 共享DTO
```

## API 模块分类

| 模块 | 路径 | 说明 |
|------|------|------|
| 钱包 | /wallet | 余额查询、转账 |
| 红包 | /redPacket | 发红包、抢红包 |
| 用户 | /user | 用户信息 |
| 群组 | /group | 群组管理 |
| Token | /token | 登录认证 |

## 钱包 API (/wallet)

| 接口 | 方法 | 说明 | 注解 |
|------|------|------|------|
| /balance | POST | 查询用户余额 | @Login |
| /batchBalance | POST | 批量查询余额 | @Login |
| /transferOut | POST | 转账出 | @Login @Sign |
| /transferOutV2 | POST | 转账出V2 | @Login @Sign |
| /transferIn | POST | 转账入(收款) | @Login |
| /returnTransfer | POST | 转账退款 | @Login |
| /listChatTransfer | POST | 查询转账列表 | @Login |
| /getChatTransferInStatus | POST | 查询收款状态 | @Login |
| /getTransferLimit | GET | 查询出款限额 | @Login |

## 红包 API (/redPacket)

| 接口 | 方法 | 说明 | 注解 |
|------|------|------|------|
| /fill | POST | 发红包 | @Login @Sign |
| /claimStatus | POST | 红包领取状态查询 | @Login |
| /getRedPacketOrder | POST | 查询红包订单 | @Login |
| /redPacketUserWhiteCreate | POST | 设置特殊号(托/财务/抢包号) | @Login |
| /redPacketUserWhiteEdit | POST | 修改特殊号 | @Login |
| /redPacketUserWhiteInfo | POST | 查看特殊号信息 | @Login |
| /receive | POST | 托号抢包 | @Login @Sign |
| /checkReceiveKey | POST | 托号抢红包反查 | @OtcSign |

## 安全注解

### @Login

```java
// 需要登录验证
// 验证 Authorization Header 中的 token
// 从 token 中提取 botUid
```

### @Sign

```java
// 需要签名验证
// 用于涉及资金操作的接口
// 签名算法见下方
```

### @OtcSign

```java
// OTC 系统签名验证
// 用于 OTC 系统回调接口
```

## 签名验证流程

```java
// SignRequestBodyAdvice
1. 获取请求体 JSON
2. 提取 timestamp 和 sign 字段
3. 验证 timestamp 是否在有效期内 (5分钟)
4. 计算签名: MD5(body + appSecret + timestamp)
5. 比较签名是否一致
```

## 认证流程

```java
// AuthorizationInterceptor
1. 从 Header 获取 Authorization: Bearer {token}
2. 解析 token 获取 botUid
3. 验证 token 有效性
4. 将 botUid 存入 request attribute
```

## Controller 基类

```java
// BaseController
public class BaseController {
    // 获取当前登录的机器人UID
    protected Long getBotUid() {
        return (Long) request.getAttribute("botUid");
    }
}
```

## 核心业务流程

### 转账流程

```
1. 调用 /wallet/transferOut
2. 验证发送者余额
3. 调用 ZHOTC 冻结余额
4. 创建转账记录 (user_chat_transfer)
5. 发送转账消息
6. 对方调用 /wallet/transferIn 收款
   → 调用 ZHOTC frozenTransferAmount
7. 或者调用 /wallet/returnTransfer 退款
   → 调用 ZHOTC unfrozenBalance
```

### 发红包流程

```
1. 调用 /redPacket/fill
2. 验证发送者余额
3. 调用 ZHOTC 冻结余额
4. 创建红包模板 (red_packet_template)
5. 发送红包消息到群
6. 用户领取 → 调用 frozenTransferAmount
7. 过期 → 调用 unfrozenBalance 退回
```

## 拦截器

| 拦截器 | 说明 |
|--------|------|
| AuthorizationInterceptor | 授权验证 |
| AuthorizationAccountInterceptor | 账户授权 |
| OtcServiceSignInterceptor | OTC签名验证 |
| FeignClientInterceptor | Feign调用拦截 |

## 机器人UID范围

```java
// 机器人UID在特定范围内
ROBOT_UID_MIN = 100000000L;
ROBOT_UID_MAX = 200000000L;

// 判断是否是机器人
boolean isBot = uid >= ROBOT_UID_MIN && uid <= ROBOT_UID_MAX;
```

## 问题排查

### 签名错误
1. 检查 timestamp 是否过期 (5分钟)
2. 检查 appSecret 是否正确
3. 检查签名算法是否一致
4. 注意 body 顺序是否一致

### 授权失败
1. 检查 token 格式 (Bearer {token})
2. 检查 token 是否过期
3. 检查机器人是否已绑定

### 余额不足
1. 查询机器人绑定的用户余额
2. 检查是否有冻结金额

## 详细参考

- [API接口详情](references/api-reference.md)
- [签名算法说明](references/sign-algorithm.md)
