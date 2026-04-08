"""
根据 PostgreSQL ``trade_journal_events`` 中的平仓结果，在安全边界内微调各策略的打分门槛（运行时生效），
实现「吸取教训、持续改进」的闭环；不修改 config.yaml 原文，增量存在独立 JSON。

数据源：``engine/trade_journal_pg.fetch_journal_rows_for_analytics``（不再读取 CSV）。

启用：binance/config.yaml 顶层 strategy_growth.enabled: true。需 ``DATABASE_URL``。

详见 docs/TRADE_JOURNAL_DB.md。
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

STATE_VERSION = 1


@dataclass
class GrowthConfig:
    enabled: bool = False
    interval_sec: int = 21_600
    state_path: str = "data/strategy_growth_state.json"
    # 已废弃：分析仅读 PostgreSQL；保留字段仅为兼容旧版 config.yaml
    journal_path: str = ""
    min_close_trades: int = 12
    recent_days: float = 45.0
    win_rate_floor_pct: float = 38.0
    win_rate_ceiling_pct: float = 55.0
    bump: float = 0.12
    relax: float = 0.06
    max_bump_total: float = 0.7
    max_relax_total: float = 0.35
    telegram_on_adjust: bool = True
    # 盈亏比（profit_factor）低于此值额外收紧，高于 pf_ceiling 时放松
    pf_floor: float = 0.8
    pf_ceiling: float = 1.5
    pf_extra_bump: float = 0.06
    pf_extra_relax: float = 0.03
    # 步长自适应：样本数越多、偏离越大步长越大（上限 = bump/relax 的 adaptive_max_mult 倍）
    adaptive_step_enabled: bool = True
    adaptive_max_mult: float = 2.0
    adaptive_min_mult: float = 0.5
    # --- 亏损单中「止损类 reason」占比过高时额外收紧门槛 ---
    stop_loss_ratio_trigger_enabled: bool = True
    # 亏损笔数至少此值才统计占比（防小样本）
    min_losses_for_sl_ratio: int = 8
    # 止损类亏损 / 全部亏损 ≥ 该百分比时，在 max_bump_total 内额外 +stop_loss_extra_bump
    stop_loss_share_floor_pct: float = 50.0
    stop_loss_extra_bump: float = 0.05
    # reason 子串匹配（不区分大小写）；可在 YAML 中覆盖为列表
    stop_loss_reason_substrings: list[str] = field(
        default_factory=lambda: ["STOP", "SL", "止损", "stop_loss"]
    )
    # --- 可选：按合约子增量（与策略层增量相加；默认关）---
    per_symbol_growth_enabled: bool = False
    min_close_trades_per_symbol: int = 20
    symbol_bump: float = 0.06
    symbol_relax: float = 0.04
    max_symbol_delta_abs: float = 0.25

    @classmethod
    def from_yaml_dict(cls, raw: dict[str, Any] | None) -> GrowthConfig:
        if not raw:
            return cls()
        kw: dict[str, Any] = {}
        for f in (
            "enabled", "interval_sec", "state_path", "journal_path",
            "min_close_trades", "recent_days", "win_rate_floor_pct",
            "win_rate_ceiling_pct", "bump", "relax", "max_bump_total",
            "max_relax_total", "telegram_on_adjust",
            "pf_floor", "pf_ceiling", "pf_extra_bump", "pf_extra_relax",
            "adaptive_step_enabled", "adaptive_max_mult", "adaptive_min_mult",
            "stop_loss_ratio_trigger_enabled",
            "min_losses_for_sl_ratio",
            "stop_loss_share_floor_pct",
            "stop_loss_extra_bump",
            "per_symbol_growth_enabled",
            "min_close_trades_per_symbol",
            "symbol_bump",
            "symbol_relax",
            "max_symbol_delta_abs",
        ):
            if f in raw:
                kw[f] = raw[f]
        if "stop_loss_reason_substrings" in raw and isinstance(
            raw["stop_loss_reason_substrings"], list
        ):
            kw["stop_loss_reason_substrings"] = [
                str(x).strip() for x in raw["stop_loss_reason_substrings"] if str(x).strip()
            ]
        merged = asdict(cls())
        merged.update(kw)
        return cls(**merged)


def load_growth_config(yaml_path: str) -> GrowthConfig:
    try:
        import yaml
        with open(yaml_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    except Exception as e:
        logger.warning("读取 strategy_growth 配置失败: %s", e)
        return GrowthConfig()
    return GrowthConfig.from_yaml_dict(cfg.get("strategy_growth"))


def _per_strategy_close_stats(
    rows: list[dict[str, Any]],
) -> dict[str, tuple[int, int, int, float]]:
    """
    strategy -> (wins, losses, breakeven, total_pnl) 仅统计有 pnl 的平仓
    """
    from collections import defaultdict

    agg: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"w": 0, "l": 0, "b": 0, "pnl": 0.0}
    )
    for row in rows:
        ev = (row.get("event") or "").strip()
        if ev not in ("CLOSE_FULL", "CLOSE_PARTIAL"):
            continue
        raw_p = (row.get("pnl_usdt_est") or "").strip()
        if raw_p == "":
            continue
        try:
            pnl = float(raw_p)
        except ValueError:
            continue
        strat = (row.get("strategy") or "").strip() or "(未标注)"
        a = agg[strat]
        a["pnl"] += pnl
        if pnl > 1e-9:
            a["w"] += 1
        elif pnl < -1e-9:
            a["l"] += 1
        else:
            a["b"] += 1

    out: dict[str, tuple[int, int, int, float]] = {}
    for k, v in agg.items():
        out[k] = (v["w"], v["l"], v["b"], v["pnl"])
    return out


def _per_strategy_symbol_close_stats(
    rows: list[dict[str, Any]],
) -> dict[tuple[str, str], tuple[int, int, int, float]]:
    """(strategy, symbol) -> (wins, losses, breakeven, total_pnl)，symbol 大写。"""
    from collections import defaultdict

    agg: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {"w": 0, "l": 0, "b": 0, "pnl": 0.0}
    )
    for row in rows:
        ev = (row.get("event") or "").strip()
        if ev not in ("CLOSE_FULL", "CLOSE_PARTIAL"):
            continue
        raw_p = (row.get("pnl_usdt_est") or "").strip()
        if raw_p == "":
            continue
        try:
            pnl = float(raw_p)
        except ValueError:
            continue
        strat = (row.get("strategy") or "").strip() or "(未标注)"
        sym = (row.get("symbol") or "").strip().upper() or "(未标注)"
        key = (strat, sym)
        a = agg[key]
        a["pnl"] += pnl
        if pnl > 1e-9:
            a["w"] += 1
        elif pnl < -1e-9:
            a["l"] += 1
        else:
            a["b"] += 1

    out: dict[tuple[str, str], tuple[int, int, int, float]] = {}
    for k, v in agg.items():
        out[k] = (v["w"], v["l"], v["b"], v["pnl"])
    return out


def _stop_like_loss_count(
    rows: list[dict[str, Any]],
    strategy: str,
    substrings: list[str],
) -> int:
    """统计该策略亏损平仓中 reason 命中止损类子串的笔数。"""
    subs = [s.strip() for s in substrings if s and str(s).strip()]
    if not subs:
        return 0
    n = 0
    for row in rows:
        if (row.get("strategy") or "").strip() != strategy:
            continue
        if (row.get("event") or "").strip() not in ("CLOSE_FULL", "CLOSE_PARTIAL"):
            continue
        raw_p = (row.get("pnl_usdt_est") or "").strip()
        if raw_p == "":
            continue
        try:
            pnl = float(raw_p)
        except ValueError:
            continue
        if pnl >= -1e-9:
            continue
        reason = (row.get("reason") or "").strip()
        low = reason.lower()
        for s in subs:
            if s.lower() in low:
                n += 1
                break
    return n


def _load_state(path: str) -> dict[str, Any]:
    empty = {
        "version": STATE_VERSION,
        "deltas": {},
        "symbol_deltas": {},
        "meta": {},
    }
    if not os.path.isfile(path):
        return dict(empty)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return dict(empty)
        data.setdefault("version", STATE_VERSION)
        data.setdefault("deltas", {})
        data.setdefault("symbol_deltas", {})
        data.setdefault("meta", {})
        return data
    except Exception as e:
        logger.warning("读取成长状态失败 %s: %s", path, e)
        return dict(empty)


def _save_state(path: str, state: dict[str, Any]) -> None:
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    state["updated_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def run_growth_tick(
    cfg: GrowthConfig,
    strategy_names: list[str],
) -> dict[str, Any]:
    """
    分析流水并更新 state 文件中的 threshold_delta；返回本次摘要（便于打日志）。
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spath = cfg.state_path
    if not os.path.isabs(spath):
        spath = os.path.join(root, spath)

    from engine.trade_journal_pg import fetch_journal_rows_for_analytics

    rows = fetch_journal_rows_for_analytics(cfg.recent_days)
    stats = _per_strategy_close_stats(rows)
    state = _load_state(spath)
    deltas: dict[str, float] = state.get("deltas") or {}
    if not isinstance(deltas, dict):
        deltas = {}
    symbol_deltas: dict[str, Any] = state.get("symbol_deltas") or {}
    if not isinstance(symbol_deltas, dict):
        symbol_deltas = {}

    summary: dict[str, Any] = {
        "journal_rows": len(rows),
        "changes": [],
    }

    for name in strategy_names:
        st = stats.get(name)
        if not st:
            continue
        wins, losses, _b, total_pnl = st
        decided = wins + losses
        if decided < cfg.min_close_trades:
            summary.setdefault("skipped", []).append(
                f"{name}: 有效平仓 {decided} < {cfg.min_close_trades}"
            )
            continue

        win_rate_pct = 100.0 * wins / decided
        # 精确统计盈亏比
        _gp = sum(float(r.get("pnl_usdt_est") or 0) for r in rows
                   if (r.get("strategy") or "").strip() == name
                   and float(r.get("pnl_usdt_est") or 0) > 0
                   and (r.get("event") or "").strip() in ("CLOSE_FULL", "CLOSE_PARTIAL"))
        _gl = abs(sum(float(r.get("pnl_usdt_est") or 0) for r in rows
                       if (r.get("strategy") or "").strip() == name
                       and float(r.get("pnl_usdt_est") or 0) < 0
                       and (r.get("event") or "").strip() in ("CLOSE_FULL", "CLOSE_PARTIAL")))
        profit_factor = _gp / _gl if _gl > 0 else float("inf")

        # --- 自适应步长 ---
        def _step(base: float, wr_deviation_pct: float) -> float:
            if not cfg.adaptive_step_enabled:
                return base
            sample_mult = min(decided / max(cfg.min_close_trades, 1), cfg.adaptive_max_mult)
            deviation_mult = min(abs(wr_deviation_pct) / 10.0 + 0.5, cfg.adaptive_max_mult)
            mult = max(min(sample_mult * deviation_mult, cfg.adaptive_max_mult), cfg.adaptive_min_mult)
            return base * mult

        cur = float(deltas.get(name, 0.0))
        new_d = cur
        reasons_list: list[str] = []

        # --- 胜率驱动 ---
        if win_rate_pct < cfg.win_rate_floor_pct:
            deviation = cfg.win_rate_floor_pct - win_rate_pct
            step = _step(cfg.bump, deviation)
            new_d = min(cur + step, cfg.max_bump_total)
            reasons_list.append(f"bump_low_wr({win_rate_pct:.1f}%,step={step:.3f})")
        elif win_rate_pct > cfg.win_rate_ceiling_pct:
            deviation = win_rate_pct - cfg.win_rate_ceiling_pct
            step = _step(cfg.relax, deviation)
            new_d = max(cur - step, -cfg.max_relax_total)
            reasons_list.append(f"relax_high_wr({win_rate_pct:.1f}%,step={step:.3f})")

        # --- 盈亏比驱动 ---
        if profit_factor < cfg.pf_floor and "relax_high_wr" not in str(reasons_list):
            pf_step = _step(cfg.pf_extra_bump, (cfg.pf_floor - profit_factor) * 50)
            new_d = min(new_d + pf_step, cfg.max_bump_total)
            reasons_list.append(f"bump_low_pf({profit_factor:.2f},step={pf_step:.3f})")
        elif profit_factor > cfg.pf_ceiling and win_rate_pct >= cfg.win_rate_floor_pct:
            pf_step = _step(cfg.pf_extra_relax, (profit_factor - cfg.pf_ceiling) * 30)
            new_d = max(new_d - pf_step, -cfg.max_relax_total)
            reasons_list.append(f"relax_high_pf({profit_factor:.2f},step={pf_step:.3f})")

        # --- 止损类亏损占比过高 ---
        sl_applied = False
        sl_share_pct: float | None = None
        sl_like = 0
        if (
            cfg.stop_loss_ratio_trigger_enabled
            and losses >= cfg.min_losses_for_sl_ratio
            and "relax_high_wr" not in str(reasons_list)
        ):
            sl_like = _stop_like_loss_count(
                rows, name, list(cfg.stop_loss_reason_substrings)
            )
            if losses > 0:
                sl_share_pct = 100.0 * sl_like / losses
                if sl_share_pct >= cfg.stop_loss_share_floor_pct:
                    before_sl = new_d
                    new_d = min(
                        new_d + cfg.stop_loss_extra_bump,
                        cfg.max_bump_total,
                    )
                    if new_d > before_sl + 1e-9:
                        sl_applied = True
                        reasons_list.append(f"bump_sl_share({sl_share_pct:.0f}%)")
                    else:
                        sl_share_pct = None

        reason = "+".join(reasons_list) if reasons_list else "hold"

        if abs(new_d - cur) > 1e-9:
            deltas[name] = round(new_d, 4)
            ch: dict[str, Any] = {
                "strategy": name,
                "win_rate_pct": round(win_rate_pct, 2),
                "profit_factor": round(profit_factor, 3),
                "total_pnl": round(total_pnl, 4),
                "decided_closes": decided,
                "delta_before": cur,
                "delta_after": new_d,
                "reason": reason,
            }
            if sl_applied and sl_share_pct is not None:
                ch["sl_loss_share_pct"] = round(sl_share_pct, 2)
                ch["sl_like_losses"] = sl_like
                ch["losses"] = losses
            summary["changes"].append(ch)
            logger.info(
                "[策略成长] %s 胜率=%.1f%% PF=%.2f 平仓=%d PnL≈%.4f → 门槛增量 %.4f → %.4f (%s)",
                name,
                win_rate_pct,
                profit_factor,
                decided,
                total_pnl,
                cur,
                new_d,
                reason,
            )
        else:
            summary.setdefault("unchanged", []).append(
                f"{name}: 胜率={win_rate_pct:.1f}% PF={profit_factor:.2f} delta={cur:.4f}"
            )

    if cfg.per_symbol_growth_enabled:
        sym_stats = _per_strategy_symbol_close_stats(rows)
        mx = float(cfg.max_symbol_delta_abs)
        for name in strategy_names:
            inner = symbol_deltas.get(name)
            if not isinstance(inner, dict):
                inner = {}
            symbol_deltas[name] = inner
            for (sn, sym), st in sym_stats.items():
                if sn != name:
                    continue
                wins, losses, _b, total_pnl = st
                decided = wins + losses
                if decided < cfg.min_close_trades_per_symbol:
                    continue
                win_rate_pct = 100.0 * wins / decided
                cur_sym = float(inner.get(sym, 0.0))
                new_sym = cur_sym
                sym_reason = "hold"
                if win_rate_pct < cfg.win_rate_floor_pct:
                    new_sym = min(cur_sym + cfg.symbol_bump, mx)
                    sym_reason = "sym_bump_low_winrate"
                elif win_rate_pct > cfg.win_rate_ceiling_pct:
                    new_sym = max(cur_sym - cfg.symbol_relax, -mx)
                    sym_reason = "sym_relax_high_winrate"

                if abs(new_sym - cur_sym) > 1e-9:
                    inner[sym] = round(new_sym, 4)
                    summary.setdefault("symbol_changes", []).append(
                        {
                            "strategy": name,
                            "symbol": sym,
                            "win_rate_pct": round(win_rate_pct, 2),
                            "total_pnl": round(total_pnl, 4),
                            "decided_closes": decided,
                            "delta_before": cur_sym,
                            "delta_after": new_sym,
                            "reason": sym_reason,
                        }
                    )
                    logger.info(
                        "[策略成长·品种] %s %s 胜率=%.1f%% 平仓=%d → 子增量 %.4f → %.4f (%s)",
                        name,
                        sym,
                        win_rate_pct,
                        decided,
                        cur_sym,
                        new_sym,
                        sym_reason,
                    )

    state["deltas"] = deltas
    state["symbol_deltas"] = symbol_deltas
    state["meta"]["last_stats"] = {
        k: {"w": v[0], "l": v[1], "pnl": round(v[3], 6)}
        for k, v in stats.items()
    }
    _save_state(spath, state)
    summary["state_path"] = spath
    return summary


