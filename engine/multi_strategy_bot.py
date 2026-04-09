"""多策略并行交易机器人主循环与生命周期。"""
from __future__ import annotations

import os
import signal
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from binance.client import BinanceClient
from binance.config import BinanceConfig
from binance.websocket_client import BinanceWebSocket
from engine.account_reporter import log_hourly_pnl_report, log_today_pnl_summary
from engine.bot_runtime import load_bot_runtime
from engine.data_feed import DataFeed
from engine.exchange_snapshot import log_exchange_snapshot
from engine.logging_bootstrap import get_fapi_trace_path, get_main_logger
from engine.position_coordinator import PositionCoordinator
from engine.strategy_instance import StrategyInstance
from engine.telegram_alerts import (
    TelegramAlertState,
    load_telegram_alerts_config,
    load_telegram_alerts_config_merged,
    maybe_notify_daily_loss,
    notify_ws_edge,
    record_main_loop_exception,
)
from engine.telegram_notifier import load_telegram_notifier
from engine.trade_journal import TradeJournal
from indicators.trend import adx, atr
from risk.correlation import CorrelationManager
from binance.utils import get_precision
from risk.position import position_plan_from_exchange
from strategy.dynamic_tp import (
    first_tier_take_profit_price,
    generate_tp_plan,
    resolve_min_tp1_profit_fee_mult,
)
from strategy.profile import TradingProfile, symbols_universe

logger = get_main_logger()


