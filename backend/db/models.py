"""SQLAlchemy 2.0 ORM models for recommendation cards, LLM routes, and custom strategies."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for FastPath local persistence."""


class RecommendationCardRow(Base):
    """Persisted TradeRecommendationCard row."""

    __tablename__ = "recommendation_cards"

    card_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    strategy_id: Mapped[str] = mapped_column(String(128), index=True)
    risk_profile_id: Mapped[str] = mapped_column(String(128), index=True)
    action_status: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class LLMRouteRow(Base):
    """Persisted task-scoped LLMRouteConfig row (never stores raw API keys)."""

    __tablename__ = "llm_routes"

    task_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class CustomStrategyRow(Base):
    """Persisted imported/custom StrategyDefinition or AccountRiskProfile row."""

    __tablename__ = "custom_strategies"

    item_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class CustomExtensionRow(Base):
    """Persisted custom ExtensionManifest row (external ML scorers/webhooks/CLIs)."""

    __tablename__ = "custom_extensions"

    extension_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    port: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class RuleProfileRow(Base):
    """Persisted declarative RuleProfile rulebook row."""

    __tablename__ = "rule_profiles"

    profile_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    firm_name: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    platform_target: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class AccountStateRow(Base):
    """Persisted AccountState row (1 active row in V1, N rows in Phase 2)."""

    __tablename__ = "accounts"

    account_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    rule_profile_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    account_stage: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    enabled_for_scanning: Mapped[bool] = mapped_column(Boolean, index=True, nullable=False)
    priority_rank: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    updated_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class TradeSetupRow(Base):
    """Persisted account-agnostic TradeSetup emitted once per qualified bar close."""

    __tablename__ = "trade_setups"

    setup_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    proof_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    evaluated_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    pattern_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    setup_grade: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class TailoredOrderPlanRow(Base):
    """Persisted per-account TailoredOrderPlan row linked 1-to-N to TradeSetup."""

    __tablename__ = "tailored_order_plans"

    plan_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    setup_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    account_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    routing_decision: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    recommended_contracts: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class ProvenanceRow(Base):
    """Persisted immutable ProvenanceRecord ledger entry."""

    __tablename__ = "provenance_ledger"

    proof_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    created_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    pattern_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    tokens_spent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class TradeOutcomeRow(Base):
    """Persisted TradeOutcome row linked to setup, plan, and provenance proof."""

    __tablename__ = "trade_outcomes"

    outcome_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    recorded_at_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    account_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    setup_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    plan_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    proof_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    pattern_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class SessionBarRow(Base):
    """Persisted closed OHLCV bar buffered by CME trading session date in ET."""

    __tablename__ = "session_bars"

    bar_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    timeframe: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    session_date_et: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
