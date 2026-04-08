"""
订单执行器

负责:
- 开仓 (市价/限价)
- 平仓 (止损/止盈/全平)
- 设置止损止盈委托单
- 订单状态跟踪
"""
from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from binance.client import BinanceClient
from binance.utils import format_quantity, get_precision
from risk.guard import RiskGuard
from risk.position import (
    PositionPlan,
    PositionSizer,
    position_plan_from_exchange,
)
from risk.stop_loss import StopLossManager
from strategy.dynamic_tp import (
    clamp_averaging_leg_vs_main_tp,
    compute_averaging_leg_take_profit,
    compute_stop_loss_atr_mult,
    compute_tp_from_signal,
)
from strategy.profile import TradingProfile

if TYPE_CHECKING:
    from engine.telegram_notifier import TelegramNotifier
    from engine.trade_journal import TradeJournal

from utils_pos_key import dir_from_key, pos_key, sym_from_key

logger = logging.getLogger(__name__)


# Telegram：区分首次挂单 / 参数重挂 / 兜底补挂 / 对账 / 补仓后重挂
SL_TP_TELEGRAM_HEADLINES: dict[str, str] = {
    "default": "【SL/TP 条件单】",
    "resync": "【SL/TP·参数调整重挂】",
    "ensure": "【SL/TP·兜底补挂】",
    "adopt": "【SL/TP·对账补挂】",
    "scale_in": "【SL/TP·补仓后重挂】",
}


def _order_brief(order: dict[str, Any] | None) -> str:
    """币安订单字典一行摘要（市价/限价回报）。"""
    if not order or not isinstance(order, dict):
        return ""
    oid = order.get("orderId")
    st = order.get("status")
    ap = order.get("avgPrice") or order.get("price") or ""
    eq = order.get("executedQty", "")
    parts = [
        f"orderId={oid}",
        f"status={st}",
        f"avgPrice={ap}",
        f"executedQty={eq}",
    ]
    return " ".join(str(p) for p in parts)


def _estimate_partial_realized_pnl(position: dict, close_qty: float) -> float:
    """按当前持仓未实现盈亏比例，估算本次平仓对应的已实现盈亏（平仓前快照）。"""
    amt = float(position.get("positionAmt", 0))
    unreal = float(position.get("unRealizedProfit", 0))
    if abs(amt) < 1e-12:
        return 0.0
    return unreal * (close_qty / abs(amt))


