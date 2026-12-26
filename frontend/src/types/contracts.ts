/**
 * Frozen 1:1 Zod + TypeScript contracts for FastPath (by Rockson Probabilities).
 * Every schema uses `.strict()` and aligns 1:1 with `backend/core/schemas.py`.
 */

import { z } from "zod";

export const AdapterTypeSchema = z.enum(["broker", "charting", "hybrid"]);
export type AdapterType = z.infer<typeof AdapterTypeSchema>;

export const ConnectionStateSchema = z.enum([
  "connected",
  "degraded",
  "disconnected",
  "mock",
]);
export type ConnectionState = z.infer<typeof ConnectionStateSchema>;

export const TaskTypeSchema = z.enum(["triage", "chart_vision", "eod_review"]);
export type TaskType = z.infer<typeof TaskTypeSchema>;

export const LLMProviderNameSchema = z.enum([
  "gemini",
  "anthropic",
  "openai",
  "openrouter",
  "ollama",
  "mock",
]);
export type LLMProviderName = z.infer<typeof LLMProviderNameSchema>;

export const RiskProfileTypeSchema = z.enum([
  "personal_compounding",
  "prop_firm_guardrails",
]);
export type RiskProfileType = z.infer<typeof RiskProfileTypeSchema>;

export const TrailingDrawdownModeSchema = z.enum([
  "none",
  "intraday_unrealized",
  "eod_realized",
  "static",
]);
export type TrailingDrawdownMode = z.infer<typeof TrailingDrawdownModeSchema>;

export const AssetClassSchema = z.enum([
  "equity",
  "futures",
  "etf",
  "forex",
  "crypto",
]);
export type AssetClass = z.infer<typeof AssetClassSchema>;

export const SignalDirectionSchema = z.enum(["long", "short", "neutral"]);
export type SignalDirection = z.infer<typeof SignalDirectionSchema>;

export const TradeDirectionSchema = z.enum([
  "long",
  "short",
  "flat_stand_aside",
]);
export type TradeDirection = z.infer<typeof TradeDirectionSchema>;

export const RecommendationStatusSchema = z.enum([
  "PENDING_HUMAN_REVIEW",
  "BLOCKED_BY_RISK_ENGINE",
  "DRAFTED_NON_EXECUTING",
  "DISMISSED",
]);
export type RecommendationStatus = z.infer<typeof RecommendationStatusSchema>;

export const AllowedSessionSchema = z.enum([
  "premarket",
  "rth_open",
  "midday",
  "power_hour",
]);
export type AllowedSession = z.infer<typeof AllowedSessionSchema>;

export const VWAPRelationSchema = z.enum(["above", "below", "near", "any"]);
export type VWAPRelation = z.infer<typeof VWAPRelationSchema>;

export const CapabilitiesManifestSchema = z
  .object({
    provider_id: z.string().min(1),
    display_name: z.string().min(1),
    adapter_type: AdapterTypeSchema,
    can_stream_quotes: z.boolean().default(false),
    can_receive_webhooks: z.boolean().default(false),
    can_read_positions: z.boolean().default(false),
    can_draft_orders: z.boolean().default(false),
    supports_mcp: z.boolean().default(false),
    connection_state: ConnectionStateSchema.default("disconnected"),
    notes: z.string().nullable().optional(),
  })
  .strict();
export type CapabilitiesManifest = z.infer<typeof CapabilitiesManifestSchema>;

export const LLMRouteConfigSchema = z
  .object({
    task_type: TaskTypeSchema,
    provider: LLMProviderNameSchema,
    model_id: z.string().min(1),
    temperature: z.number().min(0).max(2).default(0.1),
    max_tokens: z.number().int().min(64).max(16384).default(1024),
    timeout_seconds: z.number().positive().default(15.0),
    api_base: z.string().nullable().optional(),
    api_key_env_var: z
      .string()
      .regex(
        /^[A-Z][A-Z0-9_]*$/,
        "api_key_env_var must be an uppercase env var identifier (e.g. GEMINI_API_KEY)"
      )
      .nullable()
      .optional(),
  })
  .strict();
export type LLMRouteConfig = z.infer<typeof LLMRouteConfigSchema>;

export const QuantitativeFiltersSchema = z
  .object({
    min_rvol: z.number().min(0).default(1.0),
    vwap_relation: VWAPRelationSchema.default("any"),
    orb_window_minutes: z.number().int().min(1).max(120).nullable().optional(),
    min_atr: z.number().positive().nullable().optional(),
    allowed_sessions: z.array(AllowedSessionSchema).default(["rth_open"]),
  })
  .strict();
export type QuantitativeFilters = z.infer<typeof QuantitativeFiltersSchema>;

export const QualitativeLLMCriteriaSchema = z
  .object({
    setup_rubric: z.string().min(1),
    invalidation_signals: z.array(z.string()).min(1),
    min_confidence_score: z.number().min(0).max(1).default(0.65),
    require_chart_vision: z.boolean().default(false),
  })
  .strict();
export type QualitativeLLMCriteria = z.infer<
  typeof QualitativeLLMCriteriaSchema
>;

export const StrategyDefinitionSchema = z
  .object({
    strategy_id: z.string().min(1),
    name: z.string().min(1),
    version: z.string().min(1).default("1.0.0"),
    description: z.string().min(1),
    instruments: z.array(z.string()).min(1),
    timeframes: z.array(z.string()).min(1),
    quantitative_filters: QuantitativeFiltersSchema,
    llm_criteria: QualitativeLLMCriteriaSchema,
    tags: z.array(z.string()).default([]),
  })
  .strict();
export type StrategyDefinition = z.infer<typeof StrategyDefinitionSchema>;

export const AccountRiskProfileSchema = z
  .object({
    profile_id: z.string().min(1),
    name: z.string().min(1),
    profile_type: RiskProfileTypeSchema,
    starting_equity_usd: z.number().positive(),
    risk_per_trade_pct: z.number().positive().max(5.0),
    max_daily_loss_usd: z.number().positive(),
    max_trailing_drawdown_usd: z.number().positive().nullable().optional(),
    trailing_drawdown_mode: TrailingDrawdownModeSchema.default("none"),
    min_reward_to_risk: z.number().min(0.5).default(2.0),
    max_contracts_or_shares: z.number().int().min(1).default(10),
    max_concurrent_positions: z.number().int().min(1).default(2),
  })
  .strict()
  .superRefine((data, ctx) => {
    if (data.profile_type === "prop_firm_guardrails") {
      if (
        data.max_trailing_drawdown_usd === null ||
        data.max_trailing_drawdown_usd === undefined
      ) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message:
            "max_trailing_drawdown_usd is required for prop_firm_guardrails profiles",
          path: ["max_trailing_drawdown_usd"],
        });
      }
      if (data.trailing_drawdown_mode === "none") {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message:
            "trailing_drawdown_mode cannot be 'none' for prop_firm_guardrails profiles",
          path: ["trailing_drawdown_mode"],
        });
      }
    }
  });
