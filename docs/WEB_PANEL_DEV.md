# Web 控制台开发文档（Vue + FastAPI + PostgreSQL + Redis + 大模型）

> 状态：设计文档（实现前评审用）  
> 路径：`/Volumes/TRANSCEND/works/objects/py/trading/docs/WEB_PANEL_DEV.md`  
> 关联：`/Volumes/TRANSCEND/works/objects/py/trading/docs/LLM_LOCAL.md`（oMLX / LoRA）、`/Volumes/TRANSCEND/works/objects/py/trading/llm/settings.py`

---

## 1. 目标与边界

### 1.1 目标

| 能力 | 说明 |
|------|------|
| 可视化 | 余额、持仓、挂单、K 线（币安 U 本位）、关键指标 |
| 统计 | 胜率、盈亏、按策略/品种/平仓原因；与交易所 `income` 可对账 |
| 配置 | 在页面编辑策略参数等；**密钥空则不改**；写前备份 YAML |
| 数据持久化 | **交易流水以 PostgreSQL 为主**（`trade_journal_events`）；可选 CSV 备份；Redis 做缓存与辅助能力 |
| 大模型 | **页面内对话**：可结合当前持仓、近期流水、自选 K 线摘要等上下文，调用 **与主程序一致的 oMLX（OpenAI 兼容）** 接口 |

### 1.2 边界（首期默认）

- **不**在页面直接启动/停止 `main.py`（可二期 + 进程管理方案）。
- **不保证** LLM 交易建议正确；界面需免责声明，**下单仍以规则引擎为准**。
- 默认监听 **`127.0.0.1`**；公网需反向代理 + HTTPS + 强鉴权（运维侧）。

---

## 2. 技术栈

| 层级 | 选型 | 说明 |
|------|------|------|
| 前端 | **Vue 3 + Vite + TypeScript** | 路由、状态管理（Pinia 可选） |
| UI | **Naive UI** 或 **Element Plus** | 统一深色/浅色主题 |
| K 线 | **TradingView Lightweight Charts** 或 **ECharts** | 数据来自后端代理币安 `klines` |
| 后端 | **FastAPI** | REST + 可选 **SSE** 流式输出 LLM |
| 关系库 | **PostgreSQL**（你已安装） | 流水、快照、统计聚合、对话记录 |
| 缓存 | **Redis**（你已安装） | Session、K 线短缓存、限流、分布式锁（多实例时） |
| ORM | **SQLAlchemy 2.x + Alembic** | 迁移与版本化表结构 |
| 配置 | 现有 **`/Volumes/TRANSCEND/works/objects/py/trading/binance/config.yaml`** | Web 读写 + 备份；机器人仍独立进程 |

---

## 3. 总体架构

```mermaid
flowchart LR
  subgraph browser [浏览器]
    Vue[Vue SPA]
  end
  subgraph web [Web 服务 FastAPI]
    API[REST / SSE]
    Svc[业务服务层]
  end
  subgraph data [数据]
    PG[(PostgreSQL)]
    RD[(Redis)]
    YAML[config.yaml]
    CSV[可选 CSV 备份]
  end
  subgraph external [外部]
    BN[币安 REST/WS]
    LLM[oMLX OpenAI API]
  end
  Vue --> API
  API --> Svc
  Svc --> PG
  Svc --> RD
  Svc --> YAML
  Svc --> BN
  Svc --> LLM
  Bot[交易进程] --> PG
  Bot --> BN
  Bot -.可选.-> CSV
  Sync[CSV 历史补录] --> PG
```

说明：

- **交易主程序**直写 **PostgreSQL**（`trade_journal_events`）；可选 **`TRADE_JOURNAL_WRITE_CSV=true`** 额外写本地 CSV 备份。
- **POST `/api/v1/sync/journal`** 将历史 CSV **增量补录**进 PG（迁移用）；日常分析与策略成长均以 **PG 为准**（见 [TRADE_JOURNAL_DB.md](TRADE_JOURNAL_DB.md)）。
- **币安行情/账户**：Web 后端使用 **`BinanceConfig` + `BinanceClient`**（与机器人同路径配置），避免浏览器暴露 API Key。

---

## 4. PostgreSQL 数据模型（建议）

### 4.1 命名与 schema

- 建议单独 schema：`trading_web`（与系统表隔离），便于权限管理。

### 4.2 核心表

#### `trade_journal_events`（与引擎行结构一致；PG 为主，可唯一约束防重复）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | BIGSERIAL PK | |
| time_utc | TIMESTAMPTZ | 来自 `time_utc` |
| strategy | TEXT | swing / scalp |
| symbol | TEXT | |
| side | TEXT | LONG / SHORT |
| event | TEXT | OPEN / CLOSE_FULL / CLOSE_PARTIAL |
| qty | NUMERIC | |
| pnl_usdt_est | NUMERIC NULL | 平仓时有值 |
| reason | TEXT | |
| note | TEXT | |
| source_hash | TEXT UNIQUE | `hash(time_utc,strategy,symbol,event,qty,pnl,...)` 去重 |
| ingested_at | TIMESTAMPTZ | 入库时间 |

