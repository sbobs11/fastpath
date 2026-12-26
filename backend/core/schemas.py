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
TrailingDrawdownMode = Literal["none", "intraday_unrealized", "eod_realized", "static"]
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


# ---------------------------------------------------------------------------
# Slice 0: Futures Contracts, Decoupled Multi-Account Envelope & Provenance
# ---------------------------------------------------------------------------

FuturesRootSymbol = Literal["MNQ", "NQ", "MES", "ES"]
RollScheduleKind = Literal["cme_quarterly_equity_index", "nymex_monthly"]
CurrencyCode = Literal["USD", "CAD"]
DisplayCurrencyMode = Literal["USD_ONLY", "USD_WITH_CAD"]
ClassicPatternId = Literal[
    "orb_15m",
    "vwap_reclaim",
    "bull_flag",
    "opening_drive_bos",
    "fair_price_reversion",
]
VolatilityBracketTier = Literal["standard_25_38", "expanded_50_76"]
SessionPlaybookPreset = Literal[
    "single_custom",
    "jjsimon_full_session",
    "classic_momentum",
    "all_patterns",
]
SessionAnchorStatus = Literal[
    "ANCHORED_FROM_BARS",
    "ANCHORED_FROM_OVERRIDE",
    "SESSION_ANCHOR_MISSING",
]
PlaybookArbitrationOutcome = Literal[
    "SINGLE_DETECTED",
    "CONFLUENCE_BOOSTED",
    "CONFLICT_STAND_ASIDE",
    "PRIORITY_RESOLVED",
    "NONE_DETECTED",
]
ConflictResolutionPolicy = Literal["stand_aside", "priority_order"]
ActiveBracketStatus = Literal["OPEN", "STOP_HIT", "TARGET_HIT"]
PositionDirection = Literal["long", "short"]
ContractSizeTier = Literal["MICRO", "MINI"]
Stage2VisionVerdict = Literal["CONFIRMED", "WEAK_STRUCTURE_CAUTION", "VETO_VISUAL_TRAP"]
SetupTimeframe = Literal["1m", "5m", "15m"]
SetupGrade = Literal["A+", "A", "B+", "B", "PASS"]
MarketRegimeTag = Literal[
    "trend_expansion",
    "range_chop",
    "high_volatility",
    "htf_resistance_near",
]
PlatformTarget = Literal[
    "ibkr_paper",
    "topstepx",
    "tradovate",
    "ninjatrader",
    "ftmo",
    "generic",
]
DailyLossMode = Literal["hard_breach", "soft_daily_pause", "personal_guardrail"]
ExecutionConstraint = Literal["hitl_manual_only", "ibkr_paper_untransmitted"]
AccountStage = Literal[
    "PAPER_LEARNING",
    "EVAL_FRESH",
    "EVAL_NEAR_TARGET",
    "FUNDED_NEAR_FLOOR",
    "FUNDED_BUILDING_BUFFER",
    "FUNDED_PAYOUT_READY",
]
AccountRoutingDecision = Literal[
    "EXECUTE_MANUAL",
    "DOWNSIZED_FOR_STATE",
    "SKIP_CONSISTENCY_GUARD",
    "SKIP_BUFFER_PRESERVATION",
    "SKIP_SETUP_GRADE_FOR_STAGE",
    "QUEUED_ROTATION_GUARD",
    "BLOCKED_CIRCUIT_BREAKER",
]
PortfolioRoutingMode = Literal["single_active", "multi_account_tailored"]
DecisionPrimitiveKind = Literal["noul", "choice", "score"]
CatalystImpact = Literal["high", "medium"]
TradeOutcomeStatus = Literal[
    "TAKEN_WIN",
    "TAKEN_LOSS",
    "TAKEN_BREAKEVEN",
    "SKIPPED",
    "MISSED",
    "BLOCKED",
]
AlertChannelKind = Literal["browser_push", "slack_webhook", "discord_webhook"]
DecisionDriverName = Literal[
    "offline_deterministic",
    "jev_openrouter",
    "neohorse_local",
    "flash_fallback",
]

_ACTIONABLE_ROUTING_DECISIONS: frozenset[AccountRoutingDecision] = frozenset(
    {"EXECUTE_MANUAL", "DOWNSIZED_FOR_STATE"}
)


def _default_reference_r_multiples() -> list[float]:
    return [1.5, 2.0, 3.0]