export type AccountRiskProfile = z.infer<typeof AccountRiskProfileSchema>;

export const AccountSnapshotSchema = z
  .object({
    account_alias: z.string().min(1),
    current_equity_usd: z.number().positive(),
    high_water_mark_usd: z.number().positive(),
    realized_daily_pnl_usd: z.number().default(0),
    unrealized_open_pnl_usd: z.number().default(0),
    open_positions_count: z.number().int().min(0).default(0),
  })
  .strict();
export type AccountSnapshot = z.infer<typeof AccountSnapshotSchema>;

export const PositionSnapshotSchema = z
  .object({
    symbol: z.string().min(1),
    quantity: z.number().int(),
    average_entry_price: z.number().positive(),
    unrealized_pnl_usd: z.number().default(0),
  })
  .strict();
export type PositionSnapshot = z.infer<typeof PositionSnapshotSchema>;

export const MarketContextPayloadSchema = z
  .object({
    event_id: z.string().min(1),
    timestamp_utc: z.string().min(1),
    source_provider: z.string().min(1),
    symbol: z.string().min(1),
    asset_class: AssetClassSchema.default("futures"),
    timeframe: z.string().min(1),
    last_price: z.number().positive(),
    vwap: z.number().positive().nullable().optional(),
    atr_14: z.number().positive().nullable().optional(),
    rvol: z.number().min(0).nullable().optional(),
    orb_high: z.number().positive().nullable().optional(),
    orb_low: z.number().positive().nullable().optional(),
    point_value_usd: z.number().positive().default(1.0),
    signal_hint: SignalDirectionSchema.default("neutral"),
    chart_snapshot_url: z.string().nullable().optional(),
    metadata: z
      .record(z.string(), z.union([z.string(), z.number(), z.boolean()]))
      .default({}),
  })
  .strict();
export type MarketContextPayload = z.infer<typeof MarketContextPayloadSchema>;

export const LLMSetupAssessmentSchema = z
  .object({
    direction: TradeDirectionSchema,
    entry_price: z.number().positive(),
    stop_loss_price: z.number().positive(),
    take_profit_targets: z.array(z.number()).min(1),
    confidence_score: z.number().min(0).max(1),
    thesis_summary: z.string().min(1),
    invalidation_reason: z.string().min(1),
  })
  .strict();
export type LLMSetupAssessment = z.infer<typeof LLMSetupAssessmentSchema>;

export const EODReviewSummarySchema = z
  .object({
    session_date: z.string().min(1),
    discipline_score: z.number().min(0).max(1),
    edge_observations: z.array(z.string()),
    risk_adherence_notes: z.array(z.string()),
    next_session_focus: z.string().min(1),
  })
  .strict();
export type EODReviewSummary = z.infer<typeof EODReviewSummarySchema>;

export const RiskCheckResultSchema = z
  .object({
    approved: z.boolean(),
    circuit_breaker_triggered: z.boolean(),
    recommended_quantity: z.number().int().min(0),
    dollar_risk_usd: z.number().min(0),
    reward_to_risk: z.number().min(0),
    remaining_daily_loss_buffer_usd: z.number(),
    remaining_trailing_dd_buffer_usd: z.number().nullable().optional(),
    rejection_reasons: z.array(z.string()).default([]),
  })
  .strict();
export type RiskCheckResult = z.infer<typeof RiskCheckResultSchema>;

export const OrderTicketDraftSchema = z
  .object({
    draft_id: z.string().min(1),
    broker_provider_id: z.string().min(1),
    symbol: z.string().min(1),
    side: z.enum(["BUY", "SELL"]),
    quantity: z.number().int().min(1),
    entry_type: z.enum(["LIMIT", "STOP_LIMIT"]).default("LIMIT"),
    limit_price: z.number().positive(),
    stop_loss_price: z.number().positive(),
    take_profit_price: z.number().positive(),
    execution_mode: z.literal("NON_EXECUTING_DRAFT").default("NON_EXECUTING_DRAFT"),
    auto_execute: z.literal(false).default(false),
    human_confirmation_instructions: z.string().min(1),
  })
  .strict();
export type OrderTicketDraft = z.infer<typeof OrderTicketDraftSchema>;

export const TradeRecommendationCardSchema = z
  .object({
    card_id: z.string().min(1),
    created_at_utc: z.string().min(1),
    symbol: z.string().min(1),
    strategy_id: z.string().min(1),
    risk_profile_id: z.string().min(1),
    direction: TradeDirectionSchema,
    action_status: RecommendationStatusSchema,
    hitl_locked: z.literal(true).default(true),
    entry_price: z.number().positive(),
    stop_loss_price: z.number().positive(),
    take_profit_targets: z.array(z.number()).min(1),
    reward_to_risk: z.number().min(0),
    recommended_quantity: z.number().int().min(0),
    dollar_risk_usd: z.number().min(0),
    confidence_score: z.number().min(0).max(1),
    thesis_summary: z.string().min(1),
    invalidation_reason: z.string().min(1),
    risk_check: RiskCheckResultSchema,
    order_ticket_draft: OrderTicketDraftSchema.nullable().optional(),
    llm_route_used: z.string().min(1),
  })
  .strict();
export type TradeRecommendationCard = z.infer<
  typeof TradeRecommendationCardSchema
>;

export const PortableStrategyBundleSchema = z
  .object({
    bundle_version: z.string().default("1.0"),
    exported_by: z.string().default("FastPath"),
    strategy: StrategyDefinitionSchema,
    risk_profile: AccountRiskProfileSchema.nullable().optional(),
  })
  .strict();
export type PortableStrategyBundle = z.infer<
  typeof PortableStrategyBundleSchema
>;

export const StrategiesCatalogResponseSchema = z
  .object({
    strategies: z.array(StrategyDefinitionSchema),
    risk_profiles: z.array(AccountRiskProfileSchema),
  })
  .strict();
export type StrategiesCatalogResponse = z.infer<
  typeof StrategiesCatalogResponseSchema