def get_deltas_for_strategies(
    state_path: str,
    strategy_names: list[str],
) -> dict[str, float]:
    """启动时从磁盘读取各策略当前门槛增量。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spath = state_path
    if not os.path.isabs(spath):
        spath = os.path.join(root, spath)
    state = _load_state(spath)
    raw = state.get("deltas") or {}
    out: dict[str, float] = {}
    for n in strategy_names:
        if n in raw:
            try:
                out[n] = float(raw[n])
            except (TypeError, ValueError):
                out[n] = 0.0
        else:
            out[n] = 0.0
    return out


def get_symbol_deltas_for_strategies(
    state_path: str,
    strategy_names: list[str],
) -> dict[str, dict[str, float]]:
    """strategy -> { symbol -> delta }，与策略层 deltas 相加后用于打分。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spath = state_path
    if not os.path.isabs(spath):
        spath = os.path.join(root, spath)
    state = _load_state(spath)
    raw = state.get("symbol_deltas") or {}
    out: dict[str, dict[str, float]] = {}
    for n in strategy_names:
        inner = raw.get(n) if isinstance(raw, dict) else None
        if not isinstance(inner, dict):
            out[n] = {}
            continue
        sd: dict[str, float] = {}
        for sym, v in inner.items():
            sk = str(sym).strip().upper()
            if not sk:
                continue
            try:
                sd[sk] = float(v)
            except (TypeError, ValueError):
                continue
        out[n] = sd
    return out