class OrderExecutor:
    """订单执行器"""

    def __init__(
        self,
        client: BinanceClient,
        sizer: PositionSizer,
        stop_manager: StopLossManager,
        guard: RiskGuard,
        trade_journal: TradeJournal | None = None,
        telegram: TelegramNotifier | None = None,
    ):
        self.client = client
        self.sizer = sizer
        self.stop_manager = stop_manager
        self.guard = guard
        self.trade_journal = trade_journal
        self.telegram = telegram

        self._active_orders: dict[str, dict] = {}  # key = pos_key(symbol, direction)
        self._ensure_sl_tp_backoff_until: dict[str, float] = {}

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------

    def _tg_event(self, key: str, text: str) -> None:
        if self.telegram:
            self.telegram.send_trade_event(key, text)

    def _tg(self, text: str) -> None:
        self._tg_event("generic", text)

    def _journal(self) -> TradeJournal | None:
        return self.trade_journal

    def _pk(self, symbol: str, direction: str | None = None) -> str:
        return pos_key(symbol, direction)

    def _find_pk(self, symbol: str, direction: str | None = None) -> str | None:
        """查找某品种（可选方向）对应的 pos_key；未找到返回 None。"""
        if direction:
            pk = pos_key(symbol, direction)
            return pk if pk in self._active_orders else None
        for d in ("LONG", "SHORT"):
            pk = pos_key(symbol, d)
            if pk in self._active_orders:
                return pk
        return None

    def _strategy_for(self, pk: str) -> str:
        return (self._active_orders.get(pk) or {}).get("strategy", "") or ""



    def adopt_exchange_position(
        self,
        plan: PositionPlan,
        atr_value: float,
        strategy_name: str = "reconcile",
    ) -> bool:
        """
        将交易所已有持仓纳入跟踪并补挂 SL/TP（不经由市价开仓）。
        用于限价单异步成交、进程重启、外部下单等导致的孤儿持仓。
        """
        pk = pos_key(plan.symbol, plan.direction)
        if pk in self._active_orders:
            return True
        self.sizer.add_position(pk, plan.margin_required)
        self._active_orders[pk] = {
            "order": {},
            "plan": plan,
            "open_time": time.time(),
            "strategy": strategy_name,
            "averaging_count": 0,
            "scale_in_count": 0,
            "base_qty": plan.quantity,
            "last_averaging_ts": 0.0,
            "last_scale_in_ts": 0.0,
        }
        self._create_stop_state(plan, atr_value)
        ok = self._place_stop_orders_after_open(plan, sl_tp_kind="adopt")
        if ok:
            logger.info(
                "已采纳交易所持仓并补挂 SL/TP: %s %s qty=%.4f SL=%.2f TP=%.2f",
                plan.symbol,
                plan.direction,
                plan.quantity,
                plan.stop_loss_price,
                plan.take_profit_price,
            )
        else:
            logger.error(
                "%s 采纳持仓后补挂 SL/TP 失败，撤销内存跟踪（持仓仍在交易所）",
                plan.symbol,
            )
            self._active_orders.pop(pk, None)
            self.sizer.remove_position(pk)
            self.stop_manager.remove(pk)
        return ok

    def resync_sl_tp_from_profile(
        self,
        pk: str,
        profile: TradingProfile,
        atr_value: float,
        adx_val: float | None,
        *,
        tp_score: float | None = None,
        anchors_only: bool = True,
        sl_mult_override: float | None = None,
        tp_ratio_override: float | None = None,
        tp1_frac_override: float | None = None,
    ) -> bool:
        """
        已有跟踪持仓时，按动态系统重算触发价并撤单重挂。
        ``pk`` 为 pos_key（如 ``BTCUSDT:LONG``）。
        """
        info = self._active_orders.get(pk)
        if not info or "plan" not in info:
            return False
        plan = info["plan"]
        symbol = sym_from_key(pk)
        prec = get_precision(symbol)
        pe = float(prec.get("price", 2))

        sl_m = sl_mult_override if sl_mult_override is not None else float(profile.stop_loss_atr_mult)
        tp_r = tp_ratio_override if tp_ratio_override is not None else float(profile.tp_ratio)
        tp1_frac = tp1_frac_override if tp1_frac_override is not None else float(profile.tp1_close_fraction)

        if not anchors_only and sl_mult_override is None:
            sc = float(tp_score) if tp_score is not None else float(profile.entry_threshold)
            is_strong = abs(sc) >= float(profile.strong_threshold) - 1e-6
            if getattr(profile, "use_dynamic_sl_atr", True):
                sl_m = compute_stop_loss_atr_mult(
                    profile.stop_loss_atr_mult,
                    atr_value,
                    plan.entry_price,
                    adx_val,
                )
            tp1_frac = plan.tp1_close_fraction
            if getattr(profile, "use_dynamic_tp", True):
                tp_r, tp1_frac = compute_tp_from_signal(
                    symbol,
                    sc,
                    is_strong,
                    profile.entry_threshold,
                    profile.strong_threshold,
                    profile.tp_ratio,
                    atr_value,
                    plan.entry_price,
                )

        new_plan = position_plan_from_exchange(
            symbol,
            plan.direction,
            plan.entry_price,
            plan.quantity,
            plan.leverage,
            atr_value,
            sl_m,
            tp_r,
            tp1_frac,
        )
        # 热重载不重算补仓分腿（避免数量与成交价不一致）；统一为单套止盈+止损
        new_plan.take_profit_leg_price = None
        new_plan.tp_leg_quantity = 0.0

        # 名义比例下限，避免微小抖动反复撤挂（与 tick 精度取大）
        ep = float(plan.entry_price) if plan.entry_price and plan.entry_price > 0 else 1.0
        eps = max(10 ** (-int(pe)) * 5, 0.5, ep * 1.5e-4)
        if (
            abs(new_plan.stop_loss_price - plan.stop_loss_price) < eps
            and abs(new_plan.take_profit_price - plan.take_profit_price) < eps
        ):
            logger.info(
                "%s SL/TP 与当前计划一致（Δ<%.2f），跳过撤单重挂",
                symbol,
                eps,
            )
            return True

        old_sl = float(plan.stop_loss_price)
        old_tp = float(plan.take_profit_price)
        if self.telegram:
            self._tg_event(
                "sl_tp_adjust",
                "【撤单·待重挂】\n"
                f"{symbol} {plan.direction}\n"
                "原因：止盈/止损锚点变更，将撤销本合约全部挂单后按新锚点重挂。\n"
                f"原触发价: SL={old_sl:.2f}  TP={old_tp:.2f}",
            )

        try:
            self.client.cancel_all_orders(symbol)
        except Exception as e:
            logger.warning("%s 重挂前撤单: %s", symbol, e)

        extra = [
            f"变更: SL {old_sl:.2f}→{new_plan.stop_loss_price:.2f}  "
            f"TP {old_tp:.2f}→{new_plan.take_profit_price:.2f}",
            f"锚点: SL×{sl_m:.4f}  tp×{tp_r:.4f}",
        ]
        ok = self._place_stop_orders(
            new_plan,
            sl_tp_kind="resync",
            sl_tp_extra_lines=extra,
        )
        if not ok:
            logger.error("%s 按新参数重挂 SL/TP 失败，保留旧计划内存", symbol)
            if self.telegram:
                self._tg_event(
                    "risk_alert",
                    f"【风控】{symbol} 参数调整重挂 SL/TP 失败（可能已撤单），"
                    "请立即检查持仓与条件单。",
                )
            return False

        info["plan"] = new_plan
        self.stop_manager.scale_in_update(
            pk,
            new_plan.entry_price,
            new_plan.stop_loss_price,
            new_plan.take_profit_price,
            new_plan.quantity,
            new_plan.tp1_close_fraction,
        )
        logger.info(
            "已按 profile 重挂 SL/TP: %s SL=%.2f TP=%.2f（SL×%.4f tp×%.4f）",
            pk,
            new_plan.stop_loss_price,
            new_plan.take_profit_price,
            sl_m,
            tp_r,
        )
        return True

    def add_to_position(
        self,
        symbol: str,
        add_qty: float,
        mark_price: float,
        atr_value: float,
        profile: TradingProfile,
        strategy_name: str = "",
        *,
        sl_atr_mult: float | None = None,
        tp_ratio: float | None = None,
        action_kind: str = "dca",
    ) -> bool:
        """
        同向补仓：市价加仑 → 按新均价重算 SL/TP → 重挂条件单。
        不改变 leverage 档位（沿用计划中的杠杆）；保证金占用随总名义更新。
        """
        can_trade, reason = self.guard.can_trade()
        if not can_trade:
            logger.warning("风控拒绝补仓: %s", reason)
            return False
        if self.guard.check_extreme_move(symbol):
            logger.warning("极端行情，跳过补仓: %s", symbol)
            return False

        pk = self._find_pk(symbol)
        if not pk:
            return False
        info = self._active_orders[pk]
        if "plan" not in info:
            return False

        plan = info["plan"]
        qprec = get_precision(symbol)["qty"]
        add_qty = float(format_quantity(add_qty, qprec))
        if qprec == 0:
            add_qty = float(int(add_qty))

        if add_qty <= 0:
            logger.warning("%s 补仓数量无效", symbol)
            return False

        if add_qty * mark_price < profile.min_order_notional_usdt:
            logger.info(
                "%s 补仓名义 %.2fU < 最小 %.2fU，跳过",
                symbol, add_qty * mark_price, profile.min_order_notional_usdt,
            )
            return False

        new_qty = plan.quantity + add_qty
        new_entry = (plan.quantity * plan.entry_price + add_qty * mark_price) / new_qty

        sl_m = float(sl_atr_mult) if sl_atr_mult is not None else float(profile.stop_loss_atr_mult)
        tp_r = float(tp_ratio) if tp_ratio is not None else float(profile.tp_ratio)
        new_plan = position_plan_from_exchange(
            symbol,
            plan.direction,
            new_entry,
            new_qty,
            plan.leverage,
            atr_value,
            sl_m,
            tp_r,
            plan.tp1_close_fraction,
        )

        stop_dist = atr_value * sl_m
        if getattr(profile, "use_averaging_leg_tp", True):
            raw_leg = compute_averaging_leg_take_profit(
                plan.direction,
                mark_price,
                stop_dist,
                tp_r,
                float(getattr(profile, "averaging_leg_tp_scale", 0.72)),
            )
            tp_leg = clamp_averaging_leg_vs_main_tp(
                plan.direction,
                raw_leg,
                new_plan.take_profit_price,
                mark_price,
            )
            prec = get_precision(symbol)
            new_plan.take_profit_leg_price = round(tp_leg, prec["price"])
            new_plan.tp_leg_quantity = add_qty
        else:
            new_plan.take_profit_leg_price = None
            new_plan.tp_leg_quantity = 0.0

        old_margin = plan.margin_required
        other_margin = self.sizer.total_margin_used - old_margin
        max_m = self.sizer.total_capital * self.sizer.max_total_allocation
        if other_margin + new_plan.margin_required > max_m + 1e-6:
            logger.warning(
                "%s 补仓后总保证金 %.2fU 将超过上限 %.2fU，跳过",
                symbol, other_margin + new_plan.margin_required, max_m,
            )
            return False

        try:
            self.client.set_leverage(symbol, new_plan.leverage)
            self.client.cancel_all_orders(symbol)

            if plan.direction == "LONG":
                order = self.client.market_open_long(symbol, add_qty)
            else:
                order = self.client.market_open_short(symbol, add_qty)

            logger.info(
                "补仓成交: %s %s +qty=%.4f orderId=%s 新均价≈%.2f",
                symbol, plan.direction, add_qty,
                order.get("orderId", "?"), new_entry,
            )

            if not self._wait_for_exchange_position(new_plan):
                logger.error("%s 补仓后仍未检测到持仓，放弃更新内存", symbol)
                return False

            info["plan"] = new_plan
            now_ts = time.time()
            if action_kind == "scale_in":
                info["scale_in_count"] = info.get("scale_in_count", 0) + 1
                info["last_scale_in_ts"] = now_ts
                nth = info["scale_in_count"]
            else:
                info["averaging_count"] = info.get("averaging_count", 0) + 1
                info["last_averaging_ts"] = now_ts
                nth = info["averaging_count"]

            self.sizer.replace_position_margin(pk, new_plan.margin_required)

            self.stop_manager.scale_in_update(
                pk,
                new_plan.entry_price,
                new_plan.stop_loss_price,
                new_plan.take_profit_price,
                new_plan.quantity,
                new_plan.tp1_close_fraction,
            )

            if not self._place_stop_orders_after_open(new_plan, sl_tp_kind="scale_in"):
                logger.critical(
                    "%s 补仓后止盈止损未挂上，保护性全平",
                    symbol,
                )
                self.close_position(pk, reason="补仓后止盈止损挂单失败(保护性平仓)")
                return False

            j = self._journal()
            if j:
                event_name = "SCALE_IN" if action_kind == "scale_in" else "DCA_IN"
                action_desc = "顺势加仓" if action_kind == "scale_in" else "亏损补仓"
                j.append(
                    strategy_name or self._strategy_for(pk),
                    symbol,
                    plan.direction,
                    event_name,
                    add_qty,
                    None,
                    action_desc,
                    f"第{nth}次 新均价≈{new_entry:.4f}",
                )

            leg_line = ""
            if new_plan.take_profit_leg_price is not None and new_plan.tp_leg_quantity > 0:
                leg_line = (
                    f"TP_补仓={new_plan.take_profit_leg_price} (qty={new_plan.tp_leg_quantity:.6f})\n"
                )
            self._tg_event(
                "scale_in",
                ("【加仓】\n" if action_kind == "scale_in" else "【补仓】\n")
                +
                f"{symbol} {plan.direction} +qty={add_qty:.6f} 新均价≈{new_entry:.2f}\n"
                f"{leg_line}"
                f"SL={new_plan.stop_loss_price} TP_主={new_plan.take_profit_price}\n"
                f"第 {nth} 次{'加仓' if action_kind == 'scale_in' else '补仓'}",
            )

            return True

        except Exception as e:
            logger.error("补仓失败 %s: %s", symbol, e)
            return False

    def open_position(self, plan: PositionPlan, atr_value: float, strategy_name: str = "") -> bool:
        """
        执行开仓

        1. 风控检查
        2. 设置杠杆
        3. 市价开仓
        4. 挂止损止盈单
        5. 更新内部状态
        """
        can_trade, reason = self.guard.can_trade()
        if not can_trade:
            logger.warning("风控拒绝开仓: %s", reason)
            return False

        if self.guard.check_extreme_move(plan.symbol):
            logger.warning("极端行情，暂停开仓: %s", plan.symbol)
            return False

        try:
            self.client.set_leverage(plan.symbol, plan.leverage)

            if plan.direction == "LONG":
                order = self.client.market_open_long(plan.symbol, plan.quantity)
            else:
                order = self.client.market_open_short(plan.symbol, plan.quantity)

            self._tg_event(
                "market_submit",
                "【市价下单】\n"
                f"{plan.symbol} {plan.direction} qty={plan.quantity:.6f}\n"
                f"{_order_brief(order)}",
            )

            actual_price = float(order.get("avgPrice") or 0)
            filled_qty = float(order.get("executedQty") or 0)
            if actual_price > 0 and abs(actual_price - plan.entry_price) > 1e-12:
                offset = actual_price - plan.entry_price
                plan.entry_price = actual_price
                plan.stop_loss_price = round(plan.stop_loss_price + offset, 4)
                plan.take_profit_price = round(plan.take_profit_price + offset, 4)
                logger.info(
                    "市价成交修正: %s entry=%.4f SL=%.4f TP=%.4f (偏移%.4f)",
                    plan.symbol, actual_price,
                    plan.stop_loss_price, plan.take_profit_price, offset,
                )
            if 0 < filled_qty != plan.quantity:
                plan.quantity = filled_qty
                plan.margin_required = round(
                    filled_qty * plan.entry_price / plan.leverage, 2,
                )

            logger.info(
                "开仓成功: %s %s qty=%.4f orderId=%s",
                plan.symbol, plan.direction, plan.quantity,
                order.get("orderId", "?"),
            )

            pk = pos_key(plan.symbol, plan.direction)
            self._active_orders[pk] = {
                "order": order,
                "plan": plan,
                "open_time": time.time(),
                "strategy": strategy_name,
                "averaging_count": 0,
                "scale_in_count": 0,
                "base_qty": plan.quantity,
                "last_averaging_ts": 0.0,
                "last_scale_in_ts": 0.0,
            }

            self.sizer.add_position(pk, plan.margin_required)

            self._create_stop_state(plan, atr_value)

            if not self._place_stop_orders_after_open(plan):
                logger.critical(
                    "%s 止损/止盈条件单未挂上，保护性平仓（无保护仓位禁止保留）",
                    plan.symbol,
                )
                self.close_position(pk, reason="止损止盈挂单失败(保护性平仓)")
                return False

            j = self._journal()
            if j:
                j.append(
                    strategy_name, plan.symbol, plan.direction, "OPEN",
                    plan.quantity, None, "市价开仓", "",
                )

            tp_info = self._format_tp_info(plan)
            self._tg_event(
                "position_ready",
                "【开仓】市价\n"
                f"{plan.symbol} {plan.direction}  qty={plan.quantity:.6f}\n"
                f"策略: {strategy_name or '-'}\n"
                f"入场≈{plan.entry_price}  SL={plan.stop_loss_price}  {tp_info}",
            )

            return True

        except Exception as e:
            logger.error("开仓失败: %s %s → %s", plan.symbol, plan.direction, e)
            return False

    def _create_stop_state(self, plan: PositionPlan, atr_value: float) -> None:
        """根据 plan.tp_plan 是否存在，创建多档或旧模式止损状态。"""
        if plan.tp_plan is not None:
            self.stop_manager.create_stop_multi(
                symbol=plan.symbol,
                direction=plan.direction,
                entry_price=plan.entry_price,
                stop_loss=plan.stop_loss_price,
                quantity=plan.quantity,
                atr_value=atr_value,
                tp_plan=plan.tp_plan,
            )
        else:
            self.stop_manager.create_stop(
                symbol=plan.symbol,
                direction=plan.direction,
                entry_price=plan.entry_price,
                stop_loss=plan.stop_loss_price,
                take_profit=plan.take_profit_price,
                quantity=plan.quantity,
                atr_value=atr_value,
                tp1_fraction=plan.tp1_close_fraction,
            )

    @staticmethod
    def _format_tp_info(plan: PositionPlan) -> str:
        """格式化 TP 信息用于 Telegram 通知。"""
        from strategy.dynamic_tp import TPPlan

        if isinstance(plan.tp_plan, TPPlan) and plan.tp_plan.levels:
            parts = [f"TP1={plan.take_profit_price}"]
            state_tag = plan.tp_plan.market_state
            parts.append(f"({len(plan.tp_plan.levels)}档/{state_tag})")
            return " ".join(parts)
        return f"TP={plan.take_profit_price}"

    def open_position_limit(
        self, plan: PositionPlan, atr_value: float,
        timeout: int = 30, fallback_market: bool = True,
        strategy_name: str = "",
    ) -> bool:
        """
        限价开仓（Maker 费率）

        流程: 盘口最优价 → GTX 限价单 → 等待成交 → 超时转市价
        """
        can_trade, reason = self.guard.can_trade()
        if not can_trade:
            logger.warning("风控拒绝开仓: %s", reason)
            return False

        if self.guard.check_extreme_move(plan.symbol):
            logger.warning("极端行情，暂停开仓: %s", plan.symbol)
            return False

        try:
            self.client.set_leverage(plan.symbol, plan.leverage)

            depth = self.client.get_depth(plan.symbol, limit=5)
            if plan.direction == "LONG":
                limit_price = float(depth["bids"][0][0])
                side = "BUY"
            else:
                limit_price = float(depth["asks"][0][0])
                side = "SELL"

            logger.info(
                "限价挂单: %s %s price=%s qty=%.4f timeout=%ds",
                plan.symbol, side, limit_price, plan.quantity, timeout,
            )

            try:
                order = self.client.place_order(
                    plan.symbol,
                    side,
                    "LIMIT",
                    quantity=plan.quantity,
                    price=limit_price,
                    time_in_force="GTX",
                    position_side=self.client.ps_for_direction(plan.direction),
                )
            except Exception as e:
                err_msg = str(e).lower()
                if "post only" in err_msg or "would immediately" in err_msg:
                    logger.info("%s GTX 被拒(会穿越盘口)，转市价", plan.symbol)
                    return self.open_position(plan, atr_value, strategy_name=strategy_name) if fallback_market else False
                raise

            order_id = order.get("orderId")
            if not order_id:
                logger.error("限价单未返回 orderId: %s", order)
                return False

            self._tg_event(
                "limit_placed",
                "【限价挂单】GTX\n"
                f"{plan.symbol} {plan.direction} side={side}\n"
                f"orderId={order_id} price={limit_price} qty={plan.quantity:.6f}",
            )

            start = time.time()
            filled_qty = 0.0
            actual_price = limit_price

            while time.time() - start < timeout:
                time.sleep(2)
                try:
                    st = self.client.get_order(plan.symbol, order_id)
                except Exception:
                    continue

                filled_qty = float(st.get("executedQty", 0))
                if st.get("status") == "FILLED":
                    actual_price = float(st.get("avgPrice") or limit_price)
                    logger.info(
                        "限价单成交: %s price=%s qty=%.4f (Maker)",
                        plan.symbol, actual_price, filled_qty,
                    )
                    self._tg_event(
                        "limit_fill_detail",
                        "【限价成交】\n"
                        f"{plan.symbol} orderId={order_id} status=FILLED\n"
                        f"avg≈{actual_price} qty={filled_qty:.6f}",
                    )
                    break
                elif st.get("status") in ("CANCELED", "EXPIRED", "REJECTED"):
                    logger.info("限价单 %s: %s", st["status"], plan.symbol)
                    return self.open_position(plan, atr_value, strategy_name=strategy_name) if fallback_market else False
            else:
                try:
                    self.client.cancel_order(plan.symbol, order_id)
                except Exception:
                    pass
                try:
                    st = self.client.get_order(plan.symbol, order_id)
                    filled_qty = float(st.get("executedQty", 0))
                    actual_price = float(st.get("avgPrice") or limit_price)
                except Exception:
                    pass

                if filled_qty <= 0:
                    logger.info("%s 限价单超时未成交", plan.symbol)
                    if fallback_market:
                        logger.info("%s 转市价开仓", plan.symbol)
                        return self.open_position(plan, atr_value, strategy_name=strategy_name)
                    return False
                logger.info(
                    "%s 部分成交 %.4f/%.4f，保留仓位",
                    plan.symbol, filled_qty, plan.quantity,
                )

            offset = actual_price - plan.entry_price
            plan.entry_price = actual_price
            plan.stop_loss_price = round(plan.stop_loss_price + offset, 4)
            plan.take_profit_price = round(plan.take_profit_price + offset, 4)
            if 0 < filled_qty != plan.quantity:
                plan.quantity = filled_qty
                plan.margin_required = round(
                    filled_qty * actual_price / plan.leverage, 2,
                )

            pk = pos_key(plan.symbol, plan.direction)
            self._active_orders[pk] = {
                "order": order,
                "plan": plan,
                "open_time": time.time(),
                "strategy": strategy_name,
                "averaging_count": 0,
                "scale_in_count": 0,
                "base_qty": plan.quantity,
                "last_averaging_ts": 0.0,
                "last_scale_in_ts": 0.0,
            }
            self.sizer.add_position(pk, plan.margin_required)

            self._create_stop_state(plan, atr_value)
            if not self._place_stop_orders_after_open(plan):
                logger.critical(
                    "%s 止损/止盈条件单未挂上，保护性平仓（无保护仓位禁止保留）",
                    plan.symbol,
                )
                self.close_position(pk, reason="止损止盈挂单失败(保护性平仓)")
                return False

            j = self._journal()
            if j:
                j.append(
                    strategy_name, plan.symbol, plan.direction, "OPEN",
                    plan.quantity, None, "限价开仓(GTX)", "",
                )
            tp_info = self._format_tp_info(plan)
            self._tg_event(
                "position_ready",
                "【开仓】限价(GTX)\n"
                f"{plan.symbol} {plan.direction}  qty={plan.quantity:.6f}\n"
                f"策略: {strategy_name or '-'}\n"
                f"成交≈{plan.entry_price}  SL={plan.stop_loss_price}  {tp_info}",
            )
            return True

        except Exception as e:
            logger.error("限价开仓失败: %s %s → %s", plan.symbol, plan.direction, e)
            return False

    @staticmethod
    def _sl_tp_from_regular_orders(orders: list) -> tuple:
        """openOrders 列表：type / origType。"""
        has_sl = has_tp = False
        for o in orders:
            t = str(o.get("type") or o.get("origType") or "").upper()
            if t == "STOP_MARKET":
                has_sl = True
            if t == "TAKE_PROFIT_MARKET":
                has_tp = True
        return has_sl, has_tp

    @staticmethod
    def _sl_tp_from_algo_orders(orders: list) -> tuple:
        """openAlgoOrders：orderType 命名可能与 REST 下单 type 略有不同。"""
        has_sl = has_tp = False
        for o in orders:
            t = str(o.get("orderType") or o.get("type") or "").upper()
            if t in ("STOP_MARKET", "STOP", "STOP_LOSS", "STOP_LOSS_MARKET"):
                has_sl = True
            if "TAKE_PROFIT" in t:
                has_tp = True
        return has_sl, has_tp

    def _merged_sl_tp_flags(self, symbol: str) -> tuple:
        """
        合并 openOrders + openAlgoOrders。
        返回 (has_sl, has_tp, debug_str)
        """
        regular: list = []
        algo: list = []
        try:
            regular = self.client.get_open_orders(symbol)
        except Exception as e:
            logger.debug("get_open_orders %s: %s", symbol, e)
        try:
            algo = self.client.get_open_algo_orders(symbol)
        except Exception as e:
            logger.debug("get_open_algo_orders %s: %s", symbol, e)

        r_sl, r_tp = self._sl_tp_from_regular_orders(regular)
        a_sl, a_tp = self._sl_tp_from_algo_orders(algo)
        has_sl = r_sl or a_sl
        has_tp = r_tp or a_tp
        dbg = (
            f"openOrders n={len(regular)} types={[o.get('type') for o in regular]} | "
            f"openAlgoOrders n={len(algo)} orderTypes={[o.get('orderType') for o in algo]}"
        )
        return has_sl, has_tp, dbg

    def _verify_sl_tp_orders(self, symbol: str) -> bool:
        """
        确认「当前委托」里已出现止损 + 止盈条件单（合并 openOrders 与 openAlgoOrders）。
        """
        deadline = time.time() + 2.0
        while time.time() < deadline:
            has_sl, has_tp, _ = self._merged_sl_tp_flags(symbol)
            if has_sl and has_tp:
                return True
            time.sleep(0.25)
        try:
            has_sl, has_tp, dbg = self._merged_sl_tp_flags(symbol)
            if not (has_sl and has_tp):
                logger.error("%s 条件单校验失败，%s", symbol, dbg)
        except Exception as e:
            logger.error("%s 条件单校验异常: %s", symbol, e)
        return False

    def _submit_sl_tp_sequential(self, plan: PositionPlan, tp_qty: float) -> list[dict[str, Any]]:
        """分两次 POST /fapi/v1/algoOrder：先止盈再止损（与 batch 顺序一致）。返回 [tp应答, sl应答]。"""
        tp_full = plan.tp1_close_fraction >= 0.999
        if not tp_full:
            prec = get_precision(plan.symbol)
            if float(format_quantity(tp_qty, prec["qty"])) <= 0:
                tp_full = True
        ps = self.client.ps_for_direction(plan.direction)
        if plan.direction == "LONG":
            tp = self.client.place_take_profit(
                plan.symbol,
                "SELL",
                plan.take_profit_price,
                quantity=None if tp_full else tp_qty,
                close_position=tp_full,
                position_side=ps,
            )
            sl = self.client.place_stop_loss(
                plan.symbol,
                "SELL",
                plan.stop_loss_price,
                close_position=True,
                position_side=ps,
            )
        else:
            tp = self.client.place_take_profit(
                plan.symbol,
                "BUY",
                plan.take_profit_price,
                quantity=None if tp_full else tp_qty,
                close_position=tp_full,
                position_side=ps,
            )
            sl = self.client.place_stop_loss(
                plan.symbol,
                "BUY",
                plan.stop_loss_price,
                close_position=True,
                position_side=ps,
            )
        return [tp, sl]

    @staticmethod
    def _format_algo_sl_tp_message(
        plan: PositionPlan,
        responses: list[Any],
        *,
        kind: str = "default",
        extra_lines: list[str] | None = None,
    ) -> str:
        headline = SL_TP_TELEGRAM_HEADLINES.get(
            kind, SL_TP_TELEGRAM_HEADLINES["default"],
        )
        dual = plan.tp_leg_quantity > 1e-12 and plan.take_profit_leg_price is not None
        if dual:
            trig = (
                f"SL={plan.stop_loss_price} TP_补仓={plan.take_profit_leg_price} "
                f"TP_主={plan.take_profit_price}"
            )
        else:
            trig = f"SL={plan.stop_loss_price} TP={plan.take_profit_price}"
        lines = [f"{headline} {plan.symbol} {plan.direction}", f"触发: {trig}"]
        if extra_lines:
            lines.extend(extra_lines)
        labels: list[str]
        if dual and len(responses) >= 3:
            labels = ["TP_补仓", "TP_主", "SL"]
        else:
            labels = ["TP", "SL"]
        for i, r in enumerate(responses):
            if isinstance(r, dict) and r.get("algoId") is not None:
                lab = labels[i] if i < len(labels) else f"#{i + 1}"
                lines.append(f"{lab} algoId={r.get('algoId')}")
        return "\n".join(lines)

    def _wait_for_exchange_position(
        self, plan: PositionPlan, max_wait: float = 15.0,
    ) -> bool:
        """开仓后 REST 持仓可能晚于成交；轮询稍久避免测试网/双向模式下 -4509 挂不上 SL/TP。"""
        deadline = time.time() + max_wait
        while time.time() < deadline:
            if self.client.has_open_position(plan.symbol, plan.direction):
                return True
            time.sleep(0.4)
        return self.client.has_open_position(plan.symbol, plan.direction)

    def _place_stop_orders_after_open(
        self,
        plan: PositionPlan,
        *,
        sl_tp_kind: str = "default",
        sl_tp_extra_lines: list[str] | None = None,
    ) -> bool:
        """
        市价/限价/对账采纳/补仓成交后挂 SL+TP：失败时撤单并重试一次。
        缓解 REST 持仓与条件单 API 的短时不同步（否则易触发保护性全平）。
        """
        if self._place_stop_orders(
            plan,
            sl_tp_kind=sl_tp_kind,
            sl_tp_extra_lines=sl_tp_extra_lines,
        ):
            return True
        logger.warning(
            "%s 首次挂 SL/TP 失败，2s 后撤单并重试一次（常见于持仓/条件单 API 延迟）",
            plan.symbol,
        )
        time.sleep(2.0)
        try:
            self.client.cancel_all_orders(plan.symbol)
        except Exception as e:
            logger.debug("%s 重试前撤单: %s", plan.symbol, e)
        return self._place_stop_orders(
            plan,
            sl_tp_kind=sl_tp_kind,
            sl_tp_extra_lines=sl_tp_extra_lines,
        )

    def _place_stop_orders(
        self,
        plan: PositionPlan,
        *,
        sl_tp_kind: str = "default",
        sl_tp_extra_lines: list[str] | None = None,
    ) -> bool:
        """
        连续 POST /fapi/v1/algoOrder（CONDITIONAL）挂 SL+TP；失败则撤单后改单笔。
        补仓后若 plan 含 tp_leg_quantity / take_profit_leg_price：双止盈（补仓段 + 剩余主目标）+ 止损。

        ``sl_tp_kind``：Telegram 标题类型（见 ``SL_TP_TELEGRAM_HEADLINES``）。
        """
        if not self._wait_for_exchange_position(plan):
            logger.error(
                "%s 交易所未检测到 %s 持仓，无法挂 Algo 止盈止损（币安 -4509："
                "减仓/全平条件单需有对应持仓）。若刚成交请稍后重试。",
                plan.symbol,
                plan.direction,
            )
            return False

        if plan.tp_leg_quantity > 1e-12 and plan.take_profit_leg_price is not None:
            return self._place_stop_orders_dual_leg(
                plan,
                sl_tp_kind=sl_tp_kind,
                sl_tp_extra_lines=sl_tp_extra_lines,
            )
        return self._place_stop_orders_single(
            plan,
            sl_tp_kind=sl_tp_kind,
            sl_tp_extra_lines=sl_tp_extra_lines,
        )

    def _place_stop_orders_dual_leg(
        self,
        plan: PositionPlan,
        *,
        sl_tp_kind: str = "default",
        sl_tp_extra_lines: list[str] | None = None,
    ) -> bool:
        """补仓数量在 TP_补仓 平仓，其余在 TP_主；止损仍全仓 closePosition。"""
        prec = get_precision(plan.symbol)
        ps = self.client.ps_for_direction(plan.direction)
        close_side = "SELL" if plan.direction == "LONG" else "BUY"
        q_leg = float(format_quantity(plan.tp_leg_quantity, prec["qty"]))
        q_main = float(format_quantity(plan.quantity - plan.tp_leg_quantity, prec["qty"]))
        if q_leg <= 0 or q_main <= 0:
            logger.warning(
                "%s 双止盈数量无效 leg=%.6f main=%.6f，改单止盈",
                plan.symbol, q_leg, q_main,
            )
            plan.tp_leg_quantity = 0.0
            plan.take_profit_leg_price = None
            return self._place_stop_orders_single(
                plan,
                sl_tp_kind=sl_tp_kind,
                sl_tp_extra_lines=sl_tp_extra_lines,
            )

        algo_responses: list[Any] = []
        try:
            tp_a = self.client.place_take_profit(
                plan.symbol,
                close_side,
                plan.take_profit_leg_price,
                quantity=q_leg,
                close_position=False,
                position_side=ps,
            )
            tp_b = self.client.place_take_profit(
                plan.symbol,
                close_side,
                plan.take_profit_price,
                quantity=q_main,
                close_position=False,
                position_side=ps,
            )
            sl = self.client.place_stop_loss(
                plan.symbol,
                close_side,
                plan.stop_loss_price,
                close_position=True,
                position_side=ps,
            )
            algo_responses = [tp_a, tp_b, sl]
            if not all(
                isinstance(r, dict) and r.get("algoId") is not None
                for r in algo_responses
            ):
                raise RuntimeError(f"双止盈+止损应答异常: {algo_responses}")
            logger.info(
                "algoOrder 已提交 双TP+SL: %s TP_补仓=%.2f×%.6f TP_主=%.2f×%.6f SL=%.2f",
                plan.symbol,
                plan.take_profit_leg_price,
                q_leg,
                plan.take_profit_price,
                q_main,
                plan.stop_loss_price,
            )
        except Exception as e:
            logger.warning(
                "%s 双止盈批量未成功 (%s)，撤单后改单笔顺序下",
                plan.symbol, e,
            )
            try:
                self.client.cancel_all_orders(plan.symbol)
            except Exception:
                pass
            try:
                tp_a = self.client.place_take_profit(
                    plan.symbol,
                    close_side,
                    plan.take_profit_leg_price,
                    quantity=q_leg,
                    close_position=False,
                    position_side=ps,
                )
                tp_b = self.client.place_take_profit(
                    plan.symbol,
                    close_side,
                    plan.take_profit_price,
                    quantity=q_main,
                    close_position=False,
                    position_side=ps,
                )
                sl = self.client.place_stop_loss(
                    plan.symbol,
                    close_side,
                    plan.stop_loss_price,
                    close_position=True,
                    position_side=ps,
                )
                algo_responses = [tp_a, tp_b, sl]
            except Exception as e2:
                logger.error("挂双止盈止损失败 %s: %s", plan.symbol, e2)
                return False

        if not self._verify_sl_tp_orders(plan.symbol):
            return False

        logger.info("止损止盈条件单校验通过: %s", plan.symbol)
        logger.info(
            "【展示说明】币安「持仓」列表里「仓位止盈止损」常为网页/仓位入口绑定价；"
            "通过 API 提交的 Algo 条件单在「当前委托 → 条件单」展示，与仓位行 --/价格 可能不同步，属正常现象。",
        )
        if self.telegram and algo_responses:
            self._tg_event(
                "algo_sl_tp",
                self._format_algo_sl_tp_message(
                    plan,
                    algo_responses,
                    kind=sl_tp_kind,
                    extra_lines=sl_tp_extra_lines,
                ),
            )
        return True

    def _place_stop_orders_single(
        self,
        plan: PositionPlan,
        *,
        sl_tp_kind: str = "default",
        sl_tp_extra_lines: list[str] | None = None,
    ) -> bool:
        """单笔止盈（或 closePosition 全平止盈）+ 止损。"""
        tp_qty = plan.quantity * plan.tp1_close_fraction
        tp_full_close = plan.tp1_close_fraction >= 0.999
        if not tp_full_close:
            prec = get_precision(plan.symbol)
            if float(format_quantity(tp_qty, prec["qty"])) <= 0:
                tp_full_close = True
                logger.info(
                    "%s TP 数量 %.4f 按精度取整后为 0，改用全仓止盈(closePosition)",
                    plan.symbol, tp_qty,
                )
        algo_responses: list[Any] = []
        try:
            data = self.client.place_stop_take_profit_batch(
                plan.symbol,
                plan.direction,
                plan.stop_loss_price,
                plan.take_profit_price,
                tp_qty,
                tp_full_close=tp_full_close,
            )
            if (
                isinstance(data, list)
                and len(data) >= 2
                and BinanceClient.algo_sl_tp_responses_ok(data)
            ):
                algo_responses = data[:2]
                logger.info(
                    "algoOrder 已提交 SL+TP: %s SL=%.2f TP=%.2f 应答=%s",
                    plan.symbol,
                    plan.stop_loss_price,
                    plan.take_profit_price,
                    data,
                )
            else:
                raise RuntimeError(f"algoOrder 应答异常: {data}")
        except Exception as e:
            logger.warning(
                "%s algoOrder 批量未成功 (%s)，撤单后改用单笔下单",
                plan.symbol, e,
            )
            try:
                self.client.cancel_all_orders(plan.symbol)
            except Exception:
                pass
            try:
                algo_responses = self._submit_sl_tp_sequential(plan, tp_qty)
                logger.info(
                    "单笔已提交 SL+TP: %s SL=%.2f TP=%.2f tp_qty=%.6f",
                    plan.symbol,
                    plan.stop_loss_price,
                    plan.take_profit_price,
                    tp_qty,
                )
            except Exception as e2:
                logger.error("挂止损止盈单失败 %s: %s", plan.symbol, e2)
                return False

        if not self._verify_sl_tp_orders(plan.symbol):
            return False

        logger.info("止损止盈条件单校验通过: %s", plan.symbol)
        logger.info(
            "【展示说明】币安「持仓」列表里「仓位止盈止损」常为网页/仓位入口绑定价；"
            "通过 API 提交的 Algo 条件单在「当前委托 → 条件单」展示，与仓位行 --/价格 可能不同步，属正常现象。",
        )
        if self.telegram and algo_responses:
            self._tg_event(
                "algo_sl_tp",
                self._format_algo_sl_tp_message(
                    plan,
                    algo_responses,
                    kind=sl_tp_kind,
                    extra_lines=sl_tp_extra_lines,
                ),
            )
        return True

    def ensure_sl_tp_orders(self, pk: str) -> bool:
        """
        兜底：若本机器人跟踪的持仓在交易所缺少 STOP_MARKET / TAKE_PROFIT_MARKET，
        则撤单后按内存中的 PositionPlan 重挂。``pk`` 为 pos_key。
        """
        info = self._active_orders.get(pk)
        if not info or "plan" not in info:
            return True
        plan = info["plan"]
        symbol = sym_from_key(pk)
        now = time.time()
        if now < self._ensure_sl_tp_backoff_until.get(pk, 0):
            return False

        try:
            has_sl, has_tp, _ = self._merged_sl_tp_flags(symbol)
        except Exception as e:
            logger.debug("%s ensure_sl_tp merged check: %s", pk, e)
            return True

        if has_sl and has_tp:
            self._ensure_sl_tp_backoff_until.pop(pk, None)
            return True

        if not self.client.has_open_position(symbol, plan.direction):
            logger.warning(
                "%s 内存有跟踪但交易已无 %s 持仓，跳过补挂 SL/TP（避免 -4509）",
                pk,
                plan.direction,
            )
            self._ensure_sl_tp_backoff_until.pop(pk, None)
            return True

        logger.warning(
            "%s 持仓存在但缺少条件单(SL=%s TP=%s)，兜底补挂",
            pk, has_sl, has_tp,
        )
        if self.telegram:
            self._tg_event(
                "sl_tp_ensure",
                "【撤单·待补挂】\n"
                f"{symbol} {plan.direction}\n"
                "原因：交易所缺少完整 SL/TP 条件单，将撤销本合约全部挂单后按内存计划补挂。\n"
                f"缺失情况: SL={has_sl}  TP={has_tp}",
            )
        try:
            self.client.cancel_all_orders(symbol)
        except Exception as e:
            logger.debug("%s cancel_all 前: %s", symbol, e)

        ok = self._place_stop_orders(
            plan,
            sl_tp_kind="ensure",
            sl_tp_extra_lines=[
                f"说明: 补挂依据内存 PositionPlan（补前缺失 SL={has_sl} TP={has_tp}）",
            ],
        )
        if not ok:
            self._ensure_sl_tp_backoff_until[pk] = now + 45.0
            logger.error("%s 兜底补挂 SL/TP 仍失败，45s 内不再重复撤单重试", pk)
            self._tg_event(
                "risk_alert",
                f"【风控】{symbol} 检测到无完整 SL/TP 条件单，补挂失败，请人工检查持仓与委托。",
            )
        else:
            self._ensure_sl_tp_backoff_until.pop(pk, None)
            logger.info("%s 兜底补挂 SL/TP 成功", pk)
        return ok

    def advance_tp_tier(self, pk: str) -> bool:
        """
        多档止盈触发后：撤销旧条件单，为下一档重新挂 SL+TP。``pk`` 为 pos_key。
        """
        state = self.stop_manager.get_state(pk)
        if not state:
            return True

        info = self._active_orders.get(pk)
        if not info or "plan" not in info:
            return True

        plan = info["plan"]
        symbol = sym_from_key(pk)

        try:
            self.client.cancel_all_orders(symbol)
        except Exception as e:
            logger.warning("%s 档位切换撤单: %s", symbol, e)

        next_tier = state.next_tier
        if next_tier is None:
            if state.trailing_stop is not None:
                logger.info(
                    "%s 所有 TP 档位已触发，仅挂 SL=%.2f 移动止损管理剩余仓位",
                    symbol, state.stop_loss,
                )
                self._place_sl_only(symbol, plan.direction, state.stop_loss)
                self._tg_event(
                    "tp_tier_advance",
                    f"【多档止盈】{symbol} 所有TP档位完成\n"
                    f"剩余 qty=... SL={state.stop_loss:.2f} 移动止损管理",
                )
            return True

        tp_price = next_tier.price
        sl_price = state.stop_loss
        tier_idx = state.current_tier_idx
        tp_qty = state.quantity_total * next_tier.close_pct

        from binance.utils import format_quantity, get_precision
        prec = get_precision(symbol)
        tp_qty_fmt = float(format_quantity(tp_qty, prec["qty"]))
        is_full_close = tp_qty_fmt <= 0 or (state.quantity_remaining - tp_qty) < 1e-10

        ps = self.client.ps_for_direction(plan.direction)
        close_side = "SELL" if plan.direction == "LONG" else "BUY"

        try:
            self.client.place_take_profit(
                symbol, close_side, tp_price,
                quantity=None if is_full_close else tp_qty_fmt,
                close_position=is_full_close,
                position_side=ps,
            )
            self.client.place_stop_loss(
                symbol, close_side, sl_price,
                close_position=True, position_side=ps,
            )
            logger.info(
                "%s 多档TP%d 挂单: TP=%.2f(%.4f) SL=%.2f",
                symbol, tier_idx + 1, tp_price, tp_qty_fmt, sl_price,
            )
            self._tg_event(
                "tp_tier_advance",
                f"【多档止盈·档位切换】{symbol}\n"
                f"下一档 TP{tier_idx + 1}={tp_price:.2f} qty={tp_qty_fmt:.6f}\n"
                f"SL={sl_price:.2f}",
            )
        except Exception as e:
            logger.error(
                "%s 多档TP档位切换挂单失败: %s — 仅挂 SL 保底", symbol, e,
            )
            self._place_sl_only(symbol, plan.direction, sl_price)
        return True

    def _place_sl_only(self, symbol: str, direction: str, sl_price: float) -> None:
        """仅挂止损单（无止盈），移动止损由 bot 管理。"""
        try:
            ps = self.client.ps_for_direction(direction)
            close_side = "SELL" if direction == "LONG" else "BUY"
            self.client.place_stop_loss(
                symbol, close_side, sl_price,
                close_position=True, position_side=ps,
            )
        except Exception as e:
            logger.error("%s 仅挂 SL 失败: %s", symbol, e)

    def close_position(self, pk: str, reason: str = "") -> bool:
        """
        平仓。``pk`` 为 pos_key（如 ``BTCUSDT:LONG``）。
        """
        symbol = sym_from_key(pk)
        try:
            self.client.cancel_all_orders(symbol)
            self._tg_event(
                "cancel_orders",
                f"【撤单】{symbol} 平仓前已请求撤销全部挂单（普通单+条件单）",
            )

            info = self._active_orders.get(pk) or {}
            plan = info.get("plan")
            direction = plan.direction if plan else dir_from_key(pk)

            pos = None
            if direction:
                pos = self.client.get_position_for_side(symbol, direction)
            if not pos:
                positions = self.client.get_positions(symbol)
                pos = positions[0] if positions else None
            if not pos:
                logger.info("%s 无持仓可平", pk)
                self._cleanup_position(pk)
                return True

            amt = float(pos.get("positionAmt", 0))
            if amt == 0:
                self._cleanup_position(pk)
                return True

            strat = self._strategy_for(pk)
            ps = pos.get("positionSide", "BOTH")
            if ps == "LONG":
                side = "LONG"
            elif ps == "SHORT":
                side = "SHORT"
            else:
                side = "LONG" if amt > 0 else "SHORT"
            close_qty = abs(amt)
            pnl = float(pos.get("unRealizedProfit", 0))

            close_order: dict[str, Any] | None = None
            if self.client.dual_position_mode:
                if side == "LONG":
                    close_order = self.client.market_close_long(symbol, abs(amt))
                else:
                    close_order = self.client.market_close_short(symbol, abs(amt))
            else:
                if amt > 0:
                    close_order = self.client.market_close_long(symbol, abs(amt))
                else:
                    close_order = self.client.market_close_short(symbol, abs(amt))

            self.guard.record_trade(symbol, side, pnl)

            j = self._journal()
            if j:
                j.append(
                    strat, symbol, side, "CLOSE_FULL",
                    close_qty, pnl, reason, "平仓前未实现盈亏快照",
                )

            logger.info("平仓成功: %s %s PnL=%.2fU 原因=%s", pk, side, pnl, reason)

            cob = _order_brief(close_order)
            self._tg_event(
                "close_full",
                "【平仓】全平\n"
                f"{symbol} {side}  qty={close_qty:.6f}\n"
                f"策略: {strat or '-'}\n"
                f"估算PnL≈{pnl:.4f} USDT\n"
                f"原因: {reason}"
                + (f"\n{cob}" if cob else ""),
            )

            self._cleanup_position(pk)
            return True

        except Exception as e:
            logger.error("平仓失败 %s: %s", pk, e)
            return False

    def close_partial(self, pk: str, quantity: float, reason: str = "") -> bool:
        """部分平仓。``pk`` 为 pos_key。"""
        symbol = sym_from_key(pk)
        try:
            info = self._active_orders.get(pk) or {}
            plan = info.get("plan")
            direction = plan.direction if plan else dir_from_key(pk)

            pos = None
            if direction:
                pos = self.client.get_position_for_side(symbol, direction)
            if not pos:
                positions = self.client.get_positions(symbol)
                if not positions:
                    return False
                pos = positions[0]

            amt = float(pos.get("positionAmt", 0))
            ps = pos.get("positionSide", "BOTH")
            if ps == "LONG":
                side = "LONG"
            elif ps == "SHORT":
                side = "SHORT"
            else:
                side = "LONG" if amt > 0 else "SHORT"
            strat = self._strategy_for(pk)
            pnl_part = _estimate_partial_realized_pnl(pos, quantity)

            close_order: dict[str, Any] | None = None
            if self.client.dual_position_mode:
                if side == "LONG":
                    close_order = self.client.market_close_long(symbol, quantity)
                else:
                    close_order = self.client.market_close_short(symbol, quantity)
            else:
                if amt > 0:
                    close_order = self.client.market_close_long(symbol, quantity)
                elif amt < 0:
                    close_order = self.client.market_close_short(symbol, quantity)

            self.guard.record_trade(
                symbol, side, pnl_part, counts_for_daily_limit=False,
            )

            j = self._journal()
            if j:
                j.append(
                    strat, symbol, side, "CLOSE_PARTIAL",
                    quantity, pnl_part, reason, "按未实现盈亏比例估算",
                )

            logger.info(
                "部分平仓: %s qty=%.4f 估算PnL=%.4fU 原因=%s",
                symbol, quantity, pnl_part, reason,
            )

            cob = _order_brief(close_order)
            self._tg_event(
                "close_partial",
                "【平仓】部分\n"
                f"{symbol} {side}  qty={quantity:.6f}\n"
                f"策略: {strat or '-'}\n"
                f"估算PnL≈{pnl_part:.4f} USDT\n"
                f"原因: {reason}"
                + (f"\n{cob}" if cob else ""),
            )

            if self.client.dual_position_mode and direction:
                rem = self.client.get_position_for_side(symbol, direction)
                if not rem or abs(float(rem.get("positionAmt", 0))) < 1e-12:
                    self._cleanup_position(pk)
            else:
                positions = self.client.get_positions(symbol)
                if not positions:
                    self._cleanup_position(pk)
                else:
                    amt2 = float(positions[0].get("positionAmt", 0))
                    if abs(amt2) < 1e-12:
                        self._cleanup_position(pk)
            return True

        except Exception as e:
            logger.error("部分平仓失败 %s: %s", pk, e)
            return False

    def close_all_positions(self, reason: str = "全部平仓"):
        """平掉所有持仓"""
        for pk in list(self._active_orders.keys()):
            self.close_position(pk, reason)

    def sync_if_flat_on_exchange(self, pk: str, reason: str = "") -> bool:
        """
        内存仍跟踪，但交易所已无持仓时清理（止损/止盈成交、手动全平等）。
        ``pk`` 为 pos_key。
        """
        if pk not in self._active_orders:
            return False
        symbol = sym_from_key(pk)
        try:
            plan = self._active_orders[pk].get("plan")
            dir_ok = plan.direction if plan else dir_from_key(pk)
            if dir_ok and getattr(self.client, "dual_position_mode", False):
                if self.client.get_position_for_side(symbol, dir_ok):
                    return False
            else:
                rows = self.client.get_positions(symbol)
                if rows:
                    return False
        except Exception as e:
            logger.debug("%s sync_if_flat get_positions: %s", pk, e)
            return False
        msg = reason or "交易所已无持仓(条件单成交/手动平仓等)"
        logger.info("%s %s → 撤销残留挂单并清理跟踪", pk, msg)
        try:
            self.client.cancel_all_orders(symbol)
        except Exception as e:
            logger.warning("%s 撤销残留挂单失败: %s", pk, e)
        self._cleanup_position(pk)
        return True

    def _cleanup_position(self, pk: str) -> None:
        self._active_orders.pop(pk, None)
        self._ensure_sl_tp_backoff_until.pop(pk, None)
        self.sizer.remove_position(pk)
        self.stop_manager.remove(pk)

    def has_position(self, symbol: str, direction: str | None = None) -> bool:
        """检查是否持有某品种（某方向）的仓位。"""
        if direction:
            return pos_key(symbol, direction) in self._active_orders
        return (
            pos_key(symbol, "LONG") in self._active_orders
            or pos_key(symbol, "SHORT") in self._active_orders
        )

    def get_position_pk(self, symbol: str, direction: str | None = None) -> str | None:
        """返回匹配的 pos_key，未找到返回 None。"""
        return self._find_pk(symbol, direction)

    @property
    def active_position_keys(self) -> list[str]:
        """返回所有活跃仓位的 pos_key 列表。"""
        return list(self._active_orders.keys())

    @property
    def active_symbols(self) -> list[str]:
        """返回所有有活跃仓位的唯一交易对。"""
        return list({sym_from_key(k) for k in self._active_orders})
