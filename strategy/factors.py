"""
五类因子：趋势 / 动量 / 市场结构 / 情绪 / 量价

每个因子返回一个 score（浮点数），正数利多，负数利空
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from indicators.moving_average import ema
from indicators.oscillators import macd, macd_cross, rsi
from indicators.trend import adx, atr_ratio_percentile_rank, bollinger_squeeze
from indicators.volume import consecutive_shrink_count, volume_price_divergence, volume_ratio

logger = logging.getLogger(__name__)


@dataclass
class FactorResult:
    """因子计算结果"""
    name: str
    score: float
    reason: str
    raw_values: dict[str, float]


class TrendFactor:
    """
    趋势因子

    评估: EMA 排列 + 价格与慢线关系 + ADX 趋势强度与连续性
         + EMA 斜率 + 多周期一致性
    得分范围: -4 ~ +4
    """

    def __init__(
        self,
        *,
        ema_fast: int = 7,
        ema_mid: int = 25,
        ema_slow: int = 99,
        adx_period: int = 14,
        slope_lookback: int = 5,
    ):
        self.ema_fast = ema_fast
        self.ema_mid = ema_mid
        self.ema_slow = ema_slow
        self.adx_period = adx_period
        self.slope_lookback = slope_lookback

    def calculate(
        self,
        closes: list[float],
        highs: list[float],
        lows: list[float],
    ) -> FactorResult:
        score = 0.0
        reasons: list[str] = []
        raw: dict[str, float] = {}

        ema_f = ema(closes, self.ema_fast)
        ema_m = ema(closes, self.ema_mid)
        ema_s = ema(closes, self.ema_slow)

        if ema_f is None or ema_m is None or ema_s is None:
            return FactorResult("trend", 0, "数据不足", {})

        raw[f"ema{self.ema_fast}"] = ema_f
        raw[f"ema{self.ema_mid}"] = ema_m
        raw[f"ema{self.ema_slow}"] = ema_s

        price = closes[-1]
        raw["price"] = price

        if ema_f > ema_m > ema_s:
            score += 1.5
            reasons.append("EMA多头排列(+1.5)")
        elif ema_f < ema_m < ema_s:
            score -= 1.5
            reasons.append("EMA空头排列(-1.5)")

        if price > ema_s:
            score += 0.3
            reasons.append(f"价格在EMA{self.ema_slow}上方(+0.3)")
        else:
            score -= 0.3
            reasons.append(f"价格在EMA{self.ema_slow}下方(-0.3)")

        lb = self.slope_lookback
        min_bars_for_slope = self.ema_mid + lb + 5
        if len(closes) >= min_bars_for_slope:
            ema_m_prev = ema(closes[:-lb], self.ema_mid)
            if ema_m_prev and ema_m and ema_m_prev > 0:
                slope = (ema_m - ema_m_prev) / ema_m_prev
                raw[f"ema{self.ema_mid}_slope"] = slope
                if abs(slope) > 0.005:
                    s = 0.5 if slope > 0 else -0.5
                    score += s
                    reasons.append(f"EMA{self.ema_mid}斜率{slope:.4f}({s:+.1f})")

        adx_result = adx(highs, lows, closes, self.adx_period)
        if adx_result:
            adx_val, plus_di, minus_di = adx_result
            raw["adx"] = adx_val
            raw["plus_di"] = plus_di
            raw["minus_di"] = minus_di

            if adx_val > 30:
                direction = 0.8 if plus_di > minus_di else -0.8
                score += direction
                reasons.append(f"ADX={adx_val:.1f}>30强趋势({direction:+.1f})")
            elif adx_val > 20:
                direction = 0.4 if plus_di > minus_di else -0.4
                score += direction
                reasons.append(f"ADX={adx_val:.1f}>20中趋势({direction:+.1f})")
            else:
                reasons.append(f"ADX={adx_val:.1f}<20震荡")

            min_bars_for_adx_delta = self.adx_period * 2 + lb
            if len(highs) > min_bars_for_adx_delta:
                adx_prev = adx(highs[:-lb], lows[:-lb], closes[:-lb], self.adx_period)
                if adx_prev:
                    adx_delta = adx_val - adx_prev[0]
                    raw["adx_delta"] = adx_delta
                    if adx_delta > 3:
                        direction = 0.3 if plus_di > minus_di else -0.3
                        score += direction
                        reasons.append(f"ADX上升Δ{adx_delta:.1f}趋势加强({direction:+.1f})")
                    elif adx_delta < -5:
                        reasons.append(f"ADX下降Δ{adx_delta:.1f}趋势衰减")

        ema_cross = int(self.ema_fast * 1.7)
        ema_short = ema(closes, ema_cross)
        if ema_short is not None:
            raw[f"ema{ema_cross}"] = ema_short
            short_bull = ema_short > ema_m if ema_m else False
            mid_bull = ema_m > ema_s if (ema_m and ema_s) else False
            short_bear = ema_short < ema_m if ema_m else False
            mid_bear = ema_m < ema_s if (ema_m and ema_s) else False

            if short_bull and mid_bull:
                score += 0.5
                reasons.append("多周期一致看多(+0.5)")
            elif short_bear and mid_bear:
                score -= 0.5
                reasons.append("多周期一致看空(-0.5)")

        return FactorResult("trend", score, " | ".join(reasons), raw)


class MomentumFactor:
    """
    动量因子

    评估: RSI + MACD 金叉/死叉
    得分范围: -2 ~ +2
    """

    def __init__(
        self,
        *,
        rsi_period: int = 14,
        macd_fast: int = 12,
        macd_slow: int = 26,
        macd_signal: int = 9,
    ):
        self.rsi_period = rsi_period
        self.macd_fast = macd_fast
        self.macd_slow = macd_slow
        self.macd_signal = macd_signal

    def calculate(self, closes: list[float]) -> FactorResult:
        score = 0.0
        reasons: list[str] = []
        raw: dict[str, float] = {}

        rsi_val = rsi(closes, self.rsi_period)
        if rsi_val is not None:
            raw["rsi"] = rsi_val

            if rsi_val > 70:
                score -= 0.5
                reasons.append(f"RSI={rsi_val:.1f}>70超买(-0.5)")
            elif rsi_val < 30:
                score += 0.5
                reasons.append(f"RSI={rsi_val:.1f}<30超卖(+0.5)")
            elif rsi_val > 50:
                score += 1.0
                reasons.append(f"RSI={rsi_val:.1f}>50偏多(+1)")
            else:
                score -= 1.0
                reasons.append(f"RSI={rsi_val:.1f}<50偏空(-1)")

        macd_result = macd(closes, self.macd_fast, self.macd_slow, self.macd_signal)
        if macd_result:
            dif, dea, hist = macd_result
            raw["macd_dif"] = dif
            raw["macd_dea"] = dea
            raw["macd_hist"] = hist

            cross = macd_cross(closes, self.macd_fast, self.macd_slow, self.macd_signal)
            if cross == "golden_cross":
                score += 1.0
                reasons.append("MACD金叉(+1)")
            elif cross == "death_cross":
                score -= 1.0
                reasons.append("MACD死叉(-1)")
            elif dif > dea:
                score += 0.5
                reasons.append("MACD DIF>DEA(+0.5)")
            else:
                score -= 0.5
                reasons.append("MACD DIF<DEA(-0.5)")

        return FactorResult("momentum", score, " | ".join(reasons), raw)


class MarketStructureFactor:
    """
    市场结构因子 (权重 25%)

    评估: 主动买卖量比 + 持仓量变化 + 清算不对称性
    得分范围: -3 ~ +3
    """

    def calculate(
        self,
        taker_buy_sell_ratio: float | None = None,
        oi_change_pct: float | None = None,
        price_change_pct: float | None = None,
        liquidation_asymmetry: float | None = None,
    ) -> FactorResult:
        score = 0.0
        reasons = []
        raw = {}

        if taker_buy_sell_ratio is not None:
            raw["taker_buy_sell_ratio"] = taker_buy_sell_ratio
            if taker_buy_sell_ratio > 1.3:
                score += 1.5
                reasons.append(f"买卖比{taker_buy_sell_ratio:.2f}>1.3多头攻击(+1.5)")
            elif taker_buy_sell_ratio < 0.7:
                score -= 1.5
                reasons.append(f"买卖比{taker_buy_sell_ratio:.2f}<0.7空头攻击(-1.5)")
            elif taker_buy_sell_ratio > 1.1:
                score += 0.5
                reasons.append(f"买卖比{taker_buy_sell_ratio:.2f}偏多(+0.5)")
            elif taker_buy_sell_ratio < 0.9:
                score -= 0.5
                reasons.append(f"买卖比{taker_buy_sell_ratio:.2f}偏空(-0.5)")
            else:
                reasons.append(f"买卖比{taker_buy_sell_ratio:.2f}均衡")

        if oi_change_pct is not None and price_change_pct is not None:
            raw["oi_change_pct"] = oi_change_pct
            raw["price_change_pct"] = price_change_pct
            oi_up = oi_change_pct > 1.0
            price_up = price_change_pct > 0

            if oi_up and price_up:
                score += 1.0
                reasons.append(f"OI涨{oi_change_pct:.1f}%+价格涨=新多入场(+1)")
            elif oi_up and not price_up:
                score -= 1.0
                reasons.append(f"OI涨{oi_change_pct:.1f}%+价格跌=新空入场(-1)")
            elif not oi_up and price_up:
                score -= 0.5
                reasons.append(f"OI跌{oi_change_pct:.1f}%+价格涨=空平推涨(-0.5)")
            else:
                score += 0.5
                reasons.append(f"OI跌{oi_change_pct:.1f}%+价格跌=多头投降(+0.5)")

        if liquidation_asymmetry is not None and abs(liquidation_asymmetry) > 0.1:
            raw["liquidation_asymmetry"] = liquidation_asymmetry
            if liquidation_asymmetry > 0.3:
                score += 0.5
                reasons.append(f"多头清算主导({liquidation_asymmetry:.2f})=反弹信号(+0.5)")
            elif liquidation_asymmetry < -0.3:
                score -= 0.5
                reasons.append(f"空头清算主导({liquidation_asymmetry:.2f})=回调信号(-0.5)")

        return FactorResult("structure", score, " | ".join(reasons) or "无数据", raw)


class SentimentFactor:
    """
    市场情绪因子

    改进: funding_rate/funding_trend 合并为单一「资金压力」信号，避免共线性；
    多空比用边际递减（tanh 曲线）；fear_greed 不再叠加分数，改为全局缩放因子。
    得分范围: -3 ~ +3（fear_greed 极端时再缩放 ×0.5）
    """

    def calculate(
        self,
        funding_rate: float | None = None,
        long_short_ratio: float | None = None,
        fear_greed_index: int | None = None,
        global_ls_ratio: float | None = None,
        top_ls_ratio: float | None = None,
        basis_pct: float | None = None,
        funding_trend: float | None = None,
    ) -> FactorResult:
        import math

        score = 0.0
        reasons: list[str] = []
        raw: dict[str, float] = {}

        # --- 1. 资金压力（funding_rate + funding_trend 合并） ---
        if funding_rate is not None:
            raw["funding_rate"] = funding_rate
            ft = funding_trend if funding_trend is not None else 0.0
            raw["funding_trend"] = ft
            combined = funding_rate + ft * 0.3
            pressure = -math.tanh(combined / 0.0005) * 1.2
            score += pressure
            reasons.append(f"资金压力{pressure:+.2f}(fr={funding_rate:.4f},Δ={ft:+.6f})")
        elif funding_trend is not None:
            raw["funding_trend"] = funding_trend

        # --- 2. 多空比（边际递减） ---
        if long_short_ratio is not None:
            raw["long_short_ratio"] = long_short_ratio
            deviation = long_short_ratio - 1.0
            ls_score = -math.tanh(deviation / 0.8) * 0.8
            score += ls_score
            reasons.append(f"多空比{long_short_ratio:.2f}({ls_score:+.2f})")

        # --- 3. 聪明钱 vs 散户背离 ---
        if global_ls_ratio is not None and top_ls_ratio is not None:
            raw["global_ls_ratio"] = global_ls_ratio
            raw["top_ls_ratio"] = top_ls_ratio
            retail_long = global_ls_ratio > 1.2
            smart_long = top_ls_ratio > 1.2
            retail_short = global_ls_ratio < 0.8
            smart_short = top_ls_ratio < 0.8

            if smart_long and retail_short:
                score += 0.8
                reasons.append(f"大户多({top_ls_ratio:.2f})+散户空({global_ls_ratio:.2f})(+0.8)")
            elif smart_short and retail_long:
                score -= 0.8
                reasons.append(f"大户空({top_ls_ratio:.2f})+散户多({global_ls_ratio:.2f})(-0.8)")

        # --- 4. 期现基差 ---
        if basis_pct is not None:
            raw["basis_pct"] = basis_pct
            if abs(basis_pct) > 0.04:
                b_score = -math.tanh(basis_pct / 0.06) * 0.5
                score += b_score
                reasons.append(f"基差{basis_pct:.3f}%({b_score:+.2f})")

        # --- 5. fear_greed 作为全局缩放器（不叠加分数） ---
        fg_scale = 1.0
        if fear_greed_index is not None:
            raw["fear_greed_index"] = float(fear_greed_index)
            if fear_greed_index < 20:
                fg_scale = 0.5
                reasons.append(f"恐惧指数={fear_greed_index}<20,做空信号减半")
            elif fear_greed_index > 80:
                fg_scale = 0.5
                reasons.append(f"贪婪指数={fear_greed_index}>80,做多信号减半")
            else:
                reasons.append(f"恐惧贪婪={fear_greed_index}正常")

        if fg_scale < 1.0:
            if score > 0 and fear_greed_index is not None and fear_greed_index > 80:
                score *= fg_scale
            elif score < 0 and fear_greed_index is not None and fear_greed_index < 20:
                score *= fg_scale

        return FactorResult("sentiment", score, " | ".join(reasons) or "无数据", raw)


class VolumeFactor:
    """
    量价因子

    评估: 量比分档 + 量价背离 + 连续缩量
    得分范围: -2.5 ~ +2.5
    """

    def __init__(self, *, vol_ma_period: int = 20, divergence_lookback: int = 5):
        self.vol_ma_period = vol_ma_period
        self.divergence_lookback = divergence_lookback

    def calculate(
        self,
        closes: list[float],
        volumes: list[float],
    ) -> FactorResult:
        score = 0.0
        reasons: list[str] = []
        raw: dict[str, float] = {}

        vol_ratio = volume_ratio(volumes, self.vol_ma_period)
        if vol_ratio is None:
            return FactorResult("volume", 0, "数据不足", {})

        raw["volume_ratio"] = vol_ratio
        raw["current_volume"] = volumes[-1]

        shrink = consecutive_shrink_count(volumes, self.vol_ma_period)
        raw["consecutive_shrink"] = float(shrink)
        if shrink >= 5:
            reasons.append(f"连续缩量{shrink}根,信号衰减(×0)")
            return FactorResult("volume", 0, " | ".join(reasons), raw)

        if vol_ratio < 0.5:
            reasons.append(f"量比{vol_ratio:.2f}<0.5缩量,信号无效")
            return FactorResult("volume", 0, " | ".join(reasons), raw)

        price_change = closes[-1] - closes[-2] if len(closes) >= 2 else 0.0

        if vol_ratio > 3.0:
            base = 1.5
            tag = "暴量"
        elif vol_ratio > 2.0:
            base = 1.2
            tag = "大幅放量"
        elif vol_ratio > 1.5:
            base = 1.0
            tag = "放量"
        elif vol_ratio > 1.0:
            base = 0.4
            tag = "温和放量"
        else:
            base = 0.0
            tag = "正常量"

        if base > 0:
            direction = 1.0 if price_change > 0 else (-1.0 if price_change < 0 else 0.0)
            score += base * direction
            sign = "+" if direction > 0 else ""
            reasons.append(f"量比{vol_ratio:.2f}{tag}({sign}{base * direction:.1f})")
        else:
            reasons.append(f"量比{vol_ratio:.2f},{tag}")

        divergence = volume_price_divergence(closes, volumes, self.divergence_lookback)
        raw["vol_price_divergence"] = divergence
        if abs(divergence) > 0.005:
            if divergence > 0:
                score -= 0.5
                reasons.append("价涨量缩顶背离(-0.5)")
            else:
                score += 0.5
                reasons.append("价跌量缩底背离(+0.5)")

        if shrink >= 3:
            score *= 0.5
            reasons.append(f"连续缩量{shrink}根,信号减半")

        return FactorResult("volume", score, " | ".join(reasons), raw)


class VolatilityFactor:
    """
    波动率因子

    评估: ATR% 百分位排名 + Bollinger Squeeze 检测
    得分范围: -2 ~ +2（辅助因子，不直接给多空方向，用于调节信心）
    - Squeeze（低波动蓄力）时给正分（预示突破机会）
    - 极高波动时给负分（追涨杀跌风险大）
    """

    def __init__(self, *, atr_period: int = 14):
        self.atr_period = atr_period

    def calculate(
        self,
        closes: list[float],
        highs: list[float],
        lows: list[float],
    ) -> FactorResult:
        score = 0.0
        reasons: list[str] = []
        raw: dict[str, float] = {}

        pct_result = atr_ratio_percentile_rank(highs, lows, closes, self.atr_period)
        percentile, atr_pct = pct_result if pct_result else (None, None)

        if percentile is not None and atr_pct is not None:
            raw["atr_percentile"] = percentile
            raw["atr_pct"] = atr_pct

            if percentile > 90:
                score -= 1.5
                reasons.append(f"ATR%分位{percentile:.0f}>90极高波动(-1.5)")
            elif percentile > 75:
                score -= 0.5
                reasons.append(f"ATR%分位{percentile:.0f}>75偏高波动(-0.5)")
            elif percentile < 15:
                score += 1.0
                reasons.append(f"ATR%分位{percentile:.0f}<15低波动蓄力(+1)")
            elif percentile < 30:
                score += 0.3
                reasons.append(f"ATR%分位{percentile:.0f}<30偏低波动(+0.3)")
            else:
                reasons.append(f"ATR%分位{percentile:.0f}正常")

        squeeze_result = bollinger_squeeze(closes)
        if squeeze_result is not None:
            is_squeeze, ratio = squeeze_result
            raw["bb_squeeze"] = 1.0 if is_squeeze else 0.0
            raw["squeeze_ratio"] = ratio
            if is_squeeze:
                score += 0.8
                reasons.append(f"BollingerSqueeze(ratio={ratio:.2f})+0.8")
            elif ratio > 1.5:
                score -= 0.3
                reasons.append(f"BB扩张(ratio={ratio:.2f})-0.3")

        return FactorResult("volatility", score, " | ".join(reasons) or "无数据", raw)
