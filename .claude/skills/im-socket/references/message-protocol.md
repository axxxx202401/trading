# 消息协议详解

## 协议格式

使用 Protobuf 序列化，消息结构定义在 `im-domain` 模块。

### 基础消息结构

```protobuf
// IMWEB.proto
message OneToOneMessageReq {
    int64 flag = 1;                    // 客户端标识
    OneToOneMessage oneToOneMessage = 2;
}

message OneToOneMessage {
    int64 msgId = 1;           // 消息ID
    int64 sendUid = 2;         // 发送者UID
    int64 receiveUid = 3;      // 接收者UID
    MessageType msgType = 4;   // 消息类型
    bytes content = 5;         // 消息内容
    int64 sendTime = 6;        // 发送时间
    UserBase sendUser = 7;     // 发送者信息
    int32 snapchatTime = 8;    // 阅后即焚时间
    int32 edit = 9;            // 编辑状态
    bool isHide = 10;          // 是否隐藏
}
```

## 消息类型 (MessageType)

```protobuf
enum MessageType {
    text = 0;           // 文本
    image = 1;          // 图片
    voice = 2;          // 语音
    video = 3;          // 视频
    file = 4;           // 文件
    location = 5;       // 位置
    card = 6;           // 名片
    redPacket = 7;      // 红包
    transfer = 8;       // 转账
    system = 9;         // 系统消息
    recall = 10;        // 撤回
    notice = 11;        // 通知
    setImage = 12;      // 套图
    animatedGame = 13;  // 动画游戏
}
```

## 响应消息结构

```protobuf
message OneToOneMessageResp {
    int64 flag = 1;        // 客户端标识
    int64 receiveUid = 2;  // 接收者UID
    int64 msgId = 3;       // 消息ID
    int32 snapchatTime = 4;// 阅后即焚时间
    int64 sentOverTime = 5;// 发送完成时间
}
```

## 群聊消息结构

```protobuf
message GroupMessageReq {
    int64 flag = 1;
    GroupMessage groupMessage = 2;
}

message GroupMessage {
    int64 msgId = 1;
    int64 groupId = 2;      // 群ID
    int64 sendUid = 3;
    MessageType msgType = 4;
    bytes content = 5;
    int64 sendTime = 6;
    UserBase sendUser = 7;
    repeated int64 atUids = 8;  // @的用户
    int32 edit = 9;
}
```

## 频道消息结构

```protobuf
message ChannelMessageReq {
    int64 flag = 1;
    ChannelMessage channelMessage = 2;
}

message ChannelMessage {
    int64 msgId = 1;
    int64 channelId = 2;    // 频道ID
    int64 sendUid = 3;
    MessageType msgType = 4;
    bytes content = 5;
    int64 sendTime = 6;
}
```

## 错误消息

```protobuf
message ErrorMessage {
    int32 code = 1;      // 错误码
    string msg = 2;      // 错误信息
    int32 msgType = 3;   // 触发消息类型
    int64 flag = 4;      // 客户端标识
    int64 targetId = 5;  // 目标ID
}
```

## 常用错误码 (MessageCode)

| 错误码 | 说明 |
|--------|------|
| SEND_MSG_IS_BANNED | 对方已被封号 |
| BE_BLACK_USER | 被对方拉黑 |
| NOT_BE_FRIEND | 不是好友关系 |
| BE_BF_CANCEL | 对方已注销 |
| GROUP_NOT_EXIST | 群不存在 |
| NOT_GROUP_MEMBER | 不是群成员 |
| GROUP_MUTED | 群已禁言 |
| USER_MUTED | 用户被禁言 |