class FuturesContractSpec(BaseModel):
    """Canonical CME futures specification keyed by clean root symbol."""

    model_config = ConfigDict(extra="forbid")

    symbol: FuturesRootSymbol
    display_name: str = Field(min_length=1)
    front_month_code: str | None = None
    micro_pair_symbol: FuturesRootSymbol | None = None
    tick_size: float = Field(gt=0.0)
    tick_value_usd: float = Field(gt=0.0)
    point_value_usd: float = Field(gt=0.0)
    quote_currency: CurrencyCode = "USD"
    roll_schedule: RollScheduleKind = "cme_quarterly_equity_index"


DEFAULT_FUTURES_CONTRACTS: dict[FuturesRootSymbol, FuturesContractSpec] = {
    "MNQ": FuturesContractSpec(
        symbol="MNQ",
        display_name="Micro E-mini Nasdaq-100",
        front_month_code="MNQH27",
        micro_pair_symbol=None,
        tick_size=0.25,
        tick_value_usd=0.50,
        point_value_usd=2.0,
    ),
    "NQ": FuturesContractSpec(
        symbol="NQ",
        display_name="E-mini Nasdaq-100",
        front_month_code="NQH27",
        micro_pair_symbol="MNQ",
        tick_size=0.25,
        tick_value_usd=5.00,
        point_value_usd=20.0,
    ),
    "MES": FuturesContractSpec(
        symbol="MES",
        display_name="Micro E-mini S&P 500",
        front_month_code="MESH27",
        micro_pair_symbol=None,
        tick_size=0.25,
        tick_value_usd=1.25,
        point_value_usd=5.0,
    ),
    "ES": FuturesContractSpec(
        symbol="ES",
        display_name="E-mini S&P 500",
        front_month_code="ESH27",
        micro_pair_symbol="MES",
        tick_size=0.25,
        tick_value_usd=12.50,
        point_value_usd=50.0,
    ),
}


class OHLCVBar(BaseModel):
    """Single closed OHLCV candlestick bar."""

    model_config = ConfigDict(extra="forbid")

    timestamp_utc: datetime
    open: float = Field(gt=0.0)
    high: float = Field(gt=0.0)
    low: float = Field(gt=0.0)
    close: float = Field(gt=0.0)
    volume: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _validate_ohlc_bounds(self) -> Self:
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("high must be >= max(open, close, low)")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("low must be <= min(open, close, high)")
        return self


class SessionAnchorOverride(BaseModel):
    """Manual or webhook-supplied opening session anchors for mid-session logins."""

    model_config = ConfigDict(extra="forbid")

    fair_price_anchor: float | None = Field(default=None, gt=0.0)
    opening_candle_range_pts: float | None = Field(default=None, ge=0.0)
    volatility_bracket_tier: VolatilityBracketTier | None = None
    orb_15m_high: float | None = Field(default=None, gt=0.0)
    orb_15m_low: float | None = Field(default=None, gt=0.0)

    @model_validator(mode="after")
    def _validate_orb_bounds(self) -> Self:
        if (
            self.orb_15m_high is not None
            and self.orb_15m_low is not None
            and self.orb_15m_low > self.orb_15m_high
        ):
            raise ValueError("orb_15m_low must be <= orb_15m_high")
        return self


class SessionContextTelemetry(BaseModel):
    """Always-on per-bar session telemetry surfaced on Live Watch regardless of trigger."""

    model_config = ConfigDict(extra="forbid")

    symbol: FuturesRootSymbol
    timeframe: SetupTimeframe
    evaluated_at_utc: datetime
    bar_count: int = Field(ge=0)
    last_close: float = Field(gt=0.0)
    session_vwap: float = Field(gt=0.0)
    rvol: float = Field(ge=0.0)
    atr_14: float = Field(ge=0.0)
    anchor_status: SessionAnchorStatus = "ANCHORED_FROM_BARS"
    initial_open_anchor: float | None = Field(default=None, gt=0.0)
    fair_price_anchor: float | None = Field(default=None, gt=0.0)
    fair_price_relocated: bool = False
    consolidation_box_high: float | None = Field(default=None, gt=0.0)
    consolidation_box_low: float | None = Field(default=None, gt=0.0)
    opening_candle_range_pts: float | None = Field(default=None, ge=0.0)
    volatility_bracket_tier: VolatilityBracketTier | None = None
    orb_15m_high: float | None = Field(default=None, gt=0.0)
    orb_15m_low: float | None = Field(default=None, gt=0.0)
    extension_efficiency: float | None = Field(default=None, ge=0.0, le=1.0)
    trend_15m: SignalDirection = "neutral"
    trend_1h: SignalDirection = "neutral"


