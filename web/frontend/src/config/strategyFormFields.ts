/**
 * 与 strategy/profile.py 中 _OVERRIDABLE_FIELDS + symbols 对齐，用于交易机器人页表单。
 */
export type FieldKind = "bool" | "int" | "float" | "str" | "symbols" | "opt_int";

export type FieldDef = {
  key: string;
  label: string;
  kind: FieldKind;
  step?: number;
  min?: number;
  max?: number;
};

export type StrategyFieldGroup = { title: string; fields: FieldDef[] };

const F = (
  key: string,
  label: string,
  kind: FieldKind,
  extra?: Partial<Pick<FieldDef, "step" | "min" | "max">>
): FieldDef => ({ key, label, kind, ...extra });

/** 分组顺序即页面展示顺序 */
export const STRATEGY_FIELD_GROUPS: StrategyFieldGroup[] = [
  {
    title: "基础与周期",
    fields: [
      F("enabled", "启用", "bool"),
      F("main_interval", "主周期 K 线", "str"),
      F("confirm_interval", "确认周期 K 线", "str"),
      F("scan_interval", "扫描间隔 (秒)", "int", { min: 5, step: 5 }),
    ],
  },
  {
    title: "信号与下单",
    fields: [
      F("entry_threshold", "开仓得分阈值", "float", { step: 0.1, min: 0 }),
      F("strong_threshold", "强信号阈值", "float", { step: 0.1, min: 0 }),
      F("only_strong_entry", "仅强信号开仓", "bool"),
      F("leverage_max", "最大杠杆", "int", { min: 1, max: 125 }),
      F("use_limit_entry", "限价开仓", "bool"),
      F("limit_entry_timeout", "限价超时 (秒)", "int", { min: 1 }),
      F("reentry_churn_cooldown_sec", "再开冷却 (秒，0=关)", "int", { min: 0 }),
      F("reentry_churn_min_bps", "同价附近阈值 (bps)", "float", { step: 1, min: 0 }),
      F("use_dynamic_tp", "动态止盈", "bool"),
      F("tp_ratio", "盈亏比锚点", "float", { step: 0.05, min: 0 }),
      F("tp1_close_fraction", "首笔止盈平仓比例", "float", { step: 0.05, min: 0, max: 1 }),
      F("min_tp1_profit_fee_mult", "首止盈毛利 ≥ 手续费×（锚点）", "float", { step: 0.5, min: 0 }),
      F("dynamic_min_tp1_fee_mult", "首止盈手续费倍数动态微调", "bool"),
      F("min_order_notional_usdt", "最小名义 (USDT)", "float", { step: 5, min: 0 }),
      F("fee_assume_round_trip_pct", "假设往返手续费比例", "float", { step: 0.0001, min: 0 }),
      F("min_data_size", "最少 K 线条数", "int", { min: 1 }),
      F("sl_tp_rehang_skip_entry_frac", "重挂跳过: 入场价比例阈值", "float", {
        step: 1e-5,
        min: 0,
      }),
      F("sl_tp_rehang_skip_atr_mult", "重挂跳过: ×ATR(14) 系数", "float", {
        step: 0.01,
        min: 0,
      }),
      F("sl_tp_rehang_skip_abs_floor", "重挂跳过: 绝对下限 (USDT)", "float", {
        step: 0.05,
        min: 0,
      }),
    ],
  },
  {
    title: "风控与持仓",
    fields: [
      F("stop_loss_atr_mult", "止损 ATR 倍数", "float", { step: 0.1, min: 0 }),
      F("trailing_atr_mult", "移动止损 ATR 倍数", "float", { step: 0.1, min: 0 }),
      F("risk_per_trade", "单笔风险占本策略资金比例", "float", { step: 0.001, min: 0 }),
      F("max_risk_pct_of_capital", "单笔止损最大占本金比例", "float", { step: 0.001, min: 0 }),
      F("max_risk_usdt_per_trade", "单笔止损最大 (USDT)", "float", { step: 1, min: 0 }),
      F("strong_signal_risk_boost", "强信号风险放大", "float", { step: 0.01, min: 0 }),
      F("max_positions", "最大同时持仓品种数", "int", { min: 0 }),
      F("max_total_allocation", "最大资金占用比例", "float", { step: 0.01, min: 0, max: 1 }),
      F("max_daily_trades", "每日最大开仓次数", "int", { min: 0 }),
      F("max_hold_minutes", "最长持仓 [已废弃，引擎不生效]", "opt_int", { min: 0 }),
      F("daily_loss_limit", "日亏损上限 (占本金比例)", "float", { step: 0.01, min: 0 }),
      F("max_daily_loss_usdt", "日亏损上限 (USDT)", "float", { step: 1, min: 0 }),
      F("max_consecutive_losses", "连亏笔数触发冷静", "int", { min: 0 }),
      F("cooldown_seconds", "冷静期 (秒)", "int", { min: 0 }),
    ],
  },
  {
    title: "趋势与过滤 (ADX/DI/辅周期)",
    fields: [
      F("use_trend_alignment", "顺势 (均线过滤)", "bool"),
      F("trend_alignment_ma_period", "均线周期", "int", { min: 1 }),
      F("require_confirm_not_wait", "辅周期 WAIT 则不开仓", "bool"),
      F("allow_confirm_wait_if_strong", "强信号可突破辅 WAIT", "bool"),
      F("min_adx_for_entry", "最低 ADX (0=关闭)", "float", { step: 0.5, min: 0 }),
      F("allow_low_adx_if_strong", "强信号可放宽 ADX", "bool"),
      F("require_trend_momentum_same_sign", "趋势与动量同号", "bool"),
      F("allow_trend_momentum_mismatch_if_strong", "强信号可放宽动量", "bool"),
      F("require_di_matches_signal", "+DI/−DI 与方向一致", "bool"),
      F("allow_di_mismatch_if_strong", "强信号可放宽 DI", "bool"),
    ],
  },
  {
    title: "补仓 (平均成本)",
    fields: [
      F("use_position_averaging", "启用补仓", "bool"),
      F("averaging_max_adds", "最大补仓次数", "int", { min: 0 }),
      F("averaging_trigger_atr_mult", "补仓触发 (×ATR)", "float", { step: 0.05, min: 0 }),
      F("averaging_qty_fraction", "补仓数量占首笔比例", "float", { step: 0.05, min: 0 }),
      F("averaging_require_signal_strength", "补仓仍要求信号强度", "bool"),
      F("averaging_min_interval_sec", "补仓最小间隔 (秒)", "int", { min: 0 }),
      F(
        "averaging_min_adverse_since_last_atr",
        "再补仓: 较上次补仓价不利方向 ≥ 本系数×ATR",
        "float",
        { step: 0.02, min: 0 },
      ),
      F(
        "averaging_min_adverse_floor_bps",
        "不利位移 bps 锚点 (与 k×ATR 取 max；引擎再按波动/ADX/层数/浮亏/仓位动态调整)",
        "float",
        { step: 1, min: 0 },
      ),
    ],
  },
];