>;

export const ExtensionPortSchema = z.enum([
  "data",
  "model_scorer",
  "visualization",
  "broker",
  "charting",
]);
export type ExtensionPort = z.infer<typeof ExtensionPortSchema>;

export const ExtensionTransportSchema = z.enum([
  "builtin",
  "python_entrypoint",
  "http_webhook",
  "cli_subprocess",
  "mcp",
]);
export type ExtensionTransport = z.infer<typeof ExtensionTransportSchema>;

export const VisualizationSeriesKindSchema = z.enum([
  "line",
  "band_upper",
  "band_lower",
  "bar",
  "level",
  "probability_density",
]);
export type VisualizationSeriesKind = z.infer<
  typeof VisualizationSeriesKindSchema
>;

export const ExtensionManifestSchema = z
  .object({
    extension_id: z.string().min(1),
    display_name: z.string().min(1),
    port: ExtensionPortSchema,
    transport: ExtensionTransportSchema,
    version: z.string().min(1).default("0.1.0"),
    enabled: z.boolean().default(true),
    connection_state: ConnectionStateSchema.default("connected"),
    description: z.string().min(1),
    endpoint_or_command: z.string().nullable().optional(),
    auth_env_var: z
      .string()
      .regex(
        /^[A-Z][A-Z0-9_]*$/,
        "auth_env_var must be an uppercase env var identifier (e.g. ML_SCORER_TOKEN)"
      )
      .nullable()
      .optional(),
    input_schema_name: z.string().min(1),
    output_schema_name: z.string().min(1),
    capabilities: z.array(z.string()).default([]),
  })
  .strict();
export type ExtensionManifest = z.infer<typeof ExtensionManifestSchema>;

export const VisualizationPointSchema = z
  .object({
    x: z.union([z.string(), z.number()]),
    y: z.number(),
    label: z.string().nullable().optional(),
  })
  .strict();
export type VisualizationPoint = z.infer<typeof VisualizationPointSchema>;

export const VisualizationSeriesSchema = z
  .object({
    series_id: z.string().min(1),
    label: z.string().min(1),
    kind: VisualizationSeriesKindSchema,
    points: z.array(VisualizationPointSchema).min(1),
  })
  .strict();
export type VisualizationSeries = z.infer<typeof VisualizationSeriesSchema>;

export const VisualizationOverlayPayloadSchema = z
  .object({
    overlay_id: z.string().min(1),
    source_extension_id: z.string().min(1),
    symbol: z.string().min(1),
    title: z.string().min(1),
    series: z.array(VisualizationSeriesSchema).min(1),
    summary_metrics: z
      .record(z.string(), z.union([z.string(), z.number(), z.boolean()]))
      .default({}),
  })
  .strict();
export type VisualizationOverlayPayload = z.infer<
  typeof VisualizationOverlayPayloadSchema
>;

export const BatchSetupItemSchema = z
  .object({
    market_context: MarketContextPayloadSchema,
    realized_outcome: z.enum(["win", "loss"]).nullable().optional(),
  })
  .strict();
export type BatchSetupItem = z.infer<typeof BatchSetupItemSchema>;

export const BatchEvaluationRequestSchema = z
  .object({
    items: z.array(BatchSetupItemSchema).min(1).max(500),
    strategy_id: z.string().min(1).default("orb_breakout"),
    risk_profile_id: z.string().min(1).default("prop_firm_50k"),
    scorer_extension_id: z.string().nullable().optional(),
  })
  .strict();
export type BatchEvaluationRequest = z.infer<
  typeof BatchEvaluationRequestSchema
>;

export const BatchEvaluationResponseSchema = z
  .object({
    total_evaluated: z.number().int().min(0),
    approved_count: z.number().int().min(0),
    blocked_count: z.number().int().min(0),
    mean_confidence_score: z.number().min(0).max(1),
    brier_score: z.number().min(0).max(1).nullable().optional(),
    scorer_used: z.string().min(1),
    cards: z.array(TradeRecommendationCardSchema),
  })
  .strict();
export type BatchEvaluationResponse = z.infer<
  typeof BatchEvaluationResponseSchema
>;

// ---------------------------------------------------------------------------
// Slice 0: Futures Contracts, Decoupled Multi-Account Envelope & Provenance
// ---------------------------------------------------------------------------

export const FuturesRootSymbolSchema = z.enum(["MNQ", "NQ", "MES", "ES"]);
export type FuturesRootSymbol = z.infer<typeof FuturesRootSymbolSchema>;

export const RollScheduleKindSchema = z.enum([
  "cme_quarterly_equity_index",
  "nymex_monthly",
]);
export type RollScheduleKind = z.infer<typeof RollScheduleKindSchema>;

export const CurrencyCodeSchema = z.enum(["USD", "CAD"]);
export type CurrencyCode = z.infer<typeof CurrencyCodeSchema>;

export const DisplayCurrencyModeSchema = z.enum(["USD_ONLY", "USD_WITH_CAD"]);
export type DisplayCurrencyMode = z.infer<typeof DisplayCurrencyModeSchema>;

export const ClassicPatternIdSchema = z.enum([
  "orb_15m",
  "vwap_reclaim",
  "bull_flag",
  "opening_drive_bos",
  "fair_price_reversion",
]);
export type ClassicPatternId = z.infer<typeof ClassicPatternIdSchema>;

export const VolatilityBracketTierSchema = z.enum([
  "standard_25_38",
  "expanded_50_76",
]);
export type VolatilityBracketTier = z.infer<typeof VolatilityBracketTierSchema>;

export const SessionPlaybookPresetSchema = z.enum([
  "single_custom",
  "jjsimon_full_session",
  "classic_momentum",
  "all_patterns",
]);
export type SessionPlaybookPreset = z.infer<typeof SessionPlaybookPresetSchema>;

export const SessionAnchorStatusSchema = z.enum([
  "ANCHORED_FROM_BARS",
  "ANCHORED_FROM_OVERRIDE",
  "SESSION_ANCHOR_MISSING",
]);
export type SessionAnchorStatus = z.infer<typeof SessionAnchorStatusSchema>;

export const PlaybookArbitrationOutcomeSchema = z.enum([
  "SINGLE_DETECTED",
  "CONFLUENCE_BOOSTED",
  "CONFLICT_STAND_ASIDE",
  "PRIORITY_RESOLVED",
  "NONE_DETECTED",
]);
export type PlaybookArbitrationOutcome = z.infer<
  typeof PlaybookArbitrationOutcomeSchema