索引：`(strategy, time_utc DESC)`、`(symbol, time_utc DESC)`、`event`。

#### `exchange_account_snapshots`（可选，定时拉取）

| 字段 | 说明 |
|------|------|
| id, captured_at | 快照时间 |
| testnet | BOOLEAN |
| usdt_wallet_balance | NUMERIC |
| raw_json | JSONB | 原始片段（控制体积） |

#### `exchange_positions_snapshots`（可选）

| 字段 | 说明 |
|------|------|
| snapshot_id FK, symbol, position_side, entry_price, position_amt, unrealized_pnl, leverage |

用于页面历史曲线；若存储成本高，可只保留「最近 N 天」或降采样。

#### `daily_performance_summary`（按日聚合，加速看板）

| 字段 | 说明 |
|------|------|
| date_utc DATE, strategy | PK 联合 |
| closes, wins, losses, total_pnl_journal | 来自 journal 表 |
| income_realized_usdt | 可选，来自 API 对账写入 |

#### `config_change_audit`（YAML 保存审计）

| 字段 | 说明 |
|------|------|
| id, changed_at, operator_ip, section_changed, backup_path | |

密钥字段不落库明文，可只记「已修改 binance.api_key」布尔。

#### `llm_conversations` / `llm_messages`（页面大模型）

| 表 | 说明 |
|----|------|
| llm_conversations | id, user_id（若多用户）, title, created_at, model |
| llm_messages | id, conversation_id, role, content, token_est, created_at |

便于历史会话与合规审计；**敏感上下文**可脱敏后存储策略见第 8 节。

### 4.3 迁移

- 使用 **Alembic**，版本化脚本放在 `/Volumes/TRANSCEND/works/objects/py/trading/web/alembic/`（实现阶段创建）。

---

## 5. Redis 用途设计

| 用途 | Key 模式 | TTL 建议 |
|------|----------|----------|
| 登录 Session | `sess:{sid}` | 与 cookie 一致，如 24h |
| K 线缓存 | `klines:{symbol}:{interval}:{bucket}` | 60～300s，按周期调整 |
| 接口限流 | `rl:{ip}:{route}` | 滑动窗口 |
| 配置缓存 | `cfg:parsed:v1` | 短 TTL，YAML 变更后主动删 |
| 同步游标（可选） | `sync:journal:last_line` 或 `last_hash` | 持久化也可用 PG `sync_state` 表双写 |

---

## 6. 后端目录规划（实现时）

建议路径：`/Volumes/TRANSCEND/works/objects/py/trading/web/`

```
web/
├── app.py                 # FastAPI 入口，挂载路由与静态 dist
├── config.py              # Web 专用：DATABASE_URL、REDIS_URL、PANEL_SECRET 等
├── deps.py                # DB Session、Redis、当前用户
├── routers/
│   ├── auth.py
│   ├── dashboard.py       # 余额、持仓、聚合指标
│   ├── klines.py          # 代理币安 K 线
│   ├── journal.py         # 分页查询 PG + 触发同步
│   ├── stats.py           # 胜率、reason 分布、策略对比
│   ├── config_yaml.py     # 读/写 YAML + 备份
│   └── llm_chat.py        # 对话 + SSE 流式
├── services/
│   ├── binance_proxy.py
│   ├── journal_sync.py    # CSV → PG
│   ├── stats_service.py
│   └── llm_context.py     # 组装 system prompt 上下文
├── models/                # SQLAlchemy models
└── alembic/
```

依赖文件：`requirements-web.txt`；根目录 `requirements.txt` 已 `-r requirements-web.txt`。开发/CI 推荐 `requirements-dev.txt`。

---

## 7. API 概要（REST）

