"""SQLAlchemy 模型（schema trading_web）。"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from web.database import SCHEMA, Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StrategyTemplate(Base):
    """
    策略模板：swing / scalp 的**业务参数唯一持久化位置**（与 ``strategy.profile.STRATEGY_CONFIG_KEYS`` 对齐）。
    ``params`` 为 JSONB，与旧版 ``config.yaml`` 的 ``strategies.swing|scalp`` 键对齐；运行时仅从数据库加载，勿与 YAML 双源维护。
    """

    __tablename__ = "strategy_templates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    base_kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    bindings: Mapped[list[SymbolStrategyBinding]] = relationship(
        "SymbolStrategyBinding", back_populates="template", cascade="all, delete-orphan"
    )


class SymbolStrategyBinding(Base):
    """交易对绑定：选择模板 + 分配资金（USDT），可附加 extra_params 覆盖模板字段。"""

    __tablename__ = "symbol_strategy_bindings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    template_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(f"{SCHEMA}.strategy_templates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    capital_usdt: Mapped[float] = mapped_column(Numeric(24, 8), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    extra_params: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    template: Mapped[StrategyTemplate] = relationship("StrategyTemplate", back_populates="bindings")


class LoraTrainingSample(Base):
    """LoRA 训练样本：与 data/lora/*.jsonl 单行结构一致，便于从 DB 导出再训练。"""

    __tablename__ = "lora_training_samples"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    source: Mapped[str] = mapped_column(String(32), default="chat", index=True)
    sample: Mapped[dict] = mapped_column(JSONB, nullable=False)


class TradeJournalEvent(Base):
    __tablename__ = "trade_journal_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    event: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    qty: Mapped[str] = mapped_column(String(48), nullable=False)
    pnl_usdt_est: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    source_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LlmConversation(Base):
    __tablename__ = "llm_conversations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), default="新对话")
    model: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    messages: Mapped[list[LlmMessage]] = relationship(
        "LlmMessage", back_populates="conversation", cascade="all, delete-orphan"
    )


class LlmMessage(Base):
    __tablename__ = "llm_messages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(f"{SCHEMA}.llm_conversations.id", ondelete="CASCADE"),
        index=True,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    conversation: Mapped[LlmConversation] = relationship("LlmConversation", back_populates="messages")


class SyncState(Base):
    __tablename__ = "sync_state"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class TradingRuntimeSettings(Base):
    """
    单行运行时配置（与 YAML 合并：库内键覆盖文件）。
    含 db_strategy_adaptive、market_regime_adaptive、strategy_growth、profile_hot_reload_sec、llm_adaptive 等 JSON。
    """

    __tablename__ = "trading_runtime_settings"

    singleton_key: Mapped[str] = mapped_column(String(16), primary_key=True, default="default")
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ExchangeAccountSnapshot(Base):
    __tablename__ = "exchange_account_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    testnet: Mapped[bool] = mapped_column(Boolean, default=True)
    usdt_wallet_balance: Mapped[str | None] = mapped_column(String(32), nullable=True)
    raw_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class DailyPerformanceSummary(Base):
    __tablename__ = "daily_performance_summary"

    date_utc: Mapped[date] = mapped_column(Date, primary_key=True)
    strategy: Mapped[str] = mapped_column(String(64), primary_key=True)
    closes: Mapped[int] = mapped_column(BigInteger, default=0)
    wins: Mapped[int] = mapped_column(BigInteger, default=0)
    losses: Mapped[int] = mapped_column(BigInteger, default=0)
    total_pnl: Mapped[str] = mapped_column(String(32), default="0")


class StrategyMetricSnapshot(Base):
    """
    策略级绩效快照（按时间窗聚合 trade_journal_events），由机器人周期写入，用于追溯与学习曲线。
    window_label: 24h / 7d 等；与流水去重无关，允许多行 append-only。
    """

    __tablename__ = "strategy_metric_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    snapshot_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    testnet: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    strategy_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    window_label: Mapped[str] = mapped_column(String(16), nullable=False)
    period_start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    close_count: Mapped[int] = mapped_column(Integer, default=0)
    win_count: Mapped[int] = mapped_column(Integer, default=0)
    loss_count: Mapped[int] = mapped_column(Integer, default=0)
    win_rate_pct: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    total_pnl_usdt: Mapped[float] = mapped_column(Numeric(24, 8), default=0)
    growth_delta: Mapped[float | None] = mapped_column(Numeric(16, 8), nullable=True)
    symbol_deltas: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class FactorSnapshot(Base):
    """因子快照 — 每次 scorer.score() 打分后写入，用于因子 IC 分析和权重学习。"""

    __tablename__ = "factor_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    signal_type: Mapped[str] = mapped_column(String(16), nullable=False)
    final_score: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    trend_score: Mapped[float] = mapped_column(Float, default=0)
    momentum_score: Mapped[float] = mapped_column(Float, default=0)
    structure_score: Mapped[float] = mapped_column(Float, default=0)
    sentiment_score: Mapped[float] = mapped_column(Float, default=0)
    volume_score: Mapped[float] = mapped_column(Float, default=0)
    volatility_score: Mapped[float] = mapped_column(Float, default=0)
    weights_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    details_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class EquitySnapshot(Base):
    """权益曲线快照 — 由机器人周期（如每5分钟）写入，用于前端展示和风控回测。"""

    __tablename__ = "equity_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    testnet: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    wallet_balance: Mapped[float] = mapped_column(Float, nullable=False)
    unrealized_pnl: Mapped[float] = mapped_column(Float, default=0)
    equity: Mapped[float] = mapped_column(Float, nullable=False)
    margin_used: Mapped[float] = mapped_column(Float, default=0)
    open_positions: Mapped[int] = mapped_column(Integer, default=0)


class TradeReview(Base):
    """交易复盘记录 — 每笔平仓后自动分析，分类亏损/盈利原因，供 strategy_growth 精细调参。"""

    __tablename__ = "trade_reviews"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    journal_event_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(f"{SCHEMA}.trade_journal_events.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    pnl_usdt: Mapped[float] = mapped_column(Float, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    exit_price: Mapped[float] = mapped_column(Float, nullable=False)
    hold_seconds: Mapped[int] = mapped_column(Integer, default=0)
    loss_category: Mapped[str] = mapped_column(String(32), default="unknown")
    entry_factor_snapshot_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(f"{SCHEMA}.factor_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    exit_market_state: Mapped[str | None] = mapped_column(String(32), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