class MultiTimeframeContext(BaseModel):
    """Higher-timeframe levels rolled up deterministically from intraday bars."""

    model_config = ConfigDict(extra="forbid")

    orb_15m_high: float | None = Field(default=None, gt=0.0)
    orb_15m_low: float | None = Field(default=None, gt=0.0)
    trend_15m: SignalDirection = "neutral"
    trend_1h: SignalDirection = "neutral"
    nearest_1h_resistance: float | None = Field(default=None, gt=0.0)
    nearest_1h_support: float | None = Field(default=None, gt=0.0)
    prior_day_high: float | None = Field(default=None, gt=0.0)
    prior_day_low: float | None = Field(default=None, gt=0.0)
    fair_price_anchor: float | None = Field(default=None, gt=0.0)
    opening_candle_range_pts: float | None = Field(default=None, ge=0.0)
    volatility_bracket_tier: VolatilityBracketTier | None = None
    fair_price_relocated: bool = False
    consolidation_box_high: float | None = Field(default=None, gt=0.0)
    consolidation_box_low: float | None = Field(default=None, gt=0.0)
    bos_pivot_price: float | None = Field(default=None, gt=0.0)
    swing_prominence_pts: float | None = Field(default=None, ge=0.0)
    extension_efficiency: float | None = Field(default=None, ge=0.0, le=1.0)
    anchor_status: SessionAnchorStatus = "ANCHORED_FROM_BARS"
    initial_open_anchor: float | None = Field(default=None, gt=0.0)


class ActivePositionState(BaseModel):
    """Tracks an in-flight manual position for layering protection and intraday HWM."""

    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(min_length=1)
    setup_id: str = Field(min_length=1)
    proof_id: str = Field(min_length=1)
    pattern_id: ClassicPatternId
    setup_grade: SetupGrade
    predicted_probability: float = Field(default=0.70, ge=0.0, le=1.0)
    symbol: FuturesRootSymbol
    execution_symbol: FuturesRootSymbol
    direction: PositionDirection
    contracts: int = Field(ge=1)
    entry_price: float = Field(gt=0.0)
    stop_loss_price: float = Field(gt=0.0)
    take_profit_price: float = Field(gt=0.0)
    applied_r_multiple: float = Field(gt=0.0)
    dollar_risk_usd: float = Field(ge=0.0)
    projected_reward_usd: float = Field(ge=0.0)
    opened_at_utc: datetime
    peak_favorable_price: float = Field(gt=0.0)
    peak_unrealized_pnl_usd: float = Field(default=0.0, ge=0.0)
    current_unrealized_pnl_usd: float = 0.0
    bracket_hit_status: ActiveBracketStatus = "OPEN"


