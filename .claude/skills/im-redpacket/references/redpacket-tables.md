# 红包表结构

## red_packet_template - 红包模板

| 字段 | 类型 | 说明 |
|------|------|------|
| id | VARCHAR | 红包ID (主键) |
| red_packet_type | SMALLINT | 类型 (1普通/2拼手气/3指定/4游戏) |
| total_amount | DECIMAL | 总金额 |
| min_threshold | DECIMAL | 最小阈值 |
| max_threshold | DECIMAL | 最大阈值 |
| lucky_word | VARCHAR | 祝福语 |
| red_packet_cover | INT | 封面ID |
| volume | INT | 红包个数 |
| issuer | BIGINT | 发送者UID |
| rate | DECIMAL | 汇率 |
| cny_amount | DECIMAL | 人民币金额 |
| deadline | TIMESTAMP | 过期时间 |
| only_for | BIGINT | 指定领取人 (指定红包) |
| lucky_packet | VARCHAR | 手气最佳包ID |
| coin_name | VARCHAR | 币种 |
| group_id | BIGINT | 群ID |
| surplus_count | INT | 剩余个数 |
| template_no | VARCHAR | 模板编号 |
| create_time | TIMESTAMP | 创建时间 |

## red_packet - 红包领取记录

| 字段 | 类型 | 说明 |
|------|------|------|
| id | VARCHAR | 记录ID (主键) |
| template_id | VARCHAR | 模板ID (关联 red_packet_template.id) |
| owner | BIGINT | 领取者UID |
| amount | DECIMAL | 领取金额 |
| issuer | BIGINT | 发送者UID |
| only_for | BIGINT | 指定领取人 |
| status | SMALLINT | 状态 (0未领/1已领/2已退) |
| category | INT | 分类 |
| lucky | TINYINT | 是否手气最佳 |
| group_id | BIGINT | 群ID |
| coin_name | VARCHAR | 币种 |
| rate | DECIMAL | 汇率 |
| cny_amount | DECIMAL | 人民币金额 |
| claim_time | TIMESTAMP | 领取时间 |
| deadline | TIMESTAMP | 过期时间 |
| create_date | TIMESTAMP | 创建时间 |

## game - 游戏记录

| 字段 | 类型 | 说明 |
|------|------|------|
| id | BIGINT | 游戏ID |
| template_id | VARCHAR | 红包模板ID |
| group_id | BIGINT | 群ID |
| status | INT | 游戏状态 |
| winner_uid | BIGINT | 赢家UID |
| thunder_number | INT | 雷号 |
| create_time | TIMESTAMP | 创建时间 |
| finish_time | TIMESTAMP | 结束时间 |

## game_freeze - 游戏冻结记录

| 字段 | 类型 | 说明 |
|------|------|------|
| id | BIGINT | 主键 |
| game_id | BIGINT | 游戏ID |
| uid | BIGINT | 用户ID |
| amount | DECIMAL | 冻结金额 |
| red_packet_id | VARCHAR | 红包ID |
| grab_amount | DECIMAL | 抢到金额 |
| is_thunder | TINYINT | 是否中雷 |
| flow_no | VARCHAR | 冻结流水号 |
| status | INT | 状态 |
| create_time | TIMESTAMP | 创建时间 |

## red_packet_cover - 红包封面

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INT | 封面ID |
| name | VARCHAR | 封面名称 |
| url | VARCHAR | 封面图片URL |
| status | INT | 状态 |

## red_packet_limit - 红包限额

| 字段 | 类型 | 说明 |
|------|------|------|
| id | BIGINT | 主键 |
| coin_name | VARCHAR | 币种 |
| min_amount | DECIMAL | 最小金额 |
| max_amount | DECIMAL | 最大金额 |
| max_count | INT | 最大个数 |
| type | INT | 红包类型 |
