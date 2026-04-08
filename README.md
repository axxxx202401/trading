# 币安 U 本位合约 · 多策略自动交易

基于 **币安 USDT-M 永续** 的多因子打分 + 风控执行引擎，支持 **中线 swing** 与 **短线 scalp** 并行；可选本地 **oMLX + LoRA** 做信号解说与学习样本沉淀。

> **重要**：任何自动化交易都有亏损风险；本项目**不保证盈利**，请以测试网或小资金验证后再扩大规模。

## 文档索引

| 文档 | 说明 |
|------|------|
| [docs/README.md](docs/README.md) | 文档中心与阅读顺序 |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | 安装、配置、运行、复盘 |
| [docs/PRODUCT.md](docs/PRODUCT.md) | 产品定位、能力与非目标 |
| [docs/PLAN.md](docs/PLAN.md) | 技术方案与架构 |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | 模块与开发进度 |
| [docs/ROADMAP.md](docs/ROADMAP.md) | 后续迭代计划 |
| [docs/STRUCTURE.md](docs/STRUCTURE.md) | 目录结构说明 |
| [docs/SECURITY.md](docs/SECURITY.md) | 密钥、API 权限与部署安全 |
| [docs/TRADE_JOURNAL_DB.md](docs/TRADE_JOURNAL_DB.md) | 交易流水 PostgreSQL 主存储与迁移 |
| [docs/WEB_PANEL_DEV.md](docs/WEB_PANEL_DEV.md) | Web 控制台开发设计（Vue / PG / Redis / LLM） |
| [docs/LLM_LOCAL.md](docs/LLM_LOCAL.md) | 本地 LLM / LoRA / oMLX |
| [QUICKSTART.md](QUICKSTART.md) | 最短路径上手 |

## 目录结构（摘要）

```
trading/
├── main.py              # 进程入口（日志、Web/独立机器人）；核心逻辑在 engine/
├── binance/             # 币安 REST / WS / 配置（config.yaml）
├── strategy/            # 多因子、profile、动态止盈、策略成长
├── engine/              # 行情、下单、监控、流水、Telegram
├── risk/                # 仓位、止损止盈、风控守卫
├── indicators/          # 技术指标
├── llm/                   # oMLX 解说、学习日志、每日 LoRA 调度
├── examples/             # 币安示例与分析脚本
├── scripts/              # LoRA 训练/合并、热重载、launchd 示例
└── data/                 # 流水、日志、LoRA 数据（勿提交密钥）
```

## 快速开始

```bash
cd /path/to/trading
pip install -r requirements-dev.txt
# 复制并编辑 binance/config.yaml、web/.env（密钥勿提交仓库；分层见 docs/CONFIGURATION.md）
bash scripts/start_web.sh
```

详见 [docs/USER_GUIDE.md](docs/USER_GUIDE.md)。面板说明见 [web/README.md](web/README.md) 与 [docs/WEB_PANEL_DEV.md](docs/WEB_PANEL_DEV.md)。

## 依赖

- `requirements.txt`：`-r requirements-web.txt`（与默认启动方式一致）
- `requirements-web.txt`：Web 控制台 + 机器人同进程依赖
- `requirements-dev.txt`：开发（含 `requirements-web` + `pytest`、`ruff`）；**与 CI 一致**，推荐本地与 CI 均用此文件安装  
- `requirements-llm.txt`：本地 LoRA / 训练（可选）

配置分层说明见 [docs/CONFIGURATION.md](docs/CONFIGURATION.md)。

## 许可证

自用项目；第三方库遵循各自许可证。