class MultiStrategyBot:
    """多策略并行交易机器人"""

    def __init__(self, config: BinanceConfig, profiles: list[TradingProfile]) -> None:
        total_capital = sum(p.capital for p in profiles)
        logger.info("=" * 60)
        logger.info("  币安 U 本位合约自动交易系统 v2.0")
        logger.info(
            "  测试网: %s | 策略数: %d | 总资金: %.0fU",
            config.testnet,
            len(profiles),
            total_capital,
        )
        for p in profiles:
            logger.info("  → %s", p)
        logger.info("=" * 60)
        logger.info(
            "U 本位 FAPI 全量请求/响应日志: %s（与 trading.log 分离，避免刷屏）",
            get_fapi_trace_path(),
        )

        self.config = config
        self.profiles = profiles
        self._all_symbols = symbols_universe(profiles)
        if not self._all_symbols:
            raise ValueError(
                "未解析到任何交易合约（profiles 中均无有效 symbols/bind_symbol）。"
                "请配置 PostgreSQL symbol_strategy_bindings 与策略模板。"
            )
        self._running = False
        self._embedded = False
        self._telegram_cmd_stop = threading.Event()
        self._telegram_cmd_thread: threading.Thread | None = None
        self._telegram_poll_lock_acquired = False

        mk = getattr(config, "mainnet_api_key", "") or ""
        ms = getattr(config, "mainnet_secret_key", "") or ""
        if (
            config.testnet
            and mk
            and ms
            and not getattr(config, "extra_data_from_mainnet", False)
        ):
            logger.warning(
                "已填写 mainnet_api_key/mainnet_secret_key，但 extra_data_from_mainnet=false，"
                "增强数据仍走测试网 REST，结构/情绪多为空；请在环境变量设 BINANCE_EXTRA_DATA_MAINNET=true",
            )

        self.client = BinanceClient(config)
        self.ws = BinanceWebSocket(config)

        all_intervals = sorted(set(iv for p in profiles for iv in p.intervals))
        logger.info("合并时间周期: %s", all_intervals)
        logger.info("交易合约列表: %s", self._all_symbols)

        market_client: BinanceClient = self.client
        if config.testnet and getattr(config, "extra_data_from_mainnet", True):
            market_client = BinanceClient(
                config,
                rest_url=BinanceConfig.LIVE_REST_URL,
                api_key=config.mainnet_api_key,
                secret_key=config.mainnet_secret_key,
            )
            logger.info(
                "增强数据使用主网 REST + mainnet_api_key: %s",
                BinanceConfig.LIVE_REST_URL,
            )

        self.data_feed = DataFeed(
            self.client,
            self.ws,
            symbols=self._all_symbols,
            intervals=all_intervals,
            market_client=market_client,
        )

        self.coordinator = PositionCoordinator()

        self._project_root = str(Path(__file__).resolve().parent.parent)
        _journal_path = os.path.join(self._project_root, "data", "trades_journal.csv")
        self.trade_journal = TradeJournal(_journal_path)
        logger.info(
            "交易流水: 主存储 PostgreSQL (trading_web.trade_journal_events)；"
            "CSV 备份=%s",
            _journal_path if self.trade_journal.write_csv else "关闭",
        )
        logger.info(
            "跑一段时间后可用下列命令按策略统计（默认读 PostgreSQL，需 DATABASE_URL）: "
            "python3 examples/analyze_journal.py"
        )

        self.telegram = load_telegram_notifier()
        self._alert_cfg = load_telegram_alerts_config()
        self._alert_state = TelegramAlertState()
        self._alert_state.prev_ws_ok = True

        self.correlation_manager = CorrelationManager()

        self.strategies: list[StrategyInstance] = []
        for p in profiles:
            inst = StrategyInstance(
                p,
                self.client,
                self.data_feed,
                self.coordinator,
                trade_journal=self.trade_journal,
                telegram=self.telegram,
                correlation_manager=self.correlation_manager,
            )
            self.strategies.append(inst)

        self._last_runtime_refresh_ts = 0.0
        self._last_profile_reload_ts = 0.0
        self._profile_hot_reload_sec = 120
        self._refresh_runtime_configs_from_db()
        self._last_growth_ts = time.time()
        self._last_db_adaptive_ts = time.time()
        self._last_market_context_ts = 0.0
        self._last_metric_snapshot_ts = 0.0
        self._last_market_regime_ts = time.time()
        if self.growth_cfg.enabled:
            logger.info(
                "[策略成长] 已启用：按 %s 间隔根据本地流水微调门槛（不改 yaml 原文）",
                self.growth_cfg.interval_sec,
            )
            self._apply_growth_deltas_from_disk()
        else:
            logger.info(
                "[策略成长] 未启用（运行时配置 trading_runtime_settings.strategy_growth.enabled）"
            )

        if self._db_adaptive_cfg.enabled:
            logger.info(
                "[DB自适应] 已启用：每 %s 秒用流水微调 PostgreSQL 绑定 extra_params",
                self._db_adaptive_cfg.interval_sec,
            )
        else:
            logger.info(
                "[DB自适应] 未启用（db_strategy_adaptive.enabled: true 且库内策略时生效）"
            )

        if self._market_regime_cfg.enabled:
            logger.info(
                "[行情分桶] 已启用：每 %s 秒按 ATR 分位/ADX 写回 extra_params 并触发热重载",
                self._market_regime_cfg.interval_sec,
            )
        else:
            logger.info(
                "[行情分桶] 未启用（market_regime_adaptive.enabled: true 可写库锚点）"
            )

    def _refresh_runtime_configs_from_db(self) -> None:
        """从 PostgreSQL 读取运行时配置（自适应间隔、策略成长、热重载秒数）。"""
        from strategy.db_adaptive import DbAdaptiveConfig
        from strategy.market_regime_adaptive import MarketRegimeAdaptiveConfig
        from strategy.strategy_growth import GrowthConfig

        try:
            from web.database import SessionLocal
            from web.services.runtime_settings_service import (
                get_effective_db_adaptive,
                get_effective_market_regime_adaptive,
                get_effective_strategy_growth,
                get_merged_config,
                get_profile_hot_reload_sec,
            )

            with SessionLocal() as db:
                self._db_adaptive_cfg = get_effective_db_adaptive(db)
                self.growth_cfg = get_effective_strategy_growth(db)
                self._market_regime_cfg = get_effective_market_regime_adaptive(db)
                self._profile_hot_reload_sec = get_profile_hot_reload_sec(db)
                merged = get_merged_config(db)
                tg = merged.get("telegram") or {}
                n = tg.get("notify")
                if isinstance(n, dict) and self.telegram is not None:
                    self.telegram.set_notify(dict(n))
                self._alert_cfg = load_telegram_alerts_config_merged(tg)
        except Exception as e:
            logger.debug("运行时配置回退默认值（无库或失败）: %s", e)
            self._db_adaptive_cfg = DbAdaptiveConfig.from_yaml_dict({})
            self.growth_cfg = GrowthConfig.from_yaml_dict({})
            self._profile_hot_reload_sec = 120
            self._market_regime_cfg = MarketRegimeAdaptiveConfig()

    def _maybe_refresh_runtime_configs_from_db(self) -> None:
        now = time.time()
        if now - self._last_runtime_refresh_ts < 30.0:
            return
        self._last_runtime_refresh_ts = now
        self._refresh_runtime_configs_from_db()

    def _maybe_hot_reload_profiles_from_db(self, *, force: bool = False) -> None:
        """周期性从 PostgreSQL 重载各合约合并后的 TradingProfile 并 apply_profile。

        支持策略数量变化：自动新增/移除实例，无需全量重启。
        ``force=True``：跳过间隔（在 DB 自适应 / 行情分桶刚写入后立刻拉最新锚点）。
        """
        if not force and self._profile_hot_reload_sec <= 0:
            return
        now = time.time()
        if not force and (
            now - self._last_profile_reload_ts < float(self._profile_hot_reload_sec)
        ):
            return
        self._last_profile_reload_ts = now
        try:
            _, new_profiles = load_bot_runtime()
        except Exception as e:
            logger.warning("[热重载] load_bot_runtime 失败: %s", e)
            return

        new_sym_map: dict[str, TradingProfile] = {
            p.bind_symbol: p for p in new_profiles if getattr(p, "bind_symbol", None)
        }
        old_sym_map: dict[str, StrategyInstance] = {
            inst.profile.bind_symbol: inst
            for inst in self.strategies
            if inst.profile.bind_symbol
        }

        removed = set(old_sym_map) - set(new_sym_map)
        added = set(new_sym_map) - set(old_sym_map)
        kept = set(old_sym_map) & set(new_sym_map)

        for sym in removed:
            self._remove_strategy_instance(sym)

        for sym in added:
            self._add_strategy_instance(new_sym_map[sym])

        for sym in kept:
            old_sym_map[sym].apply_profile(new_sym_map[sym])

        if self.growth_cfg.enabled:
            self._apply_growth_deltas_from_disk()

        parts: list[str] = []
        if added:
            parts.append(f"+{','.join(sorted(added))}")
        if removed:
            parts.append(f"-{','.join(sorted(removed))}")
        if kept:
            parts.append(f"更新{len(kept)}个")
        logger.info("[热重载] 已从 PostgreSQL 刷新: %s", " ".join(parts) if parts else "无变化")

    # ------------------------------------------------------------------
    # 单实例增/删/暂停
    # ------------------------------------------------------------------

    def _add_strategy_instance(self, profile: TradingProfile) -> StrategyInstance:
        """运行时新增一个合约策略实例。"""
        sym = profile.bind_symbol
        for iv in profile.intervals:
            key = f"{sym}_{iv}"
            if key not in self.data_feed.buffers:
                self.data_feed.add_symbol_interval(sym, iv)
        inst = StrategyInstance(
            profile,
            self.client,
            self.data_feed,
            self.coordinator,
            trade_journal=self.trade_journal,
            telegram=self.telegram,
            correlation_manager=self.correlation_manager,
        )
        self.strategies.append(inst)
        if sym not in self._all_symbols:
            self._all_symbols.append(sym)
        logger.info("[热增] 新增策略实例: %s (%s)", sym, profile.name)
        return inst

    def _remove_strategy_instance(self, symbol: str) -> None:
        """运行时移除一个合约策略实例并释放锁。"""
        inst = next((i for i in self.strategies if i.profile.bind_symbol == symbol), None)
        if inst is None:
            return
        self.coordinator.release(symbol, position_side="LONG")
        self.coordinator.release(symbol, position_side="SHORT")
        self.strategies.remove(inst)
        logger.info("[热删] 移除策略实例: %s", symbol)

    def pause_symbol(self, symbol: str) -> bool:
        """暂停指定合约的扫描（不平仓、不撤单、不移除实例）。"""
        inst = self.get_instance(symbol)
        if inst is None:
            return False
        inst.paused = True
        logger.info("[暂停] %s 已暂停扫描", symbol)
        return True

    def resume_symbol(self, symbol: str) -> bool:
        """恢复指定合约的扫描。"""
        inst = self.get_instance(symbol)
        if inst is None:
            return False
        inst.paused = False
        logger.info("[恢复] %s 已恢复扫描", symbol)
        return True

    def get_instance(self, symbol: str) -> StrategyInstance | None:
        return next((i for i in self.strategies if i.profile.bind_symbol == symbol), None)

    def list_instances_status(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for inst in self.strategies:
            sym = inst.profile.bind_symbol or "?"
            out.append({
                "symbol": sym,
                "strategy": inst.profile.name,
                "style": inst.profile.strategy_style,
                "paused": getattr(inst, "paused", False),
                "scan_interval": inst.profile.scan_interval,
                "last_scan_ago": round(time.time() - inst._last_scan, 1),
            })
        return out

    def _apply_growth_deltas_from_disk(self) -> None:
        """从磁盘状态把门槛增量应用到各策略的 MultiFactorScorer。"""
        from strategy.strategy_growth import (
            apply_delta_to_scorer,
            get_deltas_for_strategies,
            get_symbol_deltas_for_strategies,
        )

        if not self.growth_cfg.enabled:
            return
        names = [inst.profile.name for inst in self.strategies]
        deltas = get_deltas_for_strategies(self.growth_cfg.state_path, names)
        sym_by = get_symbol_deltas_for_strategies(self.growth_cfg.state_path, names)
        for inst in self.strategies:
            d = deltas.get(inst.profile.name, 0.0)
            inst._growth_strat_delta = float(d)
            inst._growth_symbol_deltas = sym_by.get(inst.profile.name, {})
            apply_delta_to_scorer(
                inst.scorer,
                inst.profile.entry_threshold,
                inst.profile.strong_threshold,
                d,
            )
            inst.logger.info(
                "%s 打分门槛 基准 entry=%.2f strong=%.2f → 成长增量 %+.4f → 当前 entry=%.2f strong=%.2f",
                inst.tag,
                inst.profile.entry_threshold,
                inst.profile.strong_threshold,
                d,
                inst.scorer.entry_threshold,
                inst.scorer.strong_threshold,
            )

    def _maybe_run_strategy_growth(self) -> None:
        """主循环中定时：重算流水统计并可能更新门槛增量。"""
        from strategy.strategy_growth import run_growth_tick

        if not self.growth_cfg.enabled:
            return
        now = time.time()
        if now - self._last_growth_ts < self.growth_cfg.interval_sec:
            return
        self._last_growth_ts = now
        names = [p.name for p in self.profiles]
        try:
            summary = run_growth_tick(self.growth_cfg, names)
            self._apply_growth_deltas_from_disk()
            has_ch = bool(summary.get("changes"))
            has_sym = bool(summary.get("symbol_changes"))
            if has_ch or has_sym:
                logger.info(
                    "[策略成长] 本轮调整 策略层 %d 项 · 品种层 %d 项",
                    len(summary.get("changes") or []),
                    len(summary.get("symbol_changes") or []),
                )
                if getattr(self.growth_cfg, "telegram_on_adjust", True):
                    from strategy.strategy_growth import format_growth_telegram_message

                    msg = format_growth_telegram_message(summary)
                    if msg and self.telegram is not None:
                        if self.telegram.send(msg):
                            logger.info("[策略成长] 已发送 Telegram 通知")
                try:
                    from llm.market_context_log import append_strategy_growth_tick_line
                    from llm.settings import get_market_context_log_config

                    on, path, _, testnet_only = get_market_context_log_config(
                        self._project_root
                    )
                    if on and path and (not testnet_only or bool(self.config.testnet)):
                        append_strategy_growth_tick_line(path, self, summary)
                        logger.info(
                            "[行情策略快照] 已附加 strategy_growth_tick（regime_tag）→ %s",
                            path,
                        )
                except Exception as e:
                    logger.debug("[行情策略快照] strategy_growth_tick 写入失败: %s", e)
        except Exception as e:
            logger.warning("[策略成长] 本轮执行失败: %s", e)

    def _maybe_record_strategy_metric_snapshots(self) -> None:
        """将各策略近 24h/7d 聚合写入 strategy_metric_snapshots（默认 1h 一次）。"""
        try:
            sec = float(os.environ.get("STRATEGY_METRICS_SNAPSHOT_INTERVAL_SEC", "3600"))
        except ValueError:
            sec = 3600.0
        if sec <= 0:
            return
        now = time.time()
        if now - self._last_metric_snapshot_ts < sec:
            return
        self._last_metric_snapshot_ts = now
        try:
            from web.database import SessionLocal
            from web.services.strategy_metric_snapshot_service import (
                record_periodic_snapshots,
            )

            names = [p.name for p in self.profiles]
            with SessionLocal() as db:
                n = record_periodic_snapshots(
                    db,
                    trading_root=self._project_root,
                    testnet=bool(self.config.testnet),
                    strategy_names=names,
                )
                if n:
                    logger.info("[策略指标快照] 已写入 PostgreSQL %d 行", n)
        except Exception as e:
            logger.debug("[策略指标快照] 跳过: %s", e)

    def _maybe_run_db_adaptive(self) -> bool:
        """按流水微调 PostgreSQL 绑定 extra_params（规则式，非 ML）。有写入时返回 True。"""
        if not self._db_adaptive_cfg.enabled:
            return False
        now = time.time()
        if now - self._last_db_adaptive_ts < self._db_adaptive_cfg.interval_sec:
            return False
        self._last_db_adaptive_ts = now
        from strategy.db_adaptive import format_db_adaptive_telegram, run_db_adaptive_tick

        try:
            summary = run_db_adaptive_tick(
                self._project_root,
                self._db_adaptive_cfg,
                embedded=self._embedded,
            )
            if summary.get("changes"):
                logger.info(
                    "[DB自适应] 本轮更新 %d 个合约绑定",
                    len(summary["changes"]),
                )
                if (
                    getattr(self._db_adaptive_cfg, "telegram_on_adjust", False)
                    and self.telegram is not None
                ):
                    msg = format_db_adaptive_telegram(summary)
                    if msg:
                        self.telegram.send(msg[:4000])
            if summary.get("standalone_hint"):
                logger.info(summary["standalone_hint"])
            return bool(summary.get("changes"))
        except Exception as e:
            logger.warning("[DB自适应] 本轮执行失败: %s", e)
            return False

    def _maybe_run_market_regime_adaptive(self) -> bool:
        """ATR 分位 / ADX 分桶变化时写回 extra_params。有写入时返回 True。"""
        cfg = self._market_regime_cfg
        if not cfg.enabled:
            return False
        now = time.time()
        if now - self._last_market_regime_ts < cfg.interval_sec:
            return False
        self._last_market_regime_ts = now
        from strategy.market_regime_adaptive import (
            format_market_regime_telegram,
            run_market_regime_adaptive_tick,
        )

        prof_by_sym = {
            inst.profile.bind_symbol: inst.profile
            for inst in self.strategies
            if getattr(inst.profile, "bind_symbol", None)
        }
        if not prof_by_sym:
            return False
        try:
            summary = run_market_regime_adaptive_tick(
                cfg,
                get_buffer=lambda s, iv: self.data_feed.get_buffer(s, iv),
                get_profiles_by_symbol=prof_by_sym,
            )
            if summary.get("changes"):
                logger.info(
                    "[行情分桶] 本轮更新 %d 个合约绑定",
                    len(summary["changes"]),
                )
                if (
                    getattr(cfg, "telegram_on_adjust", False)
                    and self.telegram is not None
                ):
                    msg = format_market_regime_telegram(summary)
                    if msg:
                        self.telegram.send(msg[:4000])
            return bool(summary.get("changes"))
        except Exception as e:
            logger.warning("[行情分桶] 本轮执行失败: %s", e)
            return False

    def _sync_profiles_from_db_after_adaptive(self) -> None:
        """先行情分桶（波动结构）、再流水自适应（盈亏反馈），后者覆盖同名锚点；任一侧写库则强制热重载。"""
        mr_ch = self._maybe_run_market_regime_adaptive()
        db_ch = self._maybe_run_db_adaptive()
        self._maybe_hot_reload_profiles_from_db(force=bool(db_ch or mr_ch))

    def _maybe_append_market_strategy_context(self, now: float) -> None:
        """按 llm.market_context_log 间隔写入行情+策略参数 NDJSON（供大模型离线训练与复盘关联）。"""
        try:
            from llm.market_context_log import (
                append_market_context_line,
                build_market_strategy_context_record,
            )
            from llm.settings import get_market_context_log_config
        except Exception as e:
            logger.debug("[行情策略快照] 模块不可用: %s", e)
            return
        on, path, interval, testnet_only = get_market_context_log_config(self._project_root)
        if not on or not path:
            return
        if testnet_only and not bool(self.config.testnet):
            return
        if now - self._last_market_context_ts < float(interval):
            return
        self._last_market_context_ts = now
        try:
            rec = build_market_strategy_context_record(self)
            append_market_context_line(path, rec)
            logger.info("[行情策略快照] 已写入 → %s", path)
        except Exception as e:
            logger.warning("[行情策略快照] 采集或写入失败: %s", e)

    def _telegram_command_context(self) -> dict[str, Any]:
        return {
            "testnet": bool(self.config.testnet),
            "strategy_names": [p.strategy_key for p in self.profiles],
            "get_occupied": lambda: dict(self.coordinator.occupied_symbols),
            "journal_path": self.trade_journal.journal_uri,
            "project_root": self._project_root,
        }

    def _maybe_start_telegram_commands(self) -> None:
        tg = self.telegram
        if tg is None or not getattr(tg, "commands_enabled", False):
            return
        if not tg.enabled:
            logger.warning(
                "Telegram 指令已开启但成交通知未启用（缺少 token/chat），跳过指令轮询",
            )
            return

        old_thread = self._telegram_cmd_thread
        if old_thread is not None and old_thread.is_alive():
            self._telegram_cmd_stop.set()
            old_thread.join(timeout=40)
            if old_thread.is_alive():
                logger.warning("旧 Telegram 轮询线程 %s 未能及时退出", old_thread.name)

        from engine.telegram_commands import (
            acquire_telegram_poll_lock,
            release_telegram_poll_lock,
            telegram_command_loop,
        )

        if not acquire_telegram_poll_lock(self._project_root):
            logger.warning(
                "未获取 Telegram getUpdates 排他锁（见 data/telegram_getupdates_poll.lock）："
                "已有其他进程在轮询（请勿重复启动多套控制台/机器人进程）。"
                "本进程不启动指令线程，避免重复回复与 HTTP 409。请只保留一处交易进程。",
            )
            return

        stop_event = threading.Event()
        self._telegram_cmd_stop = stop_event
        self._telegram_cmd_thread = threading.Thread(
            target=telegram_command_loop,
            kwargs={
                "bot_token": tg.bot_token,
                "chat_id": tg.chat_id,
                "client": self.client,
                "notifier": tg,
                "stop_event": stop_event,
                "context": self._telegram_command_context(),
            },
            name="telegram-commands",
            daemon=True,
        )
        try:
            self._telegram_cmd_thread.start()
        except Exception:
            release_telegram_poll_lock()
            raise
        self._telegram_poll_lock_acquired = True
        logger.info("Telegram 指令轮询已启动，向 Bot 发 /help 查看命令")

    def _strategy_instance_for_symbol(
        self, symbol: str
    ) -> StrategyInstance | None:
        """按 bind_symbol 找到实例（按合约选策略模式）。"""
        for inst in self.strategies:
            if getattr(inst.profile, "bind_symbol", None) == symbol:
                return inst
        return None

    def _strategy_instance_for_orphan(self) -> StrategyInstance:
        """孤儿持仓默认挂到 scalp（若存在），否则第一个策略。"""
        for inst in self.strategies:
            if inst.profile.name == "scalp":
                return inst
        return self.strategies[0]

    def reconcile_exchange_positions(self) -> None:
        """
        交易所有持仓但任一执行器未跟踪 → 视为孤儿（限价延迟成交/外部单/重启），
        纳入跟踪并补挂 SL/TP；与「打分 WAIT 却有仓」现象一致时可消除盲区。

        采纳时在 ``adopt_exchange_position`` 内判断：若交易所已有与计划价接近的 SL/TP 则不再撤挂；
        仅在需要补挂时按方向撤销本腿条件单，避免双向持仓下误撤另一腿。
        """
        try:
            raw = self.client.get_positions()
        except Exception as e:
            logger.error("[对账] get_positions 失败: %s", e)
            return

        from utils.pos_key import pos_key as _pk

        tracked: set[str] = set()
        for inst in self.strategies:
            tracked.update(inst.executor.active_position_keys)

        orphans: list[tuple[str, str, dict]] = []
        for pos in raw:
            amt = float(pos.get("positionAmt", 0))
            if abs(amt) < 1e-12:
                continue
            sym = pos.get("symbol")
            if not sym or sym not in self._all_symbols:
                continue

            ps_raw = pos.get("positionSide", "BOTH")
            if ps_raw == "LONG":
                direction = "LONG"
            elif ps_raw == "SHORT":
                direction = "SHORT"
            else:
                direction = "LONG" if amt > 0 else "SHORT"

            if _pk(sym, direction) in tracked:
                continue
            orphans.append((sym, direction, pos))

        if not orphans:
            return

        for sym, direction, pos in orphans:
            inst = self._strategy_instance_for_symbol(
                sym
            ) or self._strategy_instance_for_orphan()
            profile = inst.profile
            entry = float(pos.get("entryPrice", 0))
            qty = abs(float(pos.get("positionAmt", 0)))
            lev = int(float(pos.get("leverage", profile.leverage_max)))
            lev = max(1, min(lev, profile.leverage_max))

            buf = inst.data_feed.get_buffer(sym, profile.main_interval)
            if not buf or buf.size < 15:
                logger.warning(
                    "[对账] %s 有持仓但 K 线不足，无法采纳 (need main=%s bars)",
                    sym,
                    profile.main_interval,
                )
                continue

            atr_val = atr(buf.highs, buf.lows, buf.closes, 14)
            if atr_val is None:
                logger.warning("[对账] %s ATR 不可用，跳过采纳", sym)
                continue

            adx_val: float | None = None
            adx_result = adx(buf.highs, buf.lows, buf.closes, 14)
            if adx_result:
                adx_val = float(adx_result[0])

            ep = entry if entry > 0 else 1.0
            atr_pct = (atr_val / ep) if atr_val > 0 else 0.015
            atr_pctile = min(100.0, max(0.0, (atr_val / ep) / 0.04 * 100))
            fee_mult = resolve_min_tp1_profit_fee_mult(
                float(profile.min_tp1_profit_fee_mult),
                strategy_style=getattr(profile, "strategy_style", "swing"),
                symbol=sym,
                atr_pct=atr_pct,
                adx_val=adx_val,
                enabled=getattr(profile, "dynamic_min_tp1_fee_mult", True),
            )
            tp_plan = generate_tp_plan(
                adx_val=adx_val,
                atr_pctile=atr_pctile,
                signal_score=float(inst.scorer.entry_threshold),
                signal_is_strong=False,
                entry_threshold=inst.scorer.entry_threshold,
                strong_threshold=inst.scorer.strong_threshold,
                base_sl_atr_mult=profile.stop_loss_atr_mult,
                base_tp_ratio=profile.tp_ratio,
                atr_value=atr_val,
                entry_price=entry,
                symbol=sym,
                strategy_style=getattr(profile, "strategy_style", "swing"),
                fee_round_trip_pct=profile.fee_assume_round_trip_pct,
                min_tp1_profit_fee_mult=fee_mult,
                dca_max_adds=profile.averaging_max_adds if profile.use_position_averaging else 0,
                dca_trigger_atr_mult=profile.averaging_trigger_atr_mult,
                position_scale=1.0,
                averaging_layers=0,
                unrealized_pnl_pct=None,
            )
            sl_mult = tp_plan.sl_atr_mult
            tp_ratio = tp_plan.effective_tp_ratio
            logger.info(
                "[对账] %s 动态 SL/TP: SL×%.3f tp_ratio=%.3f (%s %d档)",
                sym, sl_mult, tp_ratio, tp_plan.market_state, len(tp_plan.levels),
            )

            plan = position_plan_from_exchange(
                sym,
                direction,
                entry,
                qty,
                lev,
                atr_val,
                sl_mult,
                tp_ratio,
                tp_plan.effective_tp1_frac,
            )
            if getattr(profile, "dynamic_tp_levels_enabled", True):
                plan.tp_plan = tp_plan
                ftp = first_tier_take_profit_price(
                    plan.entry_price,
                    plan.stop_loss_price,
                    direction,
                    tp_plan,
                )
                if ftp is not None:
                    pe = int(get_precision(sym).get("price", 2))
                    plan.take_profit_price = round(float(ftp), pe)
                plan.tp1_close_fraction = tp_plan.effective_tp1_frac
            else:
                plan.tp_plan = None

            logger.warning(
                "[对账] 检测到孤儿持仓: %s %s qty=%.4f entry=%.2f — 纳入 [%s] 并补挂 SL/TP",
                sym,
                direction,
                qty,
                entry,
                profile.strategy_key,
            )
            ok = inst.executor.adopt_exchange_position(
                plan,
                atr_val,
                strategy_name=profile.strategy_key,
            )
            if ok:
                self.coordinator.occupy(sym, profile.strategy_key, position_side=direction)
                tracked.add(_pk(sym, direction))

    def ensure_sl_tp_all_tracked(self) -> None:
        """对已跟踪的每个持仓强制检查并补挂缺失的 SL/TP（不依赖扫描周期）。"""
        for inst in self.strategies:
            for pk in list(inst.executor.active_position_keys):
                try:
                    inst.executor.ensure_sl_tp_orders(pk)
                except Exception as e:
                    logger.warning("[止盈止损检查] %s ensure_sl_tp 异常: %s", pk, e)

    def start(self, embedded: bool = False) -> None:
        """启动主循环。embedded=True 时不注册 SIGINT/SIGTERM（供 Web 同进程内嵌）。"""
        self._embedded = embedded
        self._running = True
        self._start_ts = time.time()
        if not embedded:
            signal.signal(signal.SIGINT, self._handle_shutdown)
            signal.signal(signal.SIGTERM, self._handle_shutdown)

        logger.info("[1/7] 初始化交易对设置...")
        self._initialize_symbols()

        logger.info("[2/7] 同步账户余额...")
        self._sync_balance()

        logger.info("[3/7] 加载历史 K 线数据...")
        self.data_feed.load_history(limit=200)

        logger.info("[4/7] 注册 K 线闭合回调...")
        self.data_feed.on_kline_close(self._on_kline_close)

        logger.info("[5/7] 订阅实时数据流...")
        self.data_feed.subscribe_realtime()
        self.data_feed.subscribe_liquidations()
        self.ws.connect_market()

        logger.info("[6/7] 拉取增强数据（市场结构+情绪）...")
        self.data_feed.fetch_all_extra_data()

        logger.info("[7/7] 启动检查: 交易所持仓与挂单")
        log_exchange_snapshot(self.client, tag="[启动检查]")
        self.reconcile_exchange_positions()
        self.ensure_sl_tp_all_tracked()

        logger.info("系统启动完成，进入主循环")
        self._maybe_start_telegram_commands()
        try:
            from llm.daily_lora_scheduler import try_start_daily_lora_background

            try_start_daily_lora_background(self._project_root)
        except Exception as e:
            logger.warning("启动每日 LoRA 定时任务失败: %s", e)
        self._main_loop()

    def _initialize_symbols(self) -> None:
        max_leverage = max(p.leverage_max for p in self.profiles)
        for symbol in self._all_symbols:
            try:
                self.client.set_margin_type(symbol, "CROSSED")
                self.client.set_leverage(symbol, max_leverage)
                logger.info("初始化 %s: 全仓, 杠杆=%dx", symbol, max_leverage)
            except Exception as e:
                logger.error("初始化 %s 失败: %s", symbol, e)

    def _sync_balance(self) -> None:
        try:
            balance = self.client.get_usdt_balance()
            if balance > 0:
                logger.info("账户总余额: %.2f USDT", balance)
            else:
                logger.warning("余额为 0，使用配置资金")
        except Exception as e:
            logger.error("同步余额失败: %s", e)

    def _on_kline_close(self, symbol: str, interval: str) -> None:
        logger.debug("K线闭合: %s %s", symbol, interval)

    def _main_loop(self) -> None:
        status_interval = 300
        balance_sync_interval = 3600
        extra_data_interval = 300
        pnl_api_interval = 600
        hourly_pnl_interval = 3600
        snapshot_interval = 60
        last_status = time.time()
        last_balance_sync = time.time()
        last_extra_data = time.time()
        last_pnl_api = time.time()
        last_hourly_pnl = time.time()
        last_snapshot = time.time()

        for inst in self.strategies:
            inst._last_scan = time.time()
            inst.scan_all()

        while self._running:
            try:
                now = time.time()

                for inst in list(self.strategies):
                    if getattr(inst, "paused", False):
                        continue
                    if now - inst._last_scan >= inst.profile.scan_interval:
                        inst.scan_all()
                        inst._last_scan = now

                if now - last_extra_data >= extra_data_interval:
                    self.data_feed.fetch_all_extra_data()
                    last_extra_data = now

                if now - last_status >= status_interval:
                    for inst in self.strategies:
                        inst.monitor.print_status()
                        inst.print_status()
                    occupied = self.coordinator.occupied_symbols
                    if occupied:
                        logger.info("持仓分配: %s", occupied)
                    last_status = now

                if now - last_balance_sync >= balance_sync_interval:
                    self._sync_balance()
                    last_balance_sync = now

                if now - last_pnl_api >= pnl_api_interval:
                    net_today = log_today_pnl_summary(self.client, tag="[API盯盘]")
                    last_pnl_api = now
                    utc_d = datetime.now(timezone.utc).date().isoformat()
                    maybe_notify_daily_loss(
                        self.telegram,
                        self._alert_cfg,
                        self._alert_state,
                        net_today,
                        utc_d,
                    )

                if now - last_hourly_pnl >= hourly_pnl_interval:
                    log_hourly_pnl_report(
                        self.client,
                        telegram=self.telegram,
                        tag="[盈亏汇报]",
                    )
                    last_hourly_pnl = now

                if now - last_snapshot >= snapshot_interval:
                    log_exchange_snapshot(self.client, tag="[周期快照]")
                    self.reconcile_exchange_positions()
                    self.ensure_sl_tp_all_tracked()
                    last_snapshot = now

                self._maybe_refresh_runtime_configs_from_db()
                self._sync_profiles_from_db_after_adaptive()
                self._maybe_run_strategy_growth()
                self._maybe_record_strategy_metric_snapshots()
                self._maybe_append_market_strategy_context(now)

                if not self.ws.is_market_connected:
                    logger.warning("行情流断开，尝试重连...")
                    self.ws.connect_market()

                notify_ws_edge(
                    self.telegram,
                    self._alert_cfg,
                    self._alert_state,
                    self.ws.is_market_connected,
                )

                time.sleep(1)

            except Exception as e:
                logger.error("主循环异常: %s", e)
                record_main_loop_exception(
                    self.telegram,
                    self._alert_cfg,
                    self._alert_state,
                )
                time.sleep(5)

    def stop(self) -> None:
        """软停止：不退出进程（嵌入式 / API 调用）。"""
        logger.info("正在停止交易机器人...")
        self._running = False

        self._telegram_cmd_stop.set()
        if self._telegram_cmd_thread is not None and self._telegram_cmd_thread.is_alive():
            if self._telegram_cmd_thread is threading.current_thread():
                logger.info("stop() 在 Telegram 指令线程内触发，跳过自 join，等待线程自行退出")
            else:
                self._telegram_cmd_thread.join(timeout=40)

        if getattr(self, "_telegram_poll_lock_acquired", False):
            from engine.telegram_commands import release_telegram_poll_lock

            release_telegram_poll_lock()
            self._telegram_poll_lock_acquired = False

        logger.info("关闭 WebSocket...")
        try:
            self.ws.close()
        except Exception as e:
            logger.warning("关闭 WebSocket 异常: %s", e)

        logger.info("打印最终状态...")
        try:
            for inst in self.strategies:
                inst.monitor.print_status()
            log_exchange_snapshot(self.client, tag="[退出检查]")
        except Exception as e:
            logger.warning("退出检查异常: %s", e)

        logger.info("交易机器人已停止")

    def _handle_shutdown(self, signum: Any, frame: Any) -> None:
        logger.info("收到停止信号，正在关闭...")
        self.stop()
        if not self._embedded:
            logger.info("系统已安全关闭")
            sys.exit(0)
