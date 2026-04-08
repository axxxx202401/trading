"""
交易所持仓与挂单快照 — 写入日志，便于与策略扫描对照。

注意：币安 U 本位止盈/止损（STOP_MARKET / TAKE_PROFIT_MARKET 等）走 Algo API，
出现在 GET /fapi/v1/openAlgoOrders，不会出现在 GET /fapi/v1/openOrders。
仅查「基础挂单」会误报「挂单: 无」。
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def log_exchange_snapshot(client: Any, tag: str = "[交易所快照]") -> None:
    """
    拉取当前账户非零持仓、基础挂单(openOrders)、条件单(openAlgoOrders)，逐行 INFO 输出。
    """
    try:
        positions = client.get_positions()
        if not positions:
            logger.info("%s 持仓: 无", tag)
        else:
            logger.info("%s 持仓 %d 笔 ——", tag, len(positions))
            for p in positions:
                amt = float(p.get("positionAmt", 0))
                if amt == 0:
                    continue
                ps = p.get("positionSide", "BOTH")
                if ps == "LONG":
                    side = "LONG"
                elif ps == "SHORT":
                    side = "SHORT"
                else:
                    side = "LONG" if amt > 0 else "SHORT"
                logger.info(
                    "  %s %s | qty=%s | entry=%s | mark=%s | uPnL=%s | lev=%s",
                    p.get("symbol"),
                    side,
                    p.get("positionAmt"),
                    p.get("entryPrice"),
                    p.get("markPrice"),
                    p.get("unRealizedProfit"),
                    p.get("leverage"),
                )
    except Exception as e:
        logger.warning("%s 拉取持仓失败: %s", tag, e)

    try:
        orders = client.get_open_orders()
        if not orders:
            logger.info("%s 基础挂单(openOrders): 无", tag)
        else:
            logger.info("%s 基础挂单(openOrders) %d 笔 ——", tag, len(orders))
            for o in orders:
                logger.info(
                    "  %s | orderId=%s | %s | %s | price=%s | stop=%s | qty=%s | exec=%s | %s | reduceOnly=%s",
                    o.get("symbol"),
                    o.get("orderId"),
                    o.get("type"),
                    o.get("side"),
                    o.get("price"),
                    o.get("stopPrice"),
                    o.get("origQty"),
                    o.get("executedQty"),
                    o.get("status"),
                    o.get("reduceOnly"),
                )
    except Exception as e:
        logger.warning("%s 拉取基础挂单失败: %s", tag, e)

    try:
        algos = client.get_open_algo_orders()
        if not algos:
            logger.info("%s 条件单(openAlgoOrders): 无", tag)
        else:
            logger.info("%s 条件单(openAlgoOrders) %d 笔 ——", tag, len(algos))
            for a in algos:
                logger.info(
                    "  %s | algoId=%s | %s | %s | trigger=%s | price=%s | qty=%s | "
                    "closePos=%s | reduceOnly=%s | status=%s",
                    a.get("symbol"),
                    a.get("algoId"),
                    a.get("orderType") or a.get("type"),
                    a.get("side"),
                    a.get("triggerPrice"),
                    a.get("price"),
                    a.get("quantity"),
                    a.get("closePosition"),
                    a.get("reduceOnly"),
                    a.get("algoStatus"),
                )
    except Exception as e:
        logger.warning("%s 拉取条件单失败: %s", tag, e)
