# ZHOTC API 完整文档

## 配置项

```yaml
zhOtc:
  id: xxx          # 商户ID
  appSecret: xxx   # 签名密钥
  url: xxx         # API地址
  callback: xxx    # 回调地址
  error:
    maxRetry: 5    # 最大重试次数
```

## API 接口清单

| 接口路径 | 方法 | 说明 |
|----------|------|------|
| `/api/merchant/addMember` | POST | 创建商户会员 |
| `/api/order/withraw` | POST | 提现 |
| `/api/order/getTransferOrderV3` | POST | 查询转账订单 |
| `/api/member/queryBalance` | POST | 查询余额 |
| `/api/member/listBalanceByIds` | POST | 批量查询余额 |
| `/api/member/frozeAmount` | POST | 冻结金额 |
| `/api/member/unfrozeAmount` | POST | 解冻金额 |
| `/api/member/frozeTransferAmount` | POST | 冻结转账 |
| `/api/member/adjustMemberAmount` | POST | 会员调账 |
| `/api/member/queryMemberAccountFlow` | POST | 查询账户流水 |
| `/api/member/isInnerMember` | POST | 是否内部地址 |
| `/api/member/deregist` | POST | 注销会员 |
| `/api/merchant/queryMchFee` | POST | 查询手续费 |
| `/api/order/querywithrawAmountLimit` | POST | 查询提现限额 |
| `/api/member/exchange` | POST | 汇兑 |

## 核心接口详解

### 1. 冻结金额 (frozeAmount)

**请求参数**:
```json
{
  "mchId": "商户ID",
  "reqTime": 1234567890,
  "memberId": 123456,
  "frozenBalance": "100.00",
  "currencyType": 1,
  "remark": "订单号",
  "type": 1,
  "sign": "签名"
}
```

**currencyType 币种类型**:
- 1: TRC20-USDT
- 2: ERC20-USDT
- 3: 平台币C
- 4: TRX
- 5: ETH
- 6: BTC

**返回**:
```json
{
  "code": 200,
  "data": {
    "memberId": 123456,
    "flowNo": "冻结流水号",
    "sign": "签名"
  }
}
```

### 2. 解冻金额 (unfrozeAmount)

**请求参数**:
```json
{
  "mchId": "商户ID",
  "reqTime": 1234567890,
  "memberId": 123456,
  "unFrozenBalance": "100.00",
  "currencyType": 1,
  "remark": "订单号",
  "type": 1,
  "frozeFlowNo": "冻结流水号",
  "sign": "签名"
}
```

**注意**: `frozeFlowNo` 必须是之前冻结返回的流水号

### 3. 会员调账 (adjustMemberAmount)

**请求参数**:
```json
{
  "mchId": "商户ID",
  "reqTime": 1234567890,
  "memberId": 123456,
  "amount": "100.00",
  "isUp": true,
  "currencyType": 1,
  "remark": "订单号",
  "adjustType": 1,
  "fee": "1.00",
  "flowNo": "冻结流水号(扣手续费时)",
  "cashbackType": 0,
  "sign": "签名"
}
```

**isUp 参数**:
- `true`: 向上调整，给会员加币
- `false`: 向下调整，从冻结余额扣币

**adjustType 调账类型**:
- 1: 普通调账
- 2: 红包领取
- 3: 转账
- ...

### 4. 冻结转账 (frozeTransferAmount)

**请求参数**:
```json
{
  "mchId": "商户ID",
  "reqTime": 1234567890,
  "memberId": 123456,
  "amount": "100.00",
  "toMemberId": 789012,
  "currencyType": 1,
  "allowRepeat": false,
  "flowNo": "冻结流水号",
  "remark": "备注",
  "type": 1,
  "sign": "签名"
}
```

**说明**: 从 memberId 的冻结余额转给 toMemberId

### 5. 查询余额 (queryBalance)

**请求参数**:
```json
{
  "mchId": "商户ID",
  "reqTime": 1234567890,
  "memberId": 123456,
  "sign": "签名"
}
```

**返回**:
```json
{
  "code": 200,
  "data": {
    "memberId": 123456,
    "amount": "100.00",       // USDT
    "seBalance": "50.00",     // 平台币C
    "trxBalance": "10.00",    // TRX
    "ethBalance": "1.00",     // ETH
    "btcBalance": "0.01",     // BTC
    "sign": "签名"
  }
}
```

## 签名机制

### 请求签名生成

```java
// 1. 参数按 key 排序
TreeMap<String, Object> params = new TreeMap<>();
params.put("mchId", mchId);
params.put("reqTime", System.currentTimeMillis());
// ... 其他参数

// 2. 拼接字符串
StringBuilder sb = new StringBuilder();
for (Entry<String, Object> entry : params.entrySet()) {
    if (entry.getValue() != null && !"".equals(entry.getValue())) {
        sb.append("&").append(entry.getKey()).append("=").append(entry.getValue());
    }
}
sb.deleteCharAt(0); // 删除第一个 &

// 3. 追加密钥
sb.append("&key=").append(appSecret);

// 4. MD5 并大写
String sign = MD5.create().digestHex(sb.toString()).toUpperCase();
```

### 响应签名验证

```java
// 1. 从 data 中取出 sign
String responseSign = data.remove("sign");

// 2. 对 data 重新签名
String calculatedSign = generateSign(data, appSecret);

// 3. 比较签名
return calculatedSign.equals(responseSign);
```

## 错误码

| 错误码 | 说明 |
|--------|------|
| 200 | 成功 |
| 400 | 参数错误 |
| 401 | 签名错误 |
| 500 | 系统错误 |
| 10001 | 余额不足 |
| 10002 | 会员不存在 |
| 10003 | 冻结流水不存在 |
