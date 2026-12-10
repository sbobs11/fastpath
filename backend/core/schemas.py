"""Frozen Pydantic v2 domain contracts for FastPath (by Rockson Probabilities).

Every schema enforces ``ConfigDict(extra="forbid")`` and stays 1:1 aligned with
``frontend/src/types/contracts.ts``.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AdapterType = Literal["broker", "charting", "hybrid"]
ConnectionState = Literal["connected", "degraded", "disconnected", "mock"]
TaskType = Literal["triage", "chart_vision", "eod_review"]
LLMProviderName = Literal["gemini", "anthropic", "openai", "openrouter", "ollama", "mock"]
RiskProfileType = Literal["personal_compounding", "prop_firm_guardrails"]
TrailingDrawdownMode = Literal["none", "intraday_unrealized", "eod_realized"]
AssetClass = Literal["equity", "futures", "etf", "forex", "crypto"]
SignalDirection = Literal["long", "short", "neutral"]
TradeDirection = Literal["long", "short", "flat_stand_aside"]
RecommendationStatus = Literal[
    "PENDING_HUMAN_REVIEW",
    "BLOCKED_BY_RISK_ENGINE",
    "DRAFTED_NON_EXECUTING",
    "DISMISSED",
]
AllowedSession = Literal["premarket", "rth_open", "midday", "power_hour"]
VWAPRelation = Literal["above", "below", "near", "any"]


class CapabilitiesManifest(BaseModel):
    """Declares explicit runtime capabilities for a broker or charting provider."""

    model_config = ConfigDict(extra="forbid")

    provider_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    adapter_type: AdapterType
    can_stream_quotes: bool = False
    can_receive_webhooks: bool = False
    can_read_positions: bool = False
    can_draft_orders: bool = False
    supports_mcp: bool = False
    connection_state: ConnectionState = "disconnected"
    notes: str | None = None


class LLMRouteConfig(BaseModel):
    """Task-scoped routing settings for the LiteLLM AI gateway."""

    model_config = ConfigDict(extra="forbid")

    task_type: TaskType
    provider: LLMProviderName
    model_id: str = Field(min_length=1)
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=64, le=16384)
    timeout_seconds: float = Field(default=15.0, gt=0.0)
    api_base: str | None = None
    api_key_env_var: str | None = None

    @field_validator("api_key_env_var")
    @classmethod
    def _validate_env_var_name(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"[A-Z][A-Z0-9_]*", value):
            raise ValueError(
                "api_key_env_var must be an uppercase env var identifier (e.g. GEMINI_API_KEY)"
            )
        return value


def _default_allowed_sessions() -> list[AllowedSession]:
    return ["rth_open"]


class QuantitativeFilters(BaseModel):
    """Deterministic pre-LLM market structure filters for a portable strategy."""

    model_config = ConfigDict(extra="forbid")

    min_rvol: float = Field(default=1.0, ge=0.0)
    vwap_relation: VWAPRelation = "any"
    orb_window_minutes: int | None = Field(default=None, ge=1, le=120)
    min_atr: float | None = Field(default=None, gt=0.0)
    allowed_sessions: list[AllowedSession] = Field(default_factory=_default_allowed_sessions)


class QualitativeLLMCriteria(BaseModel):
    """Qualitative setup rubric evaluated by the AI gateway."""

    model_config = ConfigDict(extra="forbid")

    setup_rubric: str = Field(min_length=1)
    invalidation_signals: list[str] = Field(min_length=1)
    min_confidence_score: float = Field(default=0.65, ge=0.0, le=1.0)
    require_chart_vision: bool = False


class StrategyDefinition(BaseModel):
    """Portable, credential-free strategy definition decoupled from account risk."""

    model_config = ConfigDict(extra="forbid")

    strategy_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = Field(default="1.0.0", min_length=1)
    description: str = Field(min_length=1)
    instruments: list[str] = Field(min_length=1)
    timeframes: list[str] = Field(min_length=1)
    quantitative_filters: QuantitativeFilters
    llm_criteria: QualitativeLLMCriteria
    tags: list[str] = Field(default_factory=list)


class AccountRiskProfile(BaseModel):
    """Risk guardrails governing position sizing, daily loss, and trailing drawdown."""

    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    profile_type: RiskProfileType
    starting_equity_usd: float = Field(gt=0.0)
    risk_per_trade_pct: float = Field(gt=0.0, le=5.0)
    max_daily_loss_usd: float = Field(gt=0.0)
    max_trailing_drawdown_usd: float | None = Field(default=None, gt=0.0)
    trailing_drawdown_mode: TrailingDrawdownMode = "none"
    min_reward_to_risk: float = Field(default=2.0, ge=0.5)
    max_contracts_or_shares: int = Field(default=10, ge=1)
    max_concurrent_positions: int = Field(default=2, ge=1)

    @model_validator(mode="after")
    def _validate_prop_firm_drawdown(self) -> Self:
        if self.profile_type == "prop_firm_guardrails":
            if self.max_trailing_drawdown_usd is None:
                raise ValueError(
                    "max_trailing_drawdown_usd is required for prop_firm_guardrails profiles"
                )
            if self.trailing_drawdown_mode == "none":
                raise ValueError(
                    "trailing_drawdown_mode cannot be 'none' for prop_firm_guardrails profiles"
                )
        return self


class AccountSnapshot(BaseModel):
    """Read-only broker account snapshot used by the risk engine."""

    model_config = ConfigDict(extra="forbid")

    account_alias: str = Field(min_length=1)
    current_equity_usd: float = Field(gt=0.0)
    high_water_mark_usd: float = Field(gt=0.0)
    realized_daily_pnl_usd: float = 0.0
    unrealized_open_pnl_usd: float = 0.0
    open_positions_count: int = Field(default=0, ge=0)


class PositionSnapshot(BaseModel):
    """Read-only open position record reported by a broker adapter."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1)
    quantity: int
    average_entry_price: float = Field(gt=0.0)
    unrealized_pnl_usd: float = 0.0


