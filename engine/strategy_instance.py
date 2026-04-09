"""单策略实例：打分、风控、下单与持仓监控（含主动仓位管理）。"""
from __future__ import annotations

import logging
import time as time_mod
from typing import TYPE_CHECKING, Any

from binance.client import BinanceClient
from engine.active_manager import Action, PositionContext, build_context, decide
from engine.data_feed import DataFeed
from engine.executor import OrderExecutor
from engine.monitor import PositionMonitor
from engine.position_coordinator import PositionCoordinator
from engine.trade_journal import TradeJournal
from indicators.trend import adx, atr
from risk.correlation import CorrelationManager
from risk.guard import RiskGuard
from risk.position import PositionSizer
from risk.sl_tp_sanity import (
    format_issues,
    has_critical_issues,
    should_skip_sl_tp_rehang,
    validate_sl_tp,
)
from risk.stop_loss import StopLossManager
from strategy.dynamic_tp import (
    compute_dynamic_dca_qty_fraction_and_mark_factor,
    compute_stop_loss_atr_mult,
    compute_tp_from_signal,
    generate_tp_plan,
    resolve_min_tp1_profit_fee_mult,
)
from strategy.profile import TradingProfile
from utils.pos_key import dir_from_key, pos_key, sym_from_key


def _profile_sl_tp_anchors_differ(a: TradingProfile, b: TradingProfile) -> bool:
    """仅当会影响重挂 SL/TP 的锚点或开关变化时返回 True（避免定时热重载无意义撤挂）。"""
    tol = 1e-6
    if abs(float(a.stop_loss_atr_mult) - float(b.stop_loss_atr_mult)) > tol:
        return True
    if abs(float(a.tp_ratio) - float(b.tp_ratio)) > tol:
        return True
    if abs(float(a.tp1_close_fraction) - float(b.tp1_close_fraction)) > tol:
        return True
    if bool(getattr(a, "use_dynamic_tp", True)) != bool(getattr(b, "use_dynamic_tp", True)):
        return True
    if bool(getattr(a, "use_dynamic_sl_atr", True)) != bool(
        getattr(b, "use_dynamic_sl_atr", True)
    ):
        return True
    return False
from strategy.scorer import MultiFactorScorer
from strategy.signal import Signal
from strategy.time_filter import TimeFilter
from strategy.trend_alignment import passes_ma_trend_filter

try:
    from llm.trading_commentary import log_signal_commentary
except ImportError:
    log_signal_commentary = None  # type: ignore

if TYPE_CHECKING:
    from engine.telegram_notifier import TelegramNotifier


