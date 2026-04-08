# 本地大模型辅助交易（MLX LoRA + oMLX）

> 原则：**量化/规则引擎为主**，大模型只做解读、结构化输出与风险提示；**实盘下单以程序信号为准**。

## 1. 你需要安装什么

| 用途 | 安装 |
|------|------|
| 交易程序（已有） | `requirements-web.txt` 或根目录 `requirements.txt`（已 `-r requirements-web.txt`） |
| LoRA 训练 | `pip install "mlx-lm[train]"`（建议在独立 venv 中安装，避免与运行中的 bot 冲突） |
| 推理服务 | [oMLX](https://omlx.ai/)（本机 API，兼容 OpenAI） |

## 2. 目录约定（本仓库）

| 路径 | 说明 |
|------|------|
| `/Volumes/TRANSCEND/works/objects/py/trading/data/lora/train.jsonl` | 训练样本（`chat` 格式，见下） |
| `/Volumes/TRANSCEND/works/objects/py/trading/data/lora/valid.jsonl` | 可选验证集 |
| `/Volumes/TRANSCEND/works/objects/py/trading/data/lora/adapters/` | LoRA 权重输出（默认由脚本指定，已加入 `.gitignore`） |
| `/Volumes/TRANSCEND/works/objects/py/trading/data/lora/fused_model/` | `mlx_lm.fuse --save-path` 合并后的模型，供 oMLX 加载 |
| `/Volumes/TRANSCEND/works/objects/py/trading/llm/omlx_client.py` | 调用本机 oMLX 的最小客户端 |
| `/Volumes/TRANSCEND/works/objects/py/trading/scripts/lora_train.example.sh` | 训练命令示例 |
| `/Volumes/TRANSCEND/works/objects/py/trading/scripts/lora_fuse.example.sh` | 合并 adapter 示例 |

## 3. 训练数据格式（mlx-lm）

与 [mlx-lm LORA 文档](https://github.com/ml-explore/mlx-lm/blob/main/mlx_lm/LORA.md) 一致：数据目录下需有 `train.jsonl`，每行一条 JSON，**整行一条**。

推荐使用 `chat` 格式，`messages` 含 `system` / `user` / `assistant`。训练时建议加 `--mask-prompt`，只对 assistant 部分算 loss。

`user` 里放：**行情与因子快照 + 引擎给出的信号**（来自你方 `strategy/signal.py` 的 `SignalType`：`STRONG_LONG` / `LONG` / `WAIT` / `SHORT` / `STRONG_SHORT`）。

`assistant` 里放：**一行合法 JSON**（便于程序解析），字段至少包含：

- `echo`：回显 `symbol`、`engine_signal`、`score`（与引擎一致）
- `summary_zh`：简短中文说明
- `cautions`：风险提示字符串数组
- `agreement`：模型是否认同引擎方向（布尔；**不用于自动下单**，仅展示）

## 4. 训练（本机 M4 32GB 建议）

1. 基座默认脚本已设为 **`mlx-community/Qwen3-4B-Instruct-2507-4bit`**（与本仓库推荐一致）。若模型下载在本机目录，可 `export MODEL=/你的路径` 再跑脚本。
2. 一般无需改脚本；若需换模型，编辑 `/Volumes/TRANSCEND/works/objects/py/trading/scripts/lora_train.example.sh` 中的 `MODEL`。
3. 在终端执行（先 `chmod +x` 若需要）：

```bash
bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/lora_train.example.sh
```

内存紧张时可在脚本中保留：`--batch-size 1`、`--num-layers 4`、`--grad-checkpoint`（与官方文档一致）。

**手动一键（merge → train → fuse）**：`bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/run_lora_pipeline.sh`  
（仅合并样本不训练：`MERGE_ONLY=1 bash ...`；已有 `train.jsonl` 只想重训：`bash ... --no-merge`）  
**每日凌晨 3:00 + Telegram + 热重载 oMLX（推荐）**：安装 `scripts/com.trading.nightly-lora.plist.example` → `~/Library/LaunchAgents/com.trading.nightly-lora.plist` 后 `launchctl load`，会执行 **`scripts/nightly_lora_pipeline.sh`**（合并样本 → 训练 → fuse → `restart_omlx.sh` → Telegram）。日志：`data/lora/nightly_lora_pipeline.log`。安装后请将 **`llm.daily_autoupdate.enabled` 设为 `false`**，避免与控制台进程（`scripts/start_web.sh`）内嵌的每日训练重复。

**仅主程序常驻、不用 launchd**：将 `llm.daily_autoupdate.enabled` 设为 **`true`**，于本地 `hour`/`minute` 调用 `scripts/daily_lora_update.sh`（同样含 train+fuse+重载；**无 Telegram**，与 nightly 二选一）。

## 5. 合并并交给 oMLX

1. 训练完成后 adapter 在 `data/lora/adapters/`（或你在脚本里指定的路径）。
2. 执行：

```bash
bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/lora_fuse.example.sh
```

3. **把合并后的模型交给 oMLX（重要）**  
   oMLX **不会**在 `/admin` 里提供「输入任意磁盘路径」来挂载单个模型。它的规则是：只扫描 **「模型根目录」**（`model-dir`，默认多为 `~/.omlx/models`）下面的 **子文件夹**；每个子文件夹 = 一个可加载模型，见 [oMLX README · Models](https://github.com/jundot/omlx/blob/main/README.md)。  
   因此你要么：
   - **推荐**：在模型根目录下为 `fused_model` 建**符号链接**（名字自定，会作为模型显示名的一部分），例如：
     ```bash
     ln -sf "/Volumes/TRANSCEND/works/objects/py/trading/data/lora/fused_model" \
       "$HOME/.omlx/models/trading-lora-fused"
     ```
     然后 **重启 oMLX** 或在仪表盘里 **刷新/重新扫描模型**，再在列表里 **加载** `trading-lora-fused`（名称以你实际为准）。
   - 或者：把整个 `fused_model` **复制**到 `$HOME/.omlx/models/` 下某一子目录名里（占空间更大）。
4. 若你想改「模型根目录」本身（让所有模型都在别的盘）：用 oMLX **首次向导**、**菜单栏设置**，或编辑 **`~/.omlx/settings.json`** / 环境变量 **`OMLX_MODEL_DIR`**（与 [oMLX CLI](https://github.com/jundot/omlx/blob/main/README.md) 一致），再重启服务。
5. 启动 oMLX，记下本机 API 地址（常见为 `http://127.0.0.1:8000`，若你改为 **8003** 则用 `http://127.0.0.1:8003/v1`）。

## 6. 在 Python 里调用 oMLX

环境变量（可选）：

- `OMLX_BASE_URL`：默认 `http://127.0.0.1:8000/v1`；端口以 oMLX 为准（例如 `http://127.0.0.1:8003/v1`）。
- `OMLX_MODEL`：默认 `default`（请改成 oMLX 仪表盘 `/v1/models` 里显示的模型名）。
- `OMLX_API_KEY`：仅在 oMLX **开启了 API 密钥**时设置，**必须与后台配置的密钥完全一致**；未开启鉴权则可不设置。若出现 **401 Unauthorized**，请检查端口与密钥。

终端示例（密钥与端口按你的 oMLX 配置修改）：

```bash
export OMLX_BASE_URL="http://127.0.0.1:8003/v1"
export OMLX_API_KEY="你的密钥"
export OMLX_MODEL="仪表盘中的模型名"
```

Python 示例：

```python
from llm.omlx_client import OMLXClient, build_snapshot_user_message

client = OMLXClient()
text = client.chat(
    [
        {"role": "user", "content": build_snapshot_user_message(
            symbol="BTCUSDT",
            engine_signal="LONG",
            score=2.3,
            snapshot={"price": 70000, "interval": "4h", "note": "示例"},
        )}
    ],
)
print(text)
```

**注意**：解析模型返回的 JSON 时请做异常处理；下单逻辑只信任你自己的引擎输出。

## 7. 「时间不对」怎么办（不靠反复训权重）

本地 LLM **不知道真实世界此刻是几点**，权重里也不会自动更新日期。若回答里出现错误日期/「当前」含糊：

1. **在每次请求里带上参考时间**（推荐）：`build_snapshot_user_message` / `explain_engine_signal` 已默认写入 **`as_of`**（当前 **UTC** ISO8601）。模型应按 `SYSTEM_TRADING_ASSISTANT` 约定，以 `as_of` 为准表述「当前」。若你要 **北京时间**，可自行传入 `as_of_iso`（例如用 `datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()` 生成字符串）。
2. **不要指望**「多训几轮」就能自动校准时钟；正确做法是 **程序传入时间 + 必要时在 system 里强调**（见 `/Volumes/TRANSCEND/works/objects/py/trading/llm/prompts.py`）。

### 7.1 日终复盘：把平仓流水喂给模型（识别模式、写入学习 jsonl）

- 脚本：`/Volumes/TRANSCEND/works/objects/py/trading/scripts/daily_trade_review_to_jsonl.py`  
- 默认从 **PostgreSQL `trade_journal_events`** 读 **昨天（UTC）** 的平仓行（需 `DATABASE_URL`）；仅迁移/离线时可用 `--csv` 指向本地文件。调用本机 **oMLX**，按 `SYSTEM_TRADE_REVIEW_ASSISTANT`（见 `llm/prompts.py`）输出**单行 JSON**（小结、亏损模式、改进建议等），追加到 **`data/lora/train_auto_append.jsonl`**。  
- 与「信号解说」使用**不同 system 角色**；合并进 `train.jsonl` 做 LoRA 时，样本里会包含**带盈亏与原因**的复盘对，但**仍不用于自动下单**。  
- 示例：`python3 scripts/daily_trade_review_to_jsonl.py`；指定日期：`--date 2026-03-29`；只看输入：`--dry-run`；离线 CSV：`--csv /path/to/file.csv`。  
- **期望要现实**：模型学到的是「复盘表达与归纳」，不是保证下次盈利；真正提高胜率仍靠**引擎、执行与回测**。

### 7.1b 行情 + 策略参数快照（主程序周期性 NDJSON）

- 配置：`binance/config.yaml` → `llm.market_context_log.enabled: true`（可选 `interval_sec`、`jsonl_path`，默认 900 秒写入 `data/lora/market_strategy_context.jsonl`）。
- 实现：`/Volumes/TRANSCEND/works/objects/py/trading/llm/market_context_log.py`，由 `MultiStrategyBot` 主循环调用；每行一条 JSON（`schema_version`、`strategies` 含当前 `entry_threshold`/`growth_delta`、`symbols` 含价与资金费等），**不是** mlx-lm 直接可训练的 `messages` 行；用于与平仓流水按时间对齐，或经脚本转为监督样本后再 `merge` 进 `train.jsonl`。
- **与规则调整的关系**：实时策略参数仍以 `strategy_growth` / `db_strategy_adaptive` / 引擎为准；本快照**仅记录状态**，不调用大模型改参。

### 7.1c 历史平仓导出（PostgreSQL → NDJSON）

- 脚本：`/Volumes/TRANSCEND/works/objects/py/trading/scripts/prepare_llm_dataset_from_pg.py`  
- 从 `trade_journal_events` 导出平仓类事件为 NDJSON（默认 `data/lora/pg_closes_export.ndjson`），便于与 `market_strategy_context.jsonl` 离线 join，或人工筛选后写入 `train_auto_append.jsonl`。依赖 `DATABASE_URL`。

### 7.1d 快照 + 平仓 → 监督 chat 样本（自我迭代数据闭环）

- 脚本：`/Volumes/TRANSCEND/works/objects/py/trading/scripts/merge_context_to_training_pairs.py`  
  - 输入：`market_strategy_context.jsonl` + `pg_closes_export.ndjson`，或 `--from-pg` 直接读库。  
  - 在 `--window-sec`（默认 7200）内按时间最近对齐；`--dry-run` 预览；`--out` 写入 `merged_context_supervised.jsonl`。  
  - 可选：`CONFIRM_APPEND=1` 且 `--append-to-auto` 追加到 `train_auto_append.jsonl`（**仍建议人工审阅**）。  
  - System 提示：`llm/prompts.py` 中 `SYSTEM_CONTEXT_TRADE_PAIR`。  
- 一键壳：`bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/self_improve_iteration.sh`（导出 PG → 对齐 → 提示下一步 `run_lora_pipeline.sh`）。

### 7.2 Web「大模型学习」页：拉主网 K 线生成样本并训练

- 控制台 **「大模型学习」** 中可触发：按回溯天数与采样步长，从币安**主网**拉取多周期 K 线（`1m/3m/15m/1h/4h/1d`），写入 `data/lora/train_web_generated.jsonl`，并可追加到 `train_auto_append.jsonl`；`assistant` 为**规则合成** JSON（与 `SYSTEM_TRADING_ASSISTANT` 对齐），属弱监督，**非**真实盈亏标签。
- 第二键 **合并样本并训练 + fuse** 会调用 `scripts/run_lora_pipeline.sh`（需本机 `pip install 'mlx-lm[train]'`），日志见 `data/lora/web_training.log`。
- API：`POST /api/v1/lora-training/build-dataset`、`POST /api/v1/lora-training/run-train`、`POST /api/v1/lora-training/one-click`（顺序：生成样本 → merge → train → fuse）、`GET /api/v1/lora-training/job`、`GET /api/v1/lora-training/preflight`（是否配置 `MLX_PYTHON`）。

## 8. 怎样让交易辅助「更聪明」（数据 + 再训练）

1. **质量优先**：往 `/Volumes/TRANSCEND/works/objects/py/trading/data/lora/train.jsonl` 增加 **真实** `Signal` + 当时 `snapshot` + 你认可的 assistant 范例（含风险提示）；**用户 JSON 建议含 `as_of`**，与线上一致。
2. **增量训练**：在已有 adapter 上继续训时，可使用 `mlx_lm.lora --resume-adapter-file ...`（见 [mlx-lm LORA](https://github.com/ml-explore/mlx-lm/blob/main/mlx_lm/LORA.md)），避免无界重复训练把通用能力冲坏。
3. **验证**：保留 `valid.jsonl`，观察验证 loss；线上只看 **JSON 是否合法、是否与引擎一致**，**盈亏仍以回测/规则为准**。
4. **可选**：略增 `ITERS`、或换更大基座后再 fuse；**聪明度上限**主要来自 **样本质量与引擎信号**，而非无限加步数。

## 9. 建议的下一步

1. 用真实回测/纸交易里产生的 `Signal` + 当时快照 + `as_of`，人工或脚本生成更多 `train.jsonl` 行。  
2. 把 `llm` 模块接到只读日志或监控流，**不要**在未审查前把 LLM 输出接入实盘下单。

## 10. 在交易机器人里使用 `trading-lora-fused`（已接入）

主程序在 **引擎信号变化** 时**可选**调用本地 oMLX，把说明写入 **`trading.log` / 控制台**，**不改变下单逻辑**。

### 10.1 推荐：写在 `config.yaml` 里

在 `/Volumes/TRANSCEND/works/objects/py/trading/binance/config.yaml` 增加 **`llm:`** 段（示例见 `config.yaml.example`）。控制台进程启动时会调用 `llm/settings.py` 加载并同步到环境变量。

- **`commentary_enabled: true`**：开启解说。
- **`omlx_api_key`**：与 oMLX 后台一致；未开鉴权可留空 `""`。
- **`learning`**：见下「持续学习」。

仍可用 **环境变量** 覆盖（适合临时调试）：`LLM_COMMENTARY`、`OMLX_*`。

### 10.2 持续学习（测试网数据喂给后续 LoRA）

1. 配置 **`learning.enabled: true`**。**`testnet_only`**：`false`（默认）表示 **测试网与主网都写入** 学习样本；`true` 表示仅 `binance.testnet: true` 时写入（只想在测试阶段攒数据时用）。
2. 每次信号变化且 LLM 调用成功时，会向 **`jsonl_path`**（默认 `data/lora/train_auto_append.jsonl`）**追加一行** `chat` 样本（system / user / assistant）。
3. **自动训练**：配置 **`llm.daily_autoupdate.enabled: true`**（见 **10.3 方式 A**）后，由控制台进程后台按本地时间跑全流程。未开启时也可手动执行：
   ```bash
   bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/merge_auto_lora_samples.sh
   bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/lora_train.example.sh
   bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/lora_fuse.example.sh
   ```
4. 合并脚本会把 `train_auto_append.jsonl` **追加进** `train.jsonl` 并清空前者，请先确认样本质量。

实现：`/Volumes/TRANSCEND/works/objects/py/trading/llm/trading_commentary.py`、`llm/learning_log.py`、`llm/settings.py`。

### 10.3 每日自动合并 + 训练 + 合并模型

**方式 A — 随交易机器人全自动（推荐你当前需求）**  

在 `binance/config.yaml` 的 `llm.daily_autoupdate` 中设置 **`enabled: true`** 与 **`hour` / `minute`（本地时间）**。启动并**保持** `bash scripts/start_web.sh` 所起的控制台进程运行时，会在后台线程按点执行 `daily_lora_update.sh`。  

- **进程退出则当天不会跑**；机器休眠/关机也会错过。  
- 训练依赖 **`mlx_lm.lora` 在环境 PATH 中**（与你在终端手动训练时一致，建议用同一 conda/venv 启动该脚本）。  

**方式 B — 系统定时任务（不依赖机器人常开）**  

脚本：`/Volumes/TRANSCEND/works/objects/py/trading/scripts/daily_lora_update.sh`

- 顺序：`merge_auto_lora_samples.sh` → `lora_train.example.sh` → `lora_fuse.example.sh`。
- **默认**：若当日 **merge 前** `train_auto_append.jsonl` **为空**，则 **跳过** LoRA 与 fuse（避免无新数据仍跑数小时）。
- **强制每日重训**（无新样本也训练）：在 `llm.lora_automation.force_train_without_new_samples: true`；临时一行可：`DAILY_LORA_FORCE=1 bash .../daily_lora_update.sh`（会覆盖配置中的 false）。
- 日志：`/Volumes/TRANSCEND/works/objects/py/trading/data/lora/daily_lora_update.log`。

**macOS 每天定时执行**：复制并编辑  
`/Volumes/TRANSCEND/works/objects/py/trading/scripts/com.trading.daily-lora.plist.example`  
到 `~/Library/LaunchAgents/com.trading.daily-lora.plist`，改好路径与 **Hour/Minute**，再 `launchctl load`。若 launchd 里找不到 `mlx_lm.lora`，在 plist 的 `EnvironmentVariables` 中把 `PATH` 设为与你终端一致（含 conda/Homebrew）。

**fuse 完成后**：默认调用 **`scripts/restart_omlx.sh`**；可在 **`llm.lora_automation.omlx_restart_after_train: false`** 关闭。热重载顺序：`scripts/omlx_admin_reload.py` → `curl` → `brew restart`。`config.yaml` 里 **`omlx_api_key` 须为 oMLX 主密钥**。单独执行：`bash scripts/restart_omlx.sh`。

**统一配置**：`llm.lora_automation` 含 `force_train_without_new_samples`、`omlx_restart_after_train`、`notify_telegram`；`nightly_lora_pipeline.sh` / `daily_lora_update.sh` 会通过 **`scripts/load_lora_automation_env.sh`** 读入（环境变量已存在则不覆盖）。

## 11. Web 交易助手 · 互联网搜索（`web_search`）

交易助手（FastAPI `/llm/chat`）在 **工具模式**下提供：**`get_account_snapshot`**（账户）、**`get_journal_recent`**（本地流水）、**`get_futures_market_snapshot`**（币安 U 本位行情：24h、ticker、资金费、K 线摘要等，与 Web K 线同源 `market_client`）、**`web_search`**（互联网摘要）。行情分析宜 **先盘面 API、再搜索**。

- **默认**：使用 **DuckDuckGo**（依赖 `duckduckgo-search`，见 `requirements-web.txt`），无需 API Key。
- **可选**：在 `/Volumes/TRANSCEND/works/objects/py/trading/web/.env` 中设置 **`TAVILY_API_KEY`**（[Tavily](https://tavily.com/)），将优先用 Tavily；失败时自动回退 DuckDuckGo。

安装 Web 依赖后重启 uvicorn：

```bash
pip install -r /Volumes/TRANSCEND/works/objects/py/trading/requirements-web.txt
```

说明：检索结果为网页摘要，模型回答须提示 **不构成投资建议**；实盘仍以程序与风控为准。

服务端会在系统提示中注入 **当前 UTC / 北京时间**，检索结果 JSON 含 **`as_of_utc`**，用于对齐「近期」与避免引用过时稿件；模型在摘要之上可做结构化分析，非机械复述。

## 12. Web 交易助手 · 策略库（PostgreSQL）

当 `binance/config.yaml` 中 **`strategy_source: database`** 时，实盘/内嵌机器人使用的策略**来自数据库**，不是整份 YAML 里的 `strategies` 段。助手应优先用下面工具，**不要**再调用 `update_trading_strategy_config` 改 YAML（服务端会返回错误并提示改用数据库工具）。

### 12.1 读取

| 工具 | 作用 |
|------|------|
| `get_strategy_database_config` | 快照：全部策略模板、全部合约绑定、当前 `strategy_source`、是否允许写库 |

### 12.2 模板 CRUD

| 工具 | 作用 |
|------|------|
| `create_strategy_database_template` | 新建策略模板 |
| `update_strategy_database_template` | 更新模板字段 |
| `delete_strategy_database_template` | 删除模板（若仍被绑定占用需先处理绑定） |

修改模板后，若需要让运行中的机器人加载新参数，逻辑与 Web 一致：**有启用的合约绑定时会触发自动重启**（由服务端统一处理）。

### 12.3 合约绑定：启停 vs 删除

| 用户说法 | 应执行 | 说明 |
|----------|--------|------|
| 停止 / 暂停 / 关闭 BTC 策略 | `stop_strategy_database_binding` 或 `update_strategy_database_binding`（`enabled: false`） | **保留**绑定记录，仅不跑 |
| 重新开启 | `start_strategy_database_binding` 或 `update_strategy_database_binding`（`enabled: true`） | |
| **删除**某合约配置 | `delete_strategy_database_binding` 且 **`confirm_delete: true`** | 会先要求用户明确要删；缺省时服务端会提示用「停止」而非删除 |

绑定变更成功后，服务端会 **自动同步内嵌机器人**（有启用绑定时重启，全无则停止），**不要**再对用户说「必须手动重启控制台进程」。

### 12.4 绑定 CRUD（完整）

| 工具 | 作用 |
|------|------|
| `create_strategy_database_binding` | 新增强制与某币对、某模板的绑定 |
| `update_strategy_database_binding` | 改资金、排序、覆盖参数、`enabled` 等 |
| `delete_strategy_database_binding` | 删除绑定（需 `confirm_delete: true`） |

实现与系统提示摘要：`/Volumes/TRANSCEND/works/objects/py/trading/web/services/llm_tools.py`、`llm_context.py`、`strategy_db_llm.py`。
