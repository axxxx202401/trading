# 命令处理类说明

## 命令注册

```java
// ImWebSocketBootstrap.init()
context.registerCmd(MessageID.ClientToServer.hearBeat, HearBeatMessageCmd.class);
context.registerCmd(MessageID.ClientToServer.login, LoginCmd.class);
context.registerCmd(MessageID.ClientToServer.loginOut, LoginOutCmd.class);
context.registerCmd(MessageID.ClientToServer.sendOneToOne, SendOneToOneMessageCmd.class);
// ...
```

## 核心命令类

### LoginCmd - 登录处理

```java
// 职责: 处理用户登录
// 流程:
1. 解析登录请求 (token, 设备信息)
2. 验证 token
3. 检查用户状态 (封号/注销)
4. 创建 ChatPlayer 对象
5. 注册到 PlayerFactory
6. 返回登录成功响应
7. 如果有其他设备在线，发送踢出消息
```

### LoginOutCmd - 登出处理

```java
// 职责: 处理用户登出
// 流程:
1. 获取当前 player
2. 从 PlayerFactory 移除
3. 清理相关缓存
4. 返回登出响应
```

### SendOneToOneMessageCmd - 私聊消息

```java
// 职责: 处理私聊消息发送
// 核心逻辑:
@Override
protected void exec(ChatPlayer player, IMessage iMessage) {
    // 1. 解析请求
    IMWEB.OneToOneMessageReq req = parseFrom(iMessage);
    long sendUid = player.getPlayerId();
    long receiveUid = req.getReceiveUid();
    
    // 2. 验证检查
    checkBanned(receiveUid);        // 对方是否被封
    checkBlackList(receiveUid, sendUid);  // 是否被拉黑
    checkFriend(receiveUid, sendUid);     // 是否是好友
    checkCancel(receiveUid);        // 对方是否注销
    
    // 3. 生成消息ID (防重复)
    long messageId = PersonalMessageCache.getIncrPersonalMessageId();
    
    // 4. 发送响应给发送者
    sendResponse(player, flag, receiveUid, messageId);
    
    // 5. 推送给 APP (通过 MQ)
    RepeaterPcMessageUtil.repeaterMessageToApp(topic, receiveUid, message);
    
    // 6. 推送给接收者 (WebSocket)
    PushSocketService.sendPersonalMessage(receiveUid, message);
    
    // 7. 特殊消息处理
    if (msgType == setImage) sendImages(...);
    if (msgType == animatedGame) sendAnimatedGame(...);
    
    // 8. 机器人消息转发
    checkBotAndSendMsg(message, messageId);
}
```

### SendGroupMessageCmd - 群聊消息

```java
// 职责: 处理群聊消息发送
// 核心逻辑:
1. 解析请求
2. 验证群是否存在
3. 验证发送者是否是群成员
4. 检查群禁言状态
5. 检查用户禁言状态
6. 生成消息ID
7. 发送响应给发送者
8. 推送给群内所有成员 (分批推送)
9. 消息持久化
```

### HearBeatMessageCmd - 心跳处理

```java
// 职责: 处理心跳消息
// 流程:
1. 更新 player 最后活跃时间
2. 返回心跳响应
```

### SendRecallOneToOneMessageCmd - 撤回私聊

```java
// 职责: 处理私聊消息撤回
// 流程:
1. 验证是否是自己发的消息
2. 验证是否在撤回时间内
3. 标记消息为已撤回
4. 推送撤回通知给对方
```

### SendReceiptMessageCmd - 已读回执

```java
// 职责: 处理已读回执
// 流程:
1. 更新消息已读状态
2. 推送已读回执给发送者
```

## 基类说明

### BaseChatQueuedCommand

```java
// 所有聊天命令的基类
// 特点: 消息按顺序排队处理，保证消息顺序性
public abstract class BaseChatQueuedCommand<T extends ChatPlayer> {
    protected abstract void exec(T player, IMessage iMessage);
}
```

## MQ 监听器

### MessagePushListener

```java
// 监听消息推送 Topic
// 职责: 接收 MQ 消息，通过 WebSocket 推送给用户
@RocketMQMessageListener(topic = "REPEATER_PERSONAL_MESSAGE_PUSH_APP")
public class MessagePushListener {
    public void onMessage(MessageExt msg) {
        // 解析消息
        // 找到目标用户的连接
        // 推送消息
    }
}
```

### UserPcLoginOutEventPushListener

```java
// 监听用户登出事件
// 职责: 同步踢出其他设备
```
