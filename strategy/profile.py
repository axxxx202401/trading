"""
交易策略配置

- **唯一权威**：PostgreSQL ``trading_web.strategy_templates.params``（JSONB）及
  ``symbol_strategy_bindings``（``extra_params`` / ``capital_usdt``）。
- **行情/流水写回**：``strategy.market_regime_adaptive``（ATR 分位分桶）、
  ``strategy.db_adaptive``（平仓流水反馈）可更新 ``extra_params``；机器人经
  ``_sync_profiles_from_db_after_adaptive`` 触发热重载，使新锚点与盘中 ``dynamic_tp``/补仓动态层一致。
- ``load_profiles`` **只从数据库**组装 ``TradingProfile``；API 密钥等由环境变量 ``BinanceConfig`` 读取。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class TradingProfile:
    """策略参数配置"""
    name: str
    enabled: bool = True

    main_interval: str = "4h"
    confirm_interval: str = "1h"

    capital: float = 4000.0
    # 本策略扫描的合约白名单；None/空 表示未配置（引擎不得再静默填默认币对）
    symbols: list[str] | None = None
    # 非空时：本实例仅交易该合约（与顶层 symbol_strategies 联用）；协调器/流水用 strategy_key 区分实例
    bind_symbol: str | None = None

    scan_interval: int = 60

    entry_threshold: float = 4.0
    strong_threshold: float = 6.0

    leverage_max: int = 5

    stop_loss_atr_mult: float = 2.0
    tp_ratio: float = 1.5
    risk_per_trade: float = 0.01
    # 单笔止损最大亏损：占本策略资金比例（与 risk_per_trade 取收紧后的结果）
    max_risk_pct_of_capital: float = 0.02
    # 单笔止损最大亏损绝对值 USDT（兜底硬上限，DB/模板可覆盖）
    max_risk_usdt_per_trade: float | None = 20.0
    # True：仅 STRONG_LONG / STRONG_SHORT 开仓（减少噪音单）
    only_strong_entry: bool = False
    # 顺势：主周期收盘在均线上方才做多、下方才做空（提高期望，顺大势）
    use_trend_alignment: bool = True
    trend_alignment_ma_period: int = 50
    # 时间段过滤器：低胜率时段提高入场门槛
    use_time_filter: bool = True
    # True：空仓时须通过 DataFeed 结构/情绪等扩展数据校验，否则强制 WAIT（主网更稳；测试网易缺数据）
    require_full_extra_inputs: bool = True
    # 辅周期 K 线足够时：辅为 WAIT（震荡、无方向）则默认不开仓，减少假突破
    require_confirm_not_wait: bool = True
    # 辅为 WAIT 时仍允许 STRONG_LONG/STRONG_SHORT（过严时可关）
    allow_confirm_wait_if_strong: bool = True
    # 主周期 ADX(14) 低于该值视为震荡市，不开仓；0=关闭本过滤
    min_adx_for_entry: float = 0.0
    # ADX 不足时是否仍允许强信号开仓
    allow_low_adx_if_strong: bool = True
    # 趋势因子与动量因子得分须同号（一正一负则跳过）；任一为 0 视为中性不挡
    require_trend_momentum_same_sign: bool = False
    allow_trend_momentum_mismatch_if_strong: bool = True
    # +DI / −DI 须与多空方向一致（无 plus_di/minus_di 时不挡）
    require_di_matches_signal: bool = False
    allow_di_mismatch_if_strong: bool = True
    # 强信号时在硬止损上限内略微放大单笔风险（如 1.15）
    strong_signal_risk_boost: float = 1.0
    max_positions: int = 2
    max_total_allocation: float = 0.30
    max_daily_trades: int = 10
    trailing_atr_mult: float = 1.0

    # 历史字段：引擎已不再执行「超时强平」，仅保留以兼容旧 YAML/DB，加载后无效果。
    max_hold_minutes: int | None = None

    use_limit_entry: bool = True
    limit_entry_timeout: int = 120
    # 完全平仓后，若在 reentry_churn_cooldown_sec 内再开同向，且与上次平仓参考价价差 < reentry_churn_min_bps，则跳过（防同价附近无效换手、白送手续费）；0=关闭
    reentry_churn_cooldown_sec: int = 180
    reentry_churn_min_bps: float = 12.0

    # 手续费安全边际：名义过小或 TP1 预期毛利不足时不开仓
    min_order_notional_usdt: float = 40.0
    fee_assume_round_trip_pct: float = 0.001
    min_tp1_profit_fee_mult: float = 4.0
    # true：首止盈手续费倍数在锚点基础上按 ATR%/ADX/品种微调，并夹紧到 param_bounds；false 始终用锚点原值
    dynamic_min_tp1_fee_mult: bool = True
    # 首笔止盈平仓比例（仅当 use_dynamic_tp=false 时使用固定值）
    tp1_close_fraction: float = 0.5
    # true：tp_ratio / tp1_close_fraction 由打分与 ATR 动态计算（仍用 tp_ratio 作锚）
    use_dynamic_tp: bool = True
    # true：止损距离 = ATR×倍数 中的倍数随 ATR%、ADX 动态调节（仍用 stop_loss_atr_mult 作锚）
    use_dynamic_sl_atr: bool = True
    # true：启用多档自适应止盈（根据市场状态动态生成 1~5 档 TP 梯度）；false 退回单 TP 模式
    dynamic_tp_levels_enabled: bool = True
    # SL/TP 合理性校验自动修正：新算价与当前挂单差异 ≤ max(入场×比例, ATR×比例, 绝对下限) 时跳过重挂
    sl_tp_rehang_skip_entry_frac: float = 1.2e-4
    sl_tp_rehang_skip_atr_mult: float = 0.05
    sl_tp_rehang_skip_abs_floor: float = 0.32

    min_data_size: int = 100

    # RiskGuard：日亏损上限(占本金比例)、连续亏损冷静
    daily_loss_limit: float = 0.05
    # 日亏损绝对上限 USDT（None 则仅用 daily_loss_limit×资金）
    max_daily_loss_usdt: float | None = None
    max_consecutive_losses: int = 3
    cooldown_seconds: int = 7200

    # 补仓（亏损方向加仓摊薄成本）：逆势达 ATR 倍数且信号仍同向时加仓，有次数与保证金上限约束
    # 默认 False；swing()/scalp() 模板内显式 True（主流程默认开启补仓）
    use_position_averaging: bool = False
    averaging_max_adds: int = 10
    # 相对「当前持仓均价」浮亏至少达到 本系数×ATR 才允许补（做多：现价低于均价超过该距离）
    averaging_trigger_atr_mult: float = 0.75
    # 每次补仓数量 = 首笔开仓数量 × 本比例（首笔数量在内存中记为 base_qty）
    averaging_qty_fraction: float = 0.35
    # 补仓仍要求 |score| ≥ entry_threshold（与开仓一致，避免弱信号越补越亏）
    averaging_require_signal_strength: bool = True
    # 两次补仓最小间隔（秒），防止单轮扫描重复下单
    averaging_min_interval_sec: int = 120
    # 非首次补仓：现价须较「上次补仓成交价」再向亏损方向移动至少本系数×ATR，避免同价位附近连续补仓
    averaging_min_adverse_since_last_atr: float = 0.22
    # 与 k×ATR 取 max 的 bps 下限之锚点；引擎内按 ATR%/ADX/补仓层数/浮亏/相对首笔仓位再动态放大或略减
    averaging_min_adverse_floor_bps: float = 12.0
    # true：补仓触发、单笔比例、参考价滑点随 ADX/±DI/ATR%、浮亏、仓位与层数动态算；false 则仅用锚点比例与当前标价
    use_dynamic_averaging: bool = True
    # 补仓成交后是否单独挂「补仓数量 × 补仓止盈价」（先于整单主止盈）；与 take_profit_price 并存
    use_averaging_leg_tp: bool = True
    # 补仓段止盈距离 = ATR×SL倍×tp_ratio×本系数（相对整笔主目标通常更近，先落袋补仓单）
    averaging_leg_tp_scale: float = 0.72

    # --- 主动仓位管理：每周期重新评估行情，动态决定加仓/止盈/补仓/止损 ---
    # 盈利中信号增强时追加仓位（加仓）
    scale_in_enabled: bool = True
    # 加仓最大次数
    scale_in_max_adds: int = 2
    # 加仓要求最低浮盈% (相对入场价)
    scale_in_min_profit_pct: float = 0.003
    # 加仓数量 = 首笔 × 本比例
    scale_in_qty_fraction: float = 0.3
    # 两次加仓最小间隔秒
    scale_in_min_interval_sec: int = 120
    # 信号减弱时部分止盈的浮盈%门槛
    smart_tp_min_profit_pct: float = 0.004
    # 信号减弱时部分止盈比例 (每次)
    smart_tp_close_fraction: float = 0.3
    # 信号反转且盈利时全止盈
    reverse_signal_close: bool = True
    # 可选：反转全平的标价毛利硬下限（极少用）；None 表示由引擎按 ATR%/ADX/手续费动态计算
    reverse_signal_min_profit_pct: float | None = None

    # 因子权重：None 使用 MultiFactorScorer 默认值；可在 DB params 中覆盖
    factor_weights: dict[str, float] | None = None
    # 各因子指标参数：{"trend": {"ema_fast": 7, ...}, "momentum": {"rsi_period": 14, ...}, ...}
    indicator_params: dict[str, dict] | None = None
    # 策略风格标签，影响动态 TP 档位模板选择（swing / scalp）
    strategy_style: str = "swing"

    @property
    def intervals(self) -> list[str]:
        return [self.main_interval, self.confirm_interval]

    @classmethod
    def swing(cls, capital: float = 4000.0) -> TradingProfile:
        """中线趋势跟踪：重趋势+结构，高门槛精选，宽止损让利润奔跑。"""
        return cls(
            name="swing",
            capital=capital,
            scan_interval=75,
            entry_threshold=2.5,
            strong_threshold=4.0,
            stop_loss_atr_mult=2.55,
            tp_ratio=2.05,
            trailing_atr_mult=1.2,
            min_tp1_profit_fee_mult=4.0,
            min_order_notional_usdt=28.0,
            daily_loss_limit=0.03,
            max_daily_loss_usdt=120.0,
            max_risk_pct_of_capital=0.015,
            max_risk_usdt_per_trade=20.0,
            only_strong_entry=False,
            use_trend_alignment=True,
            trend_alignment_ma_period=50,
            require_full_extra_inputs=False,
            strong_signal_risk_boost=1.12,
            max_consecutive_losses=2,
            cooldown_seconds=10800,
            require_confirm_not_wait=True,
            allow_confirm_wait_if_strong=True,
            min_adx_for_entry=18.0,
            allow_low_adx_if_strong=True,
            require_trend_momentum_same_sign=True,
            allow_trend_momentum_mismatch_if_strong=True,
            require_di_matches_signal=False,
            allow_di_mismatch_if_strong=True,
            use_position_averaging=True,
            averaging_max_adds=2,
            averaging_trigger_atr_mult=0.75,
            averaging_qty_fraction=0.35,
            averaging_require_signal_strength=True,
            averaging_min_interval_sec=120,
            use_dynamic_averaging=True,
            strategy_style="swing",
            scale_in_enabled=True,
            scale_in_max_adds=2,
            scale_in_min_profit_pct=0.005,
            scale_in_qty_fraction=0.25,
            scale_in_min_interval_sec=180,
            smart_tp_min_profit_pct=0.008,
            smart_tp_close_fraction=0.3,
            reverse_signal_close=True,
            factor_weights={
                "trend": 0.30, "momentum": 0.12, "structure": 0.22,
                "sentiment": 0.18, "volume": 0.10, "volatility": 0.08,
            },
            indicator_params={
                "trend": {"ema_fast": 7, "ema_mid": 25, "ema_slow": 99, "adx_period": 14},
                "momentum": {"rsi_period": 14, "macd_fast": 12, "macd_slow": 26, "macd_signal": 9},
                "volume": {"vol_ma_period": 20},
                "volatility": {"atr_period": 14},
            },
            symbols=["BTCUSDT", "ETHUSDT", "SOLUSDT"],
        )

    @classmethod
    def scalp(cls, capital: float = 1000.0) -> TradingProfile:
        """短线动量捕捉：重动量+量价，快指标，低门槛快进快出。"""
        return cls(
            name="scalp",
            capital=capital,
            main_interval="30m",
            confirm_interval="15m",
            scan_interval=45,
            entry_threshold=2.0,
            strong_threshold=3.2,
            leverage_max=5,
            stop_loss_atr_mult=2.2,
            tp_ratio=3.5,
            risk_per_trade=0.006,
            max_risk_pct_of_capital=0.012,
            max_risk_usdt_per_trade=22.0,
            only_strong_entry=False,
            use_trend_alignment=False,
            trend_alignment_ma_period=30,
            require_full_extra_inputs=False,
            strong_signal_risk_boost=1.18,
            max_total_allocation=0.26,
            max_daily_trades=8,
            trailing_atr_mult=1.0,
            max_hold_minutes=None,
            limit_entry_timeout=45,
            min_order_notional_usdt=24.0,
            fee_assume_round_trip_pct=0.0012,
            min_tp1_profit_fee_mult=3.5,
            tp1_close_fraction=1.0,
            min_data_size=50,
            daily_loss_limit=0.025,
            max_daily_loss_usdt=60.0,
            max_consecutive_losses=2,
            cooldown_seconds=10800,
            require_confirm_not_wait=False,
            allow_confirm_wait_if_strong=True,
            min_adx_for_entry=0.0,
            allow_low_adx_if_strong=True,
            require_trend_momentum_same_sign=False,
            allow_trend_momentum_mismatch_if_strong=True,
            require_di_matches_signal=False,
            allow_di_mismatch_if_strong=True,
            use_position_averaging=True,
            averaging_max_adds=2,
            averaging_trigger_atr_mult=0.75,
            averaging_qty_fraction=0.35,
            averaging_require_signal_strength=True,
            averaging_min_interval_sec=120,
            symbols=["ETHUSDT", "SOLUSDT"],
            strategy_style="scalp",
            scale_in_enabled=True,
            scale_in_max_adds=2,
            scale_in_min_profit_pct=0.003,
            scale_in_qty_fraction=0.3,
            scale_in_min_interval_sec=120,
            smart_tp_min_profit_pct=0.005,
            smart_tp_close_fraction=0.35,
            reverse_signal_close=True,
            factor_weights={
                "trend": 0.10, "momentum": 0.30, "structure": 0.10,
                "sentiment": 0.08, "volume": 0.25, "volatility": 0.17,
            },
            indicator_params={
                "trend": {"ema_fast": 5, "ema_mid": 13, "ema_slow": 55, "adx_period": 10},
                "momentum": {"rsi_period": 7, "macd_fast": 6, "macd_slow": 13, "macd_signal": 5},
                "volume": {"vol_ma_period": 10, "divergence_lookback": 3},
                "volatility": {"atr_period": 7},
            },
        )

    @classmethod
    def turbo(cls, capital: float = 500.0) -> TradingProfile:
        """极速 DCA 均值回归：高频短线，通过多次补仓摊薄成本，小幅回弹即止盈。"""
        return cls(
            name="turbo",
            capital=capital,
            main_interval="5m",
            confirm_interval="1m",
            scan_interval=15,
            entry_threshold=1.5,
            strong_threshold=2.8,
            leverage_max=10,
            stop_loss_atr_mult=1.8,
            tp_ratio=1.2,
            risk_per_trade=0.004,
            max_risk_pct_of_capital=0.008,
            max_risk_usdt_per_trade=12.0,
            only_strong_entry=False,
            use_trend_alignment=False,
            trend_alignment_ma_period=15,
            require_full_extra_inputs=False,
            strong_signal_risk_boost=1.10,
            max_total_allocation=0.35,
            max_daily_trades=35,
            trailing_atr_mult=0.6,
            max_hold_minutes=None,
            limit_entry_timeout=20,
            min_order_notional_usdt=20.0,
            fee_assume_round_trip_pct=0.0010,
            min_tp1_profit_fee_mult=3.1,
            tp1_close_fraction=1.0,
            min_data_size=30,
            daily_loss_limit=0.03,
            max_daily_loss_usdt=40.0,
            max_consecutive_losses=3,
            cooldown_seconds=300,
            require_confirm_not_wait=False,
            allow_confirm_wait_if_strong=True,
            min_adx_for_entry=0.0,
            allow_low_adx_if_strong=True,
            require_trend_momentum_same_sign=False,
            allow_trend_momentum_mismatch_if_strong=True,
            require_di_matches_signal=False,
            allow_di_mismatch_if_strong=True,
            use_position_averaging=True,
            averaging_max_adds=4,
            averaging_trigger_atr_mult=0.5,
            averaging_qty_fraction=0.50,
            averaging_require_signal_strength=False,
            averaging_min_interval_sec=90,
            averaging_min_adverse_since_last_atr=0.35,
            averaging_min_adverse_floor_bps=14.0,
            symbols=["BTCUSDT", "ETHUSDT"],
            strategy_style="turbo",
            scale_in_enabled=True,
            scale_in_max_adds=3,
            scale_in_min_profit_pct=0.002,
            scale_in_qty_fraction=0.4,
            scale_in_min_interval_sec=60,
            smart_tp_min_profit_pct=0.003,
            smart_tp_close_fraction=0.4,
            reverse_signal_close=True,
            factor_weights={
                "trend": 0.08, "momentum": 0.35, "structure": 0.08,
                "sentiment": 0.06, "volume": 0.28, "volatility": 0.15,
            },
            indicator_params={
                "trend": {"ema_fast": 3, "ema_mid": 8, "ema_slow": 21, "adx_period": 7},
                "momentum": {"rsi_period": 5, "macd_fast": 5, "macd_slow": 8, "macd_signal": 3},
                "volume": {"vol_ma_period": 7, "divergence_lookback": 2},
                "volatility": {"atr_period": 5},
            },
        )

    @property
    def strategy_key(self) -> str:
        """持仓协调器与流水策略名：单币实例为 swing:BTCUSDT 形式，否则为 swing/scalp。"""
        if self.bind_symbol:
            return f"{self.name}:{self.bind_symbol}"
        return self.name

    def __str__(self) -> str:
        if self.symbols:
            syms = self.symbols
        elif self.bind_symbol:
            syms = [self.bind_symbol]
        else:
            syms = ["(未配置合约)"]
        tag = self.strategy_key
        return (
            f"[{tag}] {self.main_interval}/{self.confirm_interval} "
            f"品种={','.join(syms)} "
            f"资金={self.capital}U 阈值=±{self.entry_threshold} "
            f"杠杆≤{self.leverage_max}x 扫描={self.scan_interval}s"
        )


def _apply_strategy_symbols(p: TradingProfile, cfg: dict) -> None:
    """从 strategies.<name>.symbols 加载白名单；缺省则保持 dataclass 默认（含 None）。"""
    if "symbols" not in cfg:
        return
    raw = cfg["symbols"]
    if not isinstance(raw, list):
        logger.warning("strategies.%s.symbols 须为字符串列表，已忽略", p.name)
        return
    cleaned = [str(x).strip().upper() for x in raw if str(x).strip()]
    if cleaned:
        p.symbols = cleaned
    else:
        p.symbols = None


_OVERRIDABLE_FIELDS = {
    "enabled", "capital", "scan_interval",
    "entry_threshold", "strong_threshold", "leverage_max",
    "stop_loss_atr_mult", "tp_ratio", "risk_per_trade",
    "max_risk_pct_of_capital", "max_risk_usdt_per_trade", "only_strong_entry",
    "use_trend_alignment", "trend_alignment_ma_period", "require_full_extra_inputs",
    "strong_signal_risk_boost",
    "require_confirm_not_wait", "allow_confirm_wait_if_strong",
    "min_adx_for_entry", "allow_low_adx_if_strong",
    "require_trend_momentum_same_sign", "allow_trend_momentum_mismatch_if_strong",
    "require_di_matches_signal", "allow_di_mismatch_if_strong",
    "max_positions", "max_total_allocation", "max_daily_trades",
    "trailing_atr_mult", "max_hold_minutes", "min_data_size",
    "main_interval", "confirm_interval",
    "use_limit_entry", "limit_entry_timeout",
    "reentry_churn_cooldown_sec", "reentry_churn_min_bps",
    "min_order_notional_usdt", "fee_assume_round_trip_pct",
    "min_tp1_profit_fee_mult", "dynamic_min_tp1_fee_mult", "tp1_close_fraction", "use_dynamic_tp", "use_dynamic_sl_atr",
    "dynamic_tp_levels_enabled",
    "sl_tp_rehang_skip_entry_frac", "sl_tp_rehang_skip_atr_mult", "sl_tp_rehang_skip_abs_floor",
    "daily_loss_limit", "max_daily_loss_usdt", "max_consecutive_losses", "cooldown_seconds",
    "use_position_averaging", "averaging_max_adds", "averaging_trigger_atr_mult",
    "averaging_qty_fraction",     "averaging_require_signal_strength",
    "averaging_min_interval_sec",
    "averaging_min_adverse_since_last_atr",
    "averaging_min_adverse_floor_bps",
    "use_dynamic_averaging",
    "use_averaging_leg_tp",
    "averaging_leg_tp_scale",
    "strategy_style",
    "scale_in_enabled", "scale_in_max_adds", "scale_in_min_profit_pct",
    "scale_in_qty_fraction", "scale_in_min_interval_sec",
    "smart_tp_min_profit_pct", "smart_tp_close_fraction",
    "reverse_signal_close", "reverse_signal_min_profit_pct",
}

_DICT_OVERRIDABLE_FIELDS = {"factor_weights", "indicator_params"}

# 可写入 config.yaml / DB params 的键
STRATEGY_CONFIG_KEYS = frozenset(_OVERRIDABLE_FIELDS | _DICT_OVERRIDABLE_FIELDS | {"symbols"})


def trading_profile_to_template_params(profile: TradingProfile) -> dict[str, Any]:
    """
    导出为可写入 ``strategy_templates.params``（JSONB）的扁平字典，
    键与 ``STRATEGY_CONFIG_KEYS`` + ``enabled`` 一致，便于与 Web 策略库、种子脚本对齐。
    """
    from dataclasses import asdict

    raw = asdict(profile)
    out: dict[str, Any] = {}
    if raw.get("enabled") is not None:
        out["enabled"] = bool(raw["enabled"])
    for k in STRATEGY_CONFIG_KEYS:
        if k == "symbols":
            continue
        if k not in raw:
            continue
        v = raw[k]
        if v is None:
            continue
        out[k] = v
    return out


def _merge_block_into_profile(p: TradingProfile, block: dict[str, Any]) -> None:
    for k in _OVERRIDABLE_FIELDS:
        if k in block:
            setattr(
                p,
                k,
                type(getattr(p, k))(block[k]) if getattr(p, k) is not None else block[k],
            )
    for k in _DICT_OVERRIDABLE_FIELDS:
        if k in block and isinstance(block[k], dict):
            setattr(p, k, block[k])
    _apply_strategy_symbols(p, block)
    from strategy.param_bounds import apply_core_param_bounds

    apply_core_param_bounds(p)


def _profile_from_template(tmpl: str, block: dict[str, Any]) -> TradingProfile:
    _factories: dict[str, tuple[type, float]] = {
        "swing": (TradingProfile.swing, 4000),
        "scalp": (TradingProfile.scalp, 1000),
        "turbo": (TradingProfile.turbo, 500),
    }
    entry = _factories.get(tmpl)
    if entry is None:
        raise ValueError(f"未知策略模板: {tmpl}")
    factory, default_capital = entry
    p = factory(capital=float(block.get("capital", default_capital)))
    _merge_block_into_profile(p, block)
    return p


def _scale_capital(profiles: list[TradingProfile], account_balance: float) -> None:
    total_capital = sum(p.capital for p in profiles)
    if total_capital > account_balance and account_balance > 0:
        ratio = account_balance / total_capital
        for p in profiles:
            p.capital = round(p.capital * ratio, 2)
        logger.warning(
            "策略总资金 %.0fU > 账户余额 %.0fU，已按比例缩减",
            total_capital,
            account_balance,
        )


def _normalize_symbol_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    out = [str(x).strip().upper() for x in raw if str(x).strip()]
    return out


def _load_legacy_strategies(cfg: dict[str, Any], account_balance: float) -> list[TradingProfile]:
    strategies = cfg.get("strategies", {})
    profiles: list[TradingProfile] = []

    swing_cfg = strategies.get("swing", {})
    if swing_cfg.get("enabled", True):
        p = _profile_from_template("swing", swing_cfg)
        profiles.append(p)

    scalp_cfg = strategies.get("scalp", {})
    if scalp_cfg.get("enabled", True):
        p = _profile_from_template("scalp", scalp_cfg)
        profiles.append(p)

    if not profiles:
        profiles = [TradingProfile.swing(), TradingProfile.scalp()]

    _scale_capital(profiles, account_balance)
    return profiles


def _load_per_symbol_strategies(cfg: dict[str, Any], account_balance: float) -> list[TradingProfile]:
    """
    顶层 symbol_strategies: { BTCUSDT: swing, ... } + 可选 symbol_overrides + strategies.swing/scalp 模板。
    每个合约一个 StrategyInstance，参数 = 模板合并 symbol_overrides[SYMBOL]。
    """
    ss = cfg.get("symbol_strategies") or {}
    if not isinstance(ss, dict) or not ss:
        return []

    strategies = cfg.get("strategies") or {}
    overrides = cfg.get("symbol_overrides") or {}
    if not isinstance(overrides, dict):
        overrides = {}

    universe = cfg.get("symbols")
    if universe:
        universe = _normalize_symbol_list(universe)
    else:
        universe = sorted({str(k).strip().upper() for k in ss if str(k).strip()})

    profiles: list[TradingProfile] = []
    for sym in universe:
        tmpl = str(ss.get(sym, "")).strip().lower()
        if tmpl not in ("swing", "scalp", "turbo"):
            logger.warning("symbol_strategies 未配置 %s 或模板无效（kind=%r），跳过", sym, tmpl)
            continue
        base = strategies.get(tmpl, {})
        if not base.get("enabled", True):
            logger.warning("策略模板 %s 已禁用，跳过合约 %s", tmpl, sym)
            continue
        p = _profile_from_template(tmpl, base)
        ov = overrides.get(sym)
        if ov and isinstance(ov, dict):
            _merge_block_into_profile(p, ov)
        p.bind_symbol = sym
        p.symbols = [sym]
        profiles.append(p)

    if not profiles:
        logger.warning("symbol_strategies 模式未解析到任何合约，回退 legacy 双策略")
        return _load_legacy_strategies(cfg, account_balance)

    _scale_capital(profiles, account_balance)
    logger.info(
        "已启用「按合约选策略」模式: %s",
        ", ".join(f"{p.bind_symbol}→{p.name}" for p in profiles),
    )
    return profiles


def symbols_universe(profiles: list[TradingProfile]) -> list[str]:
    """合并所有实例的交易合约（供 DataFeed / 初始化杠杆）；无静默默认币对。"""
    s: set[str] = set()
    for p in profiles:
        if p.symbols:
            s.update(p.symbols)
        elif p.bind_symbol:
            s.add(p.bind_symbol)
        else:
            logger.warning(
                "策略 %s 未配置 symbols 且无 bind_symbol，不并入 universe",
                p.name,
            )
    return sorted(s)


def load_profiles_from_cfg(cfg: dict[str, Any], account_balance: float) -> list[TradingProfile]:
    if bool(cfg.get("__db_bindings_empty__", False)):
        logger.info("数据库策略绑定为空：本次不启动任何策略实例")
        return []
    ss = cfg.get("symbol_strategies")
    if isinstance(ss, dict) and len(ss) > 0:
        return _load_per_symbol_strategies(cfg, account_balance)
    return _load_legacy_strategies(cfg, account_balance)


def _try_load_profiles_from_database(account_balance: float) -> list[TradingProfile] | None:
    """
    用 web.services.strategy_db_export.build_yaml_patch_from_db 生成与写回 YAML 等价的片段，
    再走 load_profiles_from_cfg。需要 DATABASE_URL（见 web/.env）与可用的 PostgreSQL。
    """
    try:
        from web.database import SessionLocal
        from web.services.strategy_db_export import build_yaml_patch_from_db
    except ImportError as e:
        logger.warning("策略仅从 PostgreSQL 加载，但未安装或未找到 web 模块: %s", e)
        return None
    try:
        with SessionLocal() as db:
            patch, warnings = build_yaml_patch_from_db(db)
            for w in warnings:
                logger.info("策略(DB): %s", w)
            return load_profiles_from_cfg(dict(patch), account_balance)
    except Exception as e:
        logger.warning("从 PostgreSQL 加载策略失败: %s", e)
        return None


def load_profiles(account_balance: float) -> list[TradingProfile]:
    """
    仅从 PostgreSQL 加载策略。
    """
    prof = _try_load_profiles_from_database(account_balance)
    if prof is not None:
        logger.info(
            "策略配置来源: PostgreSQL trading_web.strategy_templates.params "
            "+ symbol_strategy_bindings",
        )
        return prof
    raise RuntimeError(
        "无法从 PostgreSQL 加载策略。请配置 web/.env 的 DATABASE_URL、"
        "执行迁移建表，并在策略库中维护模板与（启用的）合约绑定。"
    )
