# 项目目录结构

## im 项目 (IM核心服务)

```
/java/im/
├── im-socket/          # WebSocket 服务
│   └── src/main/java/com/im/
│       ├── cmd/        # 消息命令处理
│       ├── launcher/   # 启动类
│       ├── listener/   # MQ监听
│       ├── player/     # 连接管理
│       └── service/    # 推送服务
├── im-chat/            # 聊天业务
├── im-biz/             # 通用业务
├── im-core/            # 核心网络组件
├── im-domain/          # 领域模型
├── im-dataaccess/      # 数据访问层 (iBatis)
│   └── src/main/resources/
│       └── com/im/dataaccess/sqlmap/
│           ├── wallet/     # 钱包相关
│           ├── user/       # 用户相关
│           ├── group/      # 群组相关
│           └── chat/       # 聊天相关
├── im-common/          # 公共组件
└── im-web/             # Web服务
```

## openchat-wallet 项目 (钱包服务)

```
/java/openchat/openchat-wallet/
├── openchat-wallet-api/        # API定义 (Feign接口)
│   └── src/main/java/com/ochat/wallet/
│       ├── api/                # Feign接口
│       ├── enums/              # 枚举
│       └── pojo/               # DTO
├── openchat-wallet-biz/        # 业务逻辑
│   └── src/main/java/com/ochat/wallet/biz/
│       ├── service/
│       │   └── zhotc/          # ZHOTC对接
│       │       ├── otc/        # API调用
│       │       └── etx/        # 补偿服务
│       └── enums/
├── openchat-wallet-service/    # 服务启动
└── openchat-wallet-inner-service/ # 内部服务
```

## openchat-trade 项目 (交易服务)

```
/java/openchat/openchat-trade/
├── openchat-trade-api/         # API定义
│   └── src/main/java/com/ochat/trade/
│       ├── api/inner/          # 内部接口
│       └── pojo/               # DTO
├── openchat-trade-service/     # 服务实现
│   └── src/main/java/com/ochat/trade/
│       ├── biz/                # 业务逻辑
│       │   ├── CreateBuyOrderBiz.java
│       │   ├── CreateSellOrderBiz.java
│       │   ├── BuyOrderBiz.java
│       │   └── SellOrderBiz.java
│       ├── controller/         # 控制器
│       ├── entity/             # 实体
│       ├── mapper/             # MyBatis Mapper
│       ├── service/
│       │   └── ephandle/       # 资金系统回调处理
│       │       ├── buy/        # 买单处理
│       │       └── sell/       # 卖单处理
│       └── enums/
└── src/main/resources/mapper/  # XML映射
```

## openchat-redpacket 项目 (红包服务)

```
/java/openchat/openchat-redpacket/
├── openchat-redpacket-api/     # API定义
├── openchat-redpacket-biz/     # 公共业务
│   └── src/main/java/com/ochat/redpacket/biz/
│       ├── pojo/entity/        # 实体
│       ├── service/            # 服务
│       └── enums/              # 枚举
├── openchat-redpacket-game-service/  # 红包游戏
│   └── src/main/java/com/ochat/redpacket/game/
│       ├── biz/
│       │   ├── JoinGameBiz.java         # 参与游戏
│       │   ├── GameFinishedSettlement.java # 结算
│       │   └── SendRedPacketBiz.java    # 发红包
│       ├── controller/
│       └── mq/                 # MQ消费者
└── openchat-redpacket-bomb/    # 炸弹红包
```

## im-robot 项目 (机器人API)

```
/java/im-robot/
├── im-robot-api/               # API服务
│   └── src/main/java/com/im/robot/api/
│       ├── controller/
│       │   ├── WalletController.java     # 钱包接口
│       │   ├── RedPacketController.java  # 红包接口
│       │   ├── UserController.java       # 用户接口
│       │   └── GroupController.java      # 群组接口
│       ├── service/            # 业务服务
│       ├── interceptor/        # 拦截器(签名验证)
│       └── annotation/         # 注解(@Login/@Sign)
├── im-robot-common/            # 公共模块
└── im-robot-share/             # 共享DTO
```

## otc 项目 (管理后台)

```
/java/otc/
├── otc-admin/                  # 管理后台服务
├── otc-biz/                    # 业务逻辑
├── otc-api/                    # API接口
└── otc-domain/
    └── db/                     # 数据库脚本
        ├── v6.4.4.sql          # 最新版本
        ├── trade.sql           # 交易相关
        └── game.sql            # 游戏相关
```

## 关键文件定位

| 功能 | 文件位置 |
|------|----------|
| ZHOTC API调用 | `openchat-wallet-biz/.../zhotc/otc/ZhOtcWalletApi.java` |
| 钱包Feign接口 | `openchat-wallet-api/.../api/ZhOtcWalletApi.java` |
| 交易订单实体 | `openchat-trade-service/.../entity/Order.java` |
| WebSocket启动 | `im-socket/.../launcher/ImWebSocketBootstrap.java` |
| 消息ID协议 | `im-socket/.../message/MessageID.java` |
| 红包游戏结算 | `openchat-redpacket-game-service/.../biz/GameFinishedSettlement.java` |
