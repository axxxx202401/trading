"""双向持仓：委托按腿过滤，不把另一腿 SL/TP 混入。"""
from engine.executor import OrderExecutor


def test_filter_orders_for_leg_one_way_unchanged():
    orders = [
        {"positionSide": "BOTH", "orderType": "STOP_MARKET"},
    ]
    assert OrderExecutor._filter_orders_for_leg(orders, "LONG") is orders


def test_filter_orders_for_leg_hedge_keeps_side():
    orders = [
        {"positionSide": "LONG", "orderType": "STOP_MARKET"},
        {"positionSide": "SHORT", "orderType": "STOP_MARKET"},
    ]
    f = OrderExecutor._filter_orders_for_leg(orders, "SHORT")
    assert len(f) == 1
    assert f[0]["positionSide"] == "SHORT"
