# 实体字段说明

## Order 实体 (tr_order)

### 基础信息

| 字段 | 类型 | 说明 |
|------|------|------|
| orderId | String | 订单ID (主键) |
| epOrderNo | String | 资金系统订单号 |
| uid | Long | 用户ID |
| otcMemberId | Long | ZHOTC会员ID |

### 金额相关

| 字段 | 类型 | 说明 |
|------|------|------|
| amount | BigDecimal | 币种金额 |
| coinName | String | 币种名称 (C/USDT/ETH/BTC/TRX) |
| lawCurrency | String | 法币名称 (CNY) |
| lawAmount | BigDecimal | 法币金额 |
| feeRate | BigDecimal | 手续费费率 |
| fee | BigDecimal | 手续费 |
| rate | BigDecimal | 汇率 |
| cashbackAmount | BigDecimal | 返现金额 |

### 交易数量

| 字段 | 类型 | 说明 |
|------|------|------|
| tradedAmount | BigDecimal | 已完成的交易币种金额 |
| tradingAmount | BigDecimal | 交易中的币种金额 |
| remainTradeAmount | BigDecimal | 剩余的交易币种金额 |
| minTradeAmount | BigDecimal | 交易最小金额 |

### 状态相关

| 字段 | 类型 | 说明 |
|------|------|------|
| orderType | Integer | 订单类型：1买;2卖 |
| orderStatus | Integer | 订单状态 |
| accountTypeJson | String | 账户类型集合 "[1,2,3]" |

### 时间相关

| 字段 | 类型 | 说明 |
|------|------|------|
| publishTime | LocalDateTime | 上架时间 |
| removedTime | LocalDateTime | 下架时间 |
| automaticCloseExpireTime | LocalDateTime | 自动关闭超期时间 |
| epCompletionTime | LocalDateTime | 订单完成时间 |
| createTime | LocalDateTime | 创建时间 |
| updateTime | LocalDateTime | 更新时间 |

### 取消相关

| 字段 | 类型 | 说明 |
|------|------|------|
| cancelReason | String | 取消原因 |
| cancelReasonType | Integer | 取消原因类型 0:系统取消;1:手动取消 |

---

## Trade 实体 (tr_trade)

### 基础信息

| 字段 | 类型 | 说明 |
|------|------|------|
| tradeId | String | 交易ID (主键) |
| orderId | String | 关联广告订单ID |
| epOrderNo | String | 资金系统订单号 |
| uid | Long | APP下单用户ID |
| refOrderId | String | 对手主单号 |
| otcMemberId | Long | ZHOTC商户用户ID |

### 资金系统关联

| 字段 | 类型 | 说明 |
|------|------|------|
| epRefMchId | Integer | 资金关联商户ID |
| epRefMchOrderNo | String | 资金关联商户订单号 |
| epTradeStatus | Integer | 资金交易状态 |
| epCompletionTime | LocalDateTime | 资金完成时间 |

### 金额相关

| 字段 | 类型 | 说明 |
|------|------|------|
| orderType | Integer | 订单类型 1:买;2:卖 |
| coinName | String | 币种名称 |
| amount | BigDecimal | 币种金额 |
| legalAmount | BigDecimal | 法币金额 |
| currency | String | 法币名称 |
| rate | BigDecimal | 汇率 |
| fee | BigDecimal | 手续费 |
| feeRate | BigDecimal | 手续费率 |
| cashbackAmount | BigDecimal | 返现金额 |

### 支付信息 (加密存储)

| 字段 | 类型 | 说明 | 注解 |
|------|------|------|------|
| accountType | Integer | 账户类型 1:银行卡;2:微信;3:支付宝 | - |
| accountNo | String | 银行卡号 | @AloneCrypt |
| accountName | String | 账户名 | @AloneCrypt |
| bankCode | String | 银行代码 | - |
| bankName | String | 银行名称 | - |
| branchBankName | String | 支行名称 | - |
| qrUrl | String | 二维码URL | @AloneCrypt |
| checkEmail | String | 需要发送凭证的邮箱 | @AloneCrypt |

### 状态相关

| 字段 | 类型 | 说明 |
|------|------|------|
| tradeStatus | Integer | 交易状态 |
| takeOffParam | String | 起跳参数 (加密) |
| settleDateType | Integer | 交易结算日期类型 |
| uiType | Integer | -1无效，1当前页面转账，0起跳三方页面 |
| urlType | Integer | -1无效，1:H5，2:文件地址 |
| alipayShowFlag | Integer | 支付宝展示标识 |

### 时间相关

| 字段 | 类型 | 说明 |
|------|------|------|
| confirmTimeout | Long | 订单确认超时时间 |
| sellerExpireTime | LocalDateTime | 卖家确认超时时间 |
| confirmedTime | LocalDateTime | 确认时间 |
| coinFinishedTime | LocalDateTime | 虚拟币交易完成时间 |
| forceReleaseCoinTime | LocalDateTime | 强制放币时间 |
| releaseCoinTimeout | LocalDateTime | 放币超时时间 |
| appealTimeout | LocalDateTime | 申述超时时间 |
| cancelTime | LocalDateTime | 取消时间 |
| createTime | LocalDateTime | 创建时间 |
| updateTime | LocalDateTime | 更新时间 |

### 凭证相关

| 字段 | 类型 | 说明 |
|------|------|------|
| payVoucherUrl | String | 支付流水凭证URL (加密) |
| disputeFileUrl | String | 争议文件URL (加密) |

### 取消相关

| 字段 | 类型 | 说明 |
|------|------|------|
| cancelReasonType | Integer | 取消原因类型 0:系统取消;1:手动取消 |
| cancelReason | String | 取消原因 |
