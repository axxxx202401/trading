"""
伪撮合回测引擎

用历史 K 线模拟交易：
- 以 close 触发信号、以下一根 open 模拟成交
- 用 K 线 high/low 判 SL/TP 是否在持仓期间被触及
- 内置滑点模型和手续费模型
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


class Side(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


@dataclass
class BacktestConfig:
    initial_capital: float = 10_000.0
    leverage: int = 5
    risk_per_trade: float = 0.01
    max_risk_usdt: float = 20.0
    stop_loss_atr_mult: float = 2.0
    tp_ratio: float = 2.0
    slippage_pct: float = 0.0005
    fee_rate: float = 0.0004
    entry_threshold: float = 3.5
    strong_threshold: float = 6.0
    min_bars: int = 100


@dataclass
class Trade:
    bar_idx: int
    side: Side
    entry_price: float
    stop_loss: float
    take_profit: float
    quantity: float
    exit_bar: int = -1
    exit_price: float = 0.0
    exit_reason: str = ""
    pnl: float = 0.0
    fee: float = 0.0


@dataclass
class BacktestResult:
    trades: list[Trade] = field(default_factory=list)
    equity_curve: list[float] = field(default_factory=list)
    initial_capital: float = 10_000.0

    @property
    def total_trades(self) -> int:
        return len(self.trades)

    @property
    def win_trades(self) -> int:
        return sum(1 for t in self.trades if t.pnl > 0)

    @property
    def win_rate(self) -> float:
        return self.win_trades / self.total_trades if self.total_trades else 0.0

    @property
    def total_pnl(self) -> float:
        return sum(t.pnl for t in self.trades)

    @property
    def total_fee(self) -> float:
        return sum(t.fee for t in self.trades)

    @property
    def net_pnl(self) -> float:
        return self.total_pnl - self.total_fee

    @property
    def max_drawdown(self) -> float:
        if not self.equity_curve:
            return 0.0
        peak = self.equity_curve[0]
        max_dd = 0.0
        for eq in self.equity_curve:
            if eq > peak:
                peak = eq
            dd = (peak - eq) / peak if peak > 0 else 0
            max_dd = max(max_dd, dd)
        return max_dd

    @property
    def profit_factor(self) -> float:
        gross_profit = sum(t.pnl for t in self.trades if t.pnl > 0)
        gross_loss = abs(sum(t.pnl for t in self.trades if t.pnl < 0))
        return gross_profit / gross_loss if gross_loss > 0 else float("inf")

    @property
    def avg_win(self) -> float:
        wins = [t.pnl for t in self.trades if t.pnl > 0]
        return sum(wins) / len(wins) if wins else 0.0

    @property
    def avg_loss(self) -> float:
        losses = [t.pnl for t in self.trades if t.pnl < 0]
        return sum(losses) / len(losses) if losses else 0.0

    def summary(self) -> dict[str, Any]:
        return {
            "total_trades": self.total_trades,
            "win_rate": round(self.win_rate * 100, 2),
            "total_pnl": round(self.total_pnl, 2),
            "total_fee": round(self.total_fee, 2),
            "net_pnl": round(self.net_pnl, 2),
            "max_drawdown_pct": round(self.max_drawdown * 100, 2),
            "profit_factor": round(self.profit_factor, 3),
            "avg_win": round(self.avg_win, 2),
            "avg_loss": round(self.avg_loss, 2),
            "final_equity": round(self.equity_curve[-1], 2) if self.equity_curve else self.initial_capital,
        }


def _apply_slippage(price: float, side: Side, slippage_pct: float) -> float:
    """入场/出场滑点：做多入场价上移、做空入场价下移。"""
    if side == Side.LONG:
        return price * (1 + slippage_pct)
    return price * (1 - slippage_pct)


def run_backtest(
    opens: list[float],
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float],
    config: BacktestConfig | None = None,
    extra_inputs_per_bar: list[dict[str, Any]] | None = None,
) -> BacktestResult:
    """
    在给定的 OHLCV 序列上运行伪撮合回测。

    逻辑：
    1. 在 bar[i] 收盘后用 closes[0:i+1] 计算信号
    2. 若产生 LONG/SHORT 信号，在 bar[i+1] 开盘价 + 滑点成交
    3. 持仓期间用每根 K 线的 high/low 检查 SL/TP
    4. SL/TP 均未触及则持仓继续
    """
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

    from indicators.trend import atr
    from strategy.scorer import MultiFactorScorer

    if config is None:
        config = BacktestConfig()

    n = len(closes)
    scorer = MultiFactorScorer(
        entry_threshold=config.entry_threshold,
        strong_threshold=config.strong_threshold,
        persist_snapshots=False,
    )

    result = BacktestResult(initial_capital=config.initial_capital)
    equity = config.initial_capital
    result.equity_curve.append(equity)

    current_trade: Trade | None = None

    for i in range(config.min_bars, n - 1):
        c_slice = closes[: i + 1]
        h_slice = highs[: i + 1]
        l_slice = lows[: i + 1]
        v_slice = volumes[: i + 1]

        if current_trade is not None:
            bar_high = highs[i]
            bar_low = lows[i]
            t = current_trade

            sl_hit = False
            tp_hit = False

            if t.side == Side.LONG:
                sl_hit = bar_low <= t.stop_loss
                tp_hit = bar_high >= t.take_profit
            else:
                sl_hit = bar_high >= t.stop_loss
                tp_hit = bar_low <= t.take_profit

            if sl_hit and tp_hit:
                # both hit in same bar — conservatively assume SL hit first
                exit_price = t.stop_loss
                reason = "SL(同根TP/SL)"
            elif sl_hit:
                exit_price = t.stop_loss
                reason = "SL"
            elif tp_hit:
                exit_price = t.take_profit
                reason = "TP"
            else:
                result.equity_curve.append(equity)
                continue

            exit_price = _apply_slippage(
                exit_price,
                Side.SHORT if t.side == Side.LONG else Side.LONG,
                config.slippage_pct,
            )

            if t.side == Side.LONG:
                raw_pnl = (exit_price - t.entry_price) * t.quantity
            else:
                raw_pnl = (t.entry_price - exit_price) * t.quantity

            notional = (t.entry_price + exit_price) * t.quantity
            fee = notional * config.fee_rate

            t.exit_bar = i
            t.exit_price = exit_price
            t.exit_reason = reason
            t.pnl = raw_pnl
            t.fee = fee
            result.trades.append(t)

            equity += raw_pnl - fee
            current_trade = None
            result.equity_curve.append(equity)
            continue

        extras = (extra_inputs_per_bar[i] if extra_inputs_per_bar and i < len(extra_inputs_per_bar) else {})

        signal = scorer.score(
            symbol="BACKTEST",
            closes=c_slice,
            highs=h_slice,
            lows=l_slice,
            volumes=v_slice,
            **{k: extras.get(k) for k in (
                "funding_rate", "long_short_ratio", "taker_buy_sell_ratio",
                "oi_change_pct", "price_change_pct", "liquidation_asymmetry",
                "fear_greed_index", "global_ls_ratio", "top_ls_ratio",
                "basis_pct", "funding_trend",
            )},
        )

        from strategy.signal import SignalType
        if signal.signal_type in (SignalType.LONG, SignalType.STRONG_LONG):
            side = Side.LONG
        elif signal.signal_type in (SignalType.SHORT, SignalType.STRONG_SHORT):
            side = Side.SHORT
        else:
            result.equity_curve.append(equity)
            continue

        entry_price_raw = opens[i + 1]
        entry_price = _apply_slippage(entry_price_raw, side, config.slippage_pct)

        atr_val = atr(h_slice, l_slice, c_slice, 14)
        if atr_val is None or atr_val <= 0:
            result.equity_curve.append(equity)
            continue

        stop_distance = atr_val * config.stop_loss_atr_mult
        if stop_distance <= 0:
            result.equity_curve.append(equity)
            continue

        risk_usdt = min(equity * config.risk_per_trade, config.max_risk_usdt)
        quantity = risk_usdt / stop_distance
        if quantity <= 0:
            result.equity_curve.append(equity)
            continue

        if side == Side.LONG:
            sl = entry_price - stop_distance
            tp = entry_price + stop_distance * config.tp_ratio
        else:
            sl = entry_price + stop_distance
            tp = entry_price - stop_distance * config.tp_ratio

        current_trade = Trade(
            bar_idx=i + 1,
            side=side,
            entry_price=entry_price,
            stop_loss=sl,
            take_profit=tp,
            quantity=quantity,
        )
        result.equity_curve.append(equity)

    if current_trade is not None:
        t = current_trade
        exit_price = closes[-1]
        if t.side == Side.LONG:
            raw_pnl = (exit_price - t.entry_price) * t.quantity
        else:
            raw_pnl = (t.entry_price - exit_price) * t.quantity
        fee = (t.entry_price + exit_price) * t.quantity * config.fee_rate
        t.exit_bar = n - 1
        t.exit_price = exit_price
        t.exit_reason = "EOD"
        t.pnl = raw_pnl
        t.fee = fee
        result.trades.append(t)
        equity += raw_pnl - fee

    if result.equity_curve:
        result.equity_curve[-1] = equity
    else:
        result.equity_curve.append(equity)

    return result
