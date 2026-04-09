# Web 项目清理与规范化重构说明

**日期**：2026-04-08  
**范围**：仓库级卫生、依赖入口、文档与 CI 对齐；**不包含**大规模业务逻辑重写。  
**路径**：`/Volumes/TRANSCEND/works/objects/py/trading/docs/refactor/2026-04-08-web-cleanup-and-standardization.md`

---

## 1. 项目实际形态（避免“纯 Web”误判）

本仓库**不是**典型的「前端仓库 + 独立 API 仓库」拆分，而是：

| 事实 | 说明 |
|------|------|
| 推荐启动方式 | 项目根执行 `scripts/start_web.sh` → `python main.py` → `web.cli.run_web` |
| 进程模型 | **单进程**：FastAPI（`web/app.py`）+ 可选**内嵌**交易机器人（`web/services/trading_bot_service`） |
| 前端 | `web/frontend`：Vue 3 + Vite + TypeScript，构建产物由后端挂载静态资源 |
| 数据 | PostgreSQL（流水/策略库等）、Redis（缓存等），见各模块与 `docs/WEB_PANEL_DEV.md` |

因此：**“以 Web 为交付面”** 是对的，但 **engine/binance/strategy 仍是核心域**，清理时勿把 `web/` 以外整体当“可删垃圾”。

---

## 2. 当前问题清单（已核实）

### 2.1 高风险 / 明显误放（建议优先处理）

| 项 | 位置 | 问题 | 建议 |
|----|------|------|------|
| 编辑器本地历史 | `.history/` | 含 `config`、`web/.env` 等**历史副本**；即使用户未提交，也存在泄露与混淆风险 | **删除整个 `.history/`**；在 `.gitignore` 增加 `.history/` |
| 错误安装脚本 | `scripts/install.sh` | 内容为 **Agency Agents** 第三方仓库安装器，与本项目无关 | **删除该文件**，或替换为**本项目**的 `venv + pip + npm` 一键脚本（见第 4 节） |
| 配置备份残留 | `binance/config.yaml.bak` | 易与真实配置混淆、可能含敏感信息 | **删除**；在 `.gitignore` 增加 `*.bak`、`binance/*.bak`（按需） |

### 2.2 依赖文件重复与认知成本

| 文件 | 当前角色 | 问题 |
|------|----------|------|
| `requirements.txt` | 偏「核心/机器人」最小集合 | 与 `requirements-web.txt` **大量重叠**；README 仍要求 `pip install -r requirements.txt` 再装 web，易重复安装、版本漂移 |
| `requirements-web.txt` | Web + 交易侧共用依赖 | 与 `main.py` 报错提示、`check_env.py` 一致，**更接近真实运行集** |
| `requirements-dev.txt` | `-r requirements-web.txt` + pytest/ruff | **与 CI 一致**（`.github/workflows/ci.yml` 使用此文件） |
| `requirements-llm.txt` | `mlx-lm[train]` 等 | **可选**训练链路，与线上面板分离合理，应保留为 extras |

**结论**：不是“文件太多必然错”，而是 **缺少单一权威入口说明** + **顶层 `requirements.txt` 与 web 集重复**。

### 2.3 文档与真实命令不完全一致

- 根目录 `README.md` 仍写两步：`pip install -r requirements.txt` 再 `pip install -r requirements-web.txt`。  
- 对开发者而言，**一条命令** `pip install -r requirements-dev.txt` 已覆盖 Web + 测试工具（与 CI 对齐）。

### 2.4 仓库体积与可选内容

- `.claude/skills/` 等目录体量大，多为工具链/技能模板；**非运行时依赖**。  
- 若团队不需要在仓库内携带：可考虑 **Git 子模块**、**文档说明“本地可选 clone”** 或 **sparse checkout**；属 **P2/P3**，不影响交易与 Web 运行。

### 2.5 规范化工具现状

- **Python**：`pyproject.toml` 已配置 `pytest`、`ruff`；规范基础具备。  
- **前端**：`web/frontend/package.json` 已有 `eslint` / `prettier` / `vue-tsc`，但 **CI 当前仅 `npm ci && npm run build`**，未跑 `lint:check` / `typecheck`（可选增强）。

---

## 3. 重构目标（可验收）

1. **安全**：无本地历史目录、无误导性备份文件；敏感路径被 ignore。  
2. **单一真相**：新成员与 CI 使用**同一套**依赖安装说明（见下节推荐方案）。  
3. **无误导脚本**：根目录 `scripts/` 下不出现与本项目无关的安装器。  
4. **文档一致**：`README.md` / `QUICKSTART.md` / `docs/USER_GUIDE.md` 中安装步骤与 CI 一致。  
5. **（可选）质量门禁**：CI 增加前端 lint/typecheck（分阶段，避免一次 PR 爆炸）。

---

## 4. 依赖体系：三种可选架构（择一执行）

### 方案 A — 最小改动（推荐作为第一阶段）

- **保留** `requirements-web.txt`、`requirements-dev.txt`、`requirements-llm.txt`。  
- **处理** `requirements.txt`：  
  - **选项 A1**：改为 **一行** `-r requirements-web.txt`（或 `-r requirements-web.txt` 并加注释说明“与机器人/Web 同进程”），避免重复列举包。  
  - **选项 A2**：删除 `requirements.txt`，全部文档改为只引用 `requirements-web.txt` / `requirements-dev.txt`（需全局替换引用）。  
- **更新** README：推荐路径为  
  `pip install -r requirements-dev.txt`（开发）或  
  `pip install -r requirements-web.txt`（仅运行面板+机器人、无 pytest/ruff）。

