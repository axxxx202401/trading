"""币安 U 本位合约：与 LLM 工具同源的 REST 封装（资金流水、资金费用、强平等）。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from web.deps import require_token
from web.services import binance_futures_tools as bft
from web.settings import get_settings

router = APIRouter(prefix="/binance-futures", tags=["binance-futures"])


def _root() -> Any:
    return get_settings().trading_root


@router.get("/income-flow")
def income_flow(
    _: str = Depends(require_token),
    period: str = Query("7d", description="1d | 7d | 30d | 90d"),
    income_type: str | None = Query(None, description="可选，筛选 incomeType"),
    symbol: str | None = Query(None),
    max_detail_rows: int = Query(100, ge=10, le=500),
):
    """网页「资金流水」同源：/fapi/v1/income 汇总 + 最近明细。"""
    sym = symbol.strip().upper() if symbol else None
    it = income_type.strip() if income_type else None
    return bft.binance_futures_income_flow_json(
        _root(), period, income_type=it, symbol=sym, max_detail_rows=max_detail_rows
    )


@router.get("/funding-fees")
def funding_fees(
    _: str = Depends(require_token),
    period: str = Query("7d"),
    symbol: str | None = Query(None),
    max_detail_rows: int = Query(100, ge=10, le=500),
):
    """网页「资金费用」同源：仅 FUNDING_FEE。"""
    sym = symbol.strip().upper() if symbol else None
    return bft.binance_futures_funding_fees_json(
        _root(), period, symbol=sym, max_detail_rows=max_detail_rows
    )


@router.get("/income-summary")
def income_summary(
    _: str = Depends(require_token),
    period: str = Query("7d"),
    income_type: str | None = Query(None),
    symbol: str | None = Query(None),
):
    """与 get_binance_futures_income 同源，仅汇总无明细行。"""
    sym = symbol.strip().upper() if symbol else None
    it = income_type.strip() if income_type else None
    return bft.binance_futures_income_json(_root(), period, income_type=it, symbol=sym)


@router.get("/force-orders")
def force_orders(
    _: str = Depends(require_token),
    symbol: str | None = Query(None),
    auto_close_type: str | None = Query(None, description="LIQUIDATION 或 ADL"),
    hours: int = Query(168, ge=1, le=720),
    limit: int = Query(50, ge=1, le=100),
):
    """强平 / ADL 历史。"""
    sym = symbol.strip().upper() if symbol else None
    act = auto_close_type.strip() if auto_close_type else None
    return bft.binance_futures_force_orders_json(
        _root(), symbol=sym, auto_close_type=act, hours=hours, limit=limit
    )


@router.get("/open-algo-orders")
def open_algo_orders(
    _: str = Depends(require_token),
    symbol: str | None = Query(None),
):
    sym = symbol.strip().upper() if symbol else None
    return bft.binance_futures_open_algo_orders_json(_root(), symbol=sym)
