"""
币安多因子策略 — 单次分析示例

演示完整的策略计算流程（不执行实际交易）:
  1. 拉取 K 线数据
  2. 计算技术指标
  3. 多因子打分
  4. 生成交易信号
  5. 计算仓位
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from binance.client import BinanceClient
from binance.config import BinanceConfig
from indicators.moving_average import ema
from indicators.oscillators import macd, rsi
from indicators.trend import adx, atr
from risk.position import PositionSizer
from strategy.scorer import MultiFactorScorer


def analyze_symbol(client: BinanceClient, scorer: MultiFactorScorer, symbol: str):
    """分析单个交易对"""
    print(f"\n{'─' * 50}")
    print(f"  分析 {symbol}")
    print(f"{'─' * 50}")

    klines = client.get_klines(symbol, "4h", limit=150)
    if not klines or len(klines) < 100:
        print(f"  K线数据不足: {len(klines) if klines else 0} 根")
        return None

    closes = [float(k[4]) for k in klines]
    highs = [float(k[2]) for k in klines]
    lows = [float(k[3]) for k in klines]
    volumes = [float(k[5]) for k in klines]

    print(f"\n  最新价格: {closes[-1]:.2f} USDT")

    print("\n  [技术指标]")
    ema7 = ema(closes, 7)
    ema25 = ema(closes, 25)
    ema99 = ema(closes, 99)
    print(f"    EMA(7)={ema7:.2f}  EMA(25)={ema25:.2f}  EMA(99)={ema99:.2f}")

    if ema7 > ema25 > ema99:
        print("    → 多头排列 ✓")
    elif ema7 < ema25 < ema99:
        print("    → 空头排列 ✗")
    else:
        print("    → 排列混乱 ─")

    rsi_val = rsi(closes, 14)
    print(f"    RSI(14)={rsi_val:.1f}")

    macd_result = macd(closes, 12, 26, 9)
    if macd_result:
        dif, dea, hist = macd_result
        print(f"    MACD: DIF={dif:.2f} DEA={dea:.2f} HIST={hist:.2f}")

    atr_val = atr(highs, lows, closes, 14)
    print(f"    ATR(14)={atr_val:.2f} ({atr_val/closes[-1]*100:.2f}%)")

    adx_result = adx(highs, lows, closes, 14)
    if adx_result:
        adx_val, plus_di, minus_di = adx_result
        print(f"    ADX={adx_val:.1f} +DI={plus_di:.1f} -DI={minus_di:.1f}")

    funding_rate = None
    long_short_ratio = None
    try:
        rates = client.get_funding_rate(symbol, limit=1)
        if rates:
            funding_rate = float(rates[-1].get("fundingRate", 0))
            print("\n  [市场情绪]")
            print(f"    资金费率: {funding_rate:.6f} ({funding_rate*100:.4f}%)")
    except Exception:
        pass

    try:
        ls = client.get_long_short_ratio(symbol, period="4h", limit=1)
        if ls:
            long_short_ratio = float(ls[-1].get("longShortRatio", 1.0))
            print(f"    多空比: {long_short_ratio:.2f}")
    except Exception:
        pass

    signal = scorer.score(
        symbol=symbol,
        closes=closes,
        highs=highs,
        lows=lows,
        volumes=volumes,
        funding_rate=funding_rate,
        long_short_ratio=long_short_ratio,
    )

    print("\n  [策略信号]")
    print(f"    总分: {signal.score:+.2f}")
    print(f"    方向: {signal.signal_type.value}")
    print(f"    详细: {signal.reason}")

    if not signal.is_wait:
        sizer = PositionSizer(total_capital=1000.0)
        plan = sizer.calculate(
            symbol=symbol,
            direction=signal.direction,
            entry_price=closes[-1],
            atr_value=atr_val,
            is_strong_signal=signal.is_strong,
        )
        if plan:
            print("\n  [仓位计划]")
            print(f"    方向: {plan.direction}")
            print(f"    入场: {plan.entry_price:.2f}")
            print(f"    止损: {plan.stop_loss_price:.2f}")
            print(f"    止盈: {plan.take_profit_price:.2f}")
            print(f"    数量: {plan.quantity}")
            print(f"    杠杆: {plan.leverage}x")
            print(f"    保证金: {plan.margin_required:.2f}U")
            print(f"    风险: {plan.risk_amount:.2f}U")

    return signal


def main():
    config = BinanceConfig(testnet=True)
    client = BinanceClient(config)
    scorer = MultiFactorScorer()

    print("=" * 50)
    print("  币安多因子策略分析（仅分析，不交易）")
    print(f"  环境: {'测试网' if config.testnet else '实盘'}")
    print("=" * 50)

    for symbol in ["BTCUSDT", "ETHUSDT", "SOLUSDT"]:
        try:
            analyze_symbol(client, scorer, symbol)
        except Exception as e:
            print(f"\n  {symbol} 分析失败: {e}")

    print("\n" + "=" * 50)
    print("  分析完成（未执行任何交易）")
    print("=" * 50)


if __name__ == "__main__":
    main()