class ScheduledCatalystWindow(BaseModel):
    """Scheduled macro news event window used for blackout gating."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    release_at_utc: datetime
    impact: CatalystImpact = "high"


class TradeSetup(BaseModel):
    """Account-agnostic market setup emitted once per qualified bar close."""

    model_config = ConfigDict(extra="forbid")

    setup_id: str = Field(min_length=1)
    proof_id: str = Field(min_length=1)
    evaluated_at_utc: datetime
    symbol: FuturesRootSymbol
    front_month_code: str | None = None
    timeframe: SetupTimeframe
    pattern_id: ClassicPatternId
    direction: TradeDirection
    entry_zone_low: float = Field(gt=0.0)
    entry_zone_high: float = Field(gt=0.0)
    reference_entry_price: float = Field(gt=0.0)
    structural_stop_price: float = Field(gt=0.0)
    stop_distance_points: float = Field(gt=0.0)
    stop_ticks: int = Field(ge=1)
    reference_r_multiples: list[float] = Field(
        default_factory=_default_reference_r_multiples,
        min_length=1,
    )
    setup_grade: SetupGrade
    calibrated_probability: float = Field(ge=0.0, le=1.0)
    regime_tag: MarketRegimeTag
    htf_context: MultiTimeframeContext | None = None
    thesis_summary: str = Field(min_length=1)
    bear_risks: list[str] = Field(default_factory=list)
    validity_window_seconds: int = Field(default=180, ge=15, le=3600)
    valid_until_utc: datetime | None = None
    confluence_patterns: list[ClassicPatternId] = Field(default_factory=list)
    arbitration_outcome: PlaybookArbitrationOutcome = "SINGLE_DETECTED"

    @model_validator(mode="after")
    def _validate_entry_zone(self) -> Self:
        if self.entry_zone_low > self.entry_zone_high:
            raise ValueError("entry_zone_low must be <= entry_zone_high")
        return self


class ScalingTier(BaseModel):
    """Prop-firm contract scaling ladder tier keyed by profit buffer."""

    model_config = ConfigDict(extra="forbid")

    min_profit_buffer_usd: float = Field(ge=0.0)
    max_micro_contracts: int = Field(ge=1)
    max_mini_contracts: int = Field(ge=0)


class RuleProfile(BaseModel):
    """Immutable declarative rulebook for a prop firm or personal account type."""

    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(min_length=1)
    firm_name: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    profile_type: RiskProfileType
    platform_target: PlatformTarget = "topstepx"
    account_currency: CurrencyCode = "USD"
    starting_equity_usd: float = Field(gt=0.0)
    trailing_drawdown_mode: TrailingDrawdownMode = "eod_realized"
    max_trailing_drawdown_usd: float | None = Field(default=None, gt=0.0)
    drawdown_lock_equity_usd: float | None = Field(default=None, gt=0.0)
    max_daily_loss_usd: float = Field(gt=0.0)
    daily_loss_mode: DailyLossMode = "soft_daily_pause"
    profit_target_usd: float | None = Field(default=None, gt=0.0)
    consistency_cap_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    default_risk_per_trade_usd: float = Field(default=150.0, gt=0.0)
    eval_target_r_multiple: float = Field(default=2.0, ge=0.5)
    min_reward_to_risk: float = Field(default=1.2, ge=0.5)
    min_contracts: int = Field(default=1, ge=1)
    max_micro_contracts: int = Field(default=10, ge=1)
    max_mini_contracts: int = Field(default=2, ge=0)
    max_concurrent_positions: int = Field(default=1, ge=1)
    scaling_tiers: list[ScalingTier] = Field(default_factory=list)
    mandatory_flatten_time_et: str | None = "16:45"
    session_cutoff_time_et: str | None = None
    max_trades_per_day: int | None = Field(default=None, ge=1)
    max_consecutive_losses_per_day: int | None = Field(default=None, ge=1)
    near_target_threshold_usd: float = Field(default=500.0, gt=0.0)
    funded_near_floor_buffer_usd: float = Field(default=1000.0, gt=0.0)
    funded_payout_buffer_usd: float | None = Field(default=None, gt=0.0)
    min_winning_days_for_payout: int = Field(default=0, ge=0)
    min_winning_day_profit_usd: float = Field(default=150.0, gt=0.0)
    news_blackout_minutes: int = Field(default=0, ge=0)
    execution_constraint: ExecutionConstraint = "hitl_manual_only"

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


class AccountState(BaseModel):
    """Live per-account snapshot paired with a RuleProfile during evaluation."""

    model_config = ConfigDict(extra="forbid")

    account_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    rule_profile_id: str = Field(min_length=1)
    account_stage: AccountStage = "EVAL_FRESH"
    enabled_for_scanning: bool = True
    priority_rank: int = Field(default=1, ge=1)
    current_balance_usd: float = Field(gt=0.0)
    high_water_mark_usd: float = Field(gt=0.0)
    realized_daily_pnl_usd: float = 0.0
    unrealized_open_pnl_usd: float = 0.0
    distance_to_drawdown_floor_usd: float
    remaining_daily_loss_usd: float
    remaining_to_target_usd: float | None = None
    risk_per_trade_override_usd: float | None = Field(default=None, gt=0.0)
    display_currency: DisplayCurrencyMode = "USD_WITH_CAD"
    fx_rate_to_account: float = Field(default=1.0, gt=0.0)
    fx_usd_to_cad_display: float = Field(default=1.38, gt=0.0)
    open_positions_count: int = Field(default=0, ge=0)
    trades_taken_today: int = Field(default=0, ge=0)
    auto_lifecycle_stage: bool = True
    consecutive_losses_today: int = Field(default=0, ge=0)
    qualifying_winning_days: int = Field(default=0, ge=0)
    active_position: ActivePositionState | None = None
    last_routed_setup_at_utc: datetime | None = None


class PortfolioRoutingPolicy(BaseModel):
    """Correlated-risk and rotation queue policy across active accounts."""

    model_config = ConfigDict(extra="forbid")

    mode: PortfolioRoutingMode = "single_active"
    max_correlated_accounts_per_setup: int = Field(default=1, ge=1)
    max_portfolio_dollar_risk_usd: float | None = Field(default=None, gt=0.0)
    enable_rotation_queue: bool = False
    prefer_funded_on_a_plus: bool = True


class TailoredOrderPlan(BaseModel):
    """Account-specific HITL plan derived from one TradeSetup and AccountState."""

    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(min_length=1)
    setup_id: str = Field(min_length=1)
    account_id: str = Field(min_length=1)
    account_label: str = Field(min_length=1)
    account_stage: AccountStage
    routing_decision: AccountRoutingDecision
    suitability_score: float = Field(ge=0.0, le=1.0)
    hitl_locked: Literal[True] = True
    execution_symbol: FuturesRootSymbol
    downshifted_from_symbol: FuturesRootSymbol | None = None
    recommended_contracts: int = Field(ge=0)
    entry_price: float = Field(gt=0.0)
    stop_loss_price: float = Field(gt=0.0)
    take_profit_price: float = Field(gt=0.0)
    stop_ticks: int = Field(ge=1)
    target_ticks: int = Field(ge=1)
    applied_r_multiple: float = Field(gt=0.0)
    dollar_risk_usd: float = Field(ge=0.0)
    projected_reward_usd: float = Field(ge=0.0)
    pct_of_dd_floor_risked: float = Field(ge=0.0)
    post_stop_daily_buffer_usd: float
    post_stop_dd_buffer_usd: float
    tailoring_rationale: str = Field(min_length=1)
    platform_target: PlatformTarget = "generic"
    contract_tier: ContractSizeTier = "MICRO"
    worst_acceptable_entry_price: float | None = Field(default=None, gt=0.0)
    atm_template_hint: str | None = None
    order_ticket_draft: OrderTicketDraft | None = None

    @model_validator(mode="after")
    def _validate_hitl_routing_consistency(self) -> Self:
        if self.routing_decision in _ACTIONABLE_ROUTING_DECISIONS:
            if self.recommended_contracts < 1:
                raise ValueError(
                    "recommended_contracts must be >= 1 for actionable routing decisions"
                )
        else:
            if self.recommended_contracts != 0:
                raise ValueError(
                    "recommended_contracts must be 0 for non-actionable routing decisions"
                )
            if self.dollar_risk_usd != 0.0:
                raise ValueError(
                    "dollar_risk_usd must be 0.0 for non-actionable routing decisions"
                )
            if self.order_ticket_draft is not None:
                raise ValueError(
                    "order_ticket_draft must be None for non-actionable routing decisions"
                )
        return self


class SetupEvaluationEnvelope(BaseModel):
    """Unified output uniting one TradeSetup with 1-to-N TailoredOrderPlans."""

    model_config = ConfigDict(extra="forbid")

    envelope_id: str = Field(min_length=1)
    evaluated_at_utc: datetime
    setup: TradeSetup
    routing_policy: PortfolioRoutingPolicy
    account_plans: list[TailoredOrderPlan] = Field(min_length=1)
    portfolio_warnings: list[str] = Field(default_factory=list)


class DecisionQuestion(BaseModel):
    """Typed System 1 decision primitive (Noul, Choice, or Score)."""

    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1)
    kind: DecisionPrimitiveKind
    prompt: str = Field(min_length=1)
    options: list[str] = Field(default_factory=list)


class DecisionAnswer(BaseModel):
    """Calibrated response returned by a Stage 1 DecisionEngine driver."""

    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1)
    kind: DecisionPrimitiveKind
    probability_true: float | None = Field(default=None, ge=0.0, le=1.0)
    selected_option: str | None = None
    option_probabilities: dict[str, float] = Field(default_factory=dict)
    continuous_score: float | None = None
    confidence: float = Field(ge=0.0, le=1.0)


class DecisionBatchResult(BaseModel):
    """Aggregated result and telemetry from a single Stage 1 DecisionEngine call."""

    model_config = ConfigDict(extra="forbid")

    provider_used: str = Field(min_length=1)
    latency_ms: float = Field(ge=0.0)
    input_tokens: int = Field(default=0, ge=0)
    answers: list[DecisionAnswer]


class ProvenanceRecord(BaseModel):
    """Immutable evidence ledger entry fetched separately via GET /api/proof/{proof_id}."""

    model_config = ConfigDict(extra="forbid")

    proof_id: str = Field(min_length=1)
    created_at_utc: datetime
    symbol: FuturesRootSymbol
    timeframe: str = Field(min_length=1)
    pattern_id: ClassicPatternId
    input_bars: list[OHLCVBar] = Field(min_length=1)
    stage0_passed: bool
    stage0_trace: str = Field(min_length=1)
    stage1_decision: DecisionBatchResult | None = None
    stage2_prompt_sha256: str | None = None
    stage2_chart_sha256: str | None = None
    stage2_vision_verdict: Stage2VisionVerdict | None = None
    stage2_vision_notes: str | None = None
    tokens_spent: int = Field(default=0, ge=0)
    account_evaluation_traces: list[str] = Field(default_factory=list)
    evaluated_patterns: list[ClassicPatternId] = Field(default_factory=list)
    confluence_patterns: list[ClassicPatternId] = Field(default_factory=list)
    arbitration_outcome: PlaybookArbitrationOutcome = "NONE_DETECTED"


class TradeOutcome(BaseModel):
    """Persisted realized trade outcome linked to setup, plan, and immutable proof."""

    model_config = ConfigDict(extra="forbid")

    outcome_id: str = Field(min_length=1)
    recorded_at_utc: datetime
    account_id: str = Field(min_length=1)
    setup_id: str = Field(min_length=1)
    plan_id: str = Field(min_length=1)
    proof_id: str = Field(min_length=1)
    symbol: FuturesRootSymbol
    execution_symbol: FuturesRootSymbol
    pattern_id: ClassicPatternId
    setup_grade: SetupGrade
    predicted_probability: float = Field(ge=0.0, le=1.0)
    status: TradeOutcomeStatus
    contracts: int = Field(ge=0)
    planned_entry_price: float = Field(gt=0.0)
    actual_fill_price: float | None = Field(default=None, gt=0.0)
    actual_exit_price: float | None = Field(default=None, gt=0.0)
    slippage_ticks: float = 0.0
    fees_usd: float = Field(default=0.0, ge=0.0)
    realized_pnl_usd: float = 0.0
    realized_r_multiple: float = 0.0
    adherence_tags: list[str] = Field(default_factory=list)
    notes: str | None = None
    broker_execution_id: str | None = None


class PatternPerformanceBucket(BaseModel):
    """Aggregated outcome metrics grouped by pattern_id or setup_grade."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1)
    total_logged: int = Field(ge=0)
    taken_count: int = Field(ge=0)
    win_count: int = Field(ge=0)
    loss_count: int = Field(ge=0)
    win_rate: float = Field(ge=0.0, le=1.0)
    avg_r_multiple: float
    net_pnl_usd: float