>;

export const ConflictResolutionPolicySchema = z.enum([
  "stand_aside",
  "priority_order",
]);
export type ConflictResolutionPolicy = z.infer<
  typeof ConflictResolutionPolicySchema
>;

export const ActiveBracketStatusSchema = z.enum([
  "OPEN",
  "STOP_HIT",
  "TARGET_HIT",
]);
export type ActiveBracketStatus = z.infer<typeof ActiveBracketStatusSchema>;

export const PositionDirectionSchema = z.enum(["long", "short"]);
export type PositionDirection = z.infer<typeof PositionDirectionSchema>;

export const ContractSizeTierSchema = z.enum(["MICRO", "MINI"]);
export type ContractSizeTier = z.infer<typeof ContractSizeTierSchema>;

export const Stage2VisionVerdictSchema = z.enum([
  "CONFIRMED",
  "WEAK_STRUCTURE_CAUTION",
  "VETO_VISUAL_TRAP",
]);
export type Stage2VisionVerdict = z.infer<typeof Stage2VisionVerdictSchema>;

export const SetupTimeframeSchema = z.enum(["1m", "5m", "15m"]);
export type SetupTimeframe = z.infer<typeof SetupTimeframeSchema>;

export const SetupGradeSchema = z.enum(["A+", "A", "B+", "B", "PASS"]);
export type SetupGrade = z.infer<typeof SetupGradeSchema>;

export const MarketRegimeTagSchema = z.enum([
  "trend_expansion",
  "range_chop",
  "high_volatility",
  "htf_resistance_near",
]);
export type MarketRegimeTag = z.infer<typeof MarketRegimeTagSchema>;

export const PlatformTargetSchema = z.enum([
  "ibkr_paper",
  "topstepx",
  "tradovate",
  "ninjatrader",
  "ftmo",
  "generic",
]);
export type PlatformTarget = z.infer<typeof PlatformTargetSchema>;

export const DailyLossModeSchema = z.enum([
  "hard_breach",
  "soft_daily_pause",
  "personal_guardrail",
]);
export type DailyLossMode = z.infer<typeof DailyLossModeSchema>;

export const ExecutionConstraintSchema = z.enum([
  "hitl_manual_only",
  "ibkr_paper_untransmitted",
]);
export type ExecutionConstraint = z.infer<typeof ExecutionConstraintSchema>;

export const AccountStageSchema = z.enum([
  "PAPER_LEARNING",
  "EVAL_FRESH",
  "EVAL_NEAR_TARGET",
  "FUNDED_NEAR_FLOOR",
  "FUNDED_BUILDING_BUFFER",
  "FUNDED_PAYOUT_READY",
]);
export type AccountStage = z.infer<typeof AccountStageSchema>;

export const AccountRoutingDecisionSchema = z.enum([
  "EXECUTE_MANUAL",
  "DOWNSIZED_FOR_STATE",
  "SKIP_CONSISTENCY_GUARD",
  "SKIP_BUFFER_PRESERVATION",
  "SKIP_SETUP_GRADE_FOR_STAGE",
  "QUEUED_ROTATION_GUARD",
  "BLOCKED_CIRCUIT_BREAKER",
]);
export type AccountRoutingDecision = z.infer<
  typeof AccountRoutingDecisionSchema
>;

export const PortfolioRoutingModeSchema = z.enum([
  "single_active",
  "multi_account_tailored",
]);
export type PortfolioRoutingMode = z.infer<typeof PortfolioRoutingModeSchema>;

export const DecisionPrimitiveKindSchema = z.enum(["noul", "choice", "score"]);
export type DecisionPrimitiveKind = z.infer<typeof DecisionPrimitiveKindSchema>;

export const CatalystImpactSchema = z.enum(["high", "medium"]);
export type CatalystImpact = z.infer<typeof CatalystImpactSchema>;

export const TradeOutcomeStatusSchema = z.enum([
  "TAKEN_WIN",
  "TAKEN_LOSS",
  "TAKEN_BREAKEVEN",
  "SKIPPED",
  "MISSED",
  "BLOCKED",
]);
export type TradeOutcomeStatus = z.infer<typeof TradeOutcomeStatusSchema>;

export const AlertChannelKindSchema = z.enum([
  "browser_push",
  "slack_webhook",
  "discord_webhook",
]);
export type AlertChannelKind = z.infer<typeof AlertChannelKindSchema>;

export const DecisionDriverNameSchema = z.enum([
  "offline_deterministic",
  "jev_openrouter",
  "neohorse_local",
  "flash_fallback",
]);
export type DecisionDriverName = z.infer<typeof DecisionDriverNameSchema>;

export const FuturesContractSpecSchema = z
  .object({
    symbol: FuturesRootSymbolSchema,
    display_name: z.string().min(1),
    front_month_code: z.string().nullable().optional(),
    micro_pair_symbol: FuturesRootSymbolSchema.nullable().optional(),
    tick_size: z.number().positive(),
    tick_value_usd: z.number().positive(),
    point_value_usd: z.number().positive(),
    quote_currency: CurrencyCodeSchema.default("USD"),
    roll_schedule: RollScheduleKindSchema.default("cme_quarterly_equity_index"),
  })
  .strict();
export type FuturesContractSpec = z.infer<typeof FuturesContractSpecSchema>;

export const OHLCVBarSchema = z
  .object({
    timestamp_utc: z.string().min(1),
    open: z.number().positive(),
    high: z.number().positive(),
    low: z.number().positive(),
    close: z.number().positive(),
    volume: z.number().min(0),
  })
  .strict()
  .superRefine((data, ctx) => {
    if (data.high < Math.max(data.open, data.close, data.low)) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "high must be >= max(open, close, low)",
        path: ["high"],
      });
    }
    if (data.low > Math.min(data.open, data.close, data.high)) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "low must be <= min(open, close, high)",
        path: ["low"],
      });
    }
  });
export type OHLCVBar = z.infer<typeof OHLCVBarSchema>;

export const SessionAnchorOverrideSchema = z
  .object({
    fair_price_anchor: z.number().positive().nullable().optional(),
    opening_candle_range_pts: z.number().min(0).nullable().optional(),
    volatility_bracket_tier: VolatilityBracketTierSchema.nullable().optional(),
    orb_15m_high: z.number().positive().nullable().optional(),
    orb_15m_low: z.number().positive().nullable().optional(),
  })
  .strict()
  .superRefine((data, ctx) => {
    if (
      data.orb_15m_high != null &&
      data.orb_15m_low != null &&
      data.orb_15m_low > data.orb_15m_high
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "orb_15m_low must be <= orb_15m_high",
        path: ["orb_15m_low"],
      });
    }
  });