> 前缀示例 `/api/v1`，实际以实现为准。

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/auth/login` | 密码或 Token，写 Session |
| POST | `/auth/logout` | |
| GET | `/dashboard/summary` | 余额、持仓摘要、今日统计（PG + 实时 API） |
| GET | `/klines` | query: symbol, interval, limit |
| GET | `/journal` | 分页、筛选 strategy/symbol/event |
| POST | `/journal/sync` | 手动触发 CSV→PG 全量/增量 |
| GET | `/stats/overview` | 胜率、PnL、by reason / by symbol |
| GET | `/stats/income` | 可选：代理拉取 income 摘要（注意限频） |
| GET | `/config` | 返回结构化配置（密钥掩码） |
| PUT | `/config` | 合并更新 + 备份 YAML |
| GET | `/growth/state` | 读 `strategy_growth_state.json` 或 PG 镜像 |
| POST | `/llm/chat` | JSON：conversation_id?, messages[] |
| GET | `/llm/chat/stream` | SSE：同参数，流式 token |

---

## 8. 页面大模型接入

### 8.1 调用链

- 与 **`/Volumes/TRANSCEND/works/objects/py/trading/llm/omlx_client.py`** 一致：**OpenAI 兼容** `base_url` + `model` + `api_key`（来自 YAML `llm:` 或 Web 环境变量覆盖）。
- Web 后端发起 HTTP 请求，**不把密钥下发浏览器**。

### 8.2 上下文注入（建议由 `llm_context.py` 组装）

可配置开关项（避免 token 爆炸）：

- 当前持仓与未实现盈亏（来自 `BinanceClient`）。
- 最近 N 条 `trade_journal_events`（如 50 条）。
- 最近 7 日 `daily_performance_summary`。
- 用户当前选的 **symbol + interval** 下最近一根 K 线 OHLCV 摘要（非整表）。

System 提示中明确：**输出仅为辅助分析，不构成投资建议；实盘以程序规则与风控为准。**

### 8.3 流式输出

- 后端使用 **SSE**（`text/event-stream`）转发 oMLX 流式响应（若服务端支持 stream）；否则退化为一次性 JSON。

### 8.4 对话存储

- 用户消息与助手回复写入 **`llm_messages`**；定期清理或归档策略由运维定。

---

## 9. CSV → PostgreSQL（仅迁移 / 补录）

| 方式 | 说明 |
|------|------|
| 主流程 | 机器人 **`try_insert_trade_journal_row`** 直写 PG；**真相源为 PostgreSQL** |
| 历史补录 | `POST /api/v1/sync/journal`：扫描本地 `data/trades_journal.csv`，按 `source_hash` 去重插入 |
| 一致性 | 对账以 **PG + 交易所 API** 为准；CSV 仅为可选备份或离线归档 |

详见 [TRADE_JOURNAL_DB.md](TRADE_JOURNAL_DB.md)。可选备份路径：`data/trades_journal.csv`。

---

## 10. 前端（Vue）页面结构建议

| 路由 | 内容 |
|------|------|
| `/` | 总览：卡片 + 持仓表 + 快捷入口 |
| `/chart` | K 线：选币、周期、指标开关 |
| `/stats` | ECharts：胜率、PnL、reason 饼图、策略对比 |
| `/journal` | 流水表：分页、筛选、导出 CSV |
| `/config` | 分 Tab：binance / strategies / telegram / llm / strategy_growth |
| `/assistant` | 大模型对话 + 可选「带入当前上下文」按钮 |

构建产物由 FastAPI 挂载 **`/Volumes/TRANSCEND/works/objects/py/trading/web/frontend/dist`**（实现阶段创建 `web/frontend/`）。

---

## 11. 安全与环境变量

| 变量 | 说明 |
|------|------|
| `WEB_PANEL_SECRET` | 登录密码或 JWT 签名密钥（生产用强随机） |
| `DATABASE_URL` | `postgresql+asyncpg://user:pass@host:5432/dbname` |
| `REDIS_URL` | `redis://localhost:6379/0` |
| `TRADING_ROOT` | 可选，显式指定项目根（读 YAML、CSV） |

- 生产：**HTTPS**、**HttpOnly Cookie**、CORS 白名单。
- 日志：**禁止**打印完整 API Key。

---

## 12. 实现阶段（建议排期）

| 阶段 | 内容 |
|------|------|
| **P0** | FastAPI 骨架、PG 连接、首版表、`trade_journal_events`、流水直写 PG、可选 CSV 补录、基础鉴权 |
| **P1** | Vue 工程、总览 API、K 线代理 + 图、journal 分页读 PG |
| **P2** | 统计 API + 图表、YAML 读写与备份、Redis Session + K 线缓存 |
| **P3** | LLM 对话 + 上下文组装 + SSE；会话入库 |
| **P4** | 快照表、income 对账接口、主题 polish、文档 `USER_GUIDE` 补充「启动 Web」章节 |

---

## 13. 验收清单（摘要）

- [ ] 仅本机可访问时默认安全；登录后方可读写配置与看账户信息。  
- [ ] 保存配置后生成 `.bak` 文件且可回滚说明写在 UI。  
- [ ] PG 中流水与交易所抽样对账一致；若启用 CSV 备份则与 PG 抽样一致。  
- [ ] K 线与币安网页同周期大致一致（测试网/主网与配置一致）。  
- [ ] LLM 回复带免责声明；密钥不出前端。  

---

## 14. 文档维护

- 实现过程中同步更新：  
  - `/Volumes/TRANSCEND/works/objects/py/trading/docs/USER_GUIDE.md`（如何安装依赖、迁移库、启动 uvicorn、访问端口）。  
  - `/Volumes/TRANSCEND/works/objects/py/trading/docs/ROADMAP.md`（Web 相关条目勾选项）。  

本文档随架构变更修订版本号（文末 `Revision`）。

**Revision**: 2026-03-31 — 流水以 **PostgreSQL 为主**（见 [TRADE_JOURNAL_DB.md](TRADE_JOURNAL_DB.md)）；CSV 为可选备份/迁移。  
**Revision**: 2026-03-30 v1 — 初稿（PG+Redis+Vue+LLM+入库）。
