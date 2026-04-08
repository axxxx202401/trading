# 数据库表结构详解

## im_wallet 库 (钱包)

### user_coin - 用户币种余额
```sql
uid         BIGINT       -- 用户ID
coin_id     INT          -- 币种ID
symbol      VARCHAR(20)  -- 币种符号 (C/USDT/ETH/BTC/TRX)
coin        DECIMAL(38,18) -- 余额
status      INT          -- 状态
create_time TIMESTAMP
update_time TIMESTAMP
```

### user_coin_record - 账变流水
```sql
id          BIGINT       -- 主键
uid         BIGINT       -- 用户ID
coin_name   VARCHAR      -- 币种
amount      DECIMAL      -- 变动金额
balance     DECIMAL      -- 变动后余额
type        INT          -- 账变类型
order_no    VARCHAR      -- 关联订单号
remark      VARCHAR      -- 备注
create_time TIMESTAMP
```

### base_fee - 手续费配置
```sql
coin_name   VARCHAR      -- 币种
scenes_type INT          -- 场景类型
fee_rate    DECIMAL      -- 费率
```

### red_packet_template - 红包模板
```sql
id              VARCHAR      -- 红包ID
red_packet_type SMALLINT     -- 类型(1普通/2拼手气/3指定/4游戏)
total_amount    DECIMAL      -- 总金额
volume          INT          -- 红包个数
issuer          BIGINT       -- 发送者UID
coin_name       VARCHAR      -- 币种
group_id        BIGINT       -- 群ID
deadline        TIMESTAMP    -- 过期时间
surplus_count   INT          -- 剩余个数
```

### red_packet - 红包领取记录
```sql
id          VARCHAR      -- 记录ID
template_id VARCHAR      -- 模板ID
owner       BIGINT       -- 领取者UID
amount      DECIMAL      -- 领取金额
issuer      BIGINT       -- 发送者UID
status      SMALLINT     -- 状态(0未领/1已领/2已退)
lucky       TINYINT      -- 是否手气最佳
claim_time  TIMESTAMP    -- 领取时间
```

---

## ochat_otc_trade 库 (交易)

### tr_order - 广告订单(挂单)
```sql
order_id        VARCHAR      -- 订单ID
ep_order_no     VARCHAR      -- 资金系统订单号
uid             BIGINT       -- 用户ID
otc_member_id   BIGINT       -- ZHOTC会员ID
amount          DECIMAL      -- 币种金额
coin_name       VARCHAR      -- 币种名称
law_currency    VARCHAR      -- 法币名称
law_amount      DECIMAL      -- 法币金额
fee_rate        DECIMAL      -- 手续费率
fee             DECIMAL      -- 手续费
order_type      INT          -- 订单类型(1买/2卖)
rate            DECIMAL      -- 汇率
order_status    INT          -- 状态(10已上架/20已下架/30已关闭/40已完成)
account_type_json VARCHAR    -- 支付方式JSON [1,2,3]
publish_time    TIMESTAMP    -- 上架时间
```

### tr_trade - 交易记录(子单)
```sql
trade_id            VARCHAR      -- 交易ID
order_id            VARCHAR      -- 关联广告订单ID
ep_order_no         VARCHAR      -- 资金系统订单号
uid                 BIGINT       -- APP用户ID
ref_order_id        VARCHAR      -- 对手主单号
otc_member_id       BIGINT       -- ZHOTC会员ID
ep_ref_mch_id       INT          -- 资金关联商户ID
ep_ref_mch_order_no VARCHAR      -- 资金关联商户订单号
order_type          INT          -- 1:买 2:卖
coin_name           VARCHAR      -- 币种
amount              DECIMAL      -- 金额
legal_amount        DECIMAL      -- 法币金额
ep_trade_status     INT          -- 资金交易状态
trade_status        INT          -- 交易状态
account_type        INT          -- 账户类型(1银行卡/2微信/3支付宝)
account_no          VARCHAR      -- 银行卡号(加密)
account_name        VARCHAR      -- 账户名(加密)
```

**交易状态 (trade_status)**:
- 0: 已提交
- 7: 待确认
- 30: 待付款
- 40: 已付款
- 50: 待放币
- 55: 放币中
- 60: 申诉中
- 80: 已取消
- 90: 已完成

---

## im_user 库 (用户)

### user - 用户表
```sql
uid         BIGINT       -- 用户ID
nickname    VARCHAR      -- 昵称
avatar      VARCHAR      -- 头像
phone       VARCHAR      -- 手机号(加密)
status      INT          -- 状态
bf_banned   TINYINT      -- 是否封号
bf_cancel   TINYINT      -- 是否注销
create_time TIMESTAMP
```

### account - 账号表
```sql
uid         BIGINT       -- 用户ID
account     VARCHAR      -- 账号
password    VARCHAR      -- 密码(加密)
```

---

## im_group 库 (群组)

### groups - 群组表
```sql
group_id    BIGINT       -- 群ID
name        VARCHAR      -- 群名称
owner_uid   BIGINT       -- 群主UID
member_count INT         -- 成员数
status      INT          -- 状态
create_time TIMESTAMP
```

### group_member - 群成员
```sql
group_id    BIGINT       -- 群ID
uid         BIGINT       -- 用户ID
role        INT          -- 角色(0普通/1管理员/2群主)
join_time   TIMESTAMP    -- 加入时间
```

---

## im_chat 库 (聊天)

### chat_message - 私聊消息
```sql
msg_id      BIGINT       -- 消息ID
send_uid    BIGINT       -- 发送者
receive_uid BIGINT       -- 接收者
msg_type    INT          -- 消息类型
content     BLOB         -- 内容(加密)
send_time   TIMESTAMP
```

### chat_group_message - 群聊消息
```sql
msg_id      BIGINT       -- 消息ID
group_id    BIGINT       -- 群ID
send_uid    BIGINT       -- 发送者
msg_type    INT          -- 消息类型
content     BLOB         -- 内容(加密)
send_time   TIMESTAMP
```

---

## im_otc 库 (OTC配置)

### global_switch - 全局开关
```sql
id          BIGINT
code        VARCHAR      -- 开关代码
config_value INT         -- 值
switch_name VARCHAR      -- 名称
on_off      INT          -- 开关状态
```

### global_config - 全局配置
```sql
code        VARCHAR      -- 配置代码
config_value VARCHAR     -- 配置值
config_name VARCHAR      -- 名称
```