export type SessionAnchorOverride = z.infer<typeof SessionAnchorOverrideSchema>;

export const SessionContextTelemetrySchema = z
  .object({
    symbol: FuturesRootSymbolSchema,
    timeframe: SetupTimeframeSchema,
    evaluated_at_utc: z.string().min(1),
    bar_count: z.number().int().min(0),
    last_close: z.number().positive(),
    session_vwap: z.number().positive(),
    rvol: z.number().min(0),
    atr_14: z.number().min(0),
    anchor_status: SessionAnchorStatusSchema.default("ANCHORED_FROM_BARS"),
    initial_open_anchor: z.number().positive().nullable().optional(),
    fair_price_anchor: z.number().positive().nullable().optional(),
    fair_price_relocated: z.boolean().default(false),
    consolidation_box_high: z.number().positive().nullable().optional(),
    consolidation_box_low: z.number().positive().nullable().optional(),
    opening_candle_range_pts: z.number().min(0).nullable().optional(),
    volatility_bracket_tier: VolatilityBracketTierSchema.nullable().optional(),
    orb_15m_high: z.number().positive().nullable().optional(),
    orb_15m_low: z.number().positive().nullable().optional(),
    extension_efficiency: z.number().min(0).max(1).nullable().optional(),
    trend_15m: SignalDirectionSchema.default("neutral"),
    trend_1h: SignalDirectionSchema.default("neutral"),
  })
  .strict();
export type SessionContextTelemetry = z.infer<
  typeof SessionContextTelemetrySchema
>;

export const MultiTimeframeContextSchema = z
  .object({
    orb_15m_high: z.number().positive().nullable().optional(),
    orb_15m_low: z.number().positive().nullable().optional(),
    trend_15m: SignalDirectionSchema.default("neutral"),
    trend_1h: SignalDirectionSchema.default("neutral"),
    nearest_1h_resistance: z.number().positive().nullable().optional(),
    nearest_1h_support: z.number().positive().nullable().optional(),
    prior_day_high: z.number().positive().nullable().optional(),
    prior_day_low: z.number().positive().nullable().optional(),
    fair_price_anchor: z.number().positive().nullable().optional(),
    opening_candle_range_pts: z.number().min(0).nullable().optional(),
    volatility_bracket_tier: VolatilityBracketTierSchema.nullable().optional(),
    fair_price_relocated: z.boolean().default(false),
    consolidation_box_high: z.number().positive().nullable().optional(),
    consolidation_box_low: z.number().positive().nullable().optional(),
    bos_pivot_price: z.number().positive().nullable().optional(),
    swing_prominence_pts: z.number().min(0).nullable().optional(),
    extension_efficiency: z.number().min(0).max(1).nullable().optional(),
    anchor_status: SessionAnchorStatusSchema.default("ANCHORED_FROM_BARS"),
    initial_open_anchor: z.number().positive().nullable().optional(),
  })
  .strict();
export type MultiTimeframeContext = z.infer<typeof MultiTimeframeContextSchema>;

export const ActivePositionStateSchema = z
  .object({
    plan_id: z.string().min(1),
    setup_id: z.string().min(1),
    proof_id: z.string().min(1),
    pattern_id: ClassicPatternIdSchema,
    setup_grade: SetupGradeSchema,
    predicted_probability: z.number().min(0).max(1).default(0.7),
    symbol: FuturesRootSymbolSchema,
    execution_symbol: FuturesRootSymbolSchema,
    direction: PositionDirectionSchema,
    contracts: z.number().int().min(1),
    entry_price: z.number().positive(),
    stop_loss_price: z.number().positive(),
    take_profit_price: z.number().positive(),
    applied_r_multiple: z.number().positive(),
    dollar_risk_usd: z.number().min(0),
    projected_reward_usd: z.number().min(0),
    opened_at_utc: z.string().min(1),
    peak_favorable_price: z.number().positive(),
    peak_unrealized_pnl_usd: z.number().min(0).default(0),
    current_unrealized_pnl_usd: z.number().default(0),
    bracket_hit_status: ActiveBracketStatusSchema.default("OPEN"),
  })
  .strict();
export type ActivePositionState = z.infer<typeof ActivePositionStateSchema>;

export const ScheduledCatalystWindowSchema = z
  .object({
    event_id: z.string().min(1),
    label: z.string().min(1),
    release_at_utc: z.string().min(1),
    impact: CatalystImpactSchema.default("high"),
  })
  .strict();
export type ScheduledCatalystWindow = z.infer<
  typeof ScheduledCatalystWindowSchema
>;

export const TradeSetupSchema = z
  .object({
    setup_id: z.string().min(1),
    proof_id: z.string().min(1),
    evaluated_at_utc: z.string().min(1),
    symbol: FuturesRootSymbolSchema,
    front_month_code: z.string().nullable().optional(),
    timeframe: SetupTimeframeSchema,
    pattern_id: ClassicPatternIdSchema,
    direction: TradeDirectionSchema,
    entry_zone_low: z.number().positive(),
    entry_zone_high: z.number().positive(),
    reference_entry_price: z.number().positive(),
    structural_stop_price: z.number().positive(),
    stop_distance_points: z.number().positive(),
    stop_ticks: z.number().int().min(1),
    reference_r_multiples: z.array(z.number()).min(1).default([1.5, 2.0, 3.0]),
    setup_grade: SetupGradeSchema,
    calibrated_probability: z.number().min(0).max(1),
    regime_tag: MarketRegimeTagSchema,
    htf_context: MultiTimeframeContextSchema.nullable().optional(),
    thesis_summary: z.string().min(1),
    bear_risks: z.array(z.string()).default([]),
    validity_window_seconds: z.number().int().min(15).max(3600).default(180),
    valid_until_utc: z.string().nullable().optional(),
    confluence_patterns: z.array(ClassicPatternIdSchema).default([]),
    arbitration_outcome: PlaybookArbitrationOutcomeSchema.default("SINGLE_DETECTED"),
  })
  .strict()
  .superRefine((data, ctx) => {
    if (data.entry_zone_low > data.entry_zone_high) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "entry_zone_low must be <= entry_zone_high",
        path: ["entry_zone_low"],
      });
    }
  });
export type TradeSetup = z.infer<typeof TradeSetupSchema>;

