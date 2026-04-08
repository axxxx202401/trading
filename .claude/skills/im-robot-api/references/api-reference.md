# API 接口详情

## 钱包接口

### 查询用户余额

```http
POST /wallet/balance
Authorization: Bearer {token}

Request:
{
    "uid": 123456,        // 要查询的用户ID
    "coinName": "C"       // 币种 (可选)
}

Response:
{
    "code": 0,
    "data": {
        "uid": 123456,
        "balances": [
            {"coinName": "C", "balance": "100.00"},
            {"coinName": "USDT", "balance": "50.00"}
        ]
    }
}
```

### 转账出

```http
POST /wallet/transferOut
Authorization: Bearer {token}

Request:
{
    "uid": 123456,           // 转出用户ID
    "receiveUid": 789012,    // 收款用户ID
    "amount": "100.00",      // 金额
    "coinName": "C",         // 币种
    "groupId": 111222,       // 群ID (群内转账)
    "remark": "转账备注",     // 备注
    "truthTransfer": true,   // 是否真实转账
    "timestamp": 1234567890, // 时间戳
    "sign": "签名"           // 签名
}

Response:
{
    "code": 0,
    "data": "transfer_no_123456"  // 转账单号
}
```

### 转账入 (收款)

```http
POST /wallet/transferIn
Authorization: Bearer {token}

Request:
{
    "transferNo": "transfer_no_123456"  // 转账单号
}

Response:
{
    "code": 0,
    "data": true
}
```

### 转账退款

```http
POST /wallet/returnTransfer
Authorization: Bearer {token}

Request:
{
    "transferNo": "transfer_no_123456"  // 转账单号
}

Response:
{
    "code": 0,
    "data": true
}
```

## 红包接口

### 发红包

```http
POST /redPacket/fill
Authorization: Bearer {token}

Request:
{
    "issuer": 123456,         // 发送者UID
    "groupId": 111222,        // 群ID
    "totalAmount": "100.00",  // 总金额
    "volume": 10,             // 红包个数
    "coinName": "C",          // 币种
    "redPacketType": 2,       // 类型 (1普通/2拼手气/3指定)
    "luckyWord": "恭喜发财",   // 祝福语
    "onlyFor": null,          // 指定领取人 (指定红包)
    "timestamp": 1234567890,
    "sign": "签名"
}

Response:
{
    "code": 0,
    "data": "red_packet_id_123456"  // 红包ID
}
```

### 红包领取状态查询

```http
POST /redPacket/claimStatus
Authorization: Bearer {token}

Request:
{
    "templateId": "red_packet_id_123456"  // 红包ID
}

Response:
{
    "code": 0,
    "data": {
        "templateId": "red_packet_id_123456",
        "totalAmount": "100.00",
        "claimedAmount": "80.00",
        "totalCount": 10,
        "claimedCount": 8,
        "status": 1,  // 0未完/1已领完/2已过期
        "records": [
            {"uid": 111, "amount": "10.00", "claimTime": "2024-01-01 12:00:00"},
            // ...
        ]
    }
}
```

### 查询红包订单

```http
POST /redPacket/getRedPacketOrder
Authorization: Bearer {token}

Request:
{
    "botRedPacketNo": "red_packet_id_123456"  // 红包ID
}

Response:
{
    "code": 0,
    "data": {
        "id": "red_packet_id_123456",
        "issuer": 123456,
        "groupId": 111222,
        "totalAmount": "100.00",
        "volume": 10,
        "surplusCount": 2,
        "coinName": "C",
        "redPacketType": 2,
        "createTime": "2024-01-01 12:00:00",
        "deadline": "2024-01-02 12:00:00"
    }
}
```

### 设置特殊号

```http
POST /redPacket/redPacketUserWhiteCreate
Authorization: Bearer {token}

Request:
{
    "groupId": 111222,
    "tuoUid": 123456,       // 托号
    "cwUid": 789012,        // 财务号
    "qiangBaoUid": 111111   // 抢包号
}

Response:
{
    "code": 0,
    "data": true
}
```

## 用户接口

### 获取用户信息

```http
POST /user/getUserInfo
Authorization: Bearer {token}

Request:
{
    "uid": 123456
}

Response:
{
    "code": 0,
    "data": {
        "uid": 123456,
        "nickname": "用户昵称",
        "avatar": "头像URL",
        "status": 1
    }
}
```

## 群组接口

### 获取机器人群列表

```http
GET /group/list
Authorization: Bearer {token}

Response:
{
    "code": 0,
    "data": [
        {
            "groupId": 111222,
            "name": "群名称",
            "memberCount": 100,
            "ownerUid": 123456
        }
    ]
}
```

### 获取群成员列表

```http
POST /group/members
Authorization: Bearer {token}

Request:
{
    "groupId": 111222,
    "page": 1,
    "pageSize": 20
}

Response:
{
    "code": 0,
    "data": {
        "total": 100,
        "list": [
            {"uid": 111, "nickname": "成员1", "role": 0},
            {"uid": 222, "nickname": "成员2", "role": 1}
        ]
    }
}
```

## 错误码

| 错误码 | 说明 |
|--------|------|
| 0 | 成功 |
| 401 | 未授权 |
| 403 | 签名错误 |
| 10001 | 参数错误 |
| 10002 | 用户不存在 |
| 10003 | 余额不足 |
| 10004 | 红包不存在 |
| 10005 | 红包已过期 |
| 10006 | 已经领取过 |
| 10007 | 转账单不存在 |
| 10008 | 群不存在 |
| 10009 | 不是群成员 |