class AnalyticsSummary(BaseModel):
    """Aggregated strategy performance, slippage, veto rate, and Brier calibration."""

    model_config = ConfigDict(extra="forbid")

    total_evaluations: int = Field(ge=0)
    stage0_pass_count: int = Field(ge=0)
    stage1_veto_count: int = Field(ge=0)
    total_outcomes: int = Field(ge=0)
    taken_trades: int = Field(ge=0)
    skipped_or_missed: int = Field(ge=0)
    win_rate: float = Field(ge=0.0, le=1.0)
    profit_factor: float | None = None
    avg_realized_r: float = 0.0
    net_realized_pnl_usd: float = 0.0
    avg_slippage_ticks: float = 0.0
    brier_score: float | None = None
    total_tokens_spent: int = Field(default=0, ge=0)
    by_pattern: list[PatternPerformanceBucket] = Field(default_factory=list)
    by_grade: list[PatternPerformanceBucket] = Field(default_factory=list)


AIProviderDiagnosticStatus = Literal[
    "verified",
    "configured_untested",
    "missing_env_var",
    "unreachable",
    "offline_mock",
]


class AIProviderStatusItem(BaseModel):
    """Read-only status summary for a configured or available AI provider."""

    model_config = ConfigDict(extra="forbid")

    provider_id: LLMProviderName
    display_name: str = Field(min_length=1)
    api_key_env_var: str | None = None
    env_var_present: bool
    active_for_tasks: list[TaskType] = Field(default_factory=list)
    status: AIProviderDiagnosticStatus
    default_model_id: str = Field(min_length=1)
    endpoint_hint: str = Field(min_length=1)
    last_tested_at_utc: datetime | None = None
    latency_ms: float | None = None
    status_detail: str = Field(min_length=1)