export const ScalingTierSchema = z
  .object({
    min_profit_buffer_usd: z.number().min(0),
    max_micro_contracts: z.number().int().min(1),
    max_mini_contracts: z.number().int().min(0),
  })
  .strict();
export type ScalingTier = z.infer<typeof ScalingTierSchema>;

export const RuleProfileSchema = z
  .object({
    profile_id: z.string().min(1),
    firm_name: z.string().min(1),
    display_name: z.string().min(1),
    profile_type: RiskProfileTypeSchema,
    platform_target: PlatformTargetSchema.default("topstepx"),
    account_currency: CurrencyCodeSchema.default("USD"),
    starting_equity_usd: z.number().positive(),
    trailing_drawdown_mode: TrailingDrawdownModeSchema.default("eod_realized"),
    max_trailing_drawdown_usd: z.number().positive().nullable().optional(),
    drawdown_lock_equity_usd: z.number().positive().nullable().optional(),
    max_daily_loss_usd: z.number().positive(),
    daily_loss_mode: DailyLossModeSchema.default("soft_daily_pause"),
    profit_target_usd: z.number().positive().nullable().optional(),
    consistency_cap_pct: z.number().positive().max(100).nullable().optional(),
    default_risk_per_trade_usd: z.number().positive().default(150.0),
    eval_target_r_multiple: z.number().min(0.5).default(2.0),
    min_reward_to_risk: z.number().min(0.5).default(1.2),
    min_contracts: z.number().int().min(1).default(1),
    max_micro_contracts: z.number().int().min(1).default(10),
    max_mini_contracts: z.number().int().min(0).default(2),
    max_concurrent_positions: z.number().int().min(1).default(1),
    scaling_tiers: z.array(ScalingTierSchema).default([]),
    mandatory_flatten_time_et: z.string().nullable().optional().default("16:45"),
    session_cutoff_time_et: z.string().nullable().optional(),
    max_trades_per_day: z.number().int().min(1).nullable().optional(),
    max_consecutive_losses_per_day: z.number().int().min(1).nullable().optional(),
    near_target_threshold_usd: z.number().positive().default(500.0),
    funded_near_floor_buffer_usd: z.number().positive().default(1000.0),
    funded_payout_buffer_usd: z.number().positive().nullable().optional(),
    min_winning_days_for_payout: z.number().int().min(0).default(0),
    min_winning_day_profit_usd: z.number().positive().default(150.0),
    news_blackout_minutes: z.number().int().min(0).default(0),
    execution_constraint: ExecutionConstraintSchema.default("hitl_manual_only"),
  })
  .strict()
  .superRefine((data, ctx) => {
    if (data.profile_type === "prop_firm_guardrails") {
      if (
        data.max_trailing_drawdown_usd === null ||
        data.max_trailing_drawdown_usd === undefined
      ) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message:
            "max_trailing_drawdown_usd is required for prop_firm_guardrails profiles",
          path: ["max_trailing_drawdown_usd"],
        });
      }
      if (data.trailing_drawdown_mode === "none") {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message:
            "trailing_drawdown_mode cannot be 'none' for prop_firm_guardrails profiles",
          path: ["trailing_drawdown_mode"],
        });
      }
    }
  });
export type RuleProfile = z.infer<typeof RuleProfileSchema>;

export const AccountStateSchema = z
  .object({
    account_id: z.string().min(1),
    label: z.string().min(1),
    rule_profile_id: z.string().min(1),
    account_stage: AccountStageSchema.default("EVAL_FRESH"),
    enabled_for_scanning: z.boolean().default(true),
    priority_rank: z.number().int().min(1).default(1),
    current_balance_usd: z.number().positive(),
    high_water_mark_usd: z.number().positive(),
    realized_daily_pnl_usd: z.number().default(0),
    unrealized_open_pnl_usd: z.number().default(0),
    distance_to_drawdown_floor_usd: z.number(),
    remaining_daily_loss_usd: z.number(),
    remaining_to_target_usd: z.number().nullable().optional(),
    risk_per_trade_override_usd: z.number().positive().nullable().optional(),
    display_currency: DisplayCurrencyModeSchema.default("USD_WITH_CAD"),
    fx_rate_to_account: z.number().positive().default(1.0),
    fx_usd_to_cad_display: z.number().positive().default(1.38),
    open_positions_count: z.number().int().min(0).default(0),
    trades_taken_today: z.number().int().min(0).default(0),
    auto_lifecycle_stage: z.boolean().default(true),
    consecutive_losses_today: z.number().int().min(0).default(0),
    qualifying_winning_days: z.number().int().min(0).default(0),
    active_position: ActivePositionStateSchema.nullable().optional(),
    last_routed_setup_at_utc: z.string().nullable().optional(),
  })
  .strict();
export type AccountState = z.infer<typeof AccountStateSchema>;

export const PortfolioRoutingPolicySchema = z
  .object({
    mode: PortfolioRoutingModeSchema.default("single_active"),
    max_correlated_accounts_per_setup: z.number().int().min(1).default(1),
    max_portfolio_dollar_risk_usd: z.number().positive().nullable().optional(),
    enable_rotation_queue: z.boolean().default(false),
    prefer_funded_on_a_plus: z.boolean().default(true),
  })
  .strict();
export type PortfolioRoutingPolicy = z.infer<
  typeof PortfolioRoutingPolicySchema
>;

