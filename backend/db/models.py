"""SQLAlchemy 2.0 ORM models for recommendation cards, LLM routes, and custom strategies."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, Text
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

