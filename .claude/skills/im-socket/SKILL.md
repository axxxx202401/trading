---
name: im-socket
description: IM WebSocket通讯开发指南。当需要处理消息发送、推送、协议解析、Socket连接管理、在线状态时使用。涵盖 im-socket 项目。适用场景：消息推送开发、协议扩展、连接问题排查、消息丢失排查。
license: Internal Use Only
---

# IM 通讯系统 (im-socket)

## 项目结构

```
im-socket/src/main/java/com/im/
├── cmd/              # 消息命令处理
├── launcher/         # 启动类
├── listener/         # MQ监听
├── player/           # 连接管理
├── service/          # 推送服务
├── message/          # 消息协议
└── mq/               # 消息队列
```

## 核心组件

| 组件 | 说明 |
|------|------|
| ImWebSocketBootstrap | WebSocket 启动类 |
| WSServer | WebSocket 服务器 |
| CommandContext | 命令上下文注册 |
| ChatPlayer | 用户连接对象 |
| PushSocketService | 推送服务 |

## 消息协议 (MessageID)

### 客户端 → 服务端

| ID | 名称 | 说明 | 处理类 |
|----|------|------|--------|
| 19901 | hearBeat | 心跳 | HearBeatMessageCmd |
| 19902 | receiveServerToClient | 消息回执 | ReceiveServerToClientCmd |
| 10001 | login | 登录 | LoginCmd |
| 10002 | loginOut | 登出 | LoginOutCmd |
| 10101 | sendOneToOne | 私聊 | SendOneToOneMessageCmd |
| 10105 | sendRecall | 撤回私聊 | SendRecallOneToOneMessageCmd |
| 10106 | sendReceipt | 已读回执 | SendReceiptMessageCmd |
| 10201 | sendGroup | 群聊 | SendGroupMessageCmd |
| 10205 | sendRecallGroup | 撤回群聊 | SendRecallGroupMessageCmd |
| 10210 | receiveGroupEventReceipt | 群事件回执 | ReceiveGroupEventReceiptMessageCmd |
| 10501 | receiveKeyPairMessage | 密钥变化 | ReceiveKeyPairMessageCmd |
| 4101 | webSendChannelMessage | 频道消息 | SendChannelMessageCmd |
| 4102 | webSendRecallChannelMessage | 撤回频道 | SendRecallChannelMessageCmd |
| 4103 | webSendReadChannelMessage | 已读频道 | SendReadChannelMessageCmd |

### 服务端 → 客户端

| ID | 名称 | 说明 |
|----|------|------|
| 29999 | errrMessage | 系统错误 |
| 29901 | hearBeat | 心跳响应 |
| 20001 | login | 登录响应 |
| 20002 | loginOut | 登出响应 |
| 20003 | loginKickOut | 强制下线 |
| 20101 | sendOneToOne | 私聊发送响应 |
| 20102 | receive | 接收私聊 |
| 20103 | pushRecall | 推送撤回 |
| 20201 | sendGroup | 群聊发送响应 |
| 20202 | receiveGroup | 接收群聊 |
| 20301 | pushFriendRecordMessage | 好友消息 |
| 20401 | pushGroupReqNum | 群请求数量 |
| 20501 | pushKeyPairChange | 密钥变化 |
| 20601 | PushUserOnOrOffLineMessage | 上下线 |
| 20701 | pushGroupEventMessage | 群事件 |

## 私聊消息处理流程

```java
// SendOneToOneMessageCmd.exec()
1. 解析请求 (IMWEB.OneToOneMessageReq)
2. 验证检查:
   - 对方是否被封号 (bf_banned)
   - 是否被拉黑 (BlackListRepository)
   - 是否为好友 (ContactsRepository)
   - 对方是否已注销 (bf_cancel)
3. 生成消息ID (PersonalMessageCache.getIncrPersonalMessageId)
4. 发送响应给发送者 (MessageID.ServerToClient.sendOneToOne)
5. 通过 RocketMQ 推送给 APP
6. 通过 WebSocket 推送给接收者 (PushSocketService.sendPersonalMessage)
7. 特殊消息处理 (套图/动画游戏)
8. 机器人消息转发
```

## 推送服务

```java
// PushSocketService
sendPersonalMessage(uid, message)  // 推送私聊
sendGroupMessage(groupId, message) // 推送群聊
postToBotMessage(user, botUid, content, msgId) // 推送到机器人
```

## RocketMQ Topic

| Topic | 说明 |
|-------|------|
| REPEATER_PERSONAL_MESSAGE_PUSH_APP | 私聊消息推送APP |
| REPEATER_GROUP_MESSAGE_PUSH_APP | 群聊消息推送APP |
| OPEN_CHAT_CHAT_FAKE_MESSAGE_LOG | 隐藏消息日志 |

## 定时任务

| 任务 | 间隔 | 说明 |
|------|------|------|
| HBJob | 20秒 | 心跳检测 |
| GroupMsgRiskConfigsJob | 5分钟 | 群消息风控配置刷新 |

## 连接管理

```java
// ChatPlayer - 用户连接对象
player.getPlayerId()    // 获取用户ID
player.getSession()     // 获取连接会话
player.send(message)    // 发送消息

// PlayerFactory - 连接工厂
getPlayer(uid)          // 获取用户连接
removePlayer(uid)       // 移除用户连接
```

## 消息发送工具

```java
// MessageUtil
MessageUtil.getMessageAndSend(
    messageId,      // 消息类型ID
    content,        // 消息内容 (byte[])
    null,           // 附加数据
    session         // 连接会话
);
```

## 问题排查

### 消息未推送
1. 检查用户是否在线 (PlayerFactory.getPlayer)
2. 检查消息是否发送成功 (发送响应)
3. 检查 RocketMQ 消费是否正常
4. 查看推送日志

### 消息重复
1. 检查消息ID生成
2. 检查 PersonalMessageCache 重复判断
3. 检查 MQ 消费幂等

### 连接断开
1. 检查心跳是否正常
2. 检查网络状况
3. 查看 HBJob 日志

## 详细参考

- [消息协议详解](references/message-protocol.md)
- [命令处理类说明](references/cmd-handlers.md)