export const TailoredOrderPlanSchema = z
  .object({
    plan_id: z.string().min(1),
    setup_id: z.string().min(1),
    account_id: z.string().min(1),
    account_label: z.string().min(1),
    account_stage: AccountStageSchema,
    routing_decision: AccountRoutingDecisionSchema,
    suitability_score: z.number().min(0).max(1),
    hitl_locked: z.literal(true).default(true),
    execution_symbol: FuturesRootSymbolSchema,
    downshifted_from_symbol: FuturesRootSymbolSchema.nullable().optional(),
    recommended_contracts: z.number().int().min(0),
    entry_price: z.number().positive(),
    stop_loss_price: z.number().positive(),
    take_profit_price: z.number().positive(),
    stop_ticks: z.number().int().min(1),
    target_ticks: z.number().int().min(1),
    applied_r_multiple: z.number().positive(),
    dollar_risk_usd: z.number().min(0),
    projected_reward_usd: z.number().min(0),
    pct_of_dd_floor_risked: z.number().min(0),
    post_stop_daily_buffer_usd: z.number(),
    post_stop_dd_buffer_usd: z.number(),
    tailoring_rationale: z.string().min(1),
    platform_target: PlatformTargetSchema.default("generic"),
    contract_tier: ContractSizeTierSchema.default("MICRO"),
    worst_acceptable_entry_price: z.number().positive().nullable().optional(),
    atm_template_hint: z.string().nullable().optional(),
    order_ticket_draft: OrderTicketDraftSchema.nullable().optional(),
  })
  .strict()
  .superRefine((data, ctx) => {
    const actionable =
      data.routing_decision === "EXECUTE_MANUAL" ||
      data.routing_decision === "DOWNSIZED_FOR_STATE";
    if (actionable) {
      if (data.recommended_contracts < 1) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message:
            "recommended_contracts must be >= 1 for actionable routing decisions",
          path: ["recommended_contracts"],
        });
      }
    } else {
      if (data.recommended_contracts !== 0) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message:
            "recommended_contracts must be 0 for non-actionable routing decisions",
          path: ["recommended_contracts"],
        });
      }
      if (data.dollar_risk_usd !== 0) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message:
            "dollar_risk_usd must be 0 for non-actionable routing decisions",
          path: ["dollar_risk_usd"],
        });
      }
      if (data.order_ticket_draft !== null && data.order_ticket_draft !== undefined) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message:
            "order_ticket_draft must be null for non-actionable routing decisions",
          path: ["order_ticket_draft"],
        });
      }
    }
  });
export type TailoredOrderPlan = z.infer<typeof TailoredOrderPlanSchema>;

export const SetupEvaluationEnvelopeSchema = z
  .object({
    envelope_id: z.string().min(1),
    evaluated_at_utc: z.string().min(1),
    setup: TradeSetupSchema,
    routing_policy: PortfolioRoutingPolicySchema,
    account_plans: z.array(TailoredOrderPlanSchema).min(1),
    portfolio_warnings: z.array(z.string()).default([]),
  })
  .strict();
export type SetupEvaluationEnvelope = z.infer<
  typeof SetupEvaluationEnvelopeSchema
>;

export const DecisionQuestionSchema = z
  .object({
    question_id: z.string().min(1),
    kind: DecisionPrimitiveKindSchema,
    prompt: z.string().min(1),
    options: z.array(z.string()).default([]),
  })
  .strict();
export type DecisionQuestion = z.infer<typeof DecisionQuestionSchema>;

export const DecisionAnswerSchema = z
  .object({
    question_id: z.string().min(1),
    kind: DecisionPrimitiveKindSchema,
    probability_true: z.number().min(0).max(1).nullable().optional(),
    selected_option: z.string().nullable().optional(),
    option_probabilities: z.record(z.string(), z.number()).default({}),
    continuous_score: z.number().nullable().optional(),
    confidence: z.number().min(0).max(1),
  })
  .strict();
export type DecisionAnswer = z.infer<typeof DecisionAnswerSchema>;

export const DecisionBatchResultSchema = z
  .object({
    provider_used: z.string().min(1),
    latency_ms: z.number().min(0),
    input_tokens: z.number().int().min(0).default(0),
    answers: z.array(DecisionAnswerSchema),
  })
  .strict();
export type DecisionBatchResult = z.infer<typeof DecisionBatchResultSchema>;

export const ProvenanceRecordSchema = z
  .object({
    proof_id: z.string().min(1),
    created_at_utc: z.string().min(1),
    symbol: FuturesRootSymbolSchema,
    timeframe: z.string().min(1),
    pattern_id: ClassicPatternIdSchema,
    input_bars: z.array(OHLCVBarSchema).min(1),
    stage0_passed: z.boolean(),
    stage0_trace: z.string().min(1),
    stage1_decision: DecisionBatchResultSchema.nullable().optional(),
    stage2_prompt_sha256: z.string().nullable().optional(),
    stage2_chart_sha256: z.string().nullable().optional(),
    stage2_vision_verdict: Stage2VisionVerdictSchema.nullable().optional(),
    stage2_vision_notes: z.string().nullable().optional(),
    tokens_spent: z.number().int().min(0).default(0),
    account_evaluation_traces: z.array(z.string()).default([]),
    evaluated_patterns: z.array(ClassicPatternIdSchema).default([]),
    confluence_patterns: z.array(ClassicPatternIdSchema).default([]),
    arbitration_outcome: PlaybookArbitrationOutcomeSchema.default("NONE_DETECTED"),
  })
  .strict();
export type ProvenanceRecord = z.infer<typeof ProvenanceRecordSchema>;

export const TradeOutcomeSchema = z
  .object({
    outcome_id: z.string().min(1),
    recorded_at_utc: z.string().min(1),
    account_id: z.string().min(1),
    setup_id: z.string().min(1),
    plan_id: z.string().min(1),
    proof_id: z.string().min(1),
    symbol: FuturesRootSymbolSchema,
    execution_symbol: FuturesRootSymbolSchema,
    pattern_id: ClassicPatternIdSchema,
    setup_grade: SetupGradeSchema,
    predicted_probability: z.number().min(0).max(1),
    status: TradeOutcomeStatusSchema,
    contracts: z.number().int().min(0),
    planned_entry_price: z.number().positive(),
    actual_fill_price: z.number().positive().nullable().optional(),
    actual_exit_price: z.number().positive().nullable().optional(),
    slippage_ticks: z.number().default(0),
    fees_usd: z.number().min(0).default(0),
    realized_pnl_usd: z.number().default(0),
    realized_r_multiple: z.number().default(0),
    adherence_tags: z.array(z.string()).default([]),
    notes: z.string().nullable().optional(),
    broker_execution_id: z.string().nullable().optional(),
  })
  .strict();
export type TradeOutcome = z.infer<typeof TradeOutcomeSchema>;

export const PatternPerformanceBucketSchema = z
  .object({
    key: z.string().min(1),
    total_logged: z.number().int().min(0),
    taken_count: z.number().int().min(0),
    win_count: z.number().int().min(0),
    loss_count: z.number().int().min(0),
    win_rate: z.number().min(0).max(1),
    avg_r_multiple: z.number(),
    net_pnl_usd: z.number(),
  })
  .strict();
export type PatternPerformanceBucket = z.infer<
  typeof PatternPerformanceBucketSchema
>;

