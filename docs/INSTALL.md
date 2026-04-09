# 给他人安装：环境与一键命令

**路径**：`/Volumes/TRANSCEND/works/objects/py/trading/docs/INSTALL.md`

## 是否「符合规范」

- **Python**：`venv` + `requirements-dev.txt`（与 CI 一致），业务代码按域分包（`engine/`、`binance/`、`web/` 等），见 [STRUCTURE.md](STRUCTURE.md)。
- **配置**：`.env` 与 `binance/config.yaml` 分层见 [CONFIGURATION.md](CONFIGURATION.md)。
- **一键安装**：指 **在已装系统依赖的前提下**，一条命令完成 **Python 依赖 + 前端构建**；数据库、币安账户等仍需对方自行准备（无法单靠 pip 安装 PostgreSQL）。

---

## 对方电脑需要先有的东西

| 依赖 | 说明 |
|------|------|
| **Python 3.10+** | 必须 |
| **Node.js + npm** | 必须（用于构建 `web/frontend/dist` 控制台） |
| **PostgreSQL** | 必须（流水与 Web 策略库；需创建库并填 `DATABASE_URL`） |
| **Redis** | 可选（不配则部分能力降级，见 `web/.env.example`） |
| **操作系统** | 安装脚本为 **Bash**：macOS / Linux 可直接用；**Windows** 请用 **WSL2** 或 **Git Bash** 在同一套路径下执行 |

---

## 一键安装（克隆仓库后，在项目根执行）

```bash
cd /path/to/trading
bash scripts/install.sh
```

脚本会：

1. 创建/使用 `.venv`，安装 `requirements-dev.txt`
2. 在 `web/frontend` 执行 `npm ci` 与 **`npm run build`**（生成静态资源）
3. 若不存在 `web/.env`、`binance/config.yaml`，则从 `*.example` **复制一份**（需对方再改密钥）

---

## 安装后必做

1. 编辑 **`web/.env`**：`DATABASE_URL`、`WEB_PANEL_SECRET`（及可选 `BINANCE_*`、`OMLX_*` 等）。
2. 编辑 **`binance/config.yaml`**（或仅用 `.env` 覆盖密钥）：见 [CONFIGURATION.md](CONFIGURATION.md)。
3. 启动：**`bash scripts/start_web.sh`**，浏览器访问 `http://127.0.0.1:8765/`（端口以 `.env` 为准）。

自检（可选）：`python3 scripts/check_env.py`；数据库连通：`python3 scripts/check_env.py --strict`。

---

## 无法「完全一键」的部分

- **PostgreSQL / Redis**：需对方用系统包管理器或 Docker 自行安装并启动。
- **币安 API**：测试网/主网密钥由对方在配置或环境中填写。
- **Windows 原生 CMD**：不提供 `bash` 时，请改用 WSL2 执行上述命令，或手动：创建 venv、`pip install -r requirements-dev.txt`、`cd web/frontend && npm ci && npm run build`。
