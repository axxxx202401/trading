# 文档中心

建议按下列顺序阅读（新成员 / 运维）。

**偏策略与风控**：`PRODUCT.md` → `PLAN.md`（风控与执行章节）→ `ROADMAP.md`（研究与验证项）→ [PROJECT_IMPROVEMENT_PLAN.md](PROJECT_IMPROVEMENT_PLAN.md)（可执行 backlog）→ [SECURITY.md](SECURITY.md)（密钥与权限）。

| 顺序 | 文档 | 内容 |
|------|------|------|
| 0 | [CONFIGURATION.md](CONFIGURATION.md) | **`.env` 与 `binance/config.yaml` 分层、环境变量覆盖规则** |
| 0b | [INSTALL.md](INSTALL.md) | 给他人安装：前置依赖、`scripts/install.sh`、Windows/WSL |
| 1 | [USER_GUIDE.md](USER_GUIDE.md) | 安装、配置、运行、复盘、风控与常见问题 |
| 2 | [PRODUCT.md](PRODUCT.md) | 产品定位、能力清单、非目标与风险声明 |
| 3 | [PLAN.md](PLAN.md) | 技术方案、API、风控与架构树 |
| 4 | [DEVELOPMENT.md](DEVELOPMENT.md) | 模块划分、版本记录、与 PLAN 互补 |
| 5 | [ROADMAP.md](ROADMAP.md) | 后续迭代计划与优先级 |
| 5b | [PROJECT_IMPROVEMENT_PLAN.md](PROJECT_IMPROVEMENT_PLAN.md) | 项目完善：P0～P3 任务、验收与近期顺序 |
| 6 | [STRUCTURE.md](STRUCTURE.md) | 目录结构与设计取舍 |
| 7 | [SECURITY.md](SECURITY.md) | 密钥、API 权限、部署注意 |
| 7b | [STOP_LOSS_CHECKLIST.md](STOP_LOSS_CHECKLIST.md) | 交易所条件单 vs 程序止损兜底、日志关键字 |
| 8 | [TRADE_JOURNAL_DB.md](TRADE_JOURNAL_DB.md) | 交易流水以 PostgreSQL 为主存储、迁移与运维 |
| 9 | [LLM_LOCAL.md](LLM_LOCAL.md) | 本地 oMLX、LoRA、每日更新与热重载 |
| 10 | [WEB_PANEL_DEV.md](WEB_PANEL_DEV.md) | **Web 控制台开发设计**（Vue、FastAPI、PostgreSQL、Redis、页面大模型） |

根目录 [README.md](../README.md) 与 [QUICKSTART.md](../QUICKSTART.md) 提供仓库级入口。

---

**赚钱目标**：工程上可做的是严格风控、可复盘、规则与数据闭环；**不保证**市场正收益，见 [PRODUCT.md](PRODUCT.md)。