export const AnalyticsSummarySchema = z
  .object({
    total_evaluations: z.number().int().min(0),
    stage0_pass_count: z.number().int().min(0),
    stage1_veto_count: z.number().int().min(0),
    total_outcomes: z.number().int().min(0),
    taken_trades: z.number().int().min(0),
    skipped_or_missed: z.number().int().min(0),
    win_rate: z.number().min(0).max(1),
    profit_factor: z.number().nullable().optional(),
    avg_realized_r: z.number().default(0),
    net_realized_pnl_usd: z.number().default(0),
    avg_slippage_ticks: z.number().default(0),
    brier_score: z.number().nullable().optional(),
    total_tokens_spent: z.number().int().min(0).default(0),
    by_pattern: z.array(PatternPerformanceBucketSchema).default([]),
    by_grade: z.array(PatternPerformanceBucketSchema).default([]),
  })
  .strict();
export type AnalyticsSummary = z.infer<typeof AnalyticsSummarySchema>;

export const AIProviderDiagnosticStatusSchema = z.enum([
  "verified",
  "configured_untested",
  "missing_env_var",
  "unreachable",
  "offline_mock",
]);
export type AIProviderDiagnosticStatus = z.infer<
  typeof AIProviderDiagnosticStatusSchema
>;

export const AIProviderStatusItemSchema = z
  .object({
    provider_id: LLMProviderNameSchema,
    display_name: z.string().min(1),
    api_key_env_var: z.string().nullable().optional(),
    env_var_present: z.boolean(),
    active_for_tasks: z.array(TaskTypeSchema).default([]),
    status: AIProviderDiagnosticStatusSchema,
    default_model_id: z.string().min(1),
    endpoint_hint: z.string().min(1),
    last_tested_at_utc: z.string().nullable().optional(),
    latency_ms: z.number().min(0).nullable().optional(),
    status_detail: z.string().min(1),
  })
  .strict();
export type AIProviderStatusItem = z.infer<typeof AIProviderStatusItemSchema>;

export const AIProviderTestRequestSchema = z
  .object({
    provider_id: LLMProviderNameSchema,
    model_id: z.string().nullable().optional(),
    api_key_env_var: z
      .string()
      .regex(
        /^[A-Z][A-Z0-9_]*$/,
        "api_key_env_var must be an uppercase env var identifier (e.g. OPENROUTER_API_KEY)"
      )
      .nullable()
      .optional(),
    api_base: z.string().nullable().optional(),
  })
  .strict();
export type AIProviderTestRequest = z.infer<typeof AIProviderTestRequestSchema>;

export const AIProviderTestResponseSchema = z
  .object({
    provider_id: LLMProviderNameSchema,
    ok: z.boolean(),
    status: AIProviderDiagnosticStatusSchema,
    latency_ms: z.number().min(0),
    tested_at_utc: z.string().min(1),
    model_tested: z.string().min(1),
    env_var_checked: z.string().nullable().optional(),
    env_var_present: z.boolean(),
    message: z.string().min(1),
  })
  .strict();
export type AIProviderTestResponse = z.infer<
  typeof AIProviderTestResponseSchema
>;

export const AIModelCategorySchema = z.enum(["system1_decision", "system2_llm"]);
export type AIModelCategory = z.infer<typeof AIModelCategorySchema>;

export const OpenRouterCatalogSourceSchema = z.enum([
  "live_catalog",
  "fallback_curated",
]);
export type OpenRouterCatalogSource = z.infer<
  typeof OpenRouterCatalogSourceSchema
>;

export const AIModelOptionSchema = z
  .object({
    model_id: z.string().min(1),
    display_name: z.string().min(1),
    category: AIModelCategorySchema,
  })
  .strict();
export type AIModelOption = z.infer<typeof AIModelOptionSchema>;

export const OpenRouterModelCatalogSchema = z
  .object({
    source: OpenRouterCatalogSourceSchema,
    fetched_at_utc: z.string().min(1),
    system1_models: z.array(AIModelOptionSchema),
    system2_models: z.array(AIModelOptionSchema),
  })
  .strict();
export type OpenRouterModelCatalog = z.infer<
  typeof OpenRouterModelCatalogSchema
>;

export const MarketDataSourceModeSchema = z.enum([
  "replay_fixtures",
  "ibkr_local_bridge",
  "ibkr_direct_local",
]);
export type MarketDataSourceMode = z.infer<typeof MarketDataSourceModeSchema>;

export const MarketDataFeedConfigSchema = z
  .object({
    source_mode: MarketDataSourceModeSchema.default("replay_fixtures"),
    ibkr_host: z.string().min(1).max(128).default("127.0.0.1"),
    ibkr_port: z
      .number()
      .int()
      .min(1)
      .max(65535)
      .refine((p) => p !== 7496 && p !== 4001, {
        message:
          "Live IBKR ports (7496, 4001) are permanently blocked. Use paper port 7497 or 4002.",
      })
      .default(7497),
    ibkr_client_id: z.number().int().min(1).max(9999).default(41),
    poll_interval_sec: z.number().int().min(5).max(300).default(15),
    bar_count: z.number().int().min(4).max(200).default(24),
    auto_evaluate_on_close: z.boolean().default(true),
    bridge_token_configured: z.boolean().default(false),
  })
  .strict();
export type MarketDataFeedConfig = z.infer<typeof MarketDataFeedConfigSchema>;

export const BridgeHeartbeatStateSchema = z
  .object({
    connected: z.boolean().default(false),
    connection_state: ConnectionStateSchema.default("disconnected"),
    bridge_id: z.string().nullable().optional(),
    account_id_masked: z.string().default("unconfigured"),
    host: z.string().default("127.0.0.1"),
    port: z.number().int().min(1).max(65535).default(7497),
    last_heartbeat_utc: z.string().nullable().optional(),
    last_bar_timestamp_utc: z.string().nullable().optional(),
    last_symbol: FuturesRootSymbolSchema.nullable().optional(),
    last_timeframe: SetupTimeframeSchema.nullable().optional(),
    bars_received_count: z.number().int().min(0).default(0),
    last_evaluation_proof_id: z.string().nullable().optional(),
    last_error: z.string().nullable().optional(),
  })
  .strict();
export type BridgeHeartbeatState = z.infer<typeof BridgeHeartbeatStateSchema>;

export const MarketDataStatusResponseSchema = z
  .object({
    config: MarketDataFeedConfigSchema,
    bridge: BridgeHeartbeatStateSchema,
    direct_ibkr_connected: z.boolean(),
    direct_ibkr_account_masked: z.string(),
    direct_ibkr_notes: z.string().nullable().optional(),
  })
  .strict();
export type MarketDataStatusResponse = z.infer<
  typeof MarketDataStatusResponseSchema
>;