class StrategyInstance:
    """一个策略实例 — 绑定一个 TradingProfile，独立评估和交易"""

    def __init__(
        self,
        profile: TradingProfile,
        client: BinanceClient,
        data_feed: DataFeed,
        coordinator: PositionCoordinator,
        trade_journal: TradeJournal | None = None,
        telegram: TelegramNotifier | None = None,
        correlation_manager: CorrelationManager | None = None,
    ):
        self.profile = profile
        self.client = client
        self.data_feed = data_feed
        self.coordinator = coordinator
        self.correlation_manager = correlation_manager

        sk = profile.strategy_key
        _log_name = sk.replace(":", "_")
        self.tag = f"[{sk}]"
        self.logger = logging.getLogger(f"strategy.{_log_name}")

        self.scorer = MultiFactorScorer(
            entry_threshold=profile.entry_threshold,
            strong_threshold=profile.strong_threshold,
            strategy_name=sk,
            factor_weights=profile.factor_weights,
            indicator_params=profile.indicator_params,
        )
        self.sizer = PositionSizer(
            total_capital=profile.capital,
            risk_per_trade=profile.risk_per_trade,
            max_positions=profile.max_positions,
            max_total_allocation=profile.max_total_allocation,
            leverage_max=profile.leverage_max,
        )
        self.stop_manager = StopLossManager(
            trailing_atr_multiplier=profile.trailing_atr_mult,
        )
        self.guard = RiskGuard(
            total_capital=profile.capital,
            max_daily_trades=profile.max_daily_trades,
            daily_loss_limit=profile.daily_loss_limit,
            max_daily_loss_usdt=profile.max_daily_loss_usdt,
            max_consecutive_losses=profile.max_consecutive_losses,
            cooldown_seconds=profile.cooldown_seconds,
        )
        self.executor = OrderExecutor(
            client,
            self.sizer,
            self.stop_manager,
            self.guard,
            trade_journal=trade_journal,
            telegram=telegram,
        )
        self.monitor = PositionMonitor(
            client,
            self.executor,
            self.stop_manager,
            data_feed,
            main_interval=profile.main_interval,
            on_position_closed=self._on_position_closed,
        )

        self._last_signal: dict[str, str] = {}
        self._last_signals: dict[str, Signal] = {}
        self._last_extra_data_reason: dict[str, str] = {}
        self._last_scan: float = 0.0
        self.paused: bool = False
        if profile.symbols:
            self.symbols = tuple(profile.symbols)
        elif profile.bind_symbol:
            self.symbols = (profile.bind_symbol,)
        else:
            raise ValueError(
                f"策略 {profile.strategy_key} 未配置 symbols，且未绑定 bind_symbol；"
                "请在 config.yaml、strategy_templates 或 symbol_strategy_bindings 中显式指定合约。"
            )
        self._growth_strat_delta: float = 0.0
        self._growth_symbol_deltas: dict[str, float] = {}
        self.time_filter = TimeFilter(enabled=profile.use_time_filter)
        self._time_filter_refresh_ts: float = 0
        self._sl_tp_correction_cooldown: dict[str, float] = {}
        # 任意「参数调整重挂」最小间隔（秒），缓和 安全网更新 ↔ 合理性校验 抢撤单
        self._sl_tp_resync_cooldown_until: dict[str, float] = {}
        self._sl_tp_resync_min_interval_sec: float = 75.0
        # symbol -> (unix_ts, 平仓参考价, 方向)，用于「短时同向近价再开」拦截
        self._reentry_last_flat: dict[str, tuple[float, float, str]] = {}

    def _on_position_closed(self, pk: str) -> None:
        """仓位关闭回调：释放该方向的 coordinator 锁。"""
        sym = sym_from_key(pk)
        d = dir_from_key(pk)
        self.coordinator.release(sym, position_side=d)
        self._sl_tp_resync_cooldown_until.pop(pk, None)
        if d:
            px = self.data_feed.get_current_price(sym)
            if px and float(px) > 0:
                self._reentry_last_flat[sym] = (time_mod.time(), float(px), d)

    def _check_reentry_churn_guard(
        self, symbol: str, direction: str, entry_price: float
    ) -> tuple[bool, str]:
        """平仓后短时内同向且入场价与上次平仓价过近则拦截开仓。"""
        p = self.profile
        cd = int(getattr(p, "reentry_churn_cooldown_sec", 0) or 0)
        bps_min = float(getattr(p, "reentry_churn_min_bps", 12.0) or 0)
        if cd <= 0:
            return False, ""
        rec = self._reentry_last_flat.get(symbol)
        if not rec:
            return False, ""
        ts, ref_px, prev_dir = rec
        if prev_dir != direction:
            return False, ""
        ep = entry_price
        if ep <= 0:
            cur = self.data_feed.get_current_price(symbol)
            ep = float(cur) if cur and cur > 0 else 0.0
        if ref_px <= 0 or ep <= 0:
            return False, ""
        age = time_mod.time() - ts
        spread_bps = abs(ep - ref_px) / ref_px * 10000.0
        if age < float(cd) and spread_bps < bps_min:
            remain = max(0.0, float(cd) - age)
            return True, (
                f"跳过开仓: 平仓后{age:.0f}s 内再开同向，价差仅{spread_bps:.1f}bps "
                f"< {bps_min:.0f}bps（防刷手续费），需再等约{remain:.0f}s 或拉开价差"
            )
        return False, ""

    def scan_all(self) -> None:
        """扫描所有交易对"""
        self.logger.info(
            "%s ┄ 扫描开始 (%s/%s 间隔%ds)",
            self.tag,
            self.profile.main_interval,
            self.profile.confirm_interval,
            self.profile.scan_interval,
        )

        for symbol in self.symbols:
            try:
                self._evaluate_symbol(symbol)
            except Exception as e:
                self.logger.error("%s 扫描 %s 异常: %s", self.tag, symbol, e)

        self.monitor.check_positions()
        self._validate_existing_positions()
        self._update_prices()

    def _evaluate_symbol(self, symbol: str) -> None:
        if self.coordinator.is_occupied_by_other(
            symbol, self.profile.strategy_key, position_side=None,
        ):
            return

        main_iv = self.profile.main_interval
        confirm_iv = self.profile.confirm_interval

        buf_main = self.data_feed.get_buffer(symbol, main_iv)
        buf_confirm = self.data_feed.get_buffer(symbol, confirm_iv)

        if not buf_main or buf_main.size < self.profile.min_data_size:
            self.logger.debug(
                "%s %s %s 数据不足 (%d/%d)",
                self.tag,
                symbol,
                main_iv,
                buf_main.size if buf_main else 0,
                self.profile.min_data_size,
            )
            return

        if self.correlation_manager and buf_main.closes:
            self.correlation_manager.update_closes(symbol, list(buf_main.closes))

        has_any_pos = self.executor.has_position(symbol)
        if not has_any_pos:
            if getattr(self.profile, "require_full_extra_inputs", True):
                ok_extra, extra_reason = self.data_feed.validate_extra_inputs(symbol)
                if not ok_extra:
                    if self._last_extra_data_reason.get(symbol) != extra_reason:
                        self.logger.warning(
                            "%s %s 结构/情绪数据不全 → 强制 WAIT | %s",
                            self.tag,
                            symbol,
                            extra_reason,
                        )
                    self._last_extra_data_reason[symbol] = extra_reason
                    self._last_signal[symbol] = "WAIT"
                    return
                prev_fail = self._last_extra_data_reason.pop(symbol, None)
                if prev_fail:
                    self.logger.info(
                        "%s %s 结构+情绪数据已齐，恢复打分（此前: %s）",
                        self.tag,
                        symbol,
                        prev_fail,
                    )

        funding_rate = self.data_feed.get_funding_rate(symbol)
        long_short_ratio = self.data_feed.get_long_short_ratio(symbol)

        ms = self.data_feed.get_market_structure(symbol)
        price_change_pct = None
        if len(buf_main.closes) >= 2:
            prev = buf_main.closes[-2]
            price_change_pct = (
                ((buf_main.closes[-1] - prev) / prev * 100) if prev > 0 else 0
            )

        strat_d = float(self._growth_strat_delta)
        sk = symbol.strip().upper()
        sym_d = float(self._growth_symbol_deltas.get(sk, 0.0))
        time_adj = self.time_filter.get_threshold_adjustment()
        self.scorer.entry_threshold = (
            self.profile.entry_threshold + strat_d + sym_d + time_adj
        )
        self.scorer.strong_threshold = (
            self.profile.strong_threshold + strat_d + sym_d + time_adj
        )

        sig_main = self.scorer.score(
            symbol=symbol,
            closes=buf_main.closes,
            highs=buf_main.highs,
            lows=buf_main.lows,
            volumes=buf_main.volumes,
            funding_rate=funding_rate,
            long_short_ratio=long_short_ratio,
            taker_buy_sell_ratio=ms.taker_buy_sell_ratio if ms else None,
            oi_change_pct=ms.open_interest_change_pct if ms else None,
            price_change_pct=price_change_pct,
            liquidation_asymmetry=self.data_feed.get_liquidation_asymmetry(symbol),
            fear_greed_index=self.data_feed.get_fear_greed_index(),
            global_ls_ratio=self.data_feed.get_global_long_short_ratio(symbol),
            top_ls_ratio=self.data_feed.get_top_long_short_ratio(symbol),
            basis_pct=self.data_feed.get_basis_pct(symbol),
            funding_trend=self.data_feed.get_funding_trend(symbol),
        )

        prev_signal = self._last_signal.get(symbol)
        curr_signal = sig_main.signal_type.value
        if prev_signal != curr_signal:
            self.logger.info(
                "%s 信号变化: %s %s → %s (score=%.2f)",
                self.tag,
                symbol,
                prev_signal or "N/A",
                curr_signal,
                sig_main.score,
            )
            if log_signal_commentary is not None:
                log_signal_commentary(
                    self.logger,
                    self.tag,
                    symbol,
                    sig_main,
                    {
                        "price": float(buf_main.closes[-1]),
                        "interval": main_iv,
                        "funding_rate": funding_rate,
                        "reason_excerpt": (
                            sig_main.reason[:400] if sig_main.reason else ""
                        ),
                    },
                    binance_testnet=self.client.config.testnet,
                )
        self._last_signal[symbol] = curr_signal
        self._last_signals[symbol] = sig_main

        # --- 主动仓位管理：无论信号是否 WAIT，持仓就要评估 ---
        for direction in ("LONG", "SHORT"):
            pk = pos_key(symbol, direction)
            if pk in self.executor._active_orders:
                self._handle_existing_position(pk, sig_main)

        if sig_main.is_wait:
            return

        # --- 辅周期确认（仅用于新开仓） ---
        min_confirm = max(20, self.profile.min_data_size // 2)
        if buf_confirm and buf_confirm.size >= min_confirm:
            price_change_pct_confirm = None
            if len(buf_confirm.closes) >= 2:
                prev_c = buf_confirm.closes[-2]
                pc = buf_confirm.closes[-1]
                price_change_pct_confirm = (
                    ((pc - prev_c) / prev_c * 100) if prev_c > 0 else 0.0
                )

            sig_confirm = self.scorer.score(
                symbol=symbol,
                closes=buf_confirm.closes,
                highs=buf_confirm.highs,
                lows=buf_confirm.lows,
                volumes=buf_confirm.volumes,
                funding_rate=funding_rate,
                long_short_ratio=long_short_ratio,
                taker_buy_sell_ratio=ms.taker_buy_sell_ratio if ms else None,
                oi_change_pct=ms.open_interest_change_pct if ms else None,
                price_change_pct=price_change_pct_confirm,
                liquidation_asymmetry=self.data_feed.get_liquidation_asymmetry(
                    symbol
                ),
                fear_greed_index=self.data_feed.get_fear_greed_index(),
                global_ls_ratio=self.data_feed.get_global_long_short_ratio(symbol),
                top_ls_ratio=self.data_feed.get_top_long_short_ratio(symbol),
                basis_pct=self.data_feed.get_basis_pct(symbol),
                funding_trend=self.data_feed.get_funding_trend(symbol),
            )
            if (
                sig_main.direction != sig_confirm.direction
                and not sig_confirm.is_wait
            ):
                self.logger.info(
                    "%s %s 主=%s 辅=%s 不一致，跳过",
                    self.tag,
                    symbol,
                    sig_main.direction,
                    sig_confirm.direction,
                )
                return
            if self.profile.require_confirm_not_wait and sig_confirm.is_wait:
                allow = (
                    self.profile.allow_confirm_wait_if_strong and sig_main.is_strong
                )
                if not allow:
                    self.logger.info(
                        "%s %s 辅周期为 WAIT（震荡/无方向），跳过开仓",
                        self.tag,
                        symbol,
                    )
                    return

        # --- 新开仓逻辑 ---
        sig_dir = "LONG" if sig_main.score > 0 else "SHORT"
        pk_same = pos_key(symbol, sig_dir)
        if pk_same not in self.executor._active_orders:
            if self.profile.only_strong_entry and not sig_main.is_strong:
                return
            if not self._passes_directional_filters(sig_main):
                return
            self._handle_new_signal(symbol, sig_main)

    def _passes_directional_filters(self, sig: Signal) -> bool:
        """新开仓前：主周期趋势/动量同号 + 与 +DI/−DI 方向一致（可关或强信号放行）。"""
        p = self.profile
        if p.require_trend_momentum_same_sign:
            if not (p.allow_trend_momentum_mismatch_if_strong and sig.is_strong):
                ts = sig.details.get("trend_score")
                mom = sig.details.get("momentum_score")
                if ts is not None and mom is not None and ts != 0 and mom != 0:
                    if ts * mom < 0:
                        self.logger.info(
                            "%s %s 趋势与动量得分反向 (trend=%.2f momentum=%.2f)，跳过开仓",
                            self.tag,
                            sig.symbol,
                            ts,
                            mom,
                        )
                        return False
        if p.require_di_matches_signal:
            if not (p.allow_di_mismatch_if_strong and sig.is_strong):
                pdi = sig.details.get("plus_di")
                mdi = sig.details.get("minus_di")
                if pdi is not None and mdi is not None:
                    if sig.is_long and pdi <= mdi:
                        self.logger.info(
                            "%s %s 做多要求 +DI>−DI，当前 +DI=%.2f −DI=%.2f，跳过开仓",
                            self.tag,
                            sig.symbol,
                            pdi,
                            mdi,
                        )
                        return False
                    if sig.is_short and mdi <= pdi:
                        self.logger.info(
                            "%s %s 做空要求 −DI>+DI，当前 +DI=%.2f −DI=%.2f，跳过开仓",
                            self.tag,
                            sig.symbol,
                            pdi,
                            mdi,
                        )
                        return False
        return True

    def _handle_new_signal(self, symbol: str, sig: Signal) -> None:
        can_trade, reason = self.guard.can_trade()
        if not can_trade:
            self.logger.warning("%s 风控拒绝: %s", self.tag, reason)
            return

        if self.correlation_manager:
            direction = "LONG" if sig.score > 0 else "SHORT"
            current_pos = self._get_current_positions_map()
            ok, corr_reason = self.correlation_manager.can_open_position(
                symbol, direction, current_pos
            )
            if not ok:
                self.logger.warning("%s 相关性拒绝: %s", self.tag, corr_reason)
                return

        buf = self.data_feed.get_buffer(symbol, self.profile.main_interval)
        if not buf:
            return

        atr_val = atr(buf.highs, buf.lows, buf.closes, 14)
        if atr_val is None:
            self.logger.warning("%s %s ATR 计算失败", self.tag, symbol)
            return

        min_adx = getattr(self.profile, "min_adx_for_entry", 0.0) or 0.0
        if min_adx > 0:
            adx_result = adx(buf.highs, buf.lows, buf.closes, 14)
            if adx_result:
                adx_val, _, _ = adx_result
                low_adx = adx_val < min_adx
                allow_weak = (
                    getattr(self.profile, "allow_low_adx_if_strong", True)
                    and sig.is_strong
                )
                if low_adx and not allow_weak:
                    self.logger.info(
                        "%s %s ADX=%.1f < %.1f，震荡倾向明显，跳过开仓",
                        self.tag,
                        symbol,
                        adx_val,
                        min_adx,
                    )
                    return

        if self.profile.use_trend_alignment:
            ta = passes_ma_trend_filter(
                buf.closes,
                sig.direction,
                self.profile.trend_alignment_ma_period,
            )
            if ta is not True:
                self.logger.info(
                    "%s %s 顺势过滤：与主周期 SMA%d 不同向或数据不足，跳过（做多需价在均线上方）",
                    self.tag,
                    symbol,
                    self.profile.trend_alignment_ma_period,
                )
                return

        direction = "LONG" if sig.score > 0 else "SHORT"
        ep_for_churn = float(sig.price) if sig.price and float(sig.price) > 0 else 0.0
        block_churn, churn_reason = self._check_reentry_churn_guard(
            symbol, direction, ep_for_churn
        )
        if block_churn:
            self.logger.info("%s %s %s", self.tag, symbol, churn_reason)
            return

        risk_mult = self.guard.risk_multiplier
        if sig.is_strong and self.profile.strong_signal_risk_boost > 1.0:
            risk_mult *= self.profile.strong_signal_risk_boost

        # --- 计算 ADX（多处使用） ---
        adx_for_sl: float | None = None
        adx_sl = adx(buf.highs, buf.lows, buf.closes, 14)
        if adx_sl:
            adx_for_sl = float(adx_sl[0])

        tp_plan_obj = None

        if getattr(self.profile, "dynamic_tp_levels_enabled", True):
            # --- 多档自适应止盈模式 ---
            ep = float(sig.price) if sig.price and float(sig.price) > 0 else 1.0
            atr_pct_for_plan = atr_val / ep if atr_val > 0 else 0.015
            atr_pctile_approx = min(100.0, max(0.0, atr_pct_for_plan / 0.04 * 100))

            fee_mult = self._resolved_min_tp1_profit_fee_mult(
                symbol, atr_val, float(sig.price), adx_for_sl,
            )
            tp_plan_obj = generate_tp_plan(
                adx_val=adx_for_sl,
                atr_pctile=atr_pctile_approx,
                signal_score=sig.score,
                signal_is_strong=sig.is_strong,
                entry_threshold=self.scorer.entry_threshold,
                strong_threshold=self.scorer.strong_threshold,
                base_sl_atr_mult=self.profile.stop_loss_atr_mult,
                base_tp_ratio=self.profile.tp_ratio,
                atr_value=atr_val,
                entry_price=sig.price,
                symbol=symbol,
                strategy_style=getattr(self.profile, "strategy_style", "swing"),
                fee_round_trip_pct=self.profile.fee_assume_round_trip_pct,
                min_tp1_profit_fee_mult=fee_mult,
                dca_max_adds=self.profile.averaging_max_adds if self.profile.use_position_averaging else 0,
                dca_trigger_atr_mult=self.profile.averaging_trigger_atr_mult,
                position_scale=1.0,
                averaging_layers=0,
                unrealized_pnl_pct=None,
            )
            sl_mult = tp_plan_obj.sl_atr_mult
            tp_ratio = tp_plan_obj.effective_tp_ratio
            tp1_frac = tp_plan_obj.effective_tp1_frac

            self.logger.info(
                "%s 多档止盈: %s tp1_ratio=%.3f tp1_frac=%.0f%% SL×%.3f",
                self.tag,
                tp_plan_obj.market_state,
                tp_ratio,
                tp1_frac * 100,
                sl_mult,
            )
        else:
            # --- 旧模式：单档动态 TP ---
            sl_mult = float(self.profile.stop_loss_atr_mult)
            if getattr(self.profile, "use_dynamic_sl_atr", True):
                sl_mult = compute_stop_loss_atr_mult(
                    self.profile.stop_loss_atr_mult,
                    atr_val,
                    float(sig.price),
                    adx_for_sl,
                )
                ap = atr_val / float(sig.price) if sig.price and float(sig.price) > 0 else 0.0
                self.logger.info(
                    "%s 动态止损: SL×ATR %.3f (锚=%.2f ADX=%s atr%%=%.4f)",
                    self.tag,
                    sl_mult,
                    self.profile.stop_loss_atr_mult,
                    f"{adx_for_sl:.1f}" if adx_for_sl is not None else "—",
                    ap,
                )

            if self.profile.use_dynamic_tp:
                tp_ratio, tp1_frac = compute_tp_from_signal(
                    symbol=symbol,
                    score=sig.score,
                    is_strong=sig.is_strong,
                    entry_threshold=self.scorer.entry_threshold,
                    strong_threshold=self.scorer.strong_threshold,
                    base_tp_ratio=self.profile.tp_ratio,
                    atr_value=atr_val,
                    entry_price=sig.price,
                )
                self.logger.info(
                    "%s 动态止盈: tp_ratio=%.3f tp1_close=%.0f%% (锚=%.2f |score|=%.2f)",
                    self.tag,
                    tp_ratio,
                    tp1_frac * 100,
                    self.profile.tp_ratio,
                    abs(sig.score),
                )
            else:
                tp_ratio = self.profile.tp_ratio
                tp1_frac = self.profile.tp1_close_fraction

        plan = self.sizer.calculate(
            symbol=symbol,
            direction=sig.direction,
            entry_price=sig.price,
            atr_value=atr_val,
            atr_multiplier=sl_mult,
            tp_ratio=tp_ratio,
            is_strong_signal=sig.is_strong,
            tp1_close_fraction=tp1_frac,
            min_order_notional_usdt=self.profile.min_order_notional_usdt,
            fee_assume_round_trip_pct=self.profile.fee_assume_round_trip_pct,
            min_tp1_profit_fee_mult=self._resolved_min_tp1_profit_fee_mult(
                symbol, atr_val, float(sig.price), adx_for_sl,
            ),
            max_risk_pct_of_capital=self.profile.max_risk_pct_of_capital,
            max_risk_usdt_per_trade=self.profile.max_risk_usdt_per_trade,
            risk_multiplier=risk_mult,
        )
        if plan and tp_plan_obj:
            plan.tp_plan = tp_plan_obj

        if plan is None:
            return

        self.logger.info(
            "%s 决策开仓: %s signal=%s score=%.2f use_limit=%s",
            self.tag,
            symbol,
            sig.signal_type.value,
            sig.score,
            self.profile.use_limit_entry,
        )

        if self.profile.use_limit_entry:
            success = self.executor.open_position_limit(
                plan,
                atr_val,
                timeout=self.profile.limit_entry_timeout,
                fallback_market=True,
                strategy_name=self.profile.strategy_key,
            )
        else:
            success = self.executor.open_position(
                plan,
                atr_val,
                strategy_name=self.profile.strategy_key,
            )
        if success:
            self.coordinator.occupy(
                symbol, self.profile.strategy_key,
                position_side=plan.direction,
            )
            self.logger.info("%s 开仓成功: %s", self.tag, plan)

    def _handle_existing_position(self, pk: str, sig: Signal) -> None:
        """
        主动仓位管理：每周期根据行情重新决策。

        决策引擎综合考虑信号方向/强度、浮盈亏、DCA/加仓状态，输出:
        SCALE_IN / PARTIAL_TP / FULL_TP / DCA / TIGHTEN_SL / HOLD
        """
        symbol = sym_from_key(pk)
        buf = self.data_feed.get_buffer(symbol, self.profile.main_interval)
        if not buf or buf.size < 15:
            return

        atr_val = atr(buf.highs, buf.lows, buf.closes, 14)
        if atr_val is None:
            return

        adx_val: float | None = None
        adx_result = adx(buf.highs, buf.lows, buf.closes, 14)
        if adx_result:
            adx_val = float(adx_result[0])

        price = self.data_feed.get_current_price(symbol)
        if price <= 0:
            return

        ctx = build_context(
            pk=pk,
            executor=self.executor,
            stop_manager=self.stop_manager,
            signal=sig,
            current_price=price,
            atr_value=atr_val,
            adx_value=adx_val,
            profile=self.profile,
        )
        if ctx is None:
            return

        # 止损前保护门：若仍有容错空间，且价格仅是高噪音回撤触发边缘，优先放宽 SL 给 DCA 留出空间
        self._maybe_defer_stop_loss(pk, ctx)

        decision = decide(ctx, self.profile)

        if decision.action == Action.HOLD:
            self.logger.debug("%s %s 决策=HOLD: %s", self.tag, pk, decision.reason)
            return

        self.logger.info(
            "%s %s 主动管理决策=%s: %s",
            self.tag, pk, decision.action.value, decision.reason,
        )

        if decision.action == Action.SCALE_IN:
            self._execute_scale_in(pk, sig, ctx, atr_val, adx_val)
        elif decision.action == Action.DCA:
            self._execute_dca(pk, sig, ctx, atr_val, adx_val)
        elif decision.action == Action.PARTIAL_TP:
            self._execute_partial_tp(pk, ctx, decision.close_fraction)
        elif decision.action == Action.FULL_TP:
            self._execute_full_tp(pk, ctx, decision.reason)
        elif decision.action == Action.TIGHTEN_SL:
            self._execute_tighten_sl(pk, ctx, atr_val)

    # ---------------------------------------------------------------
    # 加仓：盈利方向追加仓位
    # ---------------------------------------------------------------

    def _execute_scale_in(
        self,
        pk: str,
        sig: Signal,
        ctx: PositionContext,
        atr_val: float,
        adx_val: float | None,
    ) -> None:
        """盈利中 + 强信号同向 → 加仓（追加仓位扩大利润）。"""
        info = self.executor._active_orders.get(pk)
        if not info:
            return
        plan = info["plan"]
        symbol = ctx.symbol
        p = self.profile

        base_qty = float(info.get("base_qty", plan.quantity))
        add_qty = base_qty * p.scale_in_qty_fraction

        sl_mult, tp_r = self._compute_sl_tp_for_action(
            symbol, sig, plan.entry_price, atr_val, adx_val, pk=pk,
        )

        ok = self.executor.add_to_position(
            symbol,
            add_qty,
            ctx.current_price,
            atr_val,
            p,
            strategy_name=self.profile.strategy_key,
            sl_atr_mult=sl_mult,
            tp_ratio=tp_r,
            action_kind="scale_in",
        )
        if ok:
            n = self.executor._active_orders.get(pk, {}).get("scale_in_count", 0)
            self.logger.info(
                "%s %s 加仓成功 (第 %d 次) 盈利%.2f%%",
                self.tag, pk, n, ctx.pnl_pct * 100,
            )

    # ---------------------------------------------------------------
    # DCA 补仓：亏损方向摊低成本
    # ---------------------------------------------------------------

    def _execute_dca(
        self,
        pk: str,
        sig: Signal,
        ctx: PositionContext,
        atr_val: float,
        adx_val: float | None,
    ) -> None:
        """信号同向 + 浮亏达阈值 → DCA 补仓。"""
        info = self.executor._active_orders.get(pk)
        if not info:
            return
        plan = info["plan"]
        symbol = ctx.symbol
        p = self.profile

        plus_di: float | None = None
        minus_di: float | None = None
        buf = self.data_feed.get_buffer(symbol, p.main_interval)
        if buf:
            adx_result = adx(buf.highs, buf.lows, buf.closes, 14)
            if adx_result:
                _, plus_di, minus_di = adx_result

        base_qty = float(info.get("base_qty", plan.quantity))
        if getattr(p, "use_dynamic_averaging", True):
            qty_frac, mark_m = compute_dynamic_dca_qty_fraction_and_mark_factor(
                plan.direction,
                p.averaging_trigger_atr_mult,
                p.averaging_qty_fraction,
                atr_val,
                plan.entry_price,
                ctx.current_price,
                adx_val,
                plus_di,
                minus_di,
                pnl_pct=ctx.pnl_pct,
                averaging_count=ctx.averaging_count,
                base_qty=base_qty,
                current_qty=ctx.quantity,
            )
            mark_px = float(ctx.current_price) * mark_m
        else:
            qty_frac = float(p.averaging_qty_fraction)
            mark_px = float(ctx.current_price)
            mark_m = 1.0

        add_qty = base_qty * qty_frac

        sl_mult, tp_r = self._compute_sl_tp_for_action(
            symbol, sig, plan.entry_price, atr_val, adx_val, pk=pk,
        )

        self.logger.info(
            "%s %s DCA 执行: qty_frac=%.4f base_qty=%.6f add_qty≈%.6f 标价=%.6f×mark_m=%.6f",
            self.tag,
            pk,
            qty_frac,
            base_qty,
            add_qty,
            ctx.current_price,
            mark_m,
        )

        ok = self.executor.add_to_position(
            symbol,
            add_qty,
            mark_px,
            atr_val,
            p,
            strategy_name=self.profile.strategy_key,
            sl_atr_mult=sl_mult,
            tp_ratio=tp_r,
            action_kind="dca",
        )
        if ok:
            n = self.executor._active_orders.get(pk, {}).get("averaging_count", 0)
            self.logger.info(
                "%s %s DCA补仓成功 (第 %d 次) 浮亏%.2f%%",
                self.tag, pk, n, ctx.pnl_pct * 100,
            )

    # ---------------------------------------------------------------
    # 智能部分止盈
    # ---------------------------------------------------------------

    def _execute_partial_tp(
        self, pk: str, ctx: PositionContext, close_fraction: float,
    ) -> None:
        """信号衰减 + 盈利充足 → 部分止盈锁利。"""
        close_qty = ctx.quantity * close_fraction
        ok = self.executor.close_partial(pk, close_qty, reason="主动管理·部分止盈")
        if ok:
            self.logger.info(
                "%s %s 部分止盈 %.0f%% 盈利%.2f%%",
                self.tag, pk, close_fraction * 100, ctx.pnl_pct * 100,
            )
            self._update_safety_net_after_action(pk, ctx)

    # ---------------------------------------------------------------
    # 全止盈
    # ---------------------------------------------------------------

    def _execute_full_tp(self, pk: str, ctx: PositionContext, reason: str) -> None:
        """信号反转 + 盈利 → 全部止盈落袋。"""
        self.executor.close_position(pk, reason=f"主动管理·{reason}")
        self.logger.info(
            "%s %s 全止盈 盈利%.2f%% 原因=%s",
            self.tag, pk, ctx.pnl_pct * 100, reason,
        )

    # ---------------------------------------------------------------
    # 收紧止损
    # ---------------------------------------------------------------

    def _execute_tighten_sl(
        self, pk: str, ctx: PositionContext, atr_val: float,
    ) -> None:
        """盈利中 → 收紧止损至保本或更优位置。"""
        state = self.stop_manager.get_state(pk)
        if not state:
            return

        if ctx.direction == "LONG":
            breakeven_sl = ctx.entry_price * 1.0005
            if state.stop_loss < breakeven_sl:
                state.stop_loss = breakeven_sl
                self.logger.info(
                    "%s %s SL收紧至保本 %.2f", self.tag, pk, breakeven_sl,
                )
                self._update_safety_net_after_action(pk, ctx)
        else:
            breakeven_sl = ctx.entry_price * 0.9995
            if state.stop_loss > breakeven_sl:
                state.stop_loss = breakeven_sl
                self.logger.info(
                    "%s %s SL收紧至保本 %.2f", self.tag, pk, breakeven_sl,
                )
                self._update_safety_net_after_action(pk, ctx)

    def _maybe_defer_stop_loss(self, pk: str, ctx: PositionContext) -> None:
        """
        止损前保护门：
        当价格逼近止损、且 DCA 尚有空间并非强反转时，适度外移 SL 避免噪音扫损。
        """
        state = self.stop_manager.get_state(pk)
        if not state:
            return
        info = self.executor._active_orders.get(pk) or {}
        p = self.profile
        used = int(info.get("averaging_count", 0))
        remaining = max(0, int(p.averaging_max_adds) - used)
        if remaining <= 0:
            return
        if ctx.signal_reversed and ctx.signal_strength >= self.scorer.strong_threshold:
            return
        if ctx.pnl_pct >= 0:
            return

        dist_to_sl = (
            (ctx.current_price - state.stop_loss) if ctx.direction == "LONG" else (state.stop_loss - ctx.current_price)
        )
        if dist_to_sl > ctx.atr_value * 0.18:
            return

        # 高噪音或低 ADX 时放宽更多，避免在震荡噪音里提前被扫
        adx_v = ctx.adx_value or 25.0
        noise_boost = 1.25 if ctx.atr_pct > 0.012 else 1.0
        regime_boost = 1.25 if adx_v < 18 else 1.0
        shift_atr = p.averaging_trigger_atr_mult * noise_boost * regime_boost
        shift_atr = max(0.25, min(1.8, shift_atr))
        shift = ctx.atr_value * shift_atr

        old_sl = state.stop_loss
        if ctx.direction == "LONG":
            new_sl = old_sl - shift
            # 保护：不超过动态系统上限
            min_sl = ctx.entry_price - 8.0 * ctx.atr_value
            new_sl = max(min_sl, new_sl)
        else:
            new_sl = old_sl + shift
            max_sl = ctx.entry_price + 8.0 * ctx.atr_value
            new_sl = min(max_sl, new_sl)

        if abs(new_sl - old_sl) < 1e-9:
            return
        state.stop_loss = new_sl
        self.logger.info(
            "%s %s 止损前保护门生效: SL %.4f -> %.4f (dist=%.4f ATR=%.4f remainDCA=%d)",
            self.tag,
            pk,
            old_sl,
            new_sl,
            dist_to_sl,
            ctx.atr_value,
            remaining,
        )
        self._update_safety_net_after_action(pk, ctx)

    # ---------------------------------------------------------------
    # 辅助: 多档 TP 与仓位/补仓层数/浮亏
    # ---------------------------------------------------------------

    def _tp_plan_pos_kwargs(self, pk: str | None, symbol: str) -> dict[str, Any]:
        """传给 generate_tp_plan：相对首笔仓位、已补仓次数、标价浮盈亏。"""
        if not pk:
            return {"position_scale": 1.0, "averaging_layers": 0, "unrealized_pnl_pct": None}
        info = self.executor._active_orders.get(pk)
        if not info or "plan" not in info:
            return {"position_scale": 1.0, "averaging_layers": 0, "unrealized_pnl_pct": None}
        plan = info["plan"]
        base = float(info.get("base_qty", plan.quantity))
        scale = float(plan.quantity) / max(1e-12, base)
        layers = int(info.get("averaging_count", 0))
        px = self.data_feed.get_current_price(symbol)
        ep = float(plan.entry_price)
        pnl: float | None = None
        if ep > 0 and px > 0:
            if plan.direction == "LONG":
                pnl = (px - ep) / ep
            else:
                pnl = (ep - px) / ep
        return {
            "position_scale": scale,
            "averaging_layers": layers,
            "unrealized_pnl_pct": pnl,
        }

    def _note_sl_tp_resync(self, pk: str) -> None:
        self._sl_tp_resync_cooldown_until[pk] = (
            time_mod.time() + self._sl_tp_resync_min_interval_sec
        )

    # ---------------------------------------------------------------
    # 辅助: 统一计算 SL/TP 参数
    # ---------------------------------------------------------------

    def _resolved_min_tp1_profit_fee_mult(
        self,
        symbol: str,
        atr_val: float,
        entry_price: float,
        adx_val: float | None,
    ) -> float:
        p = self.profile
        ep = max(float(entry_price), 1e-9)
        atr_pct = (atr_val / ep) if atr_val > 0 else 0.015
        return resolve_min_tp1_profit_fee_mult(
            float(p.min_tp1_profit_fee_mult),
            strategy_style=getattr(p, "strategy_style", "swing"),
            symbol=symbol,
            atr_pct=atr_pct,
            adx_val=adx_val,
            enabled=getattr(p, "dynamic_min_tp1_fee_mult", True),
        )

    def _compute_sl_tp_for_action(
        self,
        symbol: str,
        sig: Signal,
        entry_price: float,
        atr_val: float,
        adx_val: float | None,
        pk: str | None = None,
    ) -> tuple[float, float]:
        """根据当前行情计算 SL 倍数和 TP ratio。"""
        p = self.profile

        if getattr(p, "dynamic_tp_levels_enabled", True):
            ep = float(entry_price) if entry_price > 0 else 1.0
            atr_pctile = min(100.0, max(0.0, (atr_val / ep) / 0.04 * 100))
            fee_mult = self._resolved_min_tp1_profit_fee_mult(
                symbol, atr_val, float(entry_price), adx_val,
            )
            tp_plan = generate_tp_plan(
                adx_val=adx_val,
                atr_pctile=atr_pctile,
                signal_score=sig.score,
                signal_is_strong=sig.is_strong,
                entry_threshold=self.scorer.entry_threshold,
                strong_threshold=self.scorer.strong_threshold,
                base_sl_atr_mult=p.stop_loss_atr_mult,
                base_tp_ratio=p.tp_ratio,
                atr_value=atr_val,
                entry_price=entry_price,
                symbol=symbol,
                strategy_style=getattr(p, "strategy_style", "swing"),
                fee_round_trip_pct=p.fee_assume_round_trip_pct,
                min_tp1_profit_fee_mult=fee_mult,
                dca_max_adds=p.averaging_max_adds if p.use_position_averaging else 0,
                dca_trigger_atr_mult=p.averaging_trigger_atr_mult,
                **self._tp_plan_pos_kwargs(pk, symbol),
            )
            return tp_plan.sl_atr_mult, tp_plan.effective_tp_ratio

        sl_mult = float(p.stop_loss_atr_mult)
        if getattr(p, "use_dynamic_sl_atr", True):
            sl_mult = compute_stop_loss_atr_mult(
                p.stop_loss_atr_mult, atr_val, entry_price, adx_val,
            )
        tp_r = float(p.tp_ratio)
        if getattr(p, "use_dynamic_tp", True):
            tp_r, _ = compute_tp_from_signal(
                symbol, sig.score, sig.is_strong,
                self.scorer.entry_threshold, self.scorer.strong_threshold,
                p.tp_ratio, atr_val, entry_price,
            )
        return sl_mult, tp_r

    # ---------------------------------------------------------------
    # 辅助: 执行动作后更新交易所安全网挂单
    # ---------------------------------------------------------------

    def _update_safety_net_after_action(
        self, pk: str, ctx: PositionContext,
    ) -> None:
        """部分止盈/收紧SL后更新交易所条件单。"""
        now = time_mod.time()
        if now < self._sl_tp_resync_cooldown_until.get(pk, 0):
            self.logger.debug(
                "%s 安全网更新跳过: %s 距上次重挂未超过 %.0fs",
                self.tag, pk, self._sl_tp_resync_min_interval_sec,
            )
            return

        info = self.executor._active_orders.get(pk)
        if not info or "plan" not in info:
            return

        plan = info["plan"]
        state = self.stop_manager.get_state(pk)
        if not state:
            return

        from binance.utils import get_precision

        prec = get_precision(ctx.symbol)
        buf = self.data_feed.get_buffer(ctx.symbol, self.profile.main_interval)
        atr_val = (
            atr(buf.highs, buf.lows, buf.closes, 14)
            if buf and buf.size >= 15
            else None
        )
        if atr_val is None or atr_val <= 0:
            atr_val = abs(float(plan.entry_price)) * 0.015

        old_sl = float(plan.stop_loss_price)
        old_tp = float(plan.take_profit_price)

        new_sl = round(float(state.stop_loss), prec["price"])
        if state.is_multi_tier and state.next_tier:
            new_tp = round(float(state.next_tier.price), prec["price"])
        else:
            new_tp = round(float(state.take_profit_1), prec["price"])

        if should_skip_sl_tp_rehang(
            float(plan.entry_price),
            old_sl,
            new_sl,
            old_tp,
            new_tp,
            float(atr_val),
            entry_frac=self.profile.sl_tp_rehang_skip_entry_frac,
            atr_mult=self.profile.sl_tp_rehang_skip_atr_mult,
            abs_floor=self.profile.sl_tp_rehang_skip_abs_floor,
        ):
            plan.stop_loss_price = new_sl
            plan.take_profit_price = new_tp
            self.logger.info(
                "%s %s 安全网: 与挂单差异在跳过重挂阈值内，仅同步内存 SL/TP",
                self.tag,
                ctx.symbol,
            )
            return

        plan.stop_loss_price = new_sl
        plan.take_profit_price = new_tp

        try:
            self.executor._cancel_orders_for_slot(ctx.symbol, plan.direction)
        except Exception as e:
            self.logger.warning("%s 更新安全网撤单: %s", ctx.symbol, e)

        self.executor._place_stop_orders_after_open(
            plan,
            sl_tp_kind="resync",
            sl_tp_extra_lines=["原因: 主动管理动作后更新安全网"],
        )
        self._note_sl_tp_resync(pk)

    def _get_current_positions_map(self) -> dict[str, str]:
        """返回当前所有持仓的 {symbol: direction} 映射（含所有策略实例）。"""
        positions: dict[str, str] = {}
        for pk, info in self.executor._active_orders.items():
            plan = info.get("plan")
            if plan:
                positions[sym_from_key(pk)] = plan.direction
        return positions

    # ---------------------------------------------------------------
    # SL/TP 合理性自动校验与修正
    # ---------------------------------------------------------------

    def _validate_existing_positions(self) -> None:
        """检查已持仓位的 SL/TP 合理性，不合理时自动修正。"""
        import time as _time

        now = _time.time()

        for pk in list(self.executor.active_position_keys):
            if now < self._sl_tp_correction_cooldown.get(pk, 0):
                continue

            state = self.stop_manager.get_state(pk)
            if not state:
                continue

            symbol = sym_from_key(pk)
            buf = self.data_feed.get_buffer(symbol, self.profile.main_interval)
            if not buf or buf.size < 20:
                continue

            atr_val = atr(buf.highs, buf.lows, buf.closes, 14)
            if atr_val is None:
                continue

            tp_price = state.take_profit_1
            if state.is_multi_tier and state.next_tier:
                tp_price = state.next_tier.price

            issues = validate_sl_tp(
                direction=state.direction,
                entry_price=state.entry_price,
                sl_price=state.stop_loss,
                tp_price=tp_price,
                atr_value=atr_val,
            )

            if not issues:
                continue

            self.logger.warning(
                "%s %s SL/TP 不合理: %s",
                self.tag, pk, format_issues(issues),
            )

            if has_critical_issues(issues) or len(issues) >= 2:
                outcome = self._correct_position_sl_tp(pk, state, buf, atr_val)
                if outcome == "skipped":
                    self._sl_tp_correction_cooldown[pk] = now + 720
                elif outcome == "rehung":
                    self._sl_tp_correction_cooldown[pk] = now + 300
                else:
                    self._sl_tp_correction_cooldown[pk] = now + 120
            else:
                self._sl_tp_correction_cooldown[pk] = now + 120

    def _correct_position_sl_tp(self, pk: str, state, buf, atr_val: float) -> str:
        """用动态多档系统重新生成合理的 SL/TP 并替换交易所条件单。返回 skipped / rehung / failed。"""
        now = time_mod.time()
        if now < self._sl_tp_resync_cooldown_until.get(pk, 0):
            self.logger.debug("%s SL/TP 合理性修正跳过: 重挂冷却中", pk)
            return "skipped"

        symbol = sym_from_key(pk)
        adx_result = adx(buf.highs, buf.lows, buf.closes, 14)
        adx_val: float | None = None
        if adx_result:
            adx_val = float(adx_result[0])

        ep = float(state.entry_price) if state.entry_price > 0 else 1.0
        atr_pct = atr_val / ep
        atr_pctile_approx = min(100.0, max(0.0, atr_pct / 0.04 * 100))

        sig = self._last_signals.get(symbol)
        score = float(sig.score) if sig else float(self.profile.entry_threshold)
        is_strong = sig.is_strong if sig else False

        if getattr(self.profile, "dynamic_tp_levels_enabled", True):
            fee_mult = self._resolved_min_tp1_profit_fee_mult(
                symbol, atr_val, float(state.entry_price), adx_val,
            )
            tp_plan = generate_tp_plan(
                adx_val=adx_val,
                atr_pctile=atr_pctile_approx,
                signal_score=score,
                signal_is_strong=is_strong,
                entry_threshold=self.scorer.entry_threshold,
                strong_threshold=self.scorer.strong_threshold,
                base_sl_atr_mult=self.profile.stop_loss_atr_mult,
                base_tp_ratio=self.profile.tp_ratio,
                atr_value=atr_val,
                entry_price=state.entry_price,
                symbol=symbol,
                strategy_style=getattr(self.profile, "strategy_style", "swing"),
                fee_round_trip_pct=self.profile.fee_assume_round_trip_pct,
                min_tp1_profit_fee_mult=fee_mult,
                dca_max_adds=self.profile.averaging_max_adds if self.profile.use_position_averaging else 0,
                dca_trigger_atr_mult=self.profile.averaging_trigger_atr_mult,
                **self._tp_plan_pos_kwargs(pk, symbol),
            )
            sl_mult = tp_plan.sl_atr_mult
            tp_ratio = tp_plan.effective_tp_ratio

            stop_distance = atr_val * sl_mult
            if state.direction == "LONG":
                new_sl = state.entry_price - stop_distance
                new_tp = state.entry_price + stop_distance * tp_ratio
            else:
                new_sl = state.entry_price + stop_distance
                new_tp = state.entry_price - stop_distance * tp_ratio

            from binance.utils import get_precision
            prec = get_precision(symbol)
            new_sl = round(new_sl, prec["price"])
            new_tp = round(new_tp, prec["price"])

            old_tp = (
                state.next_tier.price
                if (state.is_multi_tier and state.next_tier)
                else state.take_profit_1
            )
            if should_skip_sl_tp_rehang(
                float(state.entry_price),
                float(state.stop_loss),
                float(new_sl),
                float(old_tp),
                float(new_tp),
                float(atr_val),
                entry_frac=self.profile.sl_tp_rehang_skip_entry_frac,
                atr_mult=self.profile.sl_tp_rehang_skip_atr_mult,
                abs_floor=self.profile.sl_tp_rehang_skip_abs_floor,
            ):
                self.logger.info(
                    "%s %s SL/TP 合理性修正: 新价与当前几乎一致 (|ΔSL|=%.4f |ΔTP|=%.4f)，跳过重挂",
                    self.tag,
                    symbol,
                    abs(new_sl - state.stop_loss),
                    abs(new_tp - old_tp),
                )
                return "skipped"

            self.logger.info(
                "%s %s SL/TP 自动修正: SL %.2f→%.2f TP %.2f→%.2f (%s %d档)",
                self.tag, symbol,
                state.stop_loss, new_sl,
                state.take_profit_1, new_tp,
                tp_plan.market_state, len(tp_plan.levels),
            )

            self.stop_manager.create_stop_multi(
                symbol=state.symbol,
                direction=state.direction,
                entry_price=state.entry_price,
                stop_loss=new_sl,
                quantity=state.quantity_total,
                atr_value=atr_val,
                tp_plan=tp_plan,
            )

            info = self.executor._active_orders.get(pk)
            if info and "plan" in info:
                plan = info["plan"]
                plan.stop_loss_price = new_sl
                plan.take_profit_price = new_tp
                plan.tp_plan = tp_plan

            try:
                self.executor._cancel_orders_for_slot(symbol, state.direction)
            except Exception as e:
                self.logger.warning("%s 修正前撤单: %s", symbol, e)

            ok = self.executor._place_stop_orders_after_open(
                info["plan"] if info else None,
                sl_tp_kind="resync",
                sl_tp_extra_lines=["原因: SL/TP 合理性校验自动修正"],
            ) if info and "plan" in info else False

            if ok:
                self.logger.info("%s SL/TP 自动修正完成", symbol)
                self._note_sl_tp_resync(pk)
                return "rehung"
            self.logger.error("%s SL/TP 自动修正挂单失败", symbol)
            return "failed"
        else:
            ep = float(state.entry_price) if state.entry_price > 0 else 1.0
            atr_pctile_fb = min(100.0, max(0.0, (atr_val / ep) / 0.04 * 100))
            fee_mult_fb = self._resolved_min_tp1_profit_fee_mult(
                symbol, atr_val, float(state.entry_price), adx_val,
            )
            tp_plan_fb = generate_tp_plan(
                adx_val=adx_val,
                atr_pctile=atr_pctile_fb,
                signal_score=score,
                signal_is_strong=is_strong,
                entry_threshold=self.scorer.entry_threshold,
                strong_threshold=self.scorer.strong_threshold,
                base_sl_atr_mult=self.profile.stop_loss_atr_mult,
                base_tp_ratio=self.profile.tp_ratio,
                atr_value=atr_val,
                entry_price=state.entry_price,
                symbol=symbol,
                strategy_style=getattr(self.profile, "strategy_style", "swing"),
                fee_round_trip_pct=self.profile.fee_assume_round_trip_pct,
                min_tp1_profit_fee_mult=fee_mult_fb,
                dca_max_adds=self.profile.averaging_max_adds if self.profile.use_position_averaging else 0,
                dca_trigger_atr_mult=self.profile.averaging_trigger_atr_mult,
                **self._tp_plan_pos_kwargs(pk, symbol),
            )
            self.executor.resync_sl_tp_from_profile(
                pk, self.profile, float(atr_val), adx_val,
                anchors_only=True,
                sl_mult_override=tp_plan_fb.sl_atr_mult,
                tp_ratio_override=tp_plan_fb.effective_tp_ratio,
                tp1_frac_override=tp_plan_fb.effective_tp1_frac,
            )
            self.logger.info(
                "%s SL/TP 自动修正（旧模式→动态）: SL×%.3f tp_ratio=%.3f",
                self.tag, tp_plan_fb.sl_atr_mult, tp_plan_fb.effective_tp_ratio,
            )
            return "rehung"

    def _update_prices(self) -> None:
        for symbol in self.symbols:
            price = self.data_feed.get_current_price(symbol)
            if price > 0:
                self.guard.update_price(symbol, price)

    def update_capital(self, new_capital: float) -> None:
        self.profile.capital = new_capital
        self.sizer.update_capital(new_capital)
        self.guard.total_capital = new_capital

    def print_status(self) -> None:
        guard_status = self.guard.status()
        self.logger.info(
            "%s 风控: PnL=%.2f 交易=%d/%d 冷静=%s",
            self.tag,
            guard_status["today_pnl"],
            guard_status["today_trades"],
            self.profile.max_daily_trades,
            "是" if guard_status["in_cooldown"] else "否",
        )

    def _resync_sl_tp_after_profile_reload(self) -> None:
        """在 SL/TP 锚点已变更的前提下，用动态系统重算并重挂条件单。"""
        if self.profile.bind_symbol:
            syms = [self.profile.bind_symbol]
        else:
            syms = list(self.symbols)
        main_iv = self.profile.main_interval
        min_bars = 20
        for symbol in syms:
            pks = [
                pk for pk in self.executor.active_position_keys
                if sym_from_key(pk) == symbol
            ]
            if not pks:
                continue
            buf = self.data_feed.get_buffer(symbol, main_iv)
            if not buf or buf.size < min_bars:
                self.logger.warning(
                    "%s %s 重挂 SL/TP 跳过：K 线不足 (%d/%d，需≥%d 根算 ATR)",
                    self.tag,
                    symbol,
                    buf.size if buf else 0,
                    min_bars,
                    min_bars,
                )
                continue
            atr_val = atr(buf.highs, buf.lows, buf.closes, 14)
            if atr_val is None:
                self.logger.warning(
                    "%s %s ATR 不可用，跳过重挂 SL/TP", self.tag, symbol
                )
                continue
            adx_r = adx(buf.highs, buf.lows, buf.closes, 14)
            adx_val = float(adx_r[0]) if adx_r else None

            for pk in pks:
                state = self.stop_manager.get_state(pk)
                entry_price = float(state.entry_price) if state else 1.0

                sig = self._last_signals.get(symbol)
                score = float(sig.score) if sig else float(self.profile.entry_threshold)
                is_strong = sig.is_strong if sig else False

                sl_mult_ov: float | None = None
                tp_ratio_ov: float | None = None
                tp1_frac_ov: float | None = None
                if getattr(self.profile, "dynamic_tp_levels_enabled", True):
                    ep = entry_price if entry_price > 0 else 1.0
                    atr_pctile = min(100.0, max(0.0, (atr_val / ep) / 0.04 * 100))
                    fee_mult = self._resolved_min_tp1_profit_fee_mult(
                        symbol, atr_val, float(entry_price), adx_val,
                    )
                    tp_plan = generate_tp_plan(
                        adx_val=adx_val,
                        atr_pctile=atr_pctile,
                        signal_score=score,
                        signal_is_strong=is_strong,
                        entry_threshold=self.scorer.entry_threshold,
                        strong_threshold=self.scorer.strong_threshold,
                        base_sl_atr_mult=self.profile.stop_loss_atr_mult,
                        base_tp_ratio=self.profile.tp_ratio,
                        atr_value=atr_val,
                        entry_price=entry_price,
                        symbol=symbol,
                        strategy_style=getattr(self.profile, "strategy_style", "swing"),
                        fee_round_trip_pct=self.profile.fee_assume_round_trip_pct,
                        min_tp1_profit_fee_mult=fee_mult,
                        dca_max_adds=self.profile.averaging_max_adds if self.profile.use_position_averaging else 0,
                        dca_trigger_atr_mult=self.profile.averaging_trigger_atr_mult,
                        **self._tp_plan_pos_kwargs(pk, symbol),
                    )
                    sl_mult_ov = tp_plan.sl_atr_mult
                    tp_ratio_ov = tp_plan.effective_tp_ratio
                    tp1_frac_ov = tp_plan.effective_tp1_frac

                self.executor.resync_sl_tp_from_profile(
                    pk,
                    self.profile,
                    float(atr_val),
                    adx_val,
                    tp_score=None,
                    anchors_only=True,
                    sl_mult_override=sl_mult_ov,
                    tp_ratio_override=tp_ratio_ov,
                    tp1_frac_override=tp1_frac_ov,
                )

    def apply_profile(self, p: TradingProfile) -> None:
        """热重载：用数据库/模板最新参数替换当前实例；仅当 SL/TP 锚点变化时才重挂条件单。"""
        if p.name != self.profile.name:
            self.logger.warning(
                "apply_profile 拒绝：策略名 %s != %s", p.name, self.profile.name
            )
            return
        if (
            self.profile.bind_symbol
            and p.bind_symbol
            and p.bind_symbol != self.profile.bind_symbol
        ):
            self.logger.warning("apply_profile 拒绝：合约不一致")
            return
        prev = self.profile
        anchors_changed = _profile_sl_tp_anchors_differ(prev, p)
        self.profile = p
        self.scorer.entry_threshold = p.entry_threshold
        self.scorer.strong_threshold = p.strong_threshold
        self.sizer.total_capital = p.capital
        self.sizer.risk_per_trade = p.risk_per_trade
        self.sizer.max_positions = p.max_positions
        self.sizer.max_total_allocation = p.max_total_allocation
        self.sizer.leverage_max = p.leverage_max
        self.stop_manager.trailing_atr_multiplier = p.trailing_atr_mult
        self.guard.total_capital = p.capital
        self.guard.daily_loss_limit = p.daily_loss_limit
        self.guard.max_daily_loss_usdt = p.max_daily_loss_usdt
        self.guard.max_consecutive_losses = p.max_consecutive_losses
        self.guard.cooldown_seconds = p.cooldown_seconds
        self.guard.max_daily_trades = p.max_daily_trades
        self.monitor.main_interval = p.main_interval
        self.logger.info(
            "%s 参数已热重载 entry=%.2f strong=%.2f tp_ratio=%.2f SL×ATR=%.2f",
            self.tag,
            p.entry_threshold,
            p.strong_threshold,
            p.tp_ratio,
            p.stop_loss_atr_mult,
        )
        if not anchors_changed:
            self.logger.debug(
                "%s 热重载：tp_ratio/SL 锚点未变，跳过交易所 SL/TP 重挂",
                self.tag,
            )
            return
        try:
            self._resync_sl_tp_after_profile_reload()
        except Exception as e:
            self.logger.warning(
                "%s 锚点变更后重挂 SL/TP 异常: %s", self.tag, e
            )