def apply_delta_to_scorer(
    scorer: Any,
    base_entry: float,
    base_strong: float,
    delta: float,
) -> None:
    """把增量写到 MultiFactorScorer（与 profile 基准相加）。"""
    scorer.entry_threshold = base_entry + delta
    scorer.strong_threshold = base_strong + delta


def format_growth_telegram_message(summary: dict[str, Any]) -> str:
    """供 Telegram 推送：策略层与品种层有变更时均可展示。"""
    changes = summary.get("changes") or []
    sym_ch = summary.get("symbol_changes") or []
    if not changes and not sym_ch:
        return ""
    lines = ["📊 策略成长 · 打分门槛已调整", ""]
    for c in changes:
        pf_str = f" PF={c['profit_factor']:.2f}" if "profit_factor" in c else ""
        lines.append(
            f"• {c['strategy']}: 胜率 {c['win_rate_pct']:.1f}%{pf_str} | "
            f"有效平仓 {c['decided_closes']} | PnL≈{c['total_pnl']:.2f} U"
        )
        lines.append(
            f"  增量 {c['delta_before']:+.4f} → {c['delta_after']:+.4f} "
            f"({c['reason']})"
        )
        lines.append("")
    if sym_ch:
        lines.append("— 品种子增量 —")
        for c in sym_ch:
            lines.append(
                f"• {c['strategy']} {c['symbol']}: 胜率 {c['win_rate_pct']:.1f}% | "
                f"平仓 {c['decided_closes']}"
            )
            lines.append(
                f"  子增量 {c['delta_before']:+.4f} → {c['delta_after']:+.4f} "
                f"({c['reason']})"
            )
            lines.append("")
    sp = summary.get("state_path") or ""
    if sp:
        lines.append(f"状态文件: {sp}")
    return "\n".join(lines).strip()[:4090]
