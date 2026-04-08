"""大模型 function calling：由模型决定是否拉取账户/流水，而非每次请求附带全文。"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from web.services import runtime_settings_service as runtime_settings_svc
from web.services import strategy_db_llm
from web.services.binance_futures_tools import (
    binance_futures_account_json,
    binance_futures_force_orders_json,
    binance_futures_funding_fees_json,
    binance_futures_income_flow_json,
    binance_futures_income_json,
    binance_futures_open_algo_orders_json,
    binance_futures_open_orders_json,
    binance_futures_recent_orders_json,
    binance_futures_user_trades_json,
)
from web.services.binance_market_context import binance_futures_market_snapshot_text
from web.services.llm_context import account_snapshot_text, recent_journal_lines
from web.services.stats_service import pnl_window_stats
from web.services.trading_strategy_context import trading_strategy_snapshot_json
from web.services.trading_strategy_update import apply_strategy_updates
from web.services.web_search import run_web_search

# OpenAI 兼容 tools 定义（供 /v1/chat/completions）
TRADING_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_trading_strategy_config",
            "description": (
                "读取 binance/config.yaml：含 mode=legacy 或 per_symbol（symbol_strategies 为每币选 swing/scalp），"
                "以及 symbol_overrides、合并后的 strategies_resolved（含 bind_symbol、strategy_key）。"
                "当 strategy_source=database 时，实盘策略以 Web「策略库」PostgreSQL 为准，应同时或优先调用 "
                "get_strategy_database_config 查看模板与合约绑定；本工具仍反映 YAML 中残留片段（可能为空）。"
                "不含 API 密钥。"
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_trading_strategy_config",
            "description": (
                "在允许字段内修改 binance/config.yaml 中 strategies.swing 或 strategies.scalp。"
                "仅接受白名单键（与 get_trading_strategy_config 返回的字段同源，如 entry_threshold、capital、"
                "symbols、cooldown_seconds 等）；写入前会备份为 binance/config.yaml.bak。"
                "仅在 strategy_source=yaml/auto 时可写。若 strategy_source=database，"
                "必须改用 create/update/delete_strategy_database_* 工具维护 PostgreSQL 策略库。"
                "yaml/auto 模式下，用户明确要求改参数且已理解风险时调用；修改后须重启 python main.py 才会生效。"
                "不要编造字段名；若不确定先 get_trading_strategy_config。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "strategy_name": {
                        "type": "string",
                        "enum": ["swing", "scalp"],
                        "description": "要修改的策略",
                    },
                    "updates": {
                        "type": "object",
                        "description": "字段名→新值，仅允许策略白名单键",
                    },
                },
                "required": ["strategy_name", "updates"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_strategy_database_config",
            "description": (
                "读取 Web 策略库（PostgreSQL）：全部 strategy_templates 与 symbol_strategy_bindings，"
                "含模板 id、params、绑定 id、合约、template_id、资金、enabled、extra_params。"
                "任意模式均可读；用户问「策略库」「合约绑定」「模板参数」时优先调用。"
                "写操作见 create/update/delete_strategy_database_* 工具，仅当 strategy_source=database 时允许。"
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_strategy_database_template",
            "description": (
                "在策略库中新建策略模板（swing/scalp 参数字典）。需 strategy_source=database。"
                "会写数据库；若当前有启用的合约绑定，将自动重启内嵌机器人使参数生效。"
                "用户明确要求且理解风险时调用；不要编造 params 键名，不确定时先 get_strategy_database_config。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "模板名称，唯一"},
                    "base_kind": {"type": "string", "enum": ["swing", "scalp"]},
                    "params": {
                        "type": "object",
                        "description": "与 profile 策略字段同名的参数对象，可空",
                    },
                },
                "required": ["name", "base_kind"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_strategy_database_template",
            "description": (
                "按 template_id 更新策略模板名称、类型或整包 params（传 params 时为全量替换）。"
                "需 strategy_source=database；有启用绑定时会尝试重启内嵌机器人。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "template_id": {"type": "integer"},
                    "name": {"type": "string", "description": "可选，新名称"},
                    "base_kind": {"type": "string", "enum": ["swing", "scalp"], "description": "可选"},
                    "params": {
                        "type": "object",
                        "description": "可选；若提供则整体替换模板 params",
                    },
                },
                "required": ["template_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_strategy_database_template",
            "description": (
                "删除策略模板（template_id）。若仍有合约绑定引用则失败。"
                "需 strategy_source=database。"
            ),
            "parameters": {
                "type": "object",
                "properties": {"template_id": {"type": "integer"}},
                "required": ["template_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_strategy_database_binding",
            "description": (
                "新增合约绑定：symbol + template_id + capital_usdt。需 strategy_source=database。"
                "保存后会按绑定启用情况自动启动/重启/停止内嵌机器人（与 Web 一致）。"
                "extra_params 可覆盖模板字段。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "如 BTCUSDT"},
                    "template_id": {"type": "integer"},
                    "capital_usdt": {"type": "number"},
                    "enabled": {"type": "boolean", "description": "默认 true"},
                    "sort_order": {"type": "integer", "description": "默认 0"},
                    "extra_params": {"type": "object"},
                },
                "required": ["symbol", "template_id", "capital_usdt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_strategy_database_binding",
            "description": (
                "按 binding_id 更新合约绑定（模板、资金、启用、排序、extra_params）。"
                "需 strategy_source=database；保存后自动联动机器人启停。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "binding_id": {"type": "integer"},
                    "template_id": {"type": "integer"},
                    "capital_usdt": {"type": "number"},
                    "enabled": {"type": "boolean"},
                    "sort_order": {"type": "integer"},
                    "extra_params": {"type": "object"},
                },
                "required": ["binding_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stop_strategy_database_binding",
            "description": (
                "停止/暂停某个合约策略（非删除）：本质是将绑定 enabled=false。"
                "支持传 binding_id 或 symbol（二选一，优先 binding_id）。"
                "需 strategy_source=database；执行后自动联动机器人启停。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "binding_id": {"type": "integer"},
                    "symbol": {"type": "string", "description": "如 BTCUSDT"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_strategy_database_binding",
            "description": (
                "启动某个合约策略（非新建）：本质是将绑定 enabled=true。"
                "支持传 binding_id 或 symbol（二选一，优先 binding_id）。"
                "需 strategy_source=database；执行后自动联动机器人启停。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "binding_id": {"type": "integer"},
                    "symbol": {"type": "string", "description": "如 BTCUSDT"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_strategy_database_binding",
            "description": (
                "按 binding_id 删除合约绑定（危险操作）。需 strategy_source=database；删除后自动联动机器人。"
                "必须显式传 confirm_delete=true 才执行；若只是想停用请改用 stop_strategy_database_binding。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "binding_id": {"type": "integer"},
                    "confirm_delete": {"type": "boolean"},
                },
                "required": ["binding_id", "confirm_delete"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_runtime_trading_settings",
            "description": (
                "读取 PostgreSQL 中的运行时交易配置（与 config.yaml 深度合并后的结果）："
                "db_strategy_adaptive（规则式按流水调绑定参数）、market_regime_adaptive（ATR 分位行情分桶写锚点）、"
                "strategy_growth（打分门槛成长）、profile_hot_reload_sec（热重载策略参数的间隔秒数）、"
                "telegram（含 notify 各事件开关，与 Web「运行时」页一致）、llm_adaptive 等。"
                "用户问「自动调参」「自适应间隔」「热重载」或需根据表现调策略频率时调用。"
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_runtime_trading_settings",
            "description": (
                "部分更新 PostgreSQL 运行时配置（与 YAML 合并，库覆盖文件）。"
                "例如 {\"db_strategy_adaptive\": {\"enabled\": true, \"interval_sec\": 3600}, "
                "\"market_regime_adaptive\": {\"enabled\": true, \"interval_sec\": 3600}, "
                "\"profile_hot_reload_sec\": 90, "
                "\"telegram\": {\"notify\": {\"algo_sl_tp\": true, \"risk_alert\": true}}}。"
                "修改后内嵌机器人会在约 30 秒内拉取（含 Telegram notify）；热重载会按 profile_hot_reload_sec 从库重新加载各合约策略参数。"
                "须用户明确同意调整自动交易行为时调用；不要编造键名。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "patch": {
                        "type": "object",
                        "description": "与现有库内 config 深度合并的对象",
                    },
                },
                "required": ["patch"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_account_snapshot",
            "description": (
                "查询当前币安合约账户：测试网/主网、USDT 余额、非零持仓明细（GET /fapi/v2/positionRisk 全字段，"
                "与 Web 概览同源）。用户问余额、持仓、多少钱、完整/详细持仓时调用；"
                "调用后须将工具返回的正文完整转述给用户，勿压缩为一句。"
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_journal_recent",
            "description": (
                "仅本机 PostgreSQL 中机器人写入的 trade_journal_events（程序内平仓/开仓等），不是币安网页「资金流水」。"
                "用户问「交易流水」「资金流水」「有没有成交记录」时不要用本工具代替交易所接口；应改用 get_binance_futures_transaction_flow。"
                "本工具适用于：用户明确要机器人日志、或对账本地 PG（主）/可选 CSV 备份时。可指定 hours（24=一天、168=一周）与 limit。"
                "盈亏汇总用 get_binance_futures_income，勿用本工具。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "hours": {
                        "type": "integer",
                        "description": "UTC 回溯小时数，默认 24，最大 168",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "最多返回多少条事件，默认 200，最大 500",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_pnl_summary",
            "description": (
                "仅统计本机 PostgreSQL 里已同步的平仓事件（CSV→journal），不是交易所权威数据。"
                "用户问「总盈亏、累计、历史以来、开户以来」时不要用本工具作主结论，应优先 get_binance_futures_income（period=all）。"
                "用户问「一周/最近几天盈亏」时：可与 get_binance_futures_income 一起用，"
                "但绝不能只依赖本工具——若 close_trades=0 或 must_also_query_exchange=true，"
                "须再调用 get_binance_futures_income（period 与天数对应，如 7 天用 7d）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "description": "回溯天数，默认 7；一月约 30，最多 90",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_binance_futures_income",
            "description": (
                "币安 U 本位 GET /fapi/v1/income：用户问盈亏时的权威数据源（费后净）。必须调用，不要仅依赖 get_pnl_summary。"
                "语义：用户问「总盈亏、累计、历史以来、总共亏/赚多少、有史以来」且未限定「最近」时，period 必须用 all（自可查起的全量汇总，含手续费与资金费）。"
                "用户明确「最近一周/7天/本月」等时，period 用 7d、30d 等与语境一致。"
                "答复时引用 pnl_components：realized_trading_pnl_usdt、commission_usdt、funding_fee_usdt、"
                "total_pnl_usdt（三者之和）；highlights.net_after_fees_usdt 与 total_pnl_usdt 相同。"
                "勿仅用 realized 代表「总」盈亏；勿把 7d 窗口说成「历史总」。"
                "密钥环境=testnet 或主网由 config 决定。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "period": {
                        "type": "string",
                        "description": "all=总/累计（尽可能长历史）；1d|7d|30d|90d=最近 N 天；未说「最近」的「总」问法用 all",
                        "enum": ["all", "1d", "7d", "30d", "90d"],
                    },
                    "income_type": {
                        "type": "string",
                        "description": "可选：REALIZED_PNL、COMMISSION、FUNDING_FEE；省略则汇总全部类型",
                    },
                    "symbol": {
                        "type": "string",
                        "description": "可选，仅统计某一交易对，如 ETHUSDT",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_binance_futures_open_orders",
            "description": "币安 GET /fapi/v1/openOrders：当前挂单。symbol 省略则返回全合约挂单（可能较多）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "可选，如 ETHUSDT"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_binance_futures_recent_orders",
            "description": "币安 GET /fapi/v1/allOrders：某合约最近历史订单（需 symbol）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "合约，如 ETHUSDT"},
                    "limit": {"type": "integer", "description": "默认 20，最大 100"},
                },
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_binance_futures_user_trades",
            "description": (
                "币安 GET /fapi/v1/userTrades：成交明细（含 realizedPnl、commission）。"
                "用于核对单笔成交；与 income 汇总口径不同。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "合约，如 ETHUSDT"},
                    "hours": {"type": "integer", "description": "回溯小时，默认 24，最大 168"},
                    "limit": {"type": "integer", "description": "条数上限，默认 100，最大 1000"},
                },
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_binance_futures_account",
            "description": (
                "币安 GET /fapi/v2/account：账户总资产、全仓资产列表、非零持仓摘要；"
                "与 get_account_snapshot(positionRisk) 互补，用户问「总权益」「钱包余额结构」时调用。"
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_binance_futures_transaction_flow",
            "description": (
                "币安 U 本位网页「资金流水」同源：GET /fapi/v1/income（测试网与主网由 binance/config 密钥环境决定）。"
                "用户问交易流水、资金流水、最近手续费/已实现盈亏/资金费、或对账时**必须优先调用本工具**；"
                "要「全部/历史」流水时 period=all；仅最近用 7d 等。"
                "返回 sum_by_income_type、recent_rows、pnl_components（含手续费+资金费+交易盈亏合计）。"
                "income_type 省略为全部类型；仅 Funding 用 get_binance_futures_funding_fee_history。"
                "禁止因 get_journal_recent 为空就断言「无流水」——本工具才是交易所侧记录。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "period": {
                        "type": "string",
                        "enum": ["all", "1d", "7d", "30d", "90d"],
                        "description": "总流水/对账用 all；仅最近用 7d 等；默认 7d",
                    },
                    "income_type": {
                        "type": "string",
                        "description": "可选，只查看一类：REALIZED_PNL、COMMISSION、FUNDING_FEE、TRANSFER 等；省略为全部",
                    },
                    "symbol": {"type": "string", "description": "可选，如 ETHUSDT"},
                    "max_detail_rows": {
                        "type": "integer",
                        "description": "明细最多条数，默认 100，最大 500",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_binance_futures_funding_fee_history",
            "description": (
                "币安合约网页「资金费用」同源：GET /fapi/v1/income 且 incomeType=FUNDING_FEE（资金费率结算记录）。"
                "用户专门问资金费、Funding、过夜费时调用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "period": {
                        "type": "string",
                        "enum": ["all", "1d", "7d", "30d", "90d"],
                        "description": "历史累计用 all；默认 7d",
                    },
                    "symbol": {"type": "string", "description": "可选"},
                    "max_detail_rows": {"type": "integer", "description": "明细条数，默认 100"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_binance_futures_force_orders",
            "description": (
                "币安 GET /fapi/v1/forceOrders：强平 / ADL（自动减仓）历史。用户问强平、爆仓、ADL 时调用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "可选"},
                    "auto_close_type": {
                        "type": "string",
                        "description": "可选 LIQUIDATION 或 ADL",
                    },
                    "hours": {"type": "integer", "description": "回溯小时，默认 168，最大 720"},
                    "limit": {"type": "integer", "description": "条数上限，默认 50，最大 100"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_binance_futures_open_algo_orders",
            "description": (
                "币安 GET /fapi/v1/openAlgoOrders：当前条件单（止盈止损等 Algo）。"
                "与 get_binance_futures_open_orders 互补；部分 STOP/TP 只在此接口。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "可选，筛选单一合约"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_futures_market_snapshot",
            "description": (
                "从本机已配置的币安 U 本位合约 API 拉取公开行情数据（与 Web K 线同源 market_client）："
                "24h 涨跌幅与成交量、标记价/指数价、持仓量、资金费率、K 线窗口摘要等。"
                "用户问走势、量能、ETH/BTC 等技术分析或「结合盘面」时优先调用；"
                "再视需要配合 web_search 看新闻。symbol 如 ETHUSDT、BTCUSDT。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {
                        "type": "string",
                        "description": "合约交易对，如 ETHUSDT、BTCUSDT；可省略 USDT 后缀。默认 ETHUSDT",
                    },
                    "interval": {
                        "type": "string",
                        "description": "K 线周期：1m 5m 15m 1h 4h 1d 等，默认 4h",
                    },
                    "kline_limit": {
                        "type": "integer",
                        "description": "K 线根数 10～300，默认 48",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "互联网搜索公开网页摘要。用户问行情展望、量能、资金费率、近期新闻、宏观时调用；"
                "不可查本机账户/流水（用 get_account_snapshot / get_journal_recent）。"
                "务必结合系统给出的「当前时间锚点」构造 query：包含当前年份/月份或 recent/latest/24h volume/funding rate 等，"
                "避免泛化「未来行情」只命中旧文章；同一话题可多次调用换不同关键词（价格、成交量、Layer2、ETF/监管）。"
                "返回 JSON 含 as_of_utc；你须基于摘要做结构化分析，勿只输出工具调用式句子或陈旧年份区间。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "检索词，须体现「近期」与维度，例如：ETH price March 2026、Ethereum trading volume 24h、"
                            "ETH funding rate、Ethereum ETF news recent"
                        ),
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "返回条数 1～10，默认 5",
                    },
                },
                "required": ["query"],
            },
        },
    },
]


def execute_tool(
    name: str,
    arguments_json: str,
    trading_root: Path,
    db: Session,
) -> str:
    """执行单个工具，返回给模型的字符串（多为 JSON）。"""
    try:
        args = json.loads(arguments_json) if arguments_json.strip() else {}
    except json.JSONDecodeError:
        args = {}

    if name == "get_trading_strategy_config":
        return json.dumps(trading_strategy_snapshot_json(trading_root), ensure_ascii=False)

    if name == "update_trading_strategy_config":
        src = strategy_db_llm.strategy_source_from_yaml(trading_root)
        if src == "database":
            return json.dumps(
                {
                    "ok": False,
                    "error": (
                        "当前 strategy_source=database，已禁止修改 YAML 策略。"
                        "请改用 create/update/delete_strategy_database_* 工具维护模板与合约绑定，"
                        "系统会自动联动机器人启停。"
                    ),
                },
                ensure_ascii=False,
            )
        sn = str(args.get("strategy_name") or "").strip().lower()
        upd = args.get("updates")
        if not isinstance(upd, dict):
            upd = {}
        return json.dumps(apply_strategy_updates(trading_root, sn, upd), ensure_ascii=False)

    if name == "get_strategy_database_config":
        return json.dumps(strategy_db_llm.snapshot(trading_root, db), ensure_ascii=False)

    if name == "create_strategy_database_template":
        p = args.get("params")
        return json.dumps(
            strategy_db_llm.create_template(
                trading_root,
                db,
                name=str(args.get("name") or ""),
                base_kind=str(args.get("base_kind") or ""),
                params=p if isinstance(p, dict) else {},
            ),
            ensure_ascii=False,
        )

    if name == "update_strategy_database_template":
        kw: dict[str, Any] = {"template_id": int(args.get("template_id"))}
        if args.get("name") is not None:
            kw["name"] = str(args["name"])
        if args.get("base_kind") is not None:
            kw["base_kind"] = str(args["base_kind"])
        if isinstance(args.get("params"), dict):
            kw["params"] = args["params"]
        return json.dumps(strategy_db_llm.update_template(trading_root, db, **kw), ensure_ascii=False)

    if name == "delete_strategy_database_template":
        return json.dumps(
            strategy_db_llm.delete_template(
                trading_root, db, template_id=int(args.get("template_id"))
            ),
            ensure_ascii=False,
        )

    if name == "create_strategy_database_binding":
        ep = args.get("extra_params")
        return json.dumps(
            strategy_db_llm.create_binding(
                trading_root,
                db,
                symbol=str(args.get("symbol") or ""),
                template_id=int(args.get("template_id")),
                capital_usdt=float(args.get("capital_usdt")),
                enabled=bool(args.get("enabled", True)),
                sort_order=int(args.get("sort_order") if args.get("sort_order") is not None else 0),
                extra_params=ep if isinstance(ep, dict) else None,
            ),
            ensure_ascii=False,
        )

    if name == "update_strategy_database_binding":
        ukw: dict[str, Any] = {"binding_id": int(args.get("binding_id"))}
        if args.get("template_id") is not None:
            ukw["template_id"] = int(args["template_id"])
        if args.get("capital_usdt") is not None:
            ukw["capital_usdt"] = float(args["capital_usdt"])
        if args.get("enabled") is not None:
            ukw["enabled"] = bool(args["enabled"])
        if args.get("sort_order") is not None:
            ukw["sort_order"] = int(args["sort_order"])
        if isinstance(args.get("extra_params"), dict):
            ukw["extra_params"] = args["extra_params"]
        return json.dumps(strategy_db_llm.update_binding(trading_root, db, **ukw), ensure_ascii=False)

    if name == "stop_strategy_database_binding":
        bid = args.get("binding_id")
        if bid is None:
            sym = str(args.get("symbol") or "").strip().upper()
            if not sym:
                return json.dumps(
                    {"ok": False, "error": "stop 需提供 binding_id 或 symbol"},
                    ensure_ascii=False,
                )
            row = db.query(strategy_db_llm.SymbolStrategyBinding).filter(strategy_db_llm.SymbolStrategyBinding.symbol == sym).first()
            if row is None:
                return json.dumps({"ok": False, "error": f"未找到绑定: {sym}"}, ensure_ascii=False)
            bid = row.id
        out = strategy_db_llm.update_binding(trading_root, db, binding_id=int(bid), enabled=False)
        out["operation"] = "stop"
        out["semantic"] = "停用策略（enabled=false），非删除"
        return json.dumps(out, ensure_ascii=False)

    if name == "start_strategy_database_binding":
        bid = args.get("binding_id")
        if bid is None:
            sym = str(args.get("symbol") or "").strip().upper()
            if not sym:
                return json.dumps(
                    {"ok": False, "error": "start 需提供 binding_id 或 symbol"},
                    ensure_ascii=False,
                )
            row = db.query(strategy_db_llm.SymbolStrategyBinding).filter(strategy_db_llm.SymbolStrategyBinding.symbol == sym).first()
            if row is None:
                return json.dumps({"ok": False, "error": f"未找到绑定: {sym}"}, ensure_ascii=False)
            bid = row.id
        out = strategy_db_llm.update_binding(trading_root, db, binding_id=int(bid), enabled=True)
        out["operation"] = "start"
        out["semantic"] = "启用策略（enabled=true）"
        return json.dumps(out, ensure_ascii=False)

    if name == "delete_strategy_database_binding":
        if not bool(args.get("confirm_delete", False)):
            return json.dumps(
                {
                    "ok": False,
                    "error": "删除绑定需要 confirm_delete=true。若你只想停止策略，请用 stop_strategy_database_binding。",
                },
                ensure_ascii=False,
            )
        return json.dumps(
            strategy_db_llm.delete_binding(trading_root, db, binding_id=int(args.get("binding_id"))),
            ensure_ascii=False,
        )

    if name == "get_runtime_trading_settings":
        merged = runtime_settings_svc.get_merged_config(db, str(trading_root / "binance" / "config.yaml"))
        raw = runtime_settings_svc.get_raw_db_config(db)
        return json.dumps(
            {"ok": True, "merged": merged, "database_patch": raw},
            ensure_ascii=False,
        )

    if name == "update_runtime_trading_settings":
        patch = args.get("patch")
        if not isinstance(patch, dict):
            return json.dumps({"ok": False, "error": "patch 须为对象"}, ensure_ascii=False)
        out = runtime_settings_svc.update_merged_config(db, patch)
        merged = runtime_settings_svc.get_merged_config(db, str(trading_root / "binance" / "config.yaml"))
        return json.dumps({"ok": True, "stored": out, "merged": merged}, ensure_ascii=False)

    if name == "get_account_snapshot":
        text = account_snapshot_text(trading_root)
        # 不用 JSON 包裹，避免模型只读 ok/snapshot 仍做过度摘要；前缀强制全文转述
        return (
            "【须完整输出】以下为实时账户与持仓快照全文（含每行字段）。"
            "请向用户逐行呈现下列内容，保留所有数字与标签，禁止只写一句概括（如仅报币种与数量）。\n\n"
            + text
        )

    if name == "get_journal_recent":
        hours = int(args.get("hours") or 24)
        limit = int(args.get("limit") or 200)
        hours = max(1, min(hours, 168))
        limit = max(1, min(limit, 500))
        text = recent_journal_lines(db, hours=hours, limit=limit)
        p = "7d" if hours >= 120 else ("30d" if hours >= 720 else "1d")
        extra: dict[str, Any] = {
            "data_scope": "local_robot_postgresql_only",
            "not_binance_official": (
                "此为机器人 trade_journal_events，不等同币安资金流水。"
                "用户若要看交易所侧流水（含测试网），须调用 get_binance_futures_transaction_flow，"
                f"建议 period={p}。"
            ),
        }
        if "无流水" in text or "PostgreSQL" in text:
            extra["must_also_call_for_binance_flow"] = (
                "本地库无记录时**不得**向用户断言「无交易流水」。"
                "请立即调用 get_binance_futures_transaction_flow（period 建议 "
                f"{p}）拉取 GET /fapi/v1/income。"
            )
        return json.dumps(
            {"ok": True, "hours": hours, "limit": limit, "journal_text": text, **extra},
            ensure_ascii=False,
        )

    if name == "get_pnl_summary":
        days = int(args.get("days") or 7)
        days = max(1, min(days, 90))
        data = pnl_window_stats(db, days)
        close_n = int(data.get("close_trades") or 0)
        if days <= 1:
            period_hint = "1d"
        elif days <= 7:
            period_hint = "7d"
        elif days <= 30:
            period_hint = "30d"
        else:
            period_hint = "90d"
        payload: dict[str, Any] = {
            "ok": True,
            "data_source": "postgresql_trade_journal_events_only",
            "说明": (
                "total_realized_pnl_usdt 等为本地库平仓汇总；未 POST /sync/journal 时可能为空。"
                "total_realized_pnl_usdt 为窗口内全部平仓盈亏合计（负值即净亏损）；"
                "sum_losing_pnl_usdt 为亏损单之和（≤0）；sum_winning_pnl_usdt 为盈利单之和。"
            ),
            **data,
        }
        if close_n == 0:
            payload["must_also_query_exchange"] = True
            payload["instruction_for_model"] = (
                "本地库该窗口内无平仓记录——这不表示交易所在该时段无成交或盈亏。"
                "你必须立即再调用工具 get_binance_futures_income，参数 period 建议为 "
                f"{period_hint}（与用户问的 {days} 天对齐），用 get_binance_futures_income 返回的 "
                "pnl_components.total_pnl_usdt 及三项分项；禁止仅依据本工具断言「无交易」。"
            )
            payload["suggested_next_call"] = {
                "tool": "get_binance_futures_income",
                "arguments": {"period": period_hint},
            }
        return json.dumps(payload, ensure_ascii=False)

    if name == "get_binance_futures_income":
        period = str(args.get("period") or "7d").strip()
        sym_raw = args.get("symbol")
        sym = str(sym_raw).strip().upper() if sym_raw else None
        it_raw = args.get("income_type")
        it = str(it_raw).strip() if it_raw else None
        data = binance_futures_income_json(
            trading_root, period, income_type=it, symbol=sym
        )
        return json.dumps(
            {
                "说明": (
                    "答复盈亏时：用 pnl_components 报 total_pnl_usdt 及三项分项；"
                    "与 highlights.net_after_fees_usdt 一致。勿仅用 realized_pnl_usdt 代表总盈亏。"
                ),
                **data,
            },
            ensure_ascii=False,
        )

    if name == "get_binance_futures_open_orders":
        sym_raw = args.get("symbol")
        sym = str(sym_raw).strip().upper() if sym_raw else None
        return json.dumps(
            binance_futures_open_orders_json(trading_root, symbol=sym), ensure_ascii=False
        )

    if name == "get_binance_futures_recent_orders":
        sym = str(args.get("symbol") or "ETHUSDT").strip().upper()
        limit = int(args.get("limit") or 20)
        return json.dumps(
            binance_futures_recent_orders_json(trading_root, sym, limit=limit),
            ensure_ascii=False,
        )

    if name == "get_binance_futures_user_trades":
        sym = str(args.get("symbol") or "ETHUSDT").strip().upper()
        hours = int(args.get("hours") or 24)
        limit = int(args.get("limit") or 100)
        return json.dumps(
            binance_futures_user_trades_json(trading_root, sym, hours=hours, limit=limit),
            ensure_ascii=False,
        )

    if name == "get_binance_futures_account":
        return json.dumps(binance_futures_account_json(trading_root), ensure_ascii=False)

    if name == "get_binance_futures_transaction_flow":
        period = str(args.get("period") or "7d").strip()
        sym_raw = args.get("symbol")
        sym = str(sym_raw).strip().upper() if sym_raw else None
        it_raw = args.get("income_type")
        it = str(it_raw).strip() if it_raw else None
        mdr = int(args.get("max_detail_rows") or 100)
        data = binance_futures_income_flow_json(
            trading_root,
            period,
            income_type=it,
            symbol=sym,
            max_detail_rows=mdr,
        )
        return json.dumps(data, ensure_ascii=False)

    if name == "get_binance_futures_funding_fee_history":
        period = str(args.get("period") or "7d").strip()
        sym_raw = args.get("symbol")
        sym = str(sym_raw).strip().upper() if sym_raw else None
        mdr = int(args.get("max_detail_rows") or 100)
        data = binance_futures_funding_fees_json(
            trading_root, period, symbol=sym, max_detail_rows=mdr
        )
        return json.dumps(data, ensure_ascii=False)

    if name == "get_binance_futures_force_orders":
        sym_raw = args.get("symbol")
        sym = str(sym_raw).strip().upper() if sym_raw else None
        act = args.get("auto_close_type")
        act = str(act).strip() if act else None
        hours = int(args.get("hours") or 168)
        limit = int(args.get("limit") or 50)
        data = binance_futures_force_orders_json(
            trading_root,
            symbol=sym,
            auto_close_type=act,
            hours=hours,
            limit=limit,
        )
        return json.dumps(data, ensure_ascii=False)

    if name == "get_binance_futures_open_algo_orders":
        sym_raw = args.get("symbol")
        sym = str(sym_raw).strip().upper() if sym_raw else None
        return json.dumps(
            binance_futures_open_algo_orders_json(trading_root, symbol=sym),
            ensure_ascii=False,
        )

    if name == "get_futures_market_snapshot":
        sym = str(args.get("symbol") or "ETHUSDT").strip()
        iv = str(args.get("interval") or "4h").strip()
        kl = int(args.get("kline_limit") or 48)
        text = binance_futures_market_snapshot_text(trading_root, sym, interval=iv, kline_limit=kl)
        return (
            "【币安合约行情快照】以下为交易所 API 实测数据，请用于分析；数据为历史/时点快照，非投资建议。\n\n"
            + text
        )

    if name == "web_search":
        q = str(args.get("query") or "").strip()
        mr = int(args.get("max_results") or 5)
        raw = run_web_search(q, mr)
        return (
            "【网络检索】以下为公开网页摘要（JSON，含 as_of_utc / as_of_beijing）。"
            "请对齐该时刻与系统「当前时间锚点」：优先采信近期走势、量能、资金费率相关摘要，对仅含旧年份区间的网页应降权或说明时效。"
            "在摘要基础上给出你的分析（因素、情景、风险与不确定性），勿只列 bullet 或复述 query；勿输出类似「web_search(query=…)」的伪代码。"
            "结尾提示不构成投资建议。\n\n"
            + raw
        )

    return json.dumps({"ok": False, "error": f"unknown tool: {name}"}, ensure_ascii=False)


def _make_synthetic_tool_call(name: str, arguments_json: str) -> dict[str, Any]:
    return {
        "id": f"call_{uuid.uuid4().hex[:16]}",
        "type": "function",
        "function": {"name": name, "arguments": arguments_json or "{}"},
    }


def parse_text_tool_calls(content: str) -> list[dict[str, Any]] | None:
    """
    部分本地模型不把 tool 写进 API 的 tool_calls，而是把 XML/伪 JSON 打在 content 里，例如：
    <tool_call>{"name": "get_account_snapshot", ...}</tool_call>
    此处解析为与 OpenAI 一致的 tool_calls 列表，供后续执行。
    """
    if not content or not content.strip():
        return None
    out: list[dict[str, Any]] = []

    for m in re.finditer(r"<tool_call>\s*([\s\S]*?)\s*</tool_call>", content, re.IGNORECASE):
        raw = m.group(1).strip()
        tc = _parse_one_tool_block(raw)
        if tc:
            out.append(tc)

    if out:
        return out

    stripped = content.strip()
    _known = (
        "get_trading_strategy_config",
        "update_trading_strategy_config",
        "get_strategy_database_config",
        "create_strategy_database_template",
        "update_strategy_database_template",
        "delete_strategy_database_template",
        "create_strategy_database_binding",
        "update_strategy_database_binding",
        "stop_strategy_database_binding",
        "start_strategy_database_binding",
        "delete_strategy_database_binding",
        "get_runtime_trading_settings",
        "update_runtime_trading_settings",
        "get_account_snapshot",
        "get_journal_recent",
        "get_pnl_summary",
        "get_binance_futures_income",
        "get_binance_futures_transaction_flow",
        "get_binance_futures_funding_fee_history",
        "get_binance_futures_force_orders",
        "get_binance_futures_open_orders",
        "get_binance_futures_open_algo_orders",
        "get_binance_futures_recent_orders",
        "get_binance_futures_user_trades",
        "get_binance_futures_account",
        "get_futures_market_snapshot",
        "web_search",
    )
    if stripped.startswith("{") and any(k in stripped for k in _known):
        tc = _parse_one_tool_block(stripped)
        if tc:
            return [tc]

    return None


def _parse_one_tool_block(raw: str) -> dict[str, Any] | None:
    """从一段 JSON 或残缺 JSON 里取出 name + arguments。"""
    raw = raw.strip()
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict) and obj.get("name"):
            name = str(obj["name"])
            args = obj.get("arguments", "{}")
            if isinstance(args, dict):
                args = json.dumps(args, ensure_ascii=False)
            elif not isinstance(args, str):
                args = json.dumps(args, ensure_ascii=False)
            return _make_synthetic_tool_call(name, args)
    except json.JSONDecodeError:
        pass

    nm = re.search(r'"name"\s*:\s*"([^"]+)"', raw)
    if not nm:
        return None
    name = nm.group(1)

    am = re.search(r'"arguments"\s*:\s*(\{[\s\S]*\})', raw)
    if am:
        args = am.group(1)
    else:
        # 无效 JSON 如 {"name": "get_account_snapshot", "{}"} —— 无 arguments 键时按空参
        args = "{}"

    return _make_synthetic_tool_call(name, args)


def run_chat_with_tools(
    client: Any,
    messages: list[dict[str, Any]],
    trading_root: Path,
    db: Session,
    *,
    temperature: float = 0.2,
    max_tokens: int = 4096,
    max_rounds: int = 8,
) -> str:
    """
    非流式多轮：直到模型不再请求 tool_calls，返回最终 assistant 文本。
    client 需实现 chat_completion(...) -> dict（完整 API JSON）。
    """
    msgs: list[dict[str, Any]] = [dict(m) for m in messages]

    for _ in range(max_rounds):
        data = client.chat_completion(
            msgs,
            tools=TRADING_TOOLS,
            tool_choice="auto",
            temperature=temperature,
            max_tokens=max_tokens,
        )
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        tool_calls = msg.get("tool_calls")
        content = (msg.get("content") or "") or ""

        # 部分 oMLX/模型把工具写进正文而非 tool_calls，这里兼容解析
        parsed_from_text: list[dict[str, Any]] | None = None
        if not tool_calls and content.strip():
            parsed_from_text = parse_text_tool_calls(content)
            if parsed_from_text:
                tool_calls = parsed_from_text

        if tool_calls:
            # 追加 assistant（含 tool_calls）；content 可为 null
            asst: dict[str, Any] = {"role": "assistant", "content": msg.get("content")}
            if asst["content"] is None:
                asst["content"] = ""
            # 若工具来自正文解析，去掉 <tool_call> 块避免污染后续轮次
            if parsed_from_text:
                asst["content"] = re.sub(
                    r"<tool_call>[\s\S]*?</tool_call>",
                    "",
                    asst["content"],
                    flags=re.IGNORECASE,
                ).strip()
            asst["tool_calls"] = tool_calls
            msgs.append(asst)

            for tc in tool_calls:
                fn = tc.get("function") or {}
                tname = fn.get("name") or ""
                targ = fn.get("arguments") or "{}"
                tid = tc.get("id") or ""
                out = execute_tool(tname, targ, trading_root, db)
                msgs.append(
                    {
                        "role": "tool",
                        "tool_call_id": tid,
                        "content": out,
                    }
                )
            continue

        # 取自然语言回复
        if content.strip() != "":
            return str(content).strip()

        # 某些实现会返回空 content
        finish = choice.get("finish_reason")
        if finish == "stop":
            return ""

    return "（工具调用轮数过多或模型未返回有效内容，请重试或关闭工具模式改用附带上下文。）"
