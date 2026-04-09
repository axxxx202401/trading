# 快速上手（币安）

## 0. 一键安装（推荐）

本机需已装 **Python 3.10+**、**Node/npm**；另需 **PostgreSQL**（见 `web/.env.example`）。在项目根执行：

```bash
bash scripts/install.sh
```

会创建 `.venv`、安装 `requirements-dev.txt`、构建 `web/frontend/dist`，并在缺失时从 `*.example` 复制 `web/.env` 与 `binance/config.yaml`。说明与 Windows/WSL 见 [docs/INSTALL.md](docs/INSTALL.md)。

## 1. 环境

建议使用 **Python 3.12**（与 MLX/LoRA 更兼容；3.10+ 亦可）。

```bash
cd /path/to/trading
python3.12 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -U pip
# 跑控制台 + 机器人：一条命令即可（含 requests、FastAPI、SQLAlchemy 等）
pip install -r requirements-web.txt
# 若还要 pytest / ruff：pip install -r requirements-dev.txt
```

根目录 `requirements.txt` 已 `-r requirements-web.txt`；开发/CI 推荐 `requirements-dev.txt`。

## 2. 配置

1. 在 `binance/` 下准备 `config.yaml`（可参考 `binance/config.yaml.example` 结构）。
2. 填入 **测试网** 或 **正式网** API；`testnet: true` 时若需主网拉增强数据，配置 `mainnet_api_key` / `mainnet_secret_key` 与 `extra_data_from_mainnet: true`。

## 3. 运行

配置 `web/.env`（`DATABASE_URL`、`WEB_PANEL_SECRET`）后，在项目根执行：

```bash
bash scripts/start_web.sh
```

浏览器访问控制台（端口见 `web/.env`）。  
日志：`trading.log`；API 细日志：`data/fapi_trace.log`。

## 4. 复盘

交易流水**以 PostgreSQL 为主**（`trade_journal_events`，需配置 `DATABASE_URL`）。默认不从 CSV 分析。

```bash
python3 examples/analyze_journal.py --by-symbol --by-reason
```

详见 [docs/TRADE_JOURNAL_DB.md](docs/TRADE_JOURNAL_DB.md)。

## 5. 环境自检与历史信号扫描

```bash
python3 scripts/check_env.py
python3 scripts/check_env.py --strict   # 顺带测 PostgreSQL
python3 examples/signal_scan.py --symbol ETHUSDT --interval 4h --days 30
```

## 6. 进一步阅读

- [docs/USER_GUIDE.md](docs/USER_GUIDE.md) — 完整使用说明  
- [docs/PRODUCT.md](docs/PRODUCT.md) — 产品能力边界  