### 方案 B — `pyproject.toml` extras（中长期）

- 在 `[project.optional-dependencies]` 定义 `web`、`dev`、`llm`。  
- `requirements*.txt` 改为 **pip-tools 导出物**或仅保留 `pip install -e ".[dev]"` 说明。  
- **代价**：需验证 setuptools 可编辑安装与现有 `PYTHONPATH` 习惯兼容。

### 方案 C — pip-tools

- `requirements.in` + 生成 `requirements.txt` 锁定版本。  
- **代价**：维护锁文件与升级流程，适合团队已采用此工作流时。

**建议**：先落地方案 **A**，稳定后再评估 **B**。

---

## 5. 分阶段执行计划

### P0 — 卫生与安全（1 次提交可完成）

- 删除 `.history/`（若存在）。  
- `.gitignore` 增加：`.history/`、`*.bak`（或更窄规则）。  
- 删除或替换 `scripts/install.sh`（见 2.1）。  
- 删除 `binance/config.yaml.bak`（若可确认不需要）。

### P1 — 依赖与文档对齐

- 按第 4 节选定方案收敛 `requirements.txt` 与文档。  
- 全局搜索 `requirements.txt` 引用并更新（含 `README.md`、`QUICKSTART.md`、`docs/USER_GUIDE.md` 等）。

### P2 — CI 与前端规范（可选）

- CI `frontend` job 增加：`npm run lint:check` 与/或 `npm run typecheck`（可先 `continue-on-error: true` 再收紧）。  
- Python 侧可选：`ruff check .`（与本地一致）。

### P3 — 代码层“垃圾”清理（需人工甄别）

- **禁止**未读业务即删：`engine/`、`strategy/` 中看似重复的函数可能是风控路径差异。  
- 建议流程：  
  1. `ruff check` 修可自动修复项；  
  2. 按模块开 issue：未引用函数、死路由、重复 API；  
  3. 每模块小步 PR + 测试。

---

## 6. 明确不在本次“清理”范围内（除非单独立项）

- 交易策略与风控逻辑大改。  
- 前后端拆成两个仓库 / 微服务化。  
- 替换 ORM、重写 `engine/` 等。

---

## 7. 验收检查表

- [x] 仓库中无 `.history/`，且 `.gitignore` 已忽略。  
- [x] `scripts/install.sh` 为本项目 venv + pip + npm。  
- [x] 无意外 `*.bak` 配置；ignore 规则已加。  
- [x] 新成员按文档一条命令可装齐与 CI 一致的 dev 依赖。  
- [x] README 安装步骤与 `requirements-dev.txt` / CI 无矛盾。  
- [x] CI：`ruff check .`、`pytest`、`frontend` 下 `lint:check` + `typecheck` + `build`（见 `.github/workflows/ci.yml`）；`scripts/ci_local.sh` 对齐。

---

## 8. 待你确认的事项（实施前）

1. **依赖方案**：是否采纳 **方案 A（A1 或 A2）** 作为第一步？  
2. **`scripts/install.sh`**：删除即可，还是需要**替换**为项目内 `venv + pip install -r requirements-dev.txt + npm ci` 的脚本？  
3. **`.claude/`**：是否在本阶段**保持不动**，仅文档标注“可选/大体积”？

确认后可按 P0 → P1 → P2 顺序在代码库中落地，并在每个阶段做一次简短变更说明。

---

## 9. 已落地（2026-04-08 后续）

- **配置分层**：见 `/Volumes/TRANSCEND/works/objects/py/trading/docs/CONFIGURATION.md`；实现 `config/env_bootstrap.py` 统一加载 `web/.env` 与根 `.env`（根覆盖同名键）。
- **币安**：`BINANCE_*` 非空时覆盖 `config.yaml`；修复构造函数原先用默认 `testnet=True` **覆盖 YAML 中 testnet** 的问题（改为仅当传入 `testnet=` 时才覆盖）。
- **LLM**：YAML 中 `omlx_api_key` 为空时不再 `pop` 掉 `.env` 里已有 `OMLX_API_KEY`。
- **依赖**：`requirements.txt` → `-r requirements-web.txt`；`scripts/install.sh` 已换成本项目安装脚本；删除 `binance/config.yaml.bak`；`.gitignore` 增加 `.history/`、`*.bak`。
- **CI**：Python job 增加 `ruff check .`；frontend job 增加 `npm run lint:check`；`scripts/ci_local.sh` 同步。
- **测试**：`test_strategy_growth_sl_ratio` 与当前「PF ceiling / bump_sl_share」文案对齐（抬高 `pf_ceiling` 以隔离止损占比逻辑）。
- **Ruff**：修正 `strategy_instance` 未用 `time` 顶层导入、动态补仓 `_trig_mult` 命名；`test_reverse_signal_min_profit` import 排序。
- **前端**：`api/client.ts` 补充 `DashboardInsightPayload` / `DashboardSummary`；`Dashboard.vue` / `Journal.vue` 与 `vue-tsc` 对齐；CI 增加 `npm run typecheck`。
- **清理（持续）**：删除本地 `.history/`；删除 `binance/config.yaml.bak.*` 时间戳备份；删除未纳入文档索引且与 `ROADMAP`/`PLAN` 重叠的 `docs/DEVELOPMENT_ROADMAP_V2.md`（需可从 Git 历史恢复）；`.gitignore` 增加 `*.bak.*` / `binance/config.yaml.bak*`。