class AIProviderTestRequest(BaseModel):
    """Request to run a live or local connectivity probe against an AI provider."""

    model_config = ConfigDict(extra="forbid")

    provider_id: LLMProviderName
    model_id: str | None = None
    api_key_env_var: str | None = None
    api_base: str | None = None

    @field_validator("api_key_env_var")
    @classmethod
    def _validate_env_var_name(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"[A-Z][A-Z0-9_]*", value):
            raise ValueError(
                "api_key_env_var must be an uppercase env var identifier (e.g. OPENROUTER_API_KEY)"
            )
        return value


class AIProviderTestResponse(BaseModel):
    """Result of an on-demand connectivity probe against an AI provider."""

    model_config = ConfigDict(extra="forbid")

    provider_id: LLMProviderName
    ok: bool
    status: AIProviderDiagnosticStatus
    latency_ms: float = Field(ge=0.0)
    tested_at_utc: datetime
    model_tested: str = Field(min_length=1)
    env_var_checked: str | None = None
    env_var_present: bool
    message: str = Field(min_length=1)


AIModelCategory = Literal["system1_decision", "system2_llm"]
OpenRouterCatalogSource = Literal["live_catalog", "fallback_curated"]


class AIModelOption(BaseModel):
    """Selectable model entry returned from the live or fallback OpenRouter catalog."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    category: AIModelCategory


class OpenRouterModelCatalog(BaseModel):
    """Categorized OpenRouter catalog separating System-1 decision models from System-2 LLMs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: OpenRouterCatalogSource
    fetched_at_utc: datetime
    system1_models: list[AIModelOption] = Field(default_factory=list)
    system2_models: list[AIModelOption] = Field(default_factory=list)


