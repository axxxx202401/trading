# 代码目录结构说明

当前仓库以 **单入口 `main.py` + 按域分包** 组织；已移除根目录 OKX 遗留文件，避免与 `binance/` 混淆。

## 顶层

| 路径 | 职责 |
|------|------|
| `main.py` | 进程入口（环境变量、日志初始化、Web/独立机器人分支） |
| `engine/multi_strategy_bot.py` | 多策略机器人主循环、对账、Telegram、成长/DB 自适应 |
| `engine/strategy_instance.py` | 单策略实例：扫描、打分、开仓、补仓 |
| `engine/bot_runtime.py` | `load_bot_runtime` / `run_standalone_bot` |
| `engine/logging_bootstrap.py` | 根日志与 `binance.fapi` 细日志 |
| `binance/` | 唯一交易所接入：配置、REST、WebSocket、签名工具 |
| `strategy/` | 因子、打分、profile、动态止盈、**策略成长** |
| `engine/` | 行情聚合、下单、监控、流水、Telegram、对账 |
| `risk/` | 仓位、止损止盈、风控守卫 |
| `indicators/` | 技术指标（纯函数，无 IO） |
| `utils/` | 与交易所无关的纯函数工具（如持仓键 `pos_key`，供 `engine`/`risk` 引用） |
| `config/` | 环境加载、`telegram_env` 等与进程配置相关的轻量模块 |
| `llm/` | oMLX 客户端、解说、学习日志、每日 LoRA 调度 |
| `examples/` | 可运行示例与复盘脚本（见 `examples/README.md`） |
| `scripts/` | Shell：LoRA 训练/合并、oMLX 热重载、launchd 示例 |
| `data/` | 运行时数据（日志、流水、LoRA）；**勿提交密钥** |
| `docs/` | 文档中心 |

## 为何不拆 `services/`、`core/` 等

现有规模下 **按域分包** 已足够清晰；再拆一层会增加跳转成本。若未来回测引擎、Web 服务独立成进程，再拆 `backtest/`、`api/` 等更合适。

## 配置与密钥

- 业务配置：`binance/config.yaml`（或 `BinanceConfig` 查找路径）
- 环境变量可覆盖部分项（见各模块 README）
