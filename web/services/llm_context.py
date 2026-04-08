"""为页面大模型组装上下文（脱敏摘要）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from web.models import TradeJournalEvent

SYSTEM = (
    "你是加密货币交易辅助助手，用中文回复。"
    "风格：按需作答、简洁优先。简单问题（如只要余额、持仓数量、是测试网还是主网）"
    "直接给结论，一两句话即可，不要套话、不要分点堆砌、不要加 emoji，"
    "不要主动复述上下文里的内部字段名或调试信息。"
    "仅在用户问及分析、原因、风险或数据明显缺失时，再补充必要说明；"
    "一句简短风险提示足够，勿重复免责声明。"
    "上下文中的快照若可用则直接引用数字；若接口失败则简短说明无法获取，勿编造。"
    "不构成投资建议；实盘以程序与风控为准。"
)

# 工具调用模式：不预先附带长上下文，由模型按需发起 function call
SYSTEM_TOOLS = (
    SYSTEM
    + "\n\n请使用接口提供的 tools（function calling）查询，不要自己在回复里输出 "
    "`<tool_call>` 标签或伪 JSON；系统会自动执行工具。"
    "用户问当前交易策略、swing/scalp 参数、阈值/止损/资金分配时："
    "若 strategy_source=database，优先用 get_strategy_database_config（模板+合约绑定）；"
    "若 strategy_source=yaml/auto，可用 get_trading_strategy_config。"
    "用户明确要修改时：database 模式用 create/update/delete_strategy_database_*；"
    "yaml/auto 模式才可用 update_trading_strategy_config（该模式需重启 main.py 生效）。"
    "运行时自动调参（自适应间隔、策略成长、从库热重载策略参数）用 get_runtime_trading_settings 读、"
    "update_runtime_trading_settings 写 PostgreSQL 合并配置；改前应先 get 并核对字段名与当前值，勿臆造键名。"
    "语义约束：用户说“停止/暂停/关闭某合约策略”时，必须执行 enabled=false（用 stop_strategy_database_binding 或 update_strategy_database_binding），"
    "不得删除绑定；只有用户明确说“删除/移除绑定”且确认后，才可调用 delete_strategy_database_binding。"
    "需要余额/持仓用 get_account_snapshot。"
    "用户问「交易流水」「资金流水」「币安流水」「最近手续费/已实现盈亏/资金费」或类似交易所记录时："
    "必须调用 get_binance_futures_transaction_flow（GET /fapi/v1/income，与网页资金流水一致；测试网/主网由 config 决定），"
    "禁止仅用 get_journal_recent 判断「有没有流水」——该工具只读本机 PostgreSQL 机器人日志，未入库时为空是正常的，不代表币安无记录。"
    "仅当用户明确要「机器人/程序/本地 PG 流水」（或可选 CSV 备份）时才用 get_journal_recent（hours：24=一天、168=一周）。"
    "用户问「总盈亏、累计盈亏、历史以来、总共亏多少、有史以来」且未限定「最近」时：必须调用 get_binance_futures_income，"
    "period 必须为 all，并用 pnl_components 报 total_pnl_usdt 及手续费、资金费三项；勿答成「最近7天」。"
    "用户明确问「最近一周/几天/本月盈亏、亏了多少」时：get_binance_futures_income 的 period 用 7d/30d 等与语境一致，"
    "同样用 total_pnl_usdt（=交易盈亏+手续费+资金费）。get_pnl_summary 仅辅助（本地同步），"
    "禁止在只调用 get_pnl_summary 且为空时向用户断言无交易。"
    "只看「资金费用」Funding 用 get_binance_futures_funding_fee_history；强平/ADL 用 get_binance_futures_force_orders；"
    "条件单列表用 get_binance_futures_open_algo_orders；"
    "挂单/历史订单/成交明细分别用 get_binance_futures_open_orders、get_binance_futures_recent_orders、get_binance_futures_user_trades；"
    "账户总权益结构用 get_binance_futures_account；"
    "需要盘面数据（价量、资金费率、K 线、持仓量等）用 get_futures_market_snapshot（币安 API，symbol 如 ETHUSDT）；"
    "需要新闻/宏观/链上外讯再用 web_search(query)。行情分析应优先结合 get_futures_market_snapshot 再辅以搜索。"
    "不要编造未经工具返回的数据。"
    "若用户只问余额或持仓概况，可简短回答；若用户要求完整/详细/全部/整个持仓、或类似交易所持仓页的信息，"
    "必须按工具返回中「每个合约」下的多行字段完整列出（可适度排版），不得压缩为一句话或只报数量。"
    "若工具返回正文以「【须完整输出】」开头，你必须将该快照剩余部分全文呈现给用户，不得删减。"
    "用户问未来行情、走势预测、宏观与币种观点时，不得仅以「无法预测」敷衍；应先 get_futures_market_snapshot 看实时/近期盘面，再 web_search 补充资讯。"
    "行情类回答须结合下方「当前时间锚点」：web_search 的检索关键词应含当前年/月或 recent/latest 等，可多次换 query；"
    "回答开头注明「截至……（UTC/北京时间）」；在摘要基础上给出有条理的分析（多空因素、情景、不确定性），区分事实与个人观点，勿把多年前旧报告当现价依据；结尾提示不构成投资建议。"
)

_CLOSE_EVENTS = frozenset({"CLOSE_FULL", "CLOSE_PARTIAL"})


def _now_anchor_block() -> str:
    """注入对话：锚定「现在」，避免模型用错误年份做检索与结论。"""
    now_utc = datetime.now(timezone.utc)
    cn = now_utc.astimezone(timezone(timedelta(hours=8)))
    return (
        "\n\n【当前时间锚点】"
        f"UTC {now_utc.strftime('%Y-%m-%d %H:%M:%S')}；"
        f"北京时间 {cn.strftime('%Y-%m-%d %H:%M:%S')}。"
        "涉及近期走势、量能、新闻、预测时均以此时为「现在」。"
        "分析行情时请先 get_futures_market_snapshot（币安 API）再视需要 web_search；"
        "调用 web_search 时 query 须含当前年份或「近期」「latest」等，避免只搜泛化词导致命中旧稿；"
        "对 ETH/BTC 等可多次搜索：新闻、宏观、生态等。"
    )


def _parse_pnl(s: str | None) -> float:
    if not s or not str(s).strip():
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _journal_window_summary(rows: list[TradeJournalEvent], window_hours: int) -> str:
    """与「最近 N 小时交易」语义对齐的摘要行（UTC）。"""
    if not rows:
        return f"过去 {window_hours} 小时（UTC）内无流水事件。"
    t0 = min(r.time_utc for r in rows)
    t1 = max(r.time_utc for r in rows)
    n_close = sum(1 for r in rows if r.event in _CLOSE_EVENTS)
    pnl_sum = sum(_parse_pnl(r.pnl_usdt_est) for r in rows if r.event in _CLOSE_EVENTS)
    parts = [
        f"查询窗口=过去 {window_hours} 小时（UTC），下列为窗口内事件（按时间正序），最多展示有限条。",
        f"事件时间跨度: {t0.isoformat()} ~ {t1.isoformat()}",
        f"条数={len(rows)}（其中平仓类 {n_close} 笔）",
    ]
    if n_close:
        parts.append(f"平仓盈亏合计(估): {round(pnl_sum, 4)} USDT")
    return "\n".join(parts)


def recent_journal_lines(session: Session, hours: int = 24, limit: int = 500) -> str:
    """
    按 UTC 滚动时间窗取流水，而不是「最近固定条数」，避免与「24 小时」描述不一致。
    高频时仍用 limit 防止上下文过长。
    """
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    q = (
        select(TradeJournalEvent)
        .where(TradeJournalEvent.time_utc >= cutoff)
        .order_by(TradeJournalEvent.time_utc.desc())
        .limit(limit)
    )
    rows = list(session.execute(q).scalars().all())
    if not rows:
        return (
            f"过去 {hours} 小时内 UTC：本机 PostgreSQL（trade_journal_events）无机器人事件。"
            "币安测试网/主网「资金流水」在交易所侧通常仍有记录——请用 get_binance_futures_transaction_flow "
            "（period：一周用 7d）拉取 GET /fapi/v1/income，与网页资金流水一致。"
        )

    rows_chrono = list(reversed(rows))
    header = _journal_window_summary(rows_chrono, hours)
    lines: list[str] = [header, ""]
    for r in rows_chrono:
        lines.append(
            f"{r.time_utc.isoformat()} {r.strategy} {r.symbol} {r.side} {r.event} "
            f"qty={r.qty} pnl={r.pnl_usdt_est or ''} {(r.reason or '')[:80]}"
        )
    return "\n".join(lines)


# Binance USDT-M GET /fapi/v2/positionRisk 常见字段（顺序即展示顺序，其余键名附后）
_POSITION_FIELD_ORDER: list[tuple[str, str]] = [
    ("symbol", "合约"),
    ("positionSide", "持仓方向"),
    ("positionAmt", "持仓数量"),
    ("entryPrice", "开仓均价"),
    ("breakEvenPrice", "盈亏平衡价"),
    ("markPrice", "标记价格"),
    ("liquidationPrice", "预估强平价"),
    ("unRealizedProfit", "未实现盈亏(USDT)"),
    ("leverage", "杠杆"),
    ("marginType", "保证金模式"),
    ("isolatedMargin", "逐仓占用保证金"),
    ("isolatedWallet", "逐仓钱包余额"),
    ("notional", "名义价值"),
    ("maxNotionalValue", "当前档位最大名义限额"),
    ("bidNotional", "买单名义"),
    ("askNotional", "卖单名义"),
    ("updateTime", "更新时间(UTC)"),
]


def _format_position_risk_block(p: dict[str, object]) -> str:
    """将单笔 positionRisk 行格式化为多行中文标签，并附带接口返回的其余键。"""
    lines: list[str] = []
    seen: set[str] = set()
    for key, label in _POSITION_FIELD_ORDER:
        if key not in p:
            continue
        seen.add(key)
        val = p.get(key)
        if key == "updateTime" and val not in (None, "", "0"):
            try:
                ms = int(float(str(val)))
                if ms > 10**11:
                    val = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).isoformat()
            except (ValueError, OSError, OverflowError):
                pass
        lines.append(f"    {label}: {val}")
    for key in sorted(p.keys()):
        if key in seen:
            continue
        lines.append(f"    {key}: {p[key]}")
    return "\n".join(lines)


def account_snapshot_text(trading_root: Path) -> str:
    """
    与 dashboard/summary 同源：USDT 余额、持仓、测试网标记。
    不写库内行数，避免模型在「只问余额」时冗述数据库状态。
    """
    from web.services import binance_service

    lines: list[str] = []
    try:
        client = binance_service.get_trading_client(trading_root)
        testnet = bool(getattr(client.config, "testnet", True))
        bal = client.get_usdt_balance()
        lines.append(f"环境: {'测试网 testnet' if testnet else '主网 live'}")
        lines.append(f"USDT 余额(接口返回，一般为合约钱包相关): {bal}")
        positions = client.get_positions()
        active = [p for p in positions if abs(float(p.get("positionAmt", 0) or 0)) > 0]
        lines.append(f"当前有持仓的合约数: {len(active)}")
        lines.append(
            "持仓明细来自交易所 GET /fapi/v2/positionRisk（与网页合约持仓同源字段）；"
            "请按下列逐合约完整引用，勿擅自删减为一句摘要："
        )
        for idx, p in enumerate(active[:40], start=1):
            sym = p.get("symbol", "?")
            lines.append(f"  [{idx}] {sym}")
            lines.append(_format_position_risk_block(p))
        if len(active) > 40:
            lines.append(f"  … 另有 {len(active) - 40} 个持仓未列出")
    except Exception as e:
        lines.append(f"交易所 REST 不可用或未配置，无法拉取实时余额/持仓: {e}")
    lines.append(f"快照时间 UTC: {datetime.now(timezone.utc).isoformat()}")
    return "\n".join(lines)


def build_messages_for_chat(
    session: Session,
    user_messages: list[dict[str, str]],
    include_context: bool,
    context_hours: int = 24,
    *,
    trading_root: Path | None = None,
    include_account: bool = False,
    use_tools: bool = False,
) -> list[dict[str, str]]:
    """use_tools=True 时不附带账户/流水长上下文，由服务端 function calling 注入。"""
    sys_content = SYSTEM_TOOLS if use_tools else SYSTEM
    if use_tools:
        sys_content = sys_content + _now_anchor_block()
    msgs: list[dict[str, str]] = [{"role": "system", "content": sys_content}]
    if use_tools:
        for m in user_messages:
            role = m.get("role", "user")
            content = m.get("content", "")
            if role in ("user", "assistant") and content:
                msgs.append({"role": role, "content": content})
        return msgs
    if include_account and trading_root is not None:
        acct = account_snapshot_text(trading_root)
        msgs.append(
            {
                "role": "system",
                "content": "以下为当前账户与持仓快照（本机 API 拉取）。用户若只问余额/持仓，请直接回答数字与简要说明，勿展开无关说明：\n"
                + acct,
            }
        )
    if include_context:
        ctx = recent_journal_lines(session, hours=context_hours)
        msgs.append(
            {
                "role": "system",
                "content": (
                    f"以下为流水摘要（UTC，按小时窗口截取）。用户未问及流水时不要主动展开；若问及再引用：\n"
                    f"{ctx}\n当前时间 UTC：{datetime.now(timezone.utc).isoformat()}"
                ),
            }
        )
    for m in user_messages:
        role = m.get("role", "user")
        content = m.get("content", "")
        if role in ("user", "assistant") and content:
            msgs.append({"role": role, "content": content})
    return msgs