MarketDataSourceMode = Literal[
    "replay_fixtures",
    "ibkr_local_bridge",
    "ibkr_direct_local",
]

_FORBIDDEN_LIVE_IBKR_PORTS: frozenset[int] = frozenset({7496, 4001})


class MarketDataFeedConfig(BaseModel):
    """Non-sensitive configuration for FastPath live market data ingestion."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_mode: MarketDataSourceMode = "replay_fixtures"
    ibkr_host: str = Field(default="127.0.0.1", min_length=1, max_length=128)
    ibkr_port: int = Field(default=7497, ge=1, le=65535)
    ibkr_client_id: int = Field(default=41, ge=1, le=9999)
    poll_interval_sec: int = Field(default=15, ge=5, le=300)
    bar_count: int = Field(default=24, ge=4, le=200)
    auto_evaluate_on_close: bool = True
    bridge_token_configured: bool = False

    @field_validator("ibkr_port")
    @classmethod
    def _block_live_ibkr_ports(cls, value: int) -> int:
        if value in _FORBIDDEN_LIVE_IBKR_PORTS:
            raise ValueError(
                f"Port {value} is a known IBKR LIVE port and is permanently blocked. "
                "Use paper port 7497 (TWS Paper) or 4002 (IB Gateway Paper)."
            )
        return value


class BridgeHeartbeatState(BaseModel):
    """Latest non-sensitive telemetry from the local IBKR Paper bar-close bridge."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connected: bool = False
    connection_state: ConnectionState = "disconnected"
    bridge_id: str | None = None
    account_id_masked: str = "unconfigured"
    host: str = "127.0.0.1"
    port: int = 7497
    last_heartbeat_utc: datetime | None = None
    last_bar_timestamp_utc: datetime | None = None
    last_symbol: FuturesRootSymbol | None = None
    last_timeframe: SetupTimeframe | None = None
    bars_received_count: int = Field(default=0, ge=0)
    last_evaluation_proof_id: str | None = None
    last_error: str | None = None


class MarketDataStatusResponse(BaseModel):
    """Combined configuration, local bridge heartbeat, and direct IBKR TWS status."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    config: MarketDataFeedConfig
    bridge: BridgeHeartbeatState
    direct_ibkr_connected: bool
    direct_ibkr_account_masked: str
    direct_ibkr_notes: str | None = None