class MarketContextPayload(BaseModel):
    """Normalized market event payload produced by charting/webhook adapters."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1)
    timestamp_utc: datetime
    source_provider: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    asset_class: AssetClass = "futures"
    timeframe: str = Field(min_length=1)
    last_price: float = Field(gt=0.0)
    vwap: float | None = Field(default=None, gt=0.0)
    atr_14: float | None = Field(default=None, gt=0.0)
    rvol: float | None = Field(default=None, ge=0.0)
    orb_high: float | None = Field(default=None, gt=0.0)
    orb_low: float | None = Field(default=None, gt=0.0)
    point_value_usd: float = Field(default=1.0, gt=0.0)
    signal_hint: SignalDirection = "neutral"
    chart_snapshot_url: str | None = None
    metadata: dict[str, str | float | int | bool] = Field(default_factory=dict)


class LLMSetupAssessment(BaseModel):
    """Structured setup assessment returned by the LiteLLM gateway."""

    model_config = ConfigDict(extra="forbid")

    direction: TradeDirection
    entry_price: float = Field(gt=0.0)
    stop_loss_price: float = Field(gt=0.0)
    take_profit_targets: list[float] = Field(min_length=1)
    confidence_score: float = Field(ge=0.0, le=1.0)
    thesis_summary: str = Field(min_length=1)
    invalidation_reason: str = Field(min_length=1)


class EODReviewSummary(BaseModel):
    """Structured end-of-day trading discipline and edge review output."""

    model_config = ConfigDict(extra="forbid")

    session_date: str = Field(min_length=1)
    discipline_score: float = Field(ge=0.0, le=1.0)
    edge_observations: list[str]
    risk_adherence_notes: list[str]
    next_session_focus: str = Field(min_length=1)


class RiskCheckResult(BaseModel):
    """Deterministic risk evaluation and circuit-breaker status."""

    model_config = ConfigDict(extra="forbid")

    approved: bool
    circuit_breaker_triggered: bool
    recommended_quantity: int = Field(ge=0)
    dollar_risk_usd: float = Field(ge=0.0)
    reward_to_risk: float = Field(ge=0.0)
    remaining_daily_loss_buffer_usd: float
    remaining_trailing_dd_buffer_usd: float | None = None
    rejection_reasons: list[str] = Field(default_factory=list)


class OrderTicketDraft(BaseModel):
    """Non-executing order ticket staged exclusively for manual human review."""

    model_config = ConfigDict(extra="forbid")

    draft_id: str = Field(min_length=1)
    broker_provider_id: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    side: Literal["BUY", "SELL"]
    quantity: int = Field(ge=1)
    entry_type: Literal["LIMIT", "STOP_LIMIT"] = "LIMIT"
    limit_price: float = Field(gt=0.0)
    stop_loss_price: float = Field(gt=0.0)
    take_profit_price: float = Field(gt=0.0)
    execution_mode: Literal["NON_EXECUTING_DRAFT"] = "NON_EXECUTING_DRAFT"
    auto_execute: Literal[False] = False
    human_confirmation_instructions: str = Field(min_length=1)


class TradeRecommendationCard(BaseModel):
    """Primary workstation card uniting AI thesis, risk sizing, and HITL ticket draft."""

    model_config = ConfigDict(extra="forbid")

    card_id: str = Field(min_length=1)
    created_at_utc: datetime
    symbol: str = Field(min_length=1)
    strategy_id: str = Field(min_length=1)
    risk_profile_id: str = Field(min_length=1)
    direction: TradeDirection
    action_status: RecommendationStatus
    hitl_locked: Literal[True] = True
    entry_price: float = Field(gt=0.0)
    stop_loss_price: float = Field(gt=0.0)
    take_profit_targets: list[float] = Field(min_length=1)
    reward_to_risk: float = Field(ge=0.0)
    recommended_quantity: int = Field(ge=0)
    dollar_risk_usd: float = Field(ge=0.0)
    confidence_score: float = Field(ge=0.0, le=1.0)
    thesis_summary: str = Field(min_length=1)
    invalidation_reason: str = Field(min_length=1)
    risk_check: RiskCheckResult
    order_ticket_draft: OrderTicketDraft | None = None
    llm_route_used: str = Field(min_length=1)


class PortableStrategyBundle(BaseModel):
    """Sanitized YAML export container stripped of all credentials and account info."""

    model_config = ConfigDict(extra="forbid")

    bundle_version: str = "1.0"
    exported_by: str = "FastPath"
    strategy: StrategyDefinition
    risk_profile: AccountRiskProfile | None = None


ExtensionPort = Literal["data", "model_scorer", "visualization", "broker", "charting"]
ExtensionTransport = Literal[
    "builtin",
    "python_entrypoint",
    "http_webhook",
    "cli_subprocess",
    "mcp",
]
VisualizationSeriesKind = Literal[
    "line",
    "band_upper",
    "band_lower",
    "bar",
    "level",
    "probability_density",
]


class ExtensionManifest(BaseModel):
    """Declarative capability contract for any data, ML scorer, viz, or trading plugin."""

    model_config = ConfigDict(extra="forbid")

    extension_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    port: ExtensionPort
    transport: ExtensionTransport
    version: str = Field(default="0.1.0", min_length=1)
    enabled: bool = True
    connection_state: ConnectionState = "connected"
    description: str = Field(min_length=1)
    endpoint_or_command: str | None = None
    auth_env_var: str | None = None
    input_schema_name: str = Field(min_length=1)
    output_schema_name: str = Field(min_length=1)
    capabilities: list[str] = Field(default_factory=list)

    @field_validator("auth_env_var")
    @classmethod
    def _validate_auth_env_var(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"[A-Z][A-Z0-9_]*", value):
            raise ValueError(
                "auth_env_var must be an uppercase env var identifier (e.g. ML_SCORER_TOKEN)"
            )
        return value


class VisualizationPoint(BaseModel):
    """Single data coordinate in a declarative visualization series."""

    model_config = ConfigDict(extra="forbid")

    x: str | float
    y: float
    label: str | None = None


class VisualizationSeries(BaseModel):
    """Named series emitted by a VisualizationPlugin for UI rendering."""

    model_config = ConfigDict(extra="forbid")

    series_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    kind: VisualizationSeriesKind
    points: list[VisualizationPoint] = Field(min_length=1)


class VisualizationOverlayPayload(BaseModel):
    """Declarative chart overlay and probability distribution payload."""

    model_config = ConfigDict(extra="forbid")

    overlay_id: str = Field(min_length=1)
    source_extension_id: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    title: str = Field(min_length=1)
    series: list[VisualizationSeries] = Field(min_length=1)
    summary_metrics: dict[str, str | float | int | bool] = Field(default_factory=dict)


class BatchSetupItem(BaseModel):
    """Single historical or live setup item for batch scoring and calibration."""

    model_config = ConfigDict(extra="forbid")

    market_context: MarketContextPayload
    realized_outcome: Literal["win", "loss"] | None = None


class BatchEvaluationRequest(BaseModel):
    """Batch evaluation payload for ML calibration and replay harnesses."""

    model_config = ConfigDict(extra="forbid")

    items: list[BatchSetupItem] = Field(min_length=1, max_length=500)
    strategy_id: str = Field(default="orb_breakout", min_length=1)
    risk_profile_id: str = Field(default="prop_firm_50k", min_length=1)
    scorer_extension_id: str | None = None


class BatchEvaluationResponse(BaseModel):
    """Batch evaluation summary including optional calibration Brier score."""

    model_config = ConfigDict(extra="forbid")

    total_evaluated: int = Field(ge=0)
    approved_count: int = Field(ge=0)
    blocked_count: int = Field(ge=0)
    mean_confidence_score: float = Field(ge=0.0, le=1.0)
    brier_score: float | None = Field(default=None, ge=0.0, le=1.0)
    scorer_used: str = Field(min_length=1)
    cards: list[TradeRecommendationCard]

