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

