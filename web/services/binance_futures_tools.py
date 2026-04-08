"""
币安 U 本位合约：供 LLM 工具调用的聚合（income / 订单等），与本地 PG 流水互补。

标准盈亏口径（与 engine.account_reporter / Telegram「费后净」一致）：
  合计 USDT = REALIZED_PNL（交易已实现盈亏）+ COMMISSION（手续费）+ FUNDING_FEE（资金费用）。
若请求时指定 income_type 只拉单一类型，则返回中另两项可能为 0，合计不代表完整费后净。
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from web.services import binance_service

PERIOD_DAYS = {"1d": 1, "7d": 7, "30d": 30, "90d": 90}

# period=all：尽可能长的 income 汇总（分页拉全）。币安账户通常远短于该窗口，实际即「可查历史以来」费后净。
ALL_INCOME_LOOKBACK_DAYS = 365 * 10

# 与币安 U 本位 GET /fapi/v1/income 的 incomeType 一致（网页「资金流水」为全部类型；「资金费用」为 FUNDING_FEE）
INCOME_TYPES_HELP = (
    "常见 incomeType：REALIZED_PNL（已实现盈亏）、COMMISSION（手续费）、FUNDING_FEE（资金费用）、"
    "TRANSFER（划转）、INSURANCE_CLEAR、REFERRAL_KICKBACK、COMMISSION_REBATE 等；"
    "具体以交易所返回为准。"
)


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _pnl_components_from_by_type(by_type: dict[str, float]) -> dict[str, Any]:
    """
    从 income 按类型汇总结果拆出：交易盈亏、手续费、资金费、三者合计。
    by_type 的 key 为币安 incomeType。
    """
    realized = round(float(by_type.get("REALIZED_PNL", 0.0) or 0.0), 8)
    commission = round(float(by_type.get("COMMISSION", 0.0) or 0.0), 8)
    funding = round(float(by_type.get("FUNDING_FEE", 0.0) or 0.0), 8)
    total = round(realized + commission + funding, 8)
    return {
        "口径说明": (
            "合计 = REALIZED_PNL（交易已实现盈亏）+ COMMISSION（手续费）+ FUNDING_FEE（资金费用）；"
            "与主程序「费后净」一致。"
        ),
        "realized_trading_pnl_usdt": realized,
        "commission_usdt": commission,
        "funding_fee_usdt": funding,
        "total_pnl_usdt": total,
    }


def _income_window_bounds(period: str) -> tuple[str, int, int, int]:
    """返回 (规范化 period, start_ms, end_ms, window_days)。"""
    end_ms = _now_ms()
    p = (period or "7d").lower().strip()
    if p == "all":
        d = ALL_INCOME_LOOKBACK_DAYS
        start_ms = int(
            (datetime.now(timezone.utc) - timedelta(days=d)).timestamp() * 1000
        )
        return (p, start_ms, end_ms, d)
    days = PERIOD_DAYS.get(p)
    if days is None:
        raise ValueError(
            f"period 须为 {list(PERIOD_DAYS.keys())} 或 all，当前: {period!r}"
        )
    start_ms = int(
        (datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1000
    )
    return (p, start_ms, end_ms, days)


def _fetch_income_window(
    client: Any,
    start_ms: int,
    end_ms: int,
    *,
    income_type: str | None = None,
    symbol: str | None = None,
) -> list[dict[str, Any]]:
    """分页拉满 GET /fapi/v1/income（单请求最多 1000 条）。"""
    out: list[dict[str, Any]] = []
    cur = start_ms
    for _ in range(200):
        batch = client.get_income_history(
            symbol=symbol,
            income_type=income_type,
            start_time=cur,
            end_time=end_ms,
            limit=1000,
        )
        if not batch:
            break
        out.extend(batch)
        if len(batch) < 1000:
            break
        last_t = max(int(x["time"]) for x in batch)
        if last_t >= end_ms:
            break
        cur = last_t + 1
        if cur > end_ms:
            break
    return out


def binance_futures_income_json(
    trading_root: Path,
    period: str = "7d",
    *,
    income_type: str | None = None,
    symbol: str | None = None,
) -> dict[str, Any]:
    """
    按滚动时间窗汇总 /fapi/v1/income。
    period: 1d | 7d | 30d | 90d | all（最近 N 天或尽可能长历史，UTC）。
    """
    try:
        p, start_ms, end_ms, days = _income_window_bounds(period)
    except ValueError as e:
        return {"ok": False, "error": str(e), "period": period}

    try:
        client = binance_service.get_trading_client(trading_root)
        testnet = bool(getattr(client.config, "testnet", True))
        rows = _fetch_income_window(
            client, start_ms, end_ms, income_type=income_type, symbol=symbol
        )
    except Exception as e:
        return {"ok": False, "error": str(e), "period": p}

    by_type: dict[str, float] = defaultdict(float)
    for r in rows:
        it = str(r.get("incomeType") or "?")
        try:
            by_type[it] += float(r.get("income", 0) or 0)
        except (TypeError, ValueError):
            continue

    comp = _pnl_components_from_by_type(by_type)
    realized = comp["realized_trading_pnl_usdt"]
    commission = comp["commission_usdt"]
    funding = comp["funding_fee_usdt"]
    net_after_fees = comp["total_pnl_usdt"]

    note_filter = ""
    if income_type:
        note_filter = (
            "本次请求指定了 income_type 筛选，pnl_components 中未请求的类型可能为 0，"
            "total_pnl_usdt 不一定等于完整费后净；要看完整三项请勿传 income_type。"
        )

    return {
        "ok": True,
        "environment": "testnet" if testnet else "live",
        "period": p,
        "window_days": days,
        "start_ms": start_ms,
        "end_ms": end_ms,
        "start_utc": datetime.fromtimestamp(start_ms / 1000.0, tz=timezone.utc).isoformat(),
        "end_utc": datetime.fromtimestamp(end_ms / 1000.0, tz=timezone.utc).isoformat(),
        "symbol_filter": symbol or None,
        "income_type_filter": income_type or None,
        "row_count": len(rows),
        "sum_by_income_type": {k: round(v, 8) for k, v in sorted(by_type.items())},
        "pnl_components": comp,
        "highlights": {
            "net_after_fees_usdt": net_after_fees,
            "realized_pnl_usdt": realized,
            "commission_usdt": commission,
            "funding_fee_usdt": funding,
        },
        "scope_note": (
            "period=all 时为自 start_utc 起至今 income 全量汇总（与「总盈亏/累计」口径一致，费后净）；"
            "若用户只问「最近」请使用 7d/30d 等并明确答复窗口。"
            if p == "all"
            else "窗口为最近若干天；用户问「总/历史累计」且未说最近时应改用 period=all。"
        ),
        "note": (
            "数据来自币安 GET /fapi/v1/income。"
            "用户要的「盈亏」应使用 pnl_components：含交易已实现盈亏、手续费、资金费及 total_pnl_usdt（三者之和）；"
            "highlights.net_after_fees_usdt 与 total_pnl_usdt 相同。"
            f" {note_filter}"
            "若需逐条流水明细请用 get_binance_futures_transaction_flow。"
        ),
    }


def _format_income_row(r: dict[str, Any]) -> dict[str, Any]:
    t = int(r.get("time", 0) or 0)
    iso = (
        datetime.fromtimestamp(t / 1000.0, tz=timezone.utc).isoformat()
        if t
        else ""
    )
    return {
        "time_utc": iso,
        "symbol": r.get("symbol"),
        "incomeType": r.get("incomeType"),
        "income": r.get("income"),
        "asset": r.get("asset"),
        "info": r.get("info"),
        "tranId": r.get("tranId"),
    }


def binance_futures_income_flow_json(
    trading_root: Path,
    period: str = "7d",
    *,
    income_type: str | None = None,
    symbol: str | None = None,
    max_detail_rows: int = 100,
) -> dict[str, Any]:
    """
    资金流水：与网页「资金流水」同源 GET /fapi/v1/income，返回按类型汇总 + 最近若干条明细（新→旧）。
    income_type 为空表示全部类型。
    """
    try:
        p, start_ms, end_ms, days = _income_window_bounds(period)
    except ValueError as e:
        return {"ok": False, "error": str(e), "period": period}

    cap = max(1, min(int(max_detail_rows), 500))

    try:
        client = binance_service.get_trading_client(trading_root)
        testnet = bool(getattr(client.config, "testnet", True))
        rows = _fetch_income_window(
            client, start_ms, end_ms, income_type=income_type, symbol=symbol
        )
    except Exception as e:
        return {"ok": False, "error": str(e), "period": p}

    by_type: dict[str, float] = defaultdict(float)
    for r in rows:
        it = str(r.get("incomeType") or "?")
        try:
            by_type[it] += float(r.get("income", 0) or 0)
        except (TypeError, ValueError):
            continue

    recent_raw = sorted(rows, key=lambda x: int(x.get("time", 0) or 0), reverse=True)[:cap]
    recent_rows = [_format_income_row(x) for x in recent_raw]

    comp = _pnl_components_from_by_type(by_type)
    net = comp["total_pnl_usdt"]
    flow_note = (
        "recent_rows 仅展示最近若干条；sum_by_income_type 为窗口内汇总。"
        "pnl_components 为交易盈亏+手续费+资金费及合计（未指定 income_type 时为完整费后净）。"
    )
    if income_type:
        flow_note += " 本次筛选了 income_type，合计可能仅为该类型之和，不等同完整三项。"

    return {
        "ok": True,
        "api": "GET /fapi/v1/income",
        "ui_mapping": "币安合约「订单 → 资金流水」同类数据（按类型筛选时传 income_type）",
        "environment": "testnet" if testnet else "live",
        "period": p,
        "window_days": days,
        "start_utc": datetime.fromtimestamp(start_ms / 1000.0, tz=timezone.utc).isoformat(),
        "end_utc": datetime.fromtimestamp(end_ms / 1000.0, tz=timezone.utc).isoformat(),
        "symbol_filter": symbol or None,
        "income_type_filter": income_type or "(全部)",
        "row_count": len(rows),
        "sum_by_income_type": {k: round(v, 8) for k, v in sorted(by_type.items())},
        "pnl_components": comp,
        "highlights": {
            "net_after_fees_usdt": net,
            "realized_pnl_usdt": comp["realized_trading_pnl_usdt"],
            "commission_usdt": comp["commission_usdt"],
            "funding_fee_usdt": comp["funding_fee_usdt"],
        },
        "recent_rows_newest_first": recent_rows,
        "income_types_help": INCOME_TYPES_HELP,
        "note": flow_note,
    }


def binance_futures_funding_fees_json(
    trading_root: Path,
    period: str = "7d",
    *,
    symbol: str | None = None,
    max_detail_rows: int = 100,
) -> dict[str, Any]:
    """网页「资金费用」：仅 FUNDING_FEE。"""
    d = binance_futures_income_flow_json(
        trading_root,
        period,
        income_type="FUNDING_FEE",
        symbol=symbol,
        max_detail_rows=max_detail_rows,
    )
    if d.get("ok"):
        d["ui_mapping"] = "币安合约「订单 → 资金费用」"
        d["note"] = (
            "仅 incomeType=FUNDING_FEE（定时资金费率结算）。"
            "与「资金流水」区别：资金流水可含 REALIZED_PNL/COMMISSION/TRANSFER 等全部类型。"
        )
    return d


def binance_futures_force_orders_json(
    trading_root: Path,
    *,
    symbol: str | None = None,
    auto_close_type: str | None = None,
    hours: int = 168,
    limit: int = 50,
) -> dict[str, Any]:
    """GET /fapi/v1/forceOrders：强平 / ADL 历史"""
    end_ms = _now_ms()
    h = max(1, min(int(hours), 720))
    start_ms = int((datetime.now(timezone.utc) - timedelta(hours=h)).timestamp() * 1000)
    lim = max(1, min(int(limit), 100))
    try:
        client = binance_service.get_trading_client(trading_root)
        testnet = bool(getattr(client.config, "testnet", True))
        rows = client.get_force_orders(
            symbol=symbol.strip().upper() if symbol else None,
            auto_close_type=auto_close_type.strip().upper() if auto_close_type else None,
            start_time=start_ms,
            end_time=end_ms,
            limit=lim,
        )
        return {
            "ok": True,
            "api": "GET /fapi/v1/forceOrders",
            "environment": "testnet" if testnet else "live",
            "hours": h,
            "auto_close_type_filter": auto_close_type,
            "symbol_filter": symbol,
            "count": len(rows),
            "orders": rows,
            "note": "autoCloseType：LIQUIDATION=强平，ADL=自动减仓。",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def binance_futures_open_algo_orders_json(
    trading_root: Path, symbol: str | None = None
) -> dict[str, Any]:
    """GET /fapi/v1/openAlgoOrders：当前条件单（止盈止损等）"""
    try:
        client = binance_service.get_trading_client(trading_root)
        testnet = bool(getattr(client.config, "testnet", True))
        rows = client.get_open_algo_orders(symbol=symbol.strip().upper() if symbol else None)
        return {
            "ok": True,
            "api": "GET /fapi/v1/openAlgoOrders",
            "environment": "testnet" if testnet else "live",
            "symbol_filter": symbol,
            "count": len(rows),
            "algo_orders": rows[:200],
            "note": "与 openOrders 互补；部分 STOP/TP 仅出现在此列表。",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def binance_futures_open_orders_json(trading_root: Path, symbol: str | None = None) -> dict[str, Any]:
    """GET /fapi/v1/openOrders"""
    try:
        client = binance_service.get_trading_client(trading_root)
        testnet = bool(getattr(client.config, "testnet", True))
        rows = client.get_open_orders(symbol=symbol)
        return {
            "ok": True,
            "environment": "testnet" if testnet else "live",
            "symbol_filter": symbol,
            "count": len(rows),
            "orders": rows[:100],
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def binance_futures_recent_orders_json(
    trading_root: Path, symbol: str, limit: int = 20
) -> dict[str, Any]:
    """GET /fapi/v1/allOrders（需 symbol）"""
    try:
        client = binance_service.get_trading_client(trading_root)
        testnet = bool(getattr(client.config, "testnet", True))
        lim = max(1, min(int(limit), 100))
        rows = client.get_all_orders(symbol=symbol.strip().upper(), limit=lim)
        return {
            "ok": True,
            "environment": "testnet" if testnet else "live",
            "symbol": symbol.strip().upper(),
            "limit": lim,
            "orders": rows,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def binance_futures_user_trades_json(
    trading_root: Path,
    symbol: str,
    hours: int = 24,
    limit: int = 100,
) -> dict[str, Any]:
    """GET /fapi/v1/userTrades：成交明细（含 realizedPnl、commission）"""
    try:
        client = binance_service.get_trading_client(trading_root)
        testnet = bool(getattr(client.config, "testnet", True))
        end_ms = _now_ms()
        h = max(1, min(int(hours), 168))
        start_ms = int((datetime.now(timezone.utc) - timedelta(hours=h)).timestamp() * 1000)
        lim = max(1, min(int(limit), 1000))
        rows = client.get_user_trades(
            symbol=symbol.strip().upper(),
            limit=lim,
            start_time=start_ms,
            end_time=end_ms,
        )
        return {
            "ok": True,
            "environment": "testnet" if testnet else "live",
            "symbol": symbol.strip().upper(),
            "hours": h,
            "start_utc": datetime.fromtimestamp(start_ms / 1000.0, tz=timezone.utc).isoformat(),
            "count": len(rows),
            "trades": rows,
            "note": "字段 realizedPnl / commission 为单笔成交层面；与 income 汇总口径不同。",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def binance_futures_account_json(trading_root: Path) -> dict[str, Any]:
    """GET /fapi/v2/account：账户级资产与持仓摘要（较 positionRisk 更全）"""
    try:
        client = binance_service.get_trading_client(trading_root)
        testnet = bool(getattr(client.config, "testnet", True))
        acc = client.get_account()
        assets = acc.get("assets") or []
        positions = acc.get("positions") or []
        return {
            "ok": True,
            "environment": "testnet" if testnet else "live",
            "total_wallet_balance": acc.get("totalWalletBalance"),
            "total_unrealized_profit": acc.get("totalUnrealizedProfit"),
            "total_margin_balance": acc.get("totalMarginBalance"),
            "assets_sample": assets[:30],
            "positions_nonzero": [p for p in positions if float(p.get("positionAmt", 0) or 0) != 0][:40],
            "note": "与 get_account_snapshot(positionRisk) 互补；用户问账户总权益时可引用。",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}
