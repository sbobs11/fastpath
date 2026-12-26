import { z } from "zod";
import {
  AIProviderStatusItem,
  AIProviderStatusItemSchema,
  AIProviderTestRequest,
  AIProviderTestRequestSchema,
  AIProviderTestResponse,
  AIProviderTestResponseSchema,
  AccountRiskProfile,
  AccountState,
  AccountStateSchema,
  AnalyticsSummary,
  AnalyticsSummarySchema,
  BridgeHeartbeatStateSchema,
  CapabilitiesManifest,
  CapabilitiesManifestSchema,
  ClassicPatternId,
  ConflictResolutionPolicy,
  ConnectionStateSchema,
  EODReviewSummary,
  EODReviewSummarySchema,
  ExtensionManifest,
  ExtensionManifestSchema,
  ExtensionPort,
  FuturesRootSymbol,
  LLMRouteConfig,
  LLMRouteConfigSchema,
  MarketDataFeedConfig,
  MarketDataFeedConfigSchema,
  MarketDataStatusResponse,
  MarketDataStatusResponseSchema,
  OHLCVBar,
  OHLCVBarSchema,
  OpenRouterModelCatalog,
  OpenRouterModelCatalogSchema,
  OrderTicketDraft,
  OrderTicketDraftSchema,
  PlaybookArbitrationOutcome,
  PortableStrategyBundle,
  PortableStrategyBundleSchema,
  PortfolioRoutingPolicy,
  PortfolioRoutingPolicySchema,
  ProvenanceRecord,
  ProvenanceRecordSchema,
  RuleProfile,
  RuleProfileSchema,
  SessionAnchorOverride,
  SessionAnchorStatus,
  SessionContextTelemetry,
  SessionContextTelemetrySchema,
  SetupEvaluationEnvelopeSchema,
  SetupGrade,
  SetupTimeframe,
  StrategiesCatalogResponse,
  StrategiesCatalogResponseSchema,
  StrategyDefinition,
  TailoredOrderPlan,
  TradeDirection,
  TradeOutcome,
  TradeOutcomeSchema,
  TradeOutcomeStatus,
  TradeRecommendationCard,
  TradeRecommendationCardSchema,
  VisualizationOverlayPayload,
  VisualizationOverlayPayloadSchema,
} from "../types/contracts";
import mnqCleanFixture from "../../../backend/tests/fixtures/mnq_5m_orb_clean.json";
import mnqTrapFixture from "../../../backend/tests/fixtures/mnq_5m_wick_trap_chop.json";
import nqWideFixture from "../../../backend/tests/fixtures/nq_5m_wide_atr_downshift.json";
import mnqVwapReclaimFixture from "../../../backend/tests/fixtures/mnq_5m_vwap_reclaim.json";
import mnqBullFlagFixture from "../../../backend/tests/fixtures/mnq_5m_bull_flag.json";
import mnqOpeningDriveFixture from "../../../backend/tests/fixtures/mnq_5m_opening_drive_high_vol.json";
import mnqFairPriceRevFixture from "../../../backend/tests/fixtures/mnq_5m_fair_price_reversion.json";

export type ApiDataSource = "live" | "offline";

export interface ApiResult<T> {
  data: T;
  source: ApiDataSource;
}

export const StrategyExportResultSchema = z
  .object({
    bundle: PortableStrategyBundleSchema,
    yaml_text: z.string().min(1),
    stripped_fields: z.array(z.string()),
  })
  .strict();
export type StrategyExportResult = z.infer<typeof StrategyExportResultSchema>;

export interface DraftTicketResponse {
  draft: OrderTicketDraft;
  updatedCard: TradeRecommendationCard | null;
}

const DEFAULT_STRIPPED_FIELDS: readonly string[] = [
  "api_key",
  "api_key_env_var",
  "bearer_token",
  "webhook_secret",
  "passphrase",
  "account_alias",
  "current_equity_usd",
  "high_water_mark_usd",
  "realized_daily_pnl_usd",
  "unrealized_open_pnl_usd",
  "starting_equity_usd",
  "max_daily_loss_usd",
];

const RAW_SEED_PROVIDERS = [
  {
    provider_id: "tradingview_webhook",
    display_name: "TradingView Pine & Remote MCP",
    adapter_type: "charting",
    can_stream_quotes: false,
    can_receive_webhooks: true,
    can_read_positions: false,
    can_draft_orders: false,
    supports_mcp: true,
    connection_state: "connected",
    notes: "Normalized TradingView webhook alerts and read-only chart telemetry.",
  },
  {
    provider_id: "ibkr_readonly",
    display_name: "Interactive Brokers (Hosted MCP)",
    adapter_type: "broker",
    can_stream_quotes: true,
    can_receive_webhooks: false,
    can_read_positions: true,
    can_draft_orders: true,
    supports_mcp: true,
    connection_state: "mock",
    notes: "Read-only balances/positions & NON_EXECUTING_DRAFT ticket staging only.",
  },
  {
    provider_id: "prop_readonly_wrapper",
    display_name: "Prop-Firm Monitor (Tradovate / Rithmic)",
    adapter_type: "broker",
    can_stream_quotes: true,
    can_receive_webhooks: false,
    can_read_positions: true,
    can_draft_orders: false,
    supports_mcp: true,
    connection_state: "degraded",
    notes: "Read-only trailing drawdown telemetry; ticket drafting unsupported by wrapper.",
  },
] as const;

const RAW_SEED_STRATEGIES = [
  {
    strategy_id: "orb_breakout",
    name: "15m Opening Range Breakout (RTH)",
    version: "1.2.0",
    description:
      "Momentum continuation out of the first 15-minute RTH opening range validated by relative volume and VWAP alignment.",
    instruments: ["ES", "NQ", "SPY", "QQQ"],
    timeframes: ["5m", "15m"],
    quantitative_filters: {
      min_rvol: 1.5,
      vwap_relation: "above",
      orb_window_minutes: 15,
      min_atr: 4.5,
      allowed_sessions: ["rth_open"],
    },
    llm_criteria: {
      setup_rubric:
        "Breakout candle closes decisively outside the 15-minute ORB range on RVOL >= 1.5x with VWAP support and clean path to prior day high/low.",
      invalidation_signals: [
        "Immediate snapback inside 15m opening range",
        "Loss of session VWAP on expanding sell volume",
        "Opposing higher-timeframe liquidity sweep",
      ],
      min_confidence_score: 0.72,
      require_chart_vision: true,
    },
    tags: ["orb", "momentum", "rth-open"],
  },
  {
    strategy_id: "vwap_rebound",
    name: "Intraday VWAP Reclaim & Rebound",
    version: "1.1.0",
    description:
      "Structured pullback into anchored session VWAP following an opening impulse, filtering for absorption and asymmetric R:R.",
    instruments: ["ES", "NQ", "MES", "MNQ"],
    timeframes: ["2m", "5m"],
    quantitative_filters: {
      min_rvol: 1.25,
      vwap_relation: "near",
      orb_window_minutes: null,
      min_atr: 3.0,
      allowed_sessions: ["rth_open", "midday", "power_hour"],
    },
    llm_criteria: {
      setup_rubric:
        "Controlled retrace into session VWAP with lower-wick rejection, higher-low market structure, and sustained breadth alignment.",
      invalidation_signals: [
        "Two consecutive 5m closes through VWAP",
        "Delta divergence against rebound leg",
        "Failure to reclaim prior 5m swing pivot",
      ],
      min_confidence_score: 0.68,
      require_chart_vision: false,
    },
    tags: ["vwap", "rebound", "pullback"],
  },
] as const;

const RAW_SEED_RISK_PROFILES = [
  {
    profile_id: "prop_firm_50k",
    name: "Prop Firm 50K Evaluation Guardrails",
    profile_type: "prop_firm_guardrails",
    starting_equity_usd: 50000,
    risk_per_trade_pct: 0.5,
    max_daily_loss_usd: 1000,
    max_trailing_drawdown_usd: 2000,
    trailing_drawdown_mode: "intraday_unrealized",
    min_reward_to_risk: 2.0,
    max_contracts_or_shares: 5,
    max_concurrent_positions: 2,
  },
  {
    profile_id: "personal_compounding",
    name: "Personal Margin Compounding ($100K)",
    profile_type: "personal_compounding",
    starting_equity_usd: 100000,
    risk_per_trade_pct: 1.0,
    max_daily_loss_usd: 2500,
    max_trailing_drawdown_usd: null,
    trailing_drawdown_mode: "none",
    min_reward_to_risk: 2.0,
    max_contracts_or_shares: 12,
    max_concurrent_positions: 3,
  },
] as const;

const RAW_SEED_ROUTING = [
  {
    task_type: "triage",
    provider: "mock",
    model_id: "mock/rockson-triage-v1",
    temperature: 0.1,
    max_tokens: 768,
    timeout_seconds: 12.0,
    api_base: null,
    api_key_env_var: null,
  },
  {
    task_type: "chart_vision",
    provider: "mock",
    model_id: "mock/rockson-vision-v1",
    temperature: 0.1,
    max_tokens: 1024,
    timeout_seconds: 20.0,
    api_base: null,
    api_key_env_var: null,
  },
  {
    task_type: "eod_review",
    provider: "mock",
    model_id: "mock/rockson-eod-v1",
    temperature: 0.2,
    max_tokens: 1536,
    timeout_seconds: 25.0,
    api_base: null,
    api_key_env_var: null,
  },
] as const;

const RAW_SEED_RECOMMENDATIONS = [
  {
    card_id: "card_es_orb_001",
    created_at_utc: "2026-12-05T14:46:10Z",
    symbol: "ES",
    strategy_id: "orb_breakout",
    risk_profile_id: "prop_firm_50k",
    direction: "long",
    action_status: "PENDING_HUMAN_REVIEW",
    hitl_locked: true,
    entry_price: 5942.5,
    stop_loss_price: 5940.0,
    take_profit_targets: [5947.5, 5950.0],
    reward_to_risk: 2.0,
    recommended_quantity: 2,
    dollar_risk_usd: 250.0,
    confidence_score: 0.84,
    thesis_summary:
      "ES broke above 15m ORB high (5941.75) on 1.78x RVOL with sustained VWAP reclaim and positive NYSE tick breadth.",
    invalidation_reason:
      "5m close below 5940.00 invalidates opening range expansion and violates VWAP defense.",
    risk_check: {
      approved: true,
      circuit_breaker_triggered: false,
      recommended_quantity: 2,
      dollar_risk_usd: 250.0,
      reward_to_risk: 2.0,
      remaining_daily_loss_buffer_usd: 820.0,
      remaining_trailing_dd_buffer_usd: 1640.0,
      rejection_reasons: [],
    },
    order_ticket_draft: null,
    llm_route_used: "mock/mock-triage-v1 + gemini/gemini-2.5-pro",
  },
  {
    card_id: "card_nq_vwap_002",
    created_at_utc: "2026-12-05T15:12:04Z",
    symbol: "NQ",
    strategy_id: "vwap_rebound",
    risk_profile_id: "prop_firm_50k",
    direction: "short",
    action_status: "BLOCKED_BY_RISK_ENGINE",
    hitl_locked: true,
    entry_price: 21180.0,
    stop_loss_price: 21215.0,
    take_profit_targets: [21125.0, 21095.0],
    reward_to_risk: 1.57,
    recommended_quantity: 0,
    dollar_risk_usd: 0.0,
    confidence_score: 0.58,
    thesis_summary:
      "NQ rejected lower VWAP band during midday chop, but wide stop structure compresses reward-to-risk below profile threshold.",
    invalidation_reason:
      "Reclaim above 21215.00 triggers short squeeze into morning value area high.",
    risk_check: {
      approved: false,
      circuit_breaker_triggered: true,
      recommended_quantity: 0,
      dollar_risk_usd: 0.0,
      reward_to_risk: 1.57,
      remaining_daily_loss_buffer_usd: 180.0,
      remaining_trailing_dd_buffer_usd: 410.0,
      rejection_reasons: [
        "Reward-to-risk 1.57x below profile minimum 2.00x",
        "FastPath score 0.58 below strategy threshold 0.68",
      ],
    },
    order_ticket_draft: null,
    llm_route_used: "mock/mock-triage-v1",
  },
] as const;

const RAW_SEED_EOD_REVIEW = {
  session_date: "2026-12-05",
  discipline_score: 0.89,
  edge_observations: [
    "High-confidence RTH opening range breakouts (>= 0.72) aligned with RVOL >= 1.5x delivered cleanest directional expansion.",
    "Standing aside on compressed midday VWAP counter-trend signals preserved intraday trailing drawdown cushion.",
  ],
  risk_adherence_notes: [
    "Zero daily loss or trailing drawdown circuit-breaker violations across the session.",
    "100% HITL non-executing workflow maintained on every staged broker order ticket.",
  ],
  next_session_focus:
    "Require >= 2.0R asymmetry on first-hour ES/NQ breakouts and halt new staging if daily buffer drops below $300.",
} as const;

const RAW_SEED_EXTENSIONS = [
  {
    extension_id: "litellm_gateway",
    display_name: "LiteLLM Task Gateway",
    port: "model_scorer",
    transport: "builtin",
    version: "1.0.0",
    enabled: true,
    connection_state: "connected",
    description: "Unified task-scoped LLM triage and chart vision scorer via LiteLLM.",
    endpoint_or_command: null,
    auth_env_var: null,
    input_schema_name: "MarketContextPayload+StrategyDefinition",
    output_schema_name: "LLMSetupAssessment",
    capabilities: ["triage", "chart_vision", "eod_review"],
  },
  {
    extension_id: "quant_bayesian_scorer",
    display_name: "Quant Bayesian Scorer",
    port: "model_scorer",
    transport: "builtin",
    version: "1.0.0",
    enabled: true,
    connection_state: "connected",
    description:
      "Deterministic Bayesian log-odds scorer calibrated on RVOL, VWAP, and ORB structure.",
    endpoint_or_command: null,
    auth_env_var: null,
    input_schema_name: "MarketContextPayload+StrategyDefinition",
    output_schema_name: "LLMSetupAssessment",
    capabilities: ["bayesian_calibration", "offline_deterministic", "zero_llm_cost"],
  },
  {
    extension_id: "hybrid_ensemble_scorer",
    display_name: "Hybrid Ensemble Scorer",
    port: "model_scorer",
    transport: "builtin",
    version: "1.0.0",
    enabled: true,
    connection_state: "connected",
    description:
      "Calibrated probability blend combining Quant Bayesian prior with LiteLLM setup reasoning.",
    endpoint_or_command: null,
    auth_env_var: null,
    input_schema_name: "MarketContextPayload+StrategyDefinition",
    output_schema_name: "LLMSetupAssessment",
    capabilities: ["weighted_ensemble", "confidence_calibration", "invalidation_synthesis"],
  },
  {
    extension_id: "synthetic_market_feed",
    display_name: "Synthetic Market Data Feed",
    port: "data",
    transport: "builtin",
    version: "1.0.0",
    enabled: true,
    connection_state: "mock",
    description:
      "Deterministic intraday OHLCV, VWAP, ATR, and RVOL context feed for replay and testing.",
    endpoint_or_command: null,
    auth_env_var: null,
    input_schema_name: "SymbolTimeframeRequest",
    output_schema_name: "MarketContextPayload",
    capabilities: ["market_context", "offline_replay", "vwap_atr_rvol"],
  },
  {
    extension_id: "fastpath_payoff_band",
    display_name: "FastPath Payoff & R-Density Overlay",
    port: "visualization",
    transport: "builtin",
    version: "1.0.0",
    enabled: true,
    connection_state: "connected",
    description:
      "Declarative structural price levels and calibrated expected R-multiple distribution.",
    endpoint_or_command: null,
    auth_env_var: null,
    input_schema_name: "MarketContextPayload+TradeRecommendationCard",
    output_schema_name: "VisualizationOverlayPayload",
    capabilities: ["structural_levels", "probability_density", "expected_value_r"],
  },
  {
    extension_id: "mock_broker",
    display_name: "Mock Broker (HITL Draft Staging)",
    port: "broker",
    transport: "builtin",
    version: "1.0.0",
    enabled: true,
    connection_state: "mock",
    description: "Read-only account telemetry and non-executing order ticket draft staging.",
    endpoint_or_command: null,
    auth_env_var: null,
    input_schema_name: "TradeRecommendationCard",
    output_schema_name: "OrderTicketDraft",
    capabilities: ["read_positions", "non_executing_draft"],
  },
  {
    extension_id: "tradingview_webhook",
    display_name: "TradingView Webhook Adapter",
    port: "charting",
    transport: "http_webhook",
    version: "1.0.0",
    enabled: true,
    connection_state: "connected",
    description: "Normalizes incoming TradingView Pine webhook alerts into MarketContextPayload.",
    endpoint_or_command: "/api/webhooks/tradingview",
    auth_env_var: null,
    input_schema_name: "TradingViewAlertPayload",
    output_schema_name: "MarketContextPayload",
    capabilities: ["webhook_ingest", "alert_normalization"],
  },
] as const;

function buildOfflineVisualizationOverlay(params: {
  symbol: string;
  extensionId?: string;
  card?: TradeRecommendationCard | null;
}): VisualizationOverlayPayload {
  const card = params.card ?? null;
  const symbol = card?.symbol ?? params.symbol;
  const extensionId = params.extensionId ?? "fastpath_payoff_band";
  const entry = card?.entry_price ?? 5942.5;
  const stop = card?.stop_loss_price ?? 5940.0;
  const target1 = card?.take_profit_targets[0] ?? 5947.5;
  const confidence = card?.confidence_score ?? 0.84;
  const rewardToRisk = card?.reward_to_risk ?? 2.0;
  const direction = card?.direction ?? "long";

  const pWin = Math.min(0.92, Math.max(0.15, confidence));
  const pLoss = 1 - pWin;
  const scratchProb = 0.08;
  const lossMass = pLoss * (1 - scratchProb);
  const winMass = pWin * (1 - scratchProb);

  const winSplits: readonly [number, number, number] =
    rewardToRisk >= 2.2
      ? [0.24, 0.46, 0.3]
      : rewardToRisk >= 1.8
        ? [0.3, 0.48, 0.22]
        : [0.48, 0.38, 0.14];

  const rawProbs = [
    lossMass * 0.18,
    lossMass * 0.52,
    lossMass * 0.3,
    scratchProb,
    winMass * winSplits[0],
    winMass * winSplits[1],
    winMass * winSplits[2],
  ];
  const rounded = rawProbs.map((val) => Number(val.toFixed(3)));
  const totalRounded = rounded.reduce((sum, val) => sum + val, 0);
  rounded[4] = Number(Math.max(0.01, rounded[4] + (1 - totalRounded)).toFixed(3));

  const rValues: readonly number[] = [-1.5, -1.0, -0.5, 0.0, 1.0, 2.0, 3.0];
  const rLabels = ["-1.5R", "-1.0R", "-0.5R", "0.0R", "+1.0R", "+2.0R", "+3.0R"] as const;
  const densityPoints = rLabels.map((label, idx) => ({
    x: label,
    y: rounded[idx],
    label: `${(rounded[idx] * 100).toFixed(1)}%`,
  }));

  const expectedValueR = Number(
    rValues.reduce<number>((acc, rVal, idx) => acc + rVal * rounded[idx], 0).toFixed(2)
  );

  return VisualizationOverlayPayloadSchema.parse({
    overlay_id: card ? `overlay_${card.card_id}` : `overlay_${symbol.toLowerCase()}_default`,
    source_extension_id: extensionId,
    symbol,
    title: card
      ? `${symbol} · ${card.strategy_id} Payoff & R-Distribution`
      : `${symbol} · Expected Payoff & R-Distribution`,
    series: [
      {
        series_id: "structural_levels",
        label: "Structural Levels",
        kind: "level",
        points: [
          { x: "Stop", y: stop, label: `Stop ${stop.toFixed(2)}` },
          { x: "Entry", y: entry, label: `Entry ${entry.toFixed(2)}` },
          { x: "Target 1", y: target1, label: `Target 1 ${target1.toFixed(2)}` },
        ],
      },
      {
        series_id: "r_multiple_density",
        label: "Expected R-Multiple Distribution",
        kind: "probability_density",
        points: densityPoints,
      },
    ],
    summary_metrics: {
      confidence_score: Number(confidence.toFixed(2)),
      reward_to_risk: Number(rewardToRisk.toFixed(2)),
      expected_value_r: expectedValueR,
      direction,
    },
  });
}

const SEED_RECOMMENDATIONS = TradeRecommendationCardSchema.array().parse(
  RAW_SEED_RECOMMENDATIONS
);

export const OFFLINE_SEED_DATA: {
  providers: CapabilitiesManifest[];
  catalog: StrategiesCatalogResponse;
  routing: LLMRouteConfig[];
  recommendations: TradeRecommendationCard[];
  eodReview: EODReviewSummary;
  extensions: ExtensionManifest[];
  visualizationOverlay: VisualizationOverlayPayload;
} = {
  providers: CapabilitiesManifestSchema.array().parse(RAW_SEED_PROVIDERS),
  catalog: StrategiesCatalogResponseSchema.parse({
    strategies: RAW_SEED_STRATEGIES,
    risk_profiles: RAW_SEED_RISK_PROFILES,
  }),
  routing: LLMRouteConfigSchema.array().parse(RAW_SEED_ROUTING),
  recommendations: SEED_RECOMMENDATIONS,
  eodReview: EODReviewSummarySchema.parse(RAW_SEED_EOD_REVIEW),
  extensions: ExtensionManifestSchema.array().parse(RAW_SEED_EXTENSIONS),
  visualizationOverlay: buildOfflineVisualizationOverlay({
    symbol: SEED_RECOMMENDATIONS[0]?.symbol ?? "ES",
    extensionId: "fastpath_payoff_band",
    card: SEED_RECOMMENDATIONS[0] ?? null,
  }),
};

interface OfflineMutableState {
  routing: LLMRouteConfig[];
  recommendations: TradeRecommendationCard[];
  extensions: ExtensionManifest[];
  visualizationOverlay: VisualizationOverlayPayload;
  simCounter: number;
}

function cloneOfflineState(): OfflineMutableState {
  return {
    routing: structuredClone(OFFLINE_SEED_DATA.routing),
    recommendations: structuredClone(OFFLINE_SEED_DATA.recommendations),
    extensions: structuredClone(OFFLINE_SEED_DATA.extensions),
    visualizationOverlay: structuredClone(OFFLINE_SEED_DATA.visualizationOverlay),
    simCounter: 0,
  };
}

let offlineState: OfflineMutableState = cloneOfflineState();

export function resetOfflineSeedState(): void {
  offlineState = cloneOfflineState();
}

function formatYamlScalar(value: string | number | boolean | null): string {
  if (value === null) {
    return "null";
  }
  if (typeof value === "boolean" || typeof value === "number") {
    return String(value);
  }
  const escaped = value.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  return `"${escaped}"`;
}

function serializeYamlLines(value: unknown, indent = 0): string[] {
  const pad = "  ".repeat(indent);
  if (value === null || typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return [`${pad}${formatYamlScalar(value)}`];
  }
  if (Array.isArray(value)) {
    if (value.length === 0) {
      return [`${pad}[]`];
    }
    const lines: string[] = [];
    for (const item of value) {
      if (
        item === null ||
        typeof item === "string" ||
        typeof item === "number" ||
        typeof item === "boolean"
      ) {
        lines.push(`${pad}- ${formatYamlScalar(item)}`);
      } else {
        lines.push(`${pad}-`);
        lines.push(...serializeYamlLines(item, indent + 1));
      }
    }
    return lines;
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) {
      return [`${pad}{}`];
    }
    const lines: string[] = [];
    for (const [key, val] of entries) {
      if (
        val === null ||
        typeof val === "string" ||
        typeof val === "number" ||
        typeof val === "boolean"
      ) {
        lines.push(`${pad}${key}: ${formatYamlScalar(val)}`);
      } else if (Array.isArray(val) && val.length === 0) {
        lines.push(`${pad}${key}: []`);
      } else {
        lines.push(`${pad}${key}:`);
        lines.push(...serializeYamlLines(val, indent + 1));
      }
    }
    return lines;
  }
  return [`${pad}null`];
}

export function buildSanitizedYamlExport(
  strategy: StrategyDefinition,
  riskProfile: AccountRiskProfile | null = null,
  strippedFields: readonly string[] = DEFAULT_STRIPPED_FIELDS
): StrategyExportResult {
  const bundle: PortableStrategyBundle = PortableStrategyBundleSchema.parse({
    bundle_version: "1.0",
    exported_by: "FastPath",
    strategy,
    risk_profile: riskProfile,
  });

  const yamlLines = [
    "# FastPath — Sanitized Portable Strategy Bundle",
    "# Credentials, API tokens, account aliases, live balances, and high-water marks stripped.",
    ...serializeYamlLines(bundle),
  ];

  return StrategyExportResultSchema.parse({
    bundle,
    yaml_text: yamlLines.join("\n"),
    stripped_fields: [...strippedFields],
  });
}

function apiUrl(path: string): string {
  const env = (import.meta as { env?: Record<string, string | undefined> }).env;
  const base = (env?.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, "");
  if (!base || /^https?:\/\//i.test(path)) {
    return path;
  }
  return `${base}${path.startsWith("/") ? path : `/${path}`}`;
}

async function fetchJsonOrOffline<T>(
  input: string,
  init: RequestInit | undefined,
  validateLive: (payload: unknown) => T,
  offlineFallback: () => T
): Promise<ApiResult<T>> {
  let response: Response | null = null;
  try {
    response = await fetch(apiUrl(input), init);
  } catch {
    return {
      data: offlineFallback(),
      source: "offline",
    };
  }

  if (!response.ok) {
    return {
      data: offlineFallback(),
      source: "offline",
    };
  }

  const json: unknown = await response.json();
  return {
    data: validateLive(json),
    source: "live",
  };
}

export async function fetchProviderCapabilities(): Promise<ApiResult<CapabilitiesManifest[]>> {
  return fetchJsonOrOffline(
    "/api/providers/capabilities",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => CapabilitiesManifestSchema.array().parse(payload),
    () => structuredClone(OFFLINE_SEED_DATA.providers)
  );
}

export async function fetchStrategiesCatalog(): Promise<ApiResult<StrategiesCatalogResponse>> {
  return fetchJsonOrOffline(
    "/api/strategies",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => StrategiesCatalogResponseSchema.parse(payload),
    () => structuredClone(OFFLINE_SEED_DATA.catalog)
  );
}

export async function fetchRoutingConfigs(): Promise<ApiResult<LLMRouteConfig[]>> {
  return fetchJsonOrOffline(
    "/api/routing",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => LLMRouteConfigSchema.array().parse(payload),
    () => structuredClone(offlineState.routing)
  );
}

export async function updateRoutingConfig(
  routeInput: LLMRouteConfig
): Promise<ApiResult<LLMRouteConfig[]>> {
  const validatedRoute = LLMRouteConfigSchema.parse(routeInput);

  const mergeSingleRoute = (routes: LLMRouteConfig[], next: LLMRouteConfig): LLMRouteConfig[] => {
    const exists = routes.some((item) => item.task_type === next.task_type);
    if (!exists) {
      return [...routes, next];
    }
    return routes.map((item) => (item.task_type === next.task_type ? next : item));
  };

  return fetchJsonOrOffline(
    "/api/routing",
    {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(validatedRoute),
    },
    (payload) => {
      if (Array.isArray(payload)) {
        const parsed = LLMRouteConfigSchema.array().parse(payload);
        offlineState.routing = parsed;
        return parsed;
      }
      if (payload !== null && typeof payload === "object" && "routes" in payload) {
        const container = z.object({ routes: LLMRouteConfigSchema.array() }).strict().parse(payload);
        offlineState.routing = container.routes;
        return container.routes;
      }
      const single = LLMRouteConfigSchema.parse(payload);
      const merged = mergeSingleRoute(offlineState.routing, single);
      offlineState.routing = merged;
      return merged;
    },
    () => {
      offlineState.routing = mergeSingleRoute(offlineState.routing, validatedRoute);
      return structuredClone(offlineState.routing);
    }
  );
}

export async function fetchRecommendations(): Promise<ApiResult<TradeRecommendationCard[]>> {
  return fetchJsonOrOffline(
    "/api/recommendations",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => TradeRecommendationCardSchema.array().parse(payload),
    () => structuredClone(offlineState.recommendations)
  );
}

export async function simulateTradingViewWebhook(params: {
  strategy: StrategyDefinition;
  riskProfile: AccountRiskProfile;
  routingConfigs: LLMRouteConfig[];
  scorerExtensionId?: string;
}): Promise<ApiResult<TradeRecommendationCard>> {
  const { strategy, riskProfile, routingConfigs, scorerExtensionId } = params;
  const isVwap = strategy.strategy_id === "vwap_rebound";
  const isProp = riskProfile.profile_type === "prop_firm_guardrails";

  const webhookPayload = isVwap
    ? {
        symbol: strategy.instruments[0] ?? "ES",
        asset_class: "futures",
        timeframe: strategy.timeframes[0] ?? "5m",
        last_price: 5948.25,
        vwap: 5947.5,
        atr_14: 6.4,
        rvol: 1.48,
        orb_high: 5952.0,
        orb_low: 5939.0,
        point_value_usd: 50.0,
        signal_hint: "long",
        strategy_id: strategy.strategy_id,
        risk_profile_id: riskProfile.profile_id,
      }
    : {
        symbol: strategy.instruments[0] ?? "ES",
        asset_class: "futures",
        timeframe: strategy.timeframes[0] ?? "5m",
        last_price: 5956.5,
        vwap: 5949.0,
        atr_14: 7.2,
        rvol: 1.85,
        orb_high: 5954.25,
        orb_low: 5941.5,
        point_value_usd: 50.0,
        signal_hint: "long",
        strategy_id: strategy.strategy_id,
        risk_profile_id: riskProfile.profile_id,
      };

  const searchParams = new URLSearchParams({
    strategy_id: strategy.strategy_id,
    risk_profile_id: riskProfile.profile_id,
  });
  if (scorerExtensionId) {
    searchParams.set("scorer_extension_id", scorerExtensionId);
  }
  const query = searchParams.toString();

  return fetchJsonOrOffline(
    `/api/webhooks/tradingview?${query}`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(webhookPayload),
    },
    (payload) => TradeRecommendationCardSchema.parse(payload),
    () => {
      offlineState.simCounter += 1;
      const triageRoute = routingConfigs.find((r) => r.task_type === "triage");
      const routeLabel =
        scorerExtensionId && scorerExtensionId !== "litellm_gateway"
          ? `extension/${scorerExtensionId}`
          : triageRoute
            ? `${triageRoute.provider}/${triageRoute.model_id}`
            : "mock/mock-triage-v1";

      const riskBudgetUsd =
        riskProfile.starting_equity_usd * (riskProfile.risk_per_trade_pct / 100);
      const stopDistancePts = isVwap ? 2.5 : 3.0;
      const pointValue = 50;
      const perContractRisk = stopDistancePts * pointValue;
      const computedQty = Math.max(
        1,
        Math.min(
          riskProfile.max_contracts_or_shares,
          Math.floor(riskBudgetUsd / perContractRisk)
        )
      );
      const entry = webhookPayload.last_price;
      const stop = Number((entry - stopDistancePts).toFixed(2));
      const tp1 = Number((entry + stopDistancePts * 2.2).toFixed(2));
      const tp2 = Number((entry + stopDistancePts * 3.0).toFixed(2));
      const dollarRisk = Number((computedQty * perContractRisk).toFixed(2));

      const card = TradeRecommendationCardSchema.parse({
        card_id: `card_sim_${strategy.strategy_id}_${offlineState.simCounter}`,
        created_at_utc: new Date().toISOString(),
        symbol: webhookPayload.symbol,
        strategy_id: strategy.strategy_id,
        risk_profile_id: riskProfile.profile_id,
        direction: "long",
        action_status: "PENDING_HUMAN_REVIEW",
        hitl_locked: true,
        entry_price: entry,
        stop_loss_price: stop,
        take_profit_targets: [tp1, tp2],
        reward_to_risk: 2.2,
        recommended_quantity: computedQty,
        dollar_risk_usd: dollarRisk,
        confidence_score: isVwap ? 0.78 : 0.86,
        thesis_summary: isVwap
          ? `Simulated TradingView alert: ${webhookPayload.symbol} reclaimed session VWAP (${webhookPayload.vwap}) on ${webhookPayload.rvol}x RVOL with higher-low absorption.`
          : `Simulated TradingView alert: ${webhookPayload.symbol} broke cleanly above 15m ORB high (${webhookPayload.orb_high}) on ${webhookPayload.rvol}x RVOL.`,
        invalidation_reason: `Sustained 5m close below ${stop.toFixed(2)} invalidates setup structure.`,
        risk_check: {
          approved: true,
          circuit_breaker_triggered: false,
          recommended_quantity: computedQty,
          dollar_risk_usd: dollarRisk,
          reward_to_risk: 2.2,
          remaining_daily_loss_buffer_usd: isProp
            ? Math.max(0, riskProfile.max_daily_loss_usd - 180)
            : Math.max(0, riskProfile.max_daily_loss_usd - 220),
          remaining_trailing_dd_buffer_usd: isProp
            ? Math.max(0, (riskProfile.max_trailing_drawdown_usd ?? 2000) - 360)
            : null,
          rejection_reasons: [],
        },
        order_ticket_draft: null,
        llm_route_used: routeLabel,
      });

      offlineState.recommendations = [card, ...offlineState.recommendations];
      return card;
    }
  );
}

export async function draftOrderTicket(params: {
  card: TradeRecommendationCard;
  brokerProviderId: string;
}): Promise<ApiResult<DraftTicketResponse>> {
  const { card, brokerProviderId } = params;

  if (card.action_status === "BLOCKED_BY_RISK_ENGINE" || card.recommended_quantity <= 0) {
    throw new Error("Risk engine blocked setup: non-executing ticket staging refused.");
  }

  return fetchJsonOrOffline(
    `/api/recommendations/${encodeURIComponent(card.card_id)}/draft-ticket`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({ broker_provider_id: brokerProviderId }),
    },
    (payload) => {
      const asDraft = OrderTicketDraftSchema.safeParse(payload);
      if (asDraft.success) {
        return {
          draft: asDraft.data,
          updatedCard: null,
        };
      }
      const asCard = TradeRecommendationCardSchema.parse(payload);
      if (!asCard.order_ticket_draft) {
        throw new Error("Server returned updated recommendation without order_ticket_draft.");
      }
      return {
        draft: asCard.order_ticket_draft,
        updatedCard: asCard,
      };
    },
    () => {
      const draft = OrderTicketDraftSchema.parse({
        draft_id: `draft_${card.card_id}`,
        broker_provider_id: brokerProviderId,
        symbol: card.symbol,
        side: card.direction === "short" ? "SELL" : "BUY",
        quantity: card.recommended_quantity,
        entry_type: "LIMIT",
        limit_price: card.entry_price,
        stop_loss_price: card.stop_loss_price,
        take_profit_price: card.take_profit_targets[0],
        execution_mode: "NON_EXECUTING_DRAFT",
        auto_execute: false,
        human_confirmation_instructions:
          "HITL NON-EXECUTING DRAFT: Review limit, stop, target, and account risk buffers, then manually submit inside your broker terminal. Automated execution is permanently disabled.",
      });

      const updatedCard = TradeRecommendationCardSchema.parse({
        ...card,
        action_status: "DRAFTED_NON_EXECUTING",
        order_ticket_draft: draft,
      });

      offlineState.recommendations = offlineState.recommendations.map((item) =>
        item.card_id === card.card_id ? updatedCard : item
      );

      return {
        draft,
        updatedCard,
      };
    }
  );
}

export async function exportSanitizedStrategy(params: {
  strategy: StrategyDefinition;
  riskProfile?: AccountRiskProfile | null;
}): Promise<ApiResult<StrategyExportResult>> {
  const { strategy, riskProfile = null } = params;

  return fetchJsonOrOffline(
    "/api/strategies/export",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({
        strategy_id: strategy.strategy_id,
      }),
    },
    (payload) => {
      if (payload !== null && typeof payload === "object") {
        const raw = payload as Record<string, unknown>;
        if (
          "bundle" in raw &&
          ("yaml_content" in raw || "yaml_text" in raw || "yaml" in raw)
        ) {
          const bundle = PortableStrategyBundleSchema.parse(raw.bundle);
          const yamlText = z
            .string()
            .min(1)
            .parse(raw.yaml_content ?? raw.yaml_text ?? raw.yaml);
          const strippedFields = z
            .array(z.string())
            .parse(
              raw.sanitized_fields_removed ??
                raw.stripped_fields ?? [...DEFAULT_STRIPPED_FIELDS]
            );
          return StrategyExportResultSchema.parse({
            bundle,
            yaml_text: yamlText,
            stripped_fields: strippedFields,
          });
        }
        if ("bundle_version" in raw && "strategy" in raw) {
          const bundle = PortableStrategyBundleSchema.parse(raw);
          return buildSanitizedYamlExport(bundle.strategy, bundle.risk_profile ?? null);
        }
      }
      return StrategyExportResultSchema.parse(payload);
    },
    () => buildSanitizedYamlExport(strategy, riskProfile)
  );
}

export async function runEodReview(sessionDate?: string): Promise<ApiResult<EODReviewSummary>> {
  const targetDate = sessionDate ?? new Date().toISOString().slice(0, 10);

  return fetchJsonOrOffline(
    "/api/review/eod",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({ session_date: targetDate }),
    },
    (payload) => EODReviewSummarySchema.parse(payload),
    () =>
      EODReviewSummarySchema.parse({
        ...OFFLINE_SEED_DATA.eodReview,
        session_date: targetDate,
      })
  );
}

export async function fetchExtensions(
  port?: ExtensionPort
): Promise<ApiResult<ExtensionManifest[]>> {
  const query = port ? `?${new URLSearchParams({ port }).toString()}` : "";

  return fetchJsonOrOffline(
    `/api/extensions${query}`,
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => {
      const parsed =
        payload !== null && typeof payload === "object" && "extensions" in payload
          ? z.object({ extensions: ExtensionManifestSchema.array() }).strict().parse(payload)
              .extensions
          : ExtensionManifestSchema.array().parse(payload);
      if (!port) {
        offlineState.extensions = parsed;
      }
      return parsed;
    },
    () => {
      const filtered = port
        ? offlineState.extensions.filter((ext) => ext.port === port)
        : offlineState.extensions;
      return structuredClone(filtered);
    }
  );
}

export async function registerScorerExtension(
  manifest: ExtensionManifest
): Promise<ApiResult<ExtensionManifest>> {
  const validated = ExtensionManifestSchema.parse(manifest);

  const upsertExtension = (
    list: ExtensionManifest[],
    next: ExtensionManifest
  ): ExtensionManifest[] => {
    const exists = list.some((item) => item.extension_id === next.extension_id);
    if (!exists) {
      return [...list, next];
    }
    return list.map((item) => (item.extension_id === next.extension_id ? next : item));
  };

  return fetchJsonOrOffline(
    "/api/extensions/register",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(validated),
    },
    (payload) => {
      const parsed = ExtensionManifestSchema.parse(payload);
      offlineState.extensions = upsertExtension(offlineState.extensions, parsed);
      return parsed;
    },
    () => {
      offlineState.extensions = upsertExtension(offlineState.extensions, validated);
      return structuredClone(validated);
    }
  );
}

export async function fetchVisualizationOverlay(params: {
  symbol: string;
  timeframe?: string;
  cardId?: string | null;
  extensionId?: string;
}): Promise<ApiResult<VisualizationOverlayPayload>> {
  const timeframe = params.timeframe ?? "5m";
  const cardId = params.cardId ?? null;
  const extensionId = params.extensionId ?? "fastpath_payoff_band";

  return fetchJsonOrOffline(
    "/api/visualizations/overlay",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({
        symbol: params.symbol,
        timeframe,
        card_id: cardId,
        extension_id: extensionId,
      }),
    },
    (payload) => {
      const parsed = VisualizationOverlayPayloadSchema.parse(payload);
      offlineState.visualizationOverlay = parsed;
      return parsed;
    },
    () => {
      const matchingCard = cardId
        ? (offlineState.recommendations.find((c) => c.card_id === cardId) ?? null)
        : (offlineState.recommendations.find((c) => c.symbol === params.symbol) ?? null);
      const overlay = buildOfflineVisualizationOverlay({
        symbol: params.symbol,
        extensionId,
        card: matchingCard,
      });
      offlineState.visualizationOverlay = overlay;
      return structuredClone(overlay);
    }
  );
}

// ---------------------------------------------------------------------------
// Slice 1: Verdict Watchman API Client & Deterministic Offline Fallback
// ---------------------------------------------------------------------------

export const WatchmanStateResponseSchema = z
  .object({
    rule_profiles: z.array(RuleProfileSchema),
    active_account: AccountStateSchema,
    available_fixtures: z.array(z.string()),
    accounts: z.array(AccountStateSchema).optional(),
    routing_policy: PortfolioRoutingPolicySchema.optional(),
  })
  .strict();
export type WatchmanStateResponse = z.infer<typeof WatchmanStateResponseSchema>;

export const EvaluateCloseResponseSchema = z
  .object({
    detected: z.boolean(),
    proof_id: z.string().min(1),
    heartbeat_message: z.string().min(1),
    envelope: SetupEvaluationEnvelopeSchema.nullable().optional(),
    input_bars: z.array(OHLCVBarSchema),
    alert_dispatched: z.boolean().optional().default(false),
    alert_preview: z.string().nullable().optional(),
    session_context: SessionContextTelemetrySchema.nullable().optional(),
  })
  .strict();
export type EvaluateCloseResponse = z.infer<typeof EvaluateCloseResponseSchema>;

export type WatchmanFixtureId =
  | "mnq_5m_orb_clean"
  | "mnq_5m_wick_trap_chop"
  | "nq_5m_wide_atr_downshift"
  | "mnq_5m_vwap_reclaim"
  | "mnq_5m_bull_flag"
  | "mnq_5m_opening_drive_high_vol"
  | "mnq_5m_fair_price_reversion";

export interface EvaluateBarCloseRequest {
  symbol: FuturesRootSymbol;
  timeframe: SetupTimeframe;
  pattern_id?: ClassicPatternId;
  pattern_ids?: ClassicPatternId[];
  conflict_policy?: ConflictResolutionPolicy;
  anchor_override?: SessionAnchorOverride | null;
  require_session_anchor?: boolean;
  use_session_buffer?: boolean;
  persist_to_session_buffer?: boolean;
  min_rvol?: number;
  min_grade?: SetupGrade;
  slack_enabled?: boolean;
  unexpected_news_repricing?: boolean;
  fixture_id: WatchmanFixtureId;
  start_idx?: number;
  slice_len?: number;
  account_state?: AccountState;
  routing_policy?: PortfolioRoutingPolicy;
}

export interface OpenActivePositionInput {
  plan: TailoredOrderPlan;
  proof_id: string;
  pattern_id: ClassicPatternId;
  setup_grade: SetupGrade;
  predicted_probability: number;
  symbol: FuturesRootSymbol;
  direction: "long" | "short";
  opened_at_utc?: string;
}

export interface RecordOutcomeInput {
  account_id: string;
  setup_id: string;
  plan_id: string;
  proof_id: string;
  symbol: FuturesRootSymbol;
  execution_symbol: FuturesRootSymbol;
  pattern_id: ClassicPatternId;
  setup_grade: SetupGrade;
  predicted_probability: number;
  status: TradeOutcomeStatus;
  contracts: number;
  planned_entry_price: number;
  actual_fill_price?: number | null;
  actual_exit_price?: number | null;
  slippage_ticks?: number;
  fees_usd?: number;
  realized_pnl_usd?: number;
  realized_r_multiple?: number;
  adherence_tags?: string[];
  notes?: string | null;
  broker_execution_id?: string | null;
}

const OFFLINE_RULE_PROFILES: RuleProfile[] = [
  RuleProfileSchema.parse({
    profile_id: "ibkr_paper_learning",
    firm_name: "IBKR",
    display_name: "IBKR Paper (V1 Learning)",
    profile_type: "personal_compounding",
    platform_target: "ibkr_paper",
    starting_equity_usd: 50000.0,
    trailing_drawdown_mode: "static",
    max_trailing_drawdown_usd: 2500.0,
    max_daily_loss_usd: 1000.0,
    daily_loss_mode: "personal_guardrail",
    default_risk_per_trade_usd: 150.0,
    execution_constraint: "ibkr_paper_untransmitted",
  }),
  RuleProfileSchema.parse({
    profile_id: "prop_topstep_50k",
    firm_name: "Topstep",
    display_name: "Topstep 50K Combine",
    profile_type: "prop_firm_guardrails",
    platform_target: "topstepx",
    starting_equity_usd: 50000.0,
    trailing_drawdown_mode: "eod_realized",
    max_trailing_drawdown_usd: 2000.0,
    max_daily_loss_usd: 1000.0,
    daily_loss_mode: "soft_daily_pause",
    profit_target_usd: 3000.0,
    consistency_cap_pct: 50.0,
    default_risk_per_trade_usd: 150.0,
    mandatory_flatten_time_et: "16:45",
    news_blackout_minutes: 5,
  }),
  RuleProfileSchema.parse({
    profile_id: "prop_mffu_50k",
    firm_name: "My Funded Futures",
    display_name: "My Funded Futures 50K",
    profile_type: "prop_firm_guardrails",
    platform_target: "tradovate",
    starting_equity_usd: 50000.0,
    trailing_drawdown_mode: "eod_realized",
    max_trailing_drawdown_usd: 2000.0,
    drawdown_lock_equity_usd: 50100.0,
    max_daily_loss_usd: 1200.0,
    daily_loss_mode: "soft_daily_pause",
    profit_target_usd: 3000.0,
    consistency_cap_pct: 40.0,
    default_risk_per_trade_usd: 150.0,
    mandatory_flatten_time_et: "16:45",
    news_blackout_minutes: 5,
  }),
  RuleProfileSchema.parse({
    profile_id: "prop_bulenox_50k",
    firm_name: "Bulenox",
    display_name: "Bulenox 50K",
    profile_type: "prop_firm_guardrails",
    platform_target: "ninjatrader",
    starting_equity_usd: 50000.0,
    trailing_drawdown_mode: "intraday_unrealized",
    max_trailing_drawdown_usd: 2500.0,
    drawdown_lock_equity_usd: 50100.0,
    max_daily_loss_usd: 1000.0,
    daily_loss_mode: "hard_breach",
    profit_target_usd: 3000.0,
    consistency_cap_pct: 40.0,
    default_risk_per_trade_usd: 150.0,
    mandatory_flatten_time_et: "16:45",
    news_blackout_minutes: 5,
  }),
  RuleProfileSchema.parse({
    profile_id: "prop_jjsimon_50k_eval",
    firm_name: "Topstep / EOD 50K",
    display_name: "JJ Simon 50K Eval (1.5R Pass-Speed)",
    profile_type: "prop_firm_guardrails",
    platform_target: "topstepx",
    starting_equity_usd: 50000.0,
    trailing_drawdown_mode: "eod_realized",
    max_trailing_drawdown_usd: 2000.0,
    max_daily_loss_usd: 1000.0,
    daily_loss_mode: "soft_daily_pause",
    profit_target_usd: 3000.0,
    consistency_cap_pct: 50.0,
    default_risk_per_trade_usd: 500.0,
    eval_target_r_multiple: 1.5,
    max_micro_contracts: 15,
    max_mini_contracts: 2,
    max_concurrent_positions: 1,
    session_cutoff_time_et: "11:00",
    max_trades_per_day: 4,
    max_consecutive_losses_per_day: 2,
    near_target_threshold_usd: 500.0,
    mandatory_flatten_time_et: "16:45",
    news_blackout_minutes: 5,
  }),
];

const OFFLINE_DEFAULT_ACCOUNT: AccountState = AccountStateSchema.parse({
  account_id: "acc-v1-primary",
  label: "JJ Simon 50K Eval (1.5R Pass-Speed)",
  rule_profile_id: "prop_jjsimon_50k_eval",
  account_stage: "EVAL_FRESH",
  enabled_for_scanning: true,
  priority_rank: 1,
  current_balance_usd: 50000.0,
  high_water_mark_usd: 50000.0,
  realized_daily_pnl_usd: 0.0,
  unrealized_open_pnl_usd: 0.0,
  distance_to_drawdown_floor_usd: 2000.0,
  remaining_daily_loss_usd: 1000.0,
  remaining_to_target_usd: 3000.0,
  display_currency: "USD_WITH_CAD",
  fx_usd_to_cad_display: 1.38,
});

const CONTRACT_SPECS: Record<
  FuturesRootSymbol,
  { pointValue: number; tickSize: number; frontMonth: string; microPair: FuturesRootSymbol | null }
> = {
  MNQ: { pointValue: 2.0, tickSize: 0.25, frontMonth: "MNQH27", microPair: null },
  NQ: { pointValue: 20.0, tickSize: 0.25, frontMonth: "NQH27", microPair: "MNQ" },
  MES: { pointValue: 5.0, tickSize: 0.25, frontMonth: "MESH27", microPair: null },
  ES: { pointValue: 50.0, tickSize: 0.25, frontMonth: "ESH27", microPair: "MES" },
};

const FIXTURE_MAP: Record<
  EvaluateBarCloseRequest["fixture_id"],
  { symbol: string; expected_orb_high: number; expected_orb_low: number; bars: OHLCVBar[] }
> = {
  mnq_5m_orb_clean: {
    ...mnqCleanFixture,
    bars: mnqCleanFixture.bars.map((b) => OHLCVBarSchema.parse(b)),
  },
  mnq_5m_wick_trap_chop: {
    ...mnqTrapFixture,
    bars: mnqTrapFixture.bars.map((b) => OHLCVBarSchema.parse(b)),
  },
  nq_5m_wide_atr_downshift: {
    ...nqWideFixture,
    bars: nqWideFixture.bars.map((b) => OHLCVBarSchema.parse(b)),
  },
  mnq_5m_vwap_reclaim: {
    ...mnqVwapReclaimFixture,
    bars: mnqVwapReclaimFixture.bars.map((b) => OHLCVBarSchema.parse(b)),
  },
  mnq_5m_bull_flag: {
    ...mnqBullFlagFixture,
    bars: mnqBullFlagFixture.bars.map((b) => OHLCVBarSchema.parse(b)),
  },
  mnq_5m_opening_drive_high_vol: {
    ...mnqOpeningDriveFixture,
    bars: mnqOpeningDriveFixture.bars.map((b) => OHLCVBarSchema.parse(b)),
  },
  mnq_5m_fair_price_reversion: {
    ...mnqFairPriceRevFixture,
    bars: mnqFairPriceRevFixture.bars.map((b) => OHLCVBarSchema.parse(b)),
  },
};

const OFFLINE_DEFAULT_POLICY: PortfolioRoutingPolicy = PortfolioRoutingPolicySchema.parse({
  mode: "single_active",
  max_correlated_accounts_per_setup: 1,
  enable_rotation_queue: false,
  prefer_funded_on_a_plus: true,
});

const OFFLINE_DEMO_ACCOUNTS: AccountState[] = [
  AccountStateSchema.parse({
    account_id: "acc-topstep-fresh",
    label: "Topstep 50K Fresh",
    rule_profile_id: "prop_topstep_50k",
    account_stage: "EVAL_FRESH",
    enabled_for_scanning: true,
    priority_rank: 1,
    current_balance_usd: 50400.0,
    high_water_mark_usd: 50800.0,
    realized_daily_pnl_usd: 0.0,
    distance_to_drawdown_floor_usd: 1600.0,
    remaining_daily_loss_usd: 1000.0,
    remaining_to_target_usd: 2600.0,
  }),
  AccountStateSchema.parse({
    account_id: "acc-topstep-near",
    label: "Topstep 50K Near Target",
    rule_profile_id: "prop_topstep_50k",
    account_stage: "EVAL_NEAR_TARGET",
    enabled_for_scanning: true,
    priority_rank: 2,
    current_balance_usd: 52600.0,
    high_water_mark_usd: 52600.0,
    realized_daily_pnl_usd: 250.0,
    distance_to_drawdown_floor_usd: 2000.0,
    remaining_daily_loss_usd: 1250.0,
    remaining_to_target_usd: 400.0,
  }),
  AccountStateSchema.parse({
    account_id: "acc-bulenox-floor",
    label: "Bulenox 50K Funded Shield",
    rule_profile_id: "prop_bulenox_50k",
    account_stage: "FUNDED_NEAR_FLOOR",
    enabled_for_scanning: true,
    priority_rank: 3,
    current_balance_usd: 48500.0,
    high_water_mark_usd: 50000.0,
    realized_daily_pnl_usd: -100.0,
    distance_to_drawdown_floor_usd: 1000.0,
    remaining_daily_loss_usd: 900.0,
  }),
  AccountStateSchema.parse({
    account_id: "acc-mffu-payout",
    label: "MFFU 50K Payout Ready",
    rule_profile_id: "prop_mffu_50k",
    account_stage: "FUNDED_PAYOUT_READY",
    enabled_for_scanning: true,
    priority_rank: 4,
    current_balance_usd: 53800.0,
    high_water_mark_usd: 53800.0,
    realized_daily_pnl_usd: 0.0,
    distance_to_drawdown_floor_usd: 3700.0,
    remaining_daily_loss_usd: 1200.0,
  }),
];

const offlineWatchman = {
  ruleProfiles: structuredClone(OFFLINE_RULE_PROFILES),
  activeAccount: structuredClone(OFFLINE_DEFAULT_ACCOUNT),
  accounts: [structuredClone(OFFLINE_DEFAULT_ACCOUNT)] as AccountState[],
  routingPolicy: structuredClone(OFFLINE_DEFAULT_POLICY),
  proofs: new Map<string, ProvenanceRecord>(),
  outcomes: [] as TradeOutcome[],
};

export function resetOfflineWatchmanState(): void {
  offlineWatchman.ruleProfiles = structuredClone(OFFLINE_RULE_PROFILES);
  offlineWatchman.activeAccount = structuredClone(OFFLINE_DEFAULT_ACCOUNT);
  offlineWatchman.accounts = [structuredClone(OFFLINE_DEFAULT_ACCOUNT)];
  offlineWatchman.routingPolicy = structuredClone(OFFLINE_DEFAULT_POLICY);
  offlineWatchman.proofs.clear();
  offlineWatchman.outcomes = [];
}

function roundTick(price: number, tick: number): number {
  return Math.round(Math.round(price / tick) * tick * 10000) / 10000;
}

function getEtHourMinute(isoUtc: string): { hour: number; minute: number; text: string } {
  try {
    const fmt = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      hour12: false,
      hour: "2-digit",
      minute: "2-digit",
    });
    const parts = fmt.formatToParts(new Date(isoUtc));
    const hour = Number(parts.find((p) => p.type === "hour")?.value ?? 0) % 24;
    const minute = Number(parts.find((p) => p.type === "minute")?.value ?? 0);
    return {
      hour,
      minute,
      text: `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`,
    };
  } catch {
    return { hour: 9, minute: 30, text: "09:30" };
  }
}

function hasOfflineOpenBar(bars: OHLCVBar[]): boolean {
  return bars.some((b) => {
    const { hour, minute } = getEtHourMinute(b.timestamp_utc);
    return (
      (hour === 9 && minute === 30) ||
      (hour === 8 && minute === 30) ||
      (hour === 18 && minute === 0) ||
      (hour === 20 && minute === 0)
    );
  });
}

function hasAnyAnchorOverride(ov: SessionAnchorOverride | null | undefined): boolean {
  if (!ov) return false;
  return (
    ov.fair_price_anchor != null ||
    ov.opening_candle_range_pts != null ||
    ov.volatility_bracket_tier != null ||
    ov.orb_15m_high != null ||
    ov.orb_15m_low != null
  );
}

function runOfflineEvaluateClose(req: EvaluateBarCloseRequest): EvaluateCloseResponse {
  const fixture = FIXTURE_MAP[req.fixture_id];
  const defaultSliceLen = req.fixture_id === "mnq_5m_opening_drive_high_vol" ? 3 : 8;
  const startIdx = req.start_idx ?? 0;
  const endIdx = req.slice_len ?? defaultSliceLen;
  const bars = fixture.bars.slice(startIdx, endIdx);
  const symbol: FuturesRootSymbol =
    req.symbol === "MNQ" && fixture.symbol === "NQ" ? "NQ" : req.symbol;
  const spec = CONTRACT_SPECS[symbol];
  const proofId = `prf-off-${req.fixture_id}-${Date.now().toString(36)}`;
  const last = bars[bars.length - 1];
  const openBar = bars[0];
  const ov = req.anchor_override ?? null;
  const anchorStatus: SessionAnchorStatus = hasAnyAnchorOverride(ov)
    ? "ANCHORED_FROM_OVERRIDE"
    : hasOfflineOpenBar(bars)
      ? "ANCHORED_FROM_BARS"
      : "SESSION_ANCHOR_MISSING";
  const openRangePts =
    ov?.opening_candle_range_pts != null
      ? Math.round(ov.opening_candle_range_pts * 10000) / 10000
      : Math.round((openBar.high - openBar.low) * 10000) / 10000;
  const fairAnchor = roundTick(
    ov?.fair_price_anchor != null ? ov.fair_price_anchor : openBar.open,
    spec.tickSize
  );
  const bracketTier: "standard_25_38" | "expanded_50_76" =
    ov?.volatility_bracket_tier != null
      ? ov.volatility_bracket_tier
      : openRangePts >= (symbol === "MNQ" || symbol === "NQ" ? 25.0 : 6.25)
        ? "expanded_50_76"
        : "standard_25_38";
  const orbWindow = bars.slice(0, Math.min(3, bars.length));
  const orbHigh =
    ov?.orb_15m_high != null
      ? roundTick(ov.orb_15m_high, spec.tickSize)
      : Math.max(...orbWindow.map((b) => b.high));
  const orbLow =
    ov?.orb_15m_low != null
      ? roundTick(ov.orb_15m_low, spec.tickSize)
      : Math.min(...orbWindow.map((b) => b.low));
  const orbMid = roundTick((orbHigh + orbLow) / 2, spec.tickSize);

  const priorMeanVol =
    bars.slice(0, -1).reduce((acc, b) => acc + b.volume, 0) / Math.max(1, bars.length - 1);
  const rvol = priorMeanVol > 0 ? last.volume / priorMeanVol : 1.0;

  let vwapNum = 0;
  let vwapDen = 0;
  for (const b of bars) {
    vwapNum += ((b.high + b.low + b.close) / 3) * b.volume;
    vwapDen += b.volume;
  }
  const vwap = vwapDen > 0 ? vwapNum / vwapDen : last.close;
  const atrSimple =
    bars.reduce((acc, b) => acc + (b.high - b.low), 0) / Math.max(1, bars.length);
  const barRange = Math.max(last.high - last.low, spec.tickSize);
  const upperWickRatio = (last.high - Math.max(last.open, last.close)) / barRange;
  const lowerWickRatio = (Math.min(last.open, last.close) - last.low) / barRange;

  const sessionContext: SessionContextTelemetry = SessionContextTelemetrySchema.parse({
    symbol,
    timeframe: req.timeframe,
    evaluated_at_utc: last.timestamp_utc,
    bar_count: bars.length,
    last_close: last.close,
    session_vwap: Number(vwap.toFixed(4)),
    rvol: Number(rvol.toFixed(3)),
    atr_14: Number(atrSimple.toFixed(4)),
    anchor_status: anchorStatus,
    initial_open_anchor: anchorStatus === "SESSION_ANCHOR_MISSING" ? null : fairAnchor,
    fair_price_anchor: anchorStatus === "SESSION_ANCHOR_MISSING" ? null : fairAnchor,
    fair_price_relocated: false,
    opening_candle_range_pts: anchorStatus === "SESSION_ANCHOR_MISSING" ? null : openRangePts,
    volatility_bracket_tier: anchorStatus === "SESSION_ANCHOR_MISSING" ? null : bracketTier,
    orb_15m_high: orbHigh,
    orb_15m_low: orbLow,
    extension_efficiency: 0.48,
    trend_15m: last.close > orbHigh ? "long" : last.close < orbLow ? "short" : "neutral",
    trend_1h: last.close >= fairAnchor ? "long" : "short",
  });

  const defaultPatternId: ClassicPatternId =
    req.pattern_id ??
    (req.fixture_id === "mnq_5m_vwap_reclaim"
      ? "vwap_reclaim"
      : req.fixture_id === "mnq_5m_bull_flag"
        ? "bull_flag"
        : req.fixture_id === "mnq_5m_opening_drive_high_vol"
          ? "opening_drive_bos"
          : req.fixture_id === "mnq_5m_fair_price_reversion"
            ? "fair_price_reversion"
            : "orb_15m");
  const rawPatternIds =
    req.pattern_ids && req.pattern_ids.length > 0 ? req.pattern_ids : [defaultPatternId];
  const evaluatedPatterns: ClassicPatternId[] = [];
  for (const pid of rawPatternIds) {
    if (!evaluatedPatterns.includes(pid)) evaluatedPatterns.push(pid);
  }
  const hasOrbOverride = ov?.orb_15m_high != null && ov?.orb_15m_low != null;
  const priorPullback = bars.slice(-4, -1);
  const flagHigh = Math.max(...priorPullback.map((b) => b.high));
  const flagLow = Math.min(...priorPullback.map((b) => b.low));
  const upExt = Math.max(...bars.slice(0, -1).map((b) => b.high)) - fairAnchor;
  const firstEtText = getEtHourMinute(openBar.timestamp_utc).text;

  const evalSingleOffline = (
    pid: ClassicPatternId
  ): { detected: boolean; direction: "long" | "short"; reason: string; score: number } => {
    const minRvol =
      req.min_rvol ??
      (pid === "orb_15m"
        ? 1.3
        : pid === "opening_drive_bos"
          ? 1.1
          : pid === "fair_price_reversion"
            ? 1.0
            : 1.2);
    if (
      req.require_session_anchor &&
      anchorStatus === "SESSION_ANCHOR_MISSING" &&
      (pid === "fair_price_reversion" ||
        pid === "opening_drive_bos" ||
        (pid === "orb_15m" && !hasOrbOverride))
    ) {
      return {
        detected: false,
        direction: "long",
        reason: `SESSION_ANCHOR_MISSING: First bar starts at ${firstEtText} ET without 09:30 ET open — backfill bars or supply SessionAnchorOverride.`,
        score: 0,
      };
    }
    if (pid === "opening_drive_bos") {
      const elapsedSec = (Date.parse(last.timestamp_utc) - Date.parse(openBar.timestamp_utc)) / 1000;
      const ok =
        bars.length >= 2 &&
        elapsedSec <= 900 &&
        last.close > openBar.high &&
        rvol >= minRvol &&
        upperWickRatio < 0.55;
      return {
        detected: ok,
        direction: "long",
        reason: ok
          ? "Opening drive BOS confirmed."
          : "Opening drive continuation window expired (> 15m from session open) or unconfirmed.",
        score: ok ? 4.0 : 0,
      };
    }
    if (pid === "fair_price_reversion") {
      const ok =
        bars.length >= 5 &&
        upExt >= 15.0 &&
        last.close - fairAnchor >= 10.0 &&
        last.close < bars[bars.length - 2].low &&
        lowerWickRatio < 0.55 &&
        rvol >= minRvol;
      return {
        detected: ok,
        direction: "short",
        reason: ok
          ? "Fair price reversion confirmed."
          : "No confirmed Fair Price reversion trigger.",
        score: ok ? 4.0 : 0,
      };
    }
    if (pid === "vwap_reclaim") {
      const ok =
        last.close > vwap &&
        priorPullback.some((b) => b.low <= vwap + 1.5 && b.close <= vwap + 0.5) &&
        rvol >= minRvol &&
        upperWickRatio < 0.55;
      return {
        detected: ok,
        direction: "long",
        reason: ok ? "VWAP reclaim confirmed." : `RVOL ${rvol.toFixed(2)}x or pullback criteria not met.`,
        score: ok ? 3.5 : 0,
      };
    }
    if (pid === "bull_flag") {
      const ok =
        last.close > flagHigh &&
        last.close > vwap &&
        priorPullback.every((b) => b.low >= vwap - 1.0) &&
        rvol >= minRvol &&
        upperWickRatio < 0.55;
      return {
        detected: ok,
        direction: "long",
        reason: ok ? "Bull flag breakout confirmed." : `No bull flag breakout above ${flagHigh.toFixed(2)}.`,
        score: ok ? 3.6 : 0,
      };
    }
    const ok =
      last.close > orbHigh && last.close >= vwap && rvol >= minRvol && upperWickRatio < 0.55;
    const reason = ok
      ? "15m ORB breakout confirmed."
      : last.close <= orbHigh
        ? `Close ${last.close.toFixed(2)} remains inside 15m ORB box (${orbLow.toFixed(2)} - ${orbHigh.toFixed(2)}) — standing pat.`
        : upperWickRatio >= 0.55
          ? `Upper rejection wick trap (${Math.round(upperWickRatio * 100)}% wick) above ORB high ${orbHigh.toFixed(2)} — filtered out.`
          : `RVOL ${rvol.toFixed(2)}x below threshold — quiet veto.`;
    return { detected: ok, direction: "long", reason, score: ok ? (rvol >= 1.75 ? 4.0 : 3.2) : 0 };
  };

  const singleResults = evaluatedPatterns.map((pid, idx) => ({
    idx,
    pid,
    ...evalSingleOffline(pid),
  }));
  const passed = singleResults.filter((r) => r.detected);
  const combinedTrace = singleResults
    .map((r) => `pattern=${r.pid} symbol=${symbol} tf=${req.timeframe} rvol=${rvol.toFixed(2)}x -> ${r.reason}`)
    .join(" | ");

  if (passed.length === 0) {
    const primaryReason = singleResults[0]?.reason ?? "No setup detected.";
    const proof = ProvenanceRecordSchema.parse({
      proof_id: proofId,
      created_at_utc: last.timestamp_utc,
      symbol,
      timeframe: req.timeframe,
      pattern_id: evaluatedPatterns[0],
      input_bars: bars,
      stage0_passed: false,
      stage0_trace: combinedTrace,
      tokens_spent: 0,
      account_evaluation_traces: [],
      evaluated_patterns: evaluatedPatterns,
      confluence_patterns: [],
      arbitration_outcome: "NONE_DETECTED",
    });
    offlineWatchman.proofs.set(proofId, proof);
    return {
      detected: false,
      proof_id: proofId,
      heartbeat_message:
        evaluatedPatterns.length > 1
          ? singleResults.find((r) => r.reason.startsWith("SESSION_ANCHOR_MISSING"))?.reason ??
            primaryReason
          : primaryReason,
      envelope: null,
      input_bars: bars,
      alert_dispatched: false,
      alert_preview: null,
      session_context: sessionContext,
    };
  }

  const longPassed = passed.filter((r) => r.direction === "long");
  const shortPassed = passed.filter((r) => r.direction === "short");
  const conflictPolicy: ConflictResolutionPolicy = req.conflict_policy ?? "stand_aside";
  let arbitrationOutcome: PlaybookArbitrationOutcome = "SINGLE_DETECTED";
  let sameDirPassed = passed;

  if (longPassed.length > 0 && shortPassed.length > 0) {
    if (conflictPolicy === "stand_aside") {
      const conflictMsg = `Playbook conflict: ${longPassed.map((r) => r.pid).join(", ")} (long) vs ${shortPassed.map((r) => r.pid).join(", ")} (short) — standing aside.`;
      const proof = ProvenanceRecordSchema.parse({
        proof_id: proofId,
        created_at_utc: last.timestamp_utc,
        symbol,
        timeframe: req.timeframe,
        pattern_id: passed[0].pid,
        input_bars: bars,
        stage0_passed: false,
        stage0_trace: `${conflictMsg} | ${combinedTrace}`,
        tokens_spent: 0,
        account_evaluation_traces: [],
        evaluated_patterns: evaluatedPatterns,
        confluence_patterns: [],
        arbitration_outcome: "CONFLICT_STAND_ASIDE",
      });
      offlineWatchman.proofs.set(proofId, proof);
      return {
        detected: false,
        proof_id: proofId,
        heartbeat_message: conflictMsg,
        envelope: null,
        input_bars: bars,
        alert_dispatched: false,
        alert_preview: null,
        session_context: sessionContext,
      };
    }
    sameDirPassed = passed[0].direction === "long" ? longPassed : shortPassed;
    arbitrationOutcome = "PRIORITY_RESOLVED";
  }

  sameDirPassed.sort((a, b) => b.score - a.score || a.idx - b.idx);
  const winner = sameDirPassed[0];
  const patternId: ClassicPatternId = winner.pid;
  const setupDirection: "long" | "short" = winner.direction;
  const confluencePatterns: ClassicPatternId[] = sameDirPassed.slice(1).map((r) => r.pid);
  if (arbitrationOutcome !== "PRIORITY_RESOLVED") {
    arbitrationOutcome = confluencePatterns.length > 0 ? "CONFLUENCE_BOOSTED" : "SINGLE_DETECTED";
  }
  const isJjPattern =
    patternId === "opening_drive_bos" || patternId === "fair_price_reversion";

  if (patternId === "fair_price_reversion" && req.unexpected_news_repricing) {
    const vetoReason =
      "Stage 1 veto: unexpected_news_repricing=True — unscheduled shock news permanently shifts fair price; mean-reversion fade blocked.";
    const proof = ProvenanceRecordSchema.parse({
      proof_id: proofId,
      created_at_utc: last.timestamp_utc,
      symbol,
      timeframe: req.timeframe,
      pattern_id: patternId,
      input_bars: bars,
      stage0_passed: true,
      stage0_trace: `pattern=${patternId} symbol=${symbol} tf=${req.timeframe} | ${vetoReason}`,
      stage1_decision: {
        provider_used: "news_drift_veto",
        latency_ms: 0.2,
        input_tokens: 0,
        answers: [
          {
            question_id: "q_news_drift_safe",
            kind: "noul",
            probability_true: 0.08,
            confidence: 0.92,
          },
        ],
      },
      stage2_prompt_sha256: null,
      tokens_spent: 0,
      account_evaluation_traces: [],
      evaluated_patterns: evaluatedPatterns,
      confluence_patterns: confluencePatterns,
      arbitration_outcome: arbitrationOutcome,
    });
    offlineWatchman.proofs.set(proofId, proof);
    return {
      detected: false,
      proof_id: proofId,
      heartbeat_message: vetoReason,
      envelope: null,
      input_bars: bars,
      alert_dispatched: false,
      alert_preview: null,
      session_context: sessionContext,
    };
  }

  const bracketStopPts = bracketTier === "expanded_50_76" ? 50.0 : 25.0;
  const stopPrice = isJjPattern
    ? roundTick(
        setupDirection === "short" ? last.close + bracketStopPts : last.close - bracketStopPts,
        spec.tickSize
      )
    : roundTick(
        Math.min(
          patternId === "vwap_reclaim"
            ? flagLow - 1.0
            : patternId === "bull_flag"
              ? flagLow - 0.5
              : Math.max(orbLow, Math.min(orbMid, last.close - Math.max(atrSimple, 1.0))),
          last.close - 1.0
        ),
        spec.tickSize
      );
  const stopPts = Math.round(Math.abs(last.close - stopPrice) * 10000) / 10000;
  const stopTicks = Math.max(1, Math.round(stopPts / spec.tickSize));
  const grade: SetupGrade =
    isJjPattern || confluencePatterns.length > 0
      ? "A+"
      : rvol >= 1.75
        ? "A+"
        : rvol >= 1.45
          ? "A"
          : "B+";
  const gradeRank: Record<SetupGrade, number> = { "A+": 4, A: 3, "B+": 2, B: 1, PASS: 0 };

  const policy = req.routing_policy ?? offlineWatchman.routingPolicy;
  const setupId = `stp-off-${Date.now().toString(36)}`;
  let evalAccounts: AccountState[];
  if (!req.account_state && policy.mode === "multi_account_tailored") {
    const enabled = offlineWatchman.accounts.filter((a) => a.enabled_for_scanning);
    evalAccounts = enabled.length > 0 ? [...enabled] : [offlineWatchman.activeAccount];
    if (policy.enable_rotation_queue) {
      evalAccounts.sort((a, b) => {
        const aNull = a.last_routed_setup_at_utc == null ? 0 : 1;
        const bNull = b.last_routed_setup_at_utc == null ? 0 : 1;
        if (aNull !== bNull) return aNull - bNull;
        const aTs = a.last_routed_setup_at_utc ?? "";
        const bTs = b.last_routed_setup_at_utc ?? "";
        if (aTs !== bTs) return aTs.localeCompare(bTs);
        return a.priority_rank - b.priority_rank || a.account_id.localeCompare(b.account_id);
      });
    } else {
      evalAccounts.sort(
        (a, b) => a.priority_rank - b.priority_rank || a.account_id.localeCompare(b.account_id)
      );
    }
  } else {
    evalAccounts = [req.account_state ?? offlineWatchman.activeAccount];
  }

  let actionableCount = 0;
  let cumulativeRisk = 0;
  const portfolioWarnings: string[] = [];
  const accountPlans = evalAccounts.map((account, idx) => {
    const profile =
      offlineWatchman.ruleProfiles.find((p) => p.profile_id === account.rule_profile_id) ??
      offlineWatchman.ruleProfiles[0];
    const remainingDaily =
      Math.round((profile.max_daily_loss_usd + account.realized_daily_pnl_usd) * 100) / 100;
    const floor =
      profile.trailing_drawdown_mode === "static"
        ? profile.starting_equity_usd - (profile.max_trailing_drawdown_usd ?? 2500)
        : (() => {
            const rawFloor =
              account.high_water_mark_usd - (profile.max_trailing_drawdown_usd ?? 2000);
            return profile.drawdown_lock_equity_usd != null
              ? Math.min(rawFloor, profile.drawdown_lock_equity_usd)
              : rawFloor;
          })();
    const remainingDd = Math.round((account.current_balance_usd - floor) * 100) / 100;

    let budget = Math.max(
      0,
      Math.min(
        account.risk_per_trade_override_usd ?? profile.default_risk_per_trade_usd,
        remainingDaily,
        remainingDd
      )
    );
    let appliedR =
      isJjPattern && profile.eval_target_r_multiple >= 1.5
        ? 1.52
        : profile.eval_target_r_multiple;
    let routingDecision:
      | "EXECUTE_MANUAL"
      | "DOWNSIZED_FOR_STATE"
      | "SKIP_BUFFER_PRESERVATION"
      | "SKIP_SETUP_GRADE_FOR_STAGE"
      | "QUEUED_ROTATION_GUARD"
      | "BLOCKED_CIRCUIT_BREAKER" = "EXECUTE_MANUAL";
    const notes: string[] = [];
    const effOpen = Math.max(account.open_positions_count, account.active_position ? 1 : 0);

    if (remainingDaily <= 0 || remainingDd <= 0) {
      routingDecision = "BLOCKED_CIRCUIT_BREAKER";
      notes.push("Daily or drawdown circuit breaker triggered.");
    } else if (effOpen >= profile.max_concurrent_positions) {
      routingDecision = "BLOCKED_CIRCUIT_BREAKER";
      notes.push(`Max concurrent positions reached (${effOpen}/${profile.max_concurrent_positions}).`);
    } else if (
      profile.max_trades_per_day != null &&
      account.trades_taken_today >= profile.max_trades_per_day
    ) {
      routingDecision = "BLOCKED_CIRCUIT_BREAKER";
      notes.push(`Daily trade frequency cap reached (${account.trades_taken_today}/${profile.max_trades_per_day}).`);
    } else if (
      profile.max_consecutive_losses_per_day != null &&
      account.consecutive_losses_today >= profile.max_consecutive_losses_per_day
    ) {
      routingDecision = "BLOCKED_CIRCUIT_BREAKER";
      notes.push(`Consecutive loss stop-rule triggered (${account.consecutive_losses_today}/${profile.max_consecutive_losses_per_day}).`);
    } else if (account.account_stage === "FUNDED_NEAR_FLOOR" && gradeRank[grade] < 3) {
      routingDecision = "SKIP_SETUP_GRADE_FOR_STAGE";
      notes.push(`FUNDED_NEAR_FLOOR requires Grade A or A+ (setup is ${grade}).`);
    } else if (account.account_stage === "FUNDED_PAYOUT_READY") {
      routingDecision = "SKIP_BUFFER_PRESERVATION";
      notes.push("Variance shield: preserving payout-ready balance.");
    } else if (account.account_stage === "EVAL_NEAR_TARGET") {
      budget = Math.round(budget * 0.45 * 100) / 100;
      appliedR = 1.33;
      routingDecision = "DOWNSIZED_FOR_STATE";
      notes.push("EVAL_NEAR_TARGET: downsized risk & 1.33R base-hit target for consistency rule.");
    } else if (account.account_stage === "FUNDED_NEAR_FLOOR") {
      budget = Math.round(budget * 0.35 * 100) / 100;
      appliedR = 1.5;
      routingDecision = "DOWNSIZED_FOR_STATE";
      notes.push("FUNDED_NEAR_FLOOR: strict minimum sizing shield protecting account lifespan.");
    } else if (account.account_stage === "FUNDED_BUILDING_BUFFER") {
      budget = Math.round(budget * 0.75 * 100) / 100;
      appliedR = 1.75;
      routingDecision = "EXECUTE_MANUAL";
      notes.push("FUNDED_BUILDING_BUFFER: balanced 0.75x risk & 1.75R target.");
    }

    let execSymbol: FuturesRootSymbol = symbol;
    let execSpec = spec;
    let downshiftedFrom: FuturesRootSymbol | null = null;
    let qty = 0;
    let unitRisk = stopPts * execSpec.pointValue;

    if (routingDecision === "EXECUTE_MANUAL" || routingDecision === "DOWNSIZED_FOR_STATE") {
      const cap = execSpec.microPair ? profile.max_mini_contracts : profile.max_micro_contracts;
      qty = unitRisk > 0 ? Math.min(cap, Math.floor(budget / unitRisk)) : 0;
      if (qty === 0 && execSpec.microPair && budget > 0) {
        const microSym = execSpec.microPair;
        const microSpec = CONTRACT_SPECS[microSym];
        const microRisk = stopPts * microSpec.pointValue;
        const microQty = Math.min(profile.max_micro_contracts, Math.floor(budget / microRisk));
        if (microQty >= 1) {
          execSymbol = microSym;
          execSpec = microSpec;
          downshiftedFrom = symbol;
          unitRisk = microRisk;
          qty = microQty;
          notes.push(`Auto-downshifted ${symbol} -> ${microSym} to fit $${budget.toFixed(2)} budget.`);
        }
      }
      if (account.account_stage === "FUNDED_NEAR_FLOOR" && qty > 1) {
        qty = 1;
        notes.push("Capped at 1 contract under FUNDED_NEAR_FLOOR shield.");
      }
      if (qty < 1) {
        routingDecision = "BLOCKED_CIRCUIT_BREAKER";
        qty = 0;
        notes.push(`Budget $${budget.toFixed(2)} below 1 ${execSymbol} stop risk.`);
      }
    }

    let candidateRisk = qty * unitRisk;
    if (
      policy.mode === "multi_account_tailored" &&
      qty >= 1 &&
      (routingDecision === "EXECUTE_MANUAL" || routingDecision === "DOWNSIZED_FOR_STATE")
    ) {
      const hitCountCap = actionableCount >= policy.max_correlated_accounts_per_setup;
      const hitDollarCap =
        policy.max_portfolio_dollar_risk_usd != null &&
        cumulativeRisk + candidateRisk > policy.max_portfolio_dollar_risk_usd;
      if (hitCountCap || hitDollarCap) {
        routingDecision = "QUEUED_ROTATION_GUARD";
        qty = 0;
        candidateRisk = 0;
        const warn = hitDollarCap && !hitCountCap
          ? `${account.label}: deferred by portfolio dollar risk cap (${symbol}).`
          : `${account.label}: deferred by correlated-risk cap (${symbol}).`;
        notes.length = 0;
        notes.push(warn);
        portfolioWarnings.push(warn);
      }
    }

    const actionable =
      routingDecision === "EXECUTE_MANUAL" || routingDecision === "DOWNSIZED_FOR_STATE";
    const finalQty = actionable ? qty : 0;
    const dollarRisk = actionable ? Math.round(finalQty * unitRisk * 100) / 100 : 0;
    const reward = actionable ? Math.round(dollarRisk * appliedR * 100) / 100 : 0;
    const takeProfit = roundTick(
      setupDirection === "short" ? last.close - stopPts * appliedR : last.close + stopPts * appliedR,
      execSpec.tickSize
    );
    const targetTicks = Math.max(1, Math.round(stopTicks * appliedR));
    const ddPct =
      remainingDd > 0 && actionable ? Math.round((dollarRisk / remainingDd) * 10000) / 100 : 0;
    const rationale =
      notes.join(" ") ||
      `Full ${appliedR.toFixed(1)}R target capture (${ddPct.toFixed(1)}% of drawdown buffer).`;
    const effRMin = Math.min(appliedR, profile.min_reward_to_risk);
    const rrSlip = (stopPts * Math.max(0, appliedR - effRMin)) / (1 + effRMin);
    const maxSlipPts = Math.max(
      execSpec.tickSize,
      Math.min(rrSlip, 0.25 * stopPts, 16 * execSpec.tickSize)
    );
    const worstEntry = actionable
      ? roundTick(
          setupDirection === "short" ? last.close - maxSlipPts : last.close + maxSlipPts,
          execSpec.tickSize
        )
      : null;
    const contractTier: "MICRO" | "MINI" = execSpec.microPair ? "MINI" : "MICRO";
    const atmHint = actionable
      ? profile.platform_target === "topstepx" ||
        profile.platform_target === "tradovate" ||
        profile.platform_target === "ninjatrader"
        ? stopTicks === 100 && targetTicks === 152
          ? "ATM 25/38 · 100t SL / 152t TP"
          : stopTicks === 200 && targetTicks === 304
            ? "ATM 50/76 · 200t SL / 304t TP"
            : `Custom ATM · ${stopTicks}t SL / ${targetTicks}t TP`
        : profile.platform_target === "ibkr_paper"
          ? `IBKR Paper Bracket (transmit=False) · ${stopTicks}t SL / ${targetTicks}t TP`
          : `Price Ticket · SL ${stopPrice.toFixed(2)} / TP ${takeProfit.toFixed(2)}`
      : null;

    if (actionable) {
      actionableCount += 1;
      cumulativeRisk = Math.round((cumulativeRisk + dollarRisk) * 100) / 100;
      if (policy.mode === "multi_account_tailored" && policy.enable_rotation_queue) {
        const stored = offlineWatchman.accounts.find((a) => a.account_id === account.account_id);
        if (stored) {
          stored.last_routed_setup_at_utc = last.timestamp_utc;
        }
      }
    }

    return {
      plan_id: `pln-off-${Date.now().toString(36)}-${idx}`,
      setup_id: setupId,
      account_id: account.account_id,
      account_label: account.label,
      account_stage: account.account_stage,
      routing_decision: routingDecision,
      suitability_score: actionable ? 0.88 : routingDecision === "QUEUED_ROTATION_GUARD" ? 0.7 : 0.15,
      hitl_locked: true as const,
      execution_symbol: execSymbol,
      downshifted_from_symbol: downshiftedFrom,
      recommended_contracts: finalQty,
      entry_price: last.close,
      stop_loss_price: stopPrice,
      take_profit_price: takeProfit,
      stop_ticks: stopTicks,
      target_ticks: targetTicks,
      applied_r_multiple: appliedR,
      dollar_risk_usd: dollarRisk,
      projected_reward_usd: reward,
      pct_of_dd_floor_risked: ddPct,
      post_stop_daily_buffer_usd: Math.round((remainingDaily - dollarRisk) * 100) / 100,
      post_stop_dd_buffer_usd: Math.round((remainingDd - dollarRisk) * 100) / 100,
      tailoring_rationale: rationale,
      platform_target: profile.platform_target,
      contract_tier: contractTier,
      worst_acceptable_entry_price: worstEntry,
      atm_template_hint: atmHint,
      order_ticket_draft: null,
    };
  });

  const thesisLabel =
    patternId === "vwap_reclaim"
      ? `Confirmed VWAP reclaim (long) at ${last.close.toFixed(2)}`
      : patternId === "bull_flag"
        ? `Confirmed bull flag breakout at ${last.close.toFixed(2)}`
        : patternId === "opening_drive_bos"
          ? `Confirmed opening-drive BOS (long) at ${last.close.toFixed(2)} (${bracketTier})`
          : patternId === "fair_price_reversion"
            ? `Confirmed fair-price reversion (short) toward ${fairAnchor.toFixed(2)} (${bracketTier})`
            : `Confirmed 15m ORB long breakout at ${last.close.toFixed(2)}`;
  const baseWindowSec = req.timeframe === "1m" ? 60 : req.timeframe === "5m" ? 180 : 300;
  const elapsedSec = Math.max(
    0,
    (Date.parse(last.timestamp_utc) - Date.parse(openBar.timestamp_utc)) / 1000
  );
  const validityWindowSec =
    patternId === "opening_drive_bos"
      ? Math.max(30, Math.min(baseWindowSec, Math.floor(900 - elapsedSec)))
      : baseWindowSec;
  const validUntilUtc = new Date(
    Date.parse(last.timestamp_utc) + validityWindowSec * 1000
  ).toISOString();

  const envelope = SetupEvaluationEnvelopeSchema.parse({
    envelope_id: `env-off-${Date.now().toString(36)}`,
    evaluated_at_utc: last.timestamp_utc,
    setup: {
      setup_id: setupId,
      proof_id: proofId,
      evaluated_at_utc: last.timestamp_utc,
      symbol,
      front_month_code: spec.frontMonth,
      timeframe: req.timeframe,
      pattern_id: patternId,
      direction: setupDirection,
      entry_zone_low: roundTick(last.close - 1, spec.tickSize),
      entry_zone_high: roundTick(last.close + 1, spec.tickSize),
      reference_entry_price: last.close,
      structural_stop_price: stopPrice,
      stop_distance_points: stopPts,
      stop_ticks: stopTicks,
      reference_r_multiples: isJjPattern ? [1.52, 2.0, 3.0] : [1.5, 2.0, 3.0],
      setup_grade: grade,
      calibrated_probability: rvol >= 1.75 ? 0.8 : rvol >= 1.45 ? 0.75 : 0.68,
      regime_tag:
        bracketTier === "expanded_50_76" || stopPts >= 19
          ? "high_volatility"
          : "trend_expansion",
      htf_context: {
        orb_15m_high: orbHigh,
        orb_15m_low: orbLow,
        trend_15m: setupDirection,
        trend_1h: setupDirection,
        nearest_1h_resistance: Math.max(...bars.map((b) => b.high)),
        nearest_1h_support: Math.min(...bars.map((b) => b.low)),
        fair_price_anchor: isJjPattern ? fairAnchor : null,
        opening_candle_range_pts: isJjPattern ? openRangePts : null,
        volatility_bracket_tier: isJjPattern ? bracketTier : null,
        fair_price_relocated: false,
        anchor_status: anchorStatus,
        initial_open_anchor: anchorStatus === "SESSION_ANCHOR_MISSING" ? null : fairAnchor,
      },
      thesis_summary:
        `${thesisLabel} (RVOL ${rvol.toFixed(2)}x, stop ${stopTicks} ticks).` +
        (confluencePatterns.length > 0
          ? ` [Confluence: ${confluencePatterns.map((p) => `+${p}`).join(", ")}]`
          : ""),
      bear_risks: [
        `Entry sits ${(last.close - vwap).toFixed(2)} pts above VWAP (${vwap.toFixed(2)}); favor a limit fill.`,
        `Confirm follow-through holds above structure.`,
      ],
      validity_window_seconds: validityWindowSec,
      valid_until_utc: validUntilUtc,
      confluence_patterns: confluencePatterns,
      arbitration_outcome: arbitrationOutcome,
    },
    routing_policy: policy,
    account_plans: accountPlans,
    portfolio_warnings: portfolioWarnings,
  });

  const proof = ProvenanceRecordSchema.parse({
    proof_id: proofId,
    created_at_utc: last.timestamp_utc,
    symbol,
    timeframe: req.timeframe,
    pattern_id: patternId,
    input_bars: bars,
    stage0_passed: true,
    stage0_trace:
      (evaluatedPatterns.length > 1
        ? `playbook=${evaluatedPatterns.join(",")} outcome=${arbitrationOutcome} primary=${patternId}` +
          (confluencePatterns.length > 0 ? ` confluence=${confluencePatterns.join(",")}` : "") +
          " | "
        : "") +
      `pattern=${patternId} symbol=${symbol} tf=${req.timeframe} orb=[${orbLow.toFixed(2)}, ${orbHigh.toFixed(2)}] vwap=${vwap.toFixed(2)} rvol=${rvol.toFixed(2)}x`,
    stage1_decision: {
      provider_used: "offline_deterministic",
      latency_ms: 0.4,
      input_tokens: 0,
      answers: [
        {
          question_id: "q_wick_trap",
          kind: "noul",
          probability_true: Number(Math.min(0.95, 0.08 + upperWickRatio * 0.85).toFixed(4)),
          confidence: 0.88,
        },
        {
          question_id: "q_trend_aligned",
          kind: "noul",
          probability_true: 0.86,
          confidence: 0.86,
        },
        {
          question_id: "q_regime",
          kind: "choice",
          selected_option: stopPts >= 19 ? "high_volatility" : "trend_expansion",
          option_probabilities: {
            trend_expansion: stopPts >= 19 ? 0.28 : 0.72,
            range_chop: 0.13,
            high_volatility: stopPts >= 19 ? 0.59 : 0.15,
          },
          confidence: stopPts >= 19 ? 0.59 : 0.72,
        },
      ],
    },
    stage2_prompt_sha256: "00000000offline00000000bearcritique000000000000000000000000000000",
    stage2_chart_sha256: "00000000offlinechart0000000000000000000000000000000000000000000",
    stage2_vision_verdict: "CONFIRMED",
    stage2_vision_notes: `Offline deterministic ${bars.length}-bar annotated setup preview.`,
    tokens_spent: 0,
    account_evaluation_traces: accountPlans.map(
      (p) =>
        `${p.account_label} [${p.account_stage}] -> ${p.routing_decision}: ${p.recommended_contracts}x ${p.execution_symbol} (risk=$${p.dollar_risk_usd.toFixed(2)})`
    ),
    evaluated_patterns: evaluatedPatterns,
    confluence_patterns: confluencePatterns,
    arbitration_outcome: arbitrationOutcome,
  });
  offlineWatchman.proofs.set(proofId, proof);

  return {
    detected: true,
    proof_id: proofId,
    heartbeat_message: envelope.setup.thesis_summary,
    envelope,
    input_bars: bars,
    alert_dispatched: true,
    alert_preview: `[FastPath Grade ${grade}] ${symbol} ${req.timeframe} (${patternId})`,
    session_context: sessionContext,
  };
}

function parseOfflineRuleProfileYaml(yamlContent: string): RuleProfile {
  const forbidden = ["api_key", "secret", "password", "token", "account_number", "bearer"];
  const mapped: Record<string, string | number | null> = {};
  const lines = yamlContent.split(/\r?\n/);
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;
    const colon = line.indexOf(":");
    if (colon === -1) {
      throw new Error(`Invalid YAML line: "${line}"`);
    }
    const key = line.slice(0, colon).trim();
    const rawVal = line
      .slice(colon + 1)
      .trim()
      .replace(/^["']|["']$/g, "");
    if (forbidden.some((f) => key.toLowerCase().includes(f))) {
      throw new Error(`Forbidden credential or account field '${key}' in RuleProfile YAML.`);
    }
    if (rawVal === "null" || rawVal === "") {
      mapped[key] = null;
    } else if (/^-?\d+(\.\d+)?$/.test(rawVal)) {
      mapped[key] = Number(rawVal);
    } else {
      mapped[key] = rawVal;
    }
  }
  return RuleProfileSchema.parse(mapped);
}

export async function fetchWatchmanState(): Promise<ApiResult<WatchmanStateResponse>> {
  return fetchJsonOrOffline(
    "/api/watchman/state",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => {
      const parsed = WatchmanStateResponseSchema.parse(payload);
      offlineWatchman.ruleProfiles = structuredClone(parsed.rule_profiles);
      offlineWatchman.activeAccount = structuredClone(parsed.active_account);
      if (parsed.accounts) {
        offlineWatchman.accounts = structuredClone(parsed.accounts);
      }
      if (parsed.routing_policy) {
        offlineWatchman.routingPolicy = structuredClone(parsed.routing_policy);
      }
      return parsed;
    },
    () => ({
      rule_profiles: structuredClone(offlineWatchman.ruleProfiles),
      active_account: structuredClone(offlineWatchman.activeAccount),
      available_fixtures: Object.keys(FIXTURE_MAP),
      accounts: structuredClone(offlineWatchman.accounts),
      routing_policy: structuredClone(offlineWatchman.routingPolicy),
    })
  );
}

export async function updateActiveAccount(
  account: AccountState
): Promise<ApiResult<AccountState>> {
  const validated = AccountStateSchema.parse(account);
  return fetchJsonOrOffline(
    "/api/watchman/account",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(validated),
    },
    (payload) => {
      const parsed = AccountStateSchema.parse(payload);
      offlineWatchman.activeAccount = structuredClone(parsed);
      const idx = offlineWatchman.accounts.findIndex((a) => a.account_id === parsed.account_id);
      if (idx >= 0) offlineWatchman.accounts[idx] = structuredClone(parsed);
      else offlineWatchman.accounts.push(structuredClone(parsed));
      return parsed;
    },
    () => {
      offlineWatchman.activeAccount = structuredClone(validated);
      const idx = offlineWatchman.accounts.findIndex((a) => a.account_id === validated.account_id);
      if (idx >= 0) offlineWatchman.accounts[idx] = structuredClone(validated);
      else offlineWatchman.accounts.push(structuredClone(validated));
      return structuredClone(validated);
    }
  );
}

export async function importRuleProfileYaml(
  yamlContent: string
): Promise<ApiResult<RuleProfile>> {
  try {
    const response = await fetch(apiUrl("/api/watchman/rule-profiles/import-yaml"), {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ yaml_content: yamlContent }),
    });
    if (response.ok) {
      const parsed = RuleProfileSchema.parse((await response.json()) as unknown);
      const idx = offlineWatchman.ruleProfiles.findIndex(
        (p) => p.profile_id === parsed.profile_id
      );
      if (idx >= 0) offlineWatchman.ruleProfiles[idx] = parsed;
      else offlineWatchman.ruleProfiles.push(parsed);
      return { data: parsed, source: "live" };
    }
    if (response.status >= 400 && response.status < 500) {
      const body = (await response.json().catch(() => ({}))) as { detail?: string };
      throw new Error(body.detail ?? `RuleProfile rejected (${response.status}).`);
    }
  } catch (err) {
    if (err instanceof Error && !err.message.toLowerCase().includes("fetch")) {
      throw err;
    }
  }
  const localProfile = parseOfflineRuleProfileYaml(yamlContent);
  const idx = offlineWatchman.ruleProfiles.findIndex(
    (p) => p.profile_id === localProfile.profile_id
  );
  if (idx >= 0) offlineWatchman.ruleProfiles[idx] = localProfile;
  else offlineWatchman.ruleProfiles.push(localProfile);
  return { data: structuredClone(localProfile), source: "offline" };
}

export async function evaluateBarClose(
  req: EvaluateBarCloseRequest
): Promise<ApiResult<EvaluateCloseResponse>> {
  return fetchJsonOrOffline(
    "/api/evaluate-close",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(req),
    },
    (payload) => EvaluateCloseResponseSchema.parse(payload),
    () => runOfflineEvaluateClose(req)
  );
}

export async function fetchProofRecord(
  proofId: string
): Promise<ApiResult<ProvenanceRecord>> {
  return fetchJsonOrOffline(
    `/api/proof/${encodeURIComponent(proofId)}`,
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => ProvenanceRecordSchema.parse(payload),
    () => {
      const found = offlineWatchman.proofs.get(proofId);
      if (!found) {
        throw new Error(`Proof record '${proofId}' not found offline.`);
      }
      return structuredClone(found);
    }
  );
}

function buildOfflineAnalyticsSummary(): AnalyticsSummary {
  const proofs = Array.from(offlineWatchman.proofs.values());
  const outcomes = offlineWatchman.outcomes;
  const takenStatuses = new Set<TradeOutcomeStatus>([
    "TAKEN_WIN",
    "TAKEN_LOSS",
    "TAKEN_BREAKEVEN",
  ]);
  const skippedStatuses = new Set<TradeOutcomeStatus>(["SKIPPED", "MISSED", "BLOCKED"]);
  const taken = outcomes.filter((o) => takenStatuses.has(o.status));
  const wins = taken.filter((o) => o.status === "TAKEN_WIN").length;
  const grossWins = taken
    .filter((o) => o.realized_pnl_usd > 0)
    .reduce((acc, o) => acc + o.realized_pnl_usd, 0);
  const grossLosses = taken
    .filter((o) => o.realized_pnl_usd < 0)
    .reduce((acc, o) => acc + o.realized_pnl_usd, 0);
  const binary = taken.filter(
    (o) => o.status === "TAKEN_WIN" || o.status === "TAKEN_LOSS"
  );
  const brier =
    binary.length > 0
      ? Number(
          (
            binary.reduce((acc, o) => {
              const y = o.status === "TAKEN_WIN" ? 1 : 0;
              return acc + (o.predicted_probability - y) ** 2;
            }, 0) / binary.length
          ).toFixed(4)
        )
      : null;

  return AnalyticsSummarySchema.parse({
    total_evaluations: proofs.length,
    stage0_pass_count: proofs.filter((p) => p.stage0_passed).length,
    stage1_veto_count: proofs.filter(
      (p) =>
        p.stage0_passed &&
        p.stage1_decision != null &&
        p.stage2_prompt_sha256 == null
    ).length,
    total_outcomes: outcomes.length,
    taken_trades: taken.length,
    skipped_or_missed: outcomes.filter((o) => skippedStatuses.has(o.status)).length,
    win_rate: taken.length > 0 ? Number((wins / taken.length).toFixed(4)) : 0,
    profit_factor:
      grossLosses < 0 ? Number((grossWins / Math.abs(grossLosses)).toFixed(4)) : null,
    avg_realized_r:
      taken.length > 0
        ? Number(
            (
              taken.reduce((acc, o) => acc + o.realized_r_multiple, 0) / taken.length
            ).toFixed(4)
          )
        : 0,
    net_realized_pnl_usd: Number(
      taken.reduce((acc, o) => acc + o.realized_pnl_usd, 0).toFixed(2)
    ),
    avg_slippage_ticks:
      taken.length > 0
        ? Number(
            (taken.reduce((acc, o) => acc + o.slippage_ticks, 0) / taken.length).toFixed(4)
          )
        : 0,
    brier_score: brier,
    total_tokens_spent: proofs.reduce((acc, p) => acc + p.tokens_spent, 0),
    by_pattern: [],
    by_grade: [],
  });
}

export async function recordTradeOutcome(
  input: RecordOutcomeInput
): Promise<ApiResult<TradeOutcome>> {
  return fetchJsonOrOffline(
    "/api/watchman/outcomes",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(input),
    },
    (payload) => {
      const parsed = TradeOutcomeSchema.parse(payload);
      offlineWatchman.outcomes = [parsed, ...offlineWatchman.outcomes];
      return parsed;
    },
    () => {
      const outcome = TradeOutcomeSchema.parse({
        outcome_id: `out-off-${Date.now().toString(36)}-${offlineWatchman.outcomes.length}`,
        recorded_at_utc: new Date().toISOString(),
        account_id: input.account_id,
        setup_id: input.setup_id,
        plan_id: input.plan_id,
        proof_id: input.proof_id,
        symbol: input.symbol,
        execution_symbol: input.execution_symbol,
        pattern_id: input.pattern_id,
        setup_grade: input.setup_grade,
        predicted_probability: input.predicted_probability,
        status: input.status,
        contracts: input.contracts,
        planned_entry_price: input.planned_entry_price,
        actual_fill_price: input.actual_fill_price ?? null,
        actual_exit_price: input.actual_exit_price ?? null,
        slippage_ticks: input.slippage_ticks ?? 0,
        fees_usd: input.fees_usd ?? 0,
        realized_pnl_usd: input.realized_pnl_usd ?? 0,
        realized_r_multiple: input.realized_r_multiple ?? 0,
        adherence_tags: input.adherence_tags ?? [],
        notes: input.notes ?? null,
        broker_execution_id: input.broker_execution_id ?? null,
      });
      offlineWatchman.outcomes = [outcome, ...offlineWatchman.outcomes];
      return structuredClone(outcome);
    }
  );
}

export async function fetchTradeOutcomes(): Promise<ApiResult<TradeOutcome[]>> {
  return fetchJsonOrOffline(
    "/api/watchman/outcomes",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => {
      const parsed = TradeOutcomeSchema.array().parse(payload);
      offlineWatchman.outcomes = structuredClone(parsed);
      return parsed;
    },
    () => structuredClone(offlineWatchman.outcomes)
  );
}

export async function fetchAnalyticsSummary(): Promise<ApiResult<AnalyticsSummary>> {
  return fetchJsonOrOffline(
    "/api/watchman/analytics",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => AnalyticsSummarySchema.parse(payload),
    () => buildOfflineAnalyticsSummary()
  );
}

export async function exportOutcomesCsv(): Promise<string> {
  try {
    const resp = await fetch(apiUrl("/api/watchman/outcomes/export.csv"));
    if (resp.ok) {
      return await resp.text();
    }
  } catch {
    // Fall back to local CSV serialization in standalone offline mode.
  }
  const cols = [
    "outcome_id",
    "recorded_at_utc",
    "account_id",
    "proof_id",
    "symbol",
    "execution_symbol",
    "pattern_id",
    "setup_grade",
    "predicted_probability",
    "status",
    "contracts",
    "planned_entry_price",
    "slippage_ticks",
    "realized_pnl_usd",
    "realized_r_multiple",
  ] as const;
  const header = cols.join(",");
  const rows = offlineWatchman.outcomes.map((o) =>
    cols.map((c) => String(o[c] ?? "")).join(",")
  );
  return [header, ...rows].join("\n");
}

// ---------------------------------------------------------------------------
// Slice 3: Local IBKR Paper (DU..., transmit=False) Status & Staging Helpers
// ---------------------------------------------------------------------------

export const IBKRStatusResponseSchema = z
  .object({
    connected: z.boolean(),
    connection_state: ConnectionStateSchema,
    account_id_masked: z.string().min(1),
    host: z.string().min(1),
    port: z.number().int().min(1).max(65535),
    can_stage_untransmitted: z.boolean(),
    notes: z.string().nullable().optional(),
  })
  .strict();
export type IBKRStatusResponse = z.infer<typeof IBKRStatusResponseSchema>;

export async function fetchIbkrPaperStatus(): Promise<ApiResult<IBKRStatusResponse>> {
  return fetchJsonOrOffline(
    "/api/watchman/ibkr/status",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => IBKRStatusResponseSchema.parse(payload),
    () => ({
      connected: false,
      connection_state: "disconnected",
      account_id_masked: "unconfigured",
      host: "127.0.0.1",
      port: 7497,
      can_stage_untransmitted: false,
      notes:
        "Run FastPath locally beside IBKR TWS Paper (port 7497) to stage untransmitted brackets.",
    })
  );
}

export async function stageIbkrPaperPlan(params: {
  plan: TailoredOrderPlan;
  direction: TradeDirection;
  front_month_code?: string | null;
}): Promise<OrderTicketDraft> {
  const response = await fetch(apiUrl("/api/watchman/ibkr/stage-plan"), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({
      plan: params.plan,
      direction: params.direction,
      front_month_code: params.front_month_code ?? null,
    }),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new Error(body.detail ?? `IBKR Paper staging failed (${response.status}).`);
  }
  return OrderTicketDraftSchema.parse((await response.json()) as unknown);
}

// ---------------------------------------------------------------------------
// Slice 4: Phase 2 Multi-Account Portfolio CRUD & Routing Policy Helpers
// ---------------------------------------------------------------------------

export async function upsertWatchmanAccount(
  account: AccountState
): Promise<ApiResult<AccountState>> {
  const validated = AccountStateSchema.parse(account);
  return fetchJsonOrOffline(
    "/api/watchman/accounts",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(validated),
    },
    (payload) => {
      const parsed = AccountStateSchema.parse(payload);
      const idx = offlineWatchman.accounts.findIndex((a) => a.account_id === parsed.account_id);
      if (idx >= 0) offlineWatchman.accounts[idx] = structuredClone(parsed);
      else offlineWatchman.accounts.push(structuredClone(parsed));
      return parsed;
    },
    () => {
      const idx = offlineWatchman.accounts.findIndex((a) => a.account_id === validated.account_id);
      if (idx >= 0) offlineWatchman.accounts[idx] = structuredClone(validated);
      else offlineWatchman.accounts.push(structuredClone(validated));
      return structuredClone(validated);
    }
  );
}

export async function deleteWatchmanAccount(accountId: string): Promise<ApiResult<string>> {
  return fetchJsonOrOffline(
    `/api/watchman/accounts/${encodeURIComponent(accountId)}`,
    { method: "DELETE", headers: { Accept: "application/json" } },
    () => {
      offlineWatchman.accounts = offlineWatchman.accounts.filter((a) => a.account_id !== accountId);
      return accountId;
    },
    () => {
      if (offlineWatchman.accounts.length > 1) {
        offlineWatchman.accounts = offlineWatchman.accounts.filter(
          (a) => a.account_id !== accountId
        );
      }
      return accountId;
    }
  );
}

export async function seedDemoPortfolio(): Promise<ApiResult<WatchmanStateResponse>> {
  return fetchJsonOrOffline(
    "/api/watchman/accounts/seed-demo-portfolio",
    { method: "POST", headers: { Accept: "application/json" } },
    (payload) => {
      const parsed = WatchmanStateResponseSchema.parse(payload);
      offlineWatchman.ruleProfiles = structuredClone(parsed.rule_profiles);
      offlineWatchman.activeAccount = structuredClone(parsed.active_account);
      if (parsed.accounts) offlineWatchman.accounts = structuredClone(parsed.accounts);
      if (parsed.routing_policy) {
        offlineWatchman.routingPolicy = structuredClone(parsed.routing_policy);
      }
      return parsed;
    },
    () => {
      offlineWatchman.accounts = structuredClone(OFFLINE_DEMO_ACCOUNTS);
      offlineWatchman.activeAccount = structuredClone(OFFLINE_DEMO_ACCOUNTS[0]);
      offlineWatchman.routingPolicy = PortfolioRoutingPolicySchema.parse({
        mode: "multi_account_tailored",
        max_correlated_accounts_per_setup: 2,
        max_portfolio_dollar_risk_usd: 350.0,
        enable_rotation_queue: true,
        prefer_funded_on_a_plus: true,
      });
      return {
        rule_profiles: structuredClone(offlineWatchman.ruleProfiles),
        active_account: structuredClone(offlineWatchman.activeAccount),
        available_fixtures: Object.keys(FIXTURE_MAP),
        accounts: structuredClone(offlineWatchman.accounts),
        routing_policy: structuredClone(offlineWatchman.routingPolicy),
      };
    }
  );
}

export async function resetSingleDefaultAccount(): Promise<ApiResult<WatchmanStateResponse>> {
  return fetchJsonOrOffline(
    "/api/watchman/accounts/reset-single-default",
    { method: "POST", headers: { Accept: "application/json" } },
    (payload) => {
      const parsed = WatchmanStateResponseSchema.parse(payload);
      offlineWatchman.ruleProfiles = structuredClone(parsed.rule_profiles);
      offlineWatchman.activeAccount = structuredClone(parsed.active_account);
      if (parsed.accounts) offlineWatchman.accounts = structuredClone(parsed.accounts);
      if (parsed.routing_policy) {
        offlineWatchman.routingPolicy = structuredClone(parsed.routing_policy);
      }
      return parsed;
    },
    () => {
      offlineWatchman.accounts = [structuredClone(OFFLINE_DEFAULT_ACCOUNT)];
      offlineWatchman.activeAccount = structuredClone(OFFLINE_DEFAULT_ACCOUNT);
      offlineWatchman.routingPolicy = structuredClone(OFFLINE_DEFAULT_POLICY);
      return {
        rule_profiles: structuredClone(offlineWatchman.ruleProfiles),
        active_account: structuredClone(offlineWatchman.activeAccount),
        available_fixtures: Object.keys(FIXTURE_MAP),
        accounts: structuredClone(offlineWatchman.accounts),
        routing_policy: structuredClone(offlineWatchman.routingPolicy),
      };
    }
  );
}

export async function updateRoutingPolicy(
  policy: PortfolioRoutingPolicy
): Promise<ApiResult<PortfolioRoutingPolicy>> {
  const validated = PortfolioRoutingPolicySchema.parse(policy);
  return fetchJsonOrOffline(
    "/api/watchman/routing-policy",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(validated),
    },
    (payload) => {
      const parsed = PortfolioRoutingPolicySchema.parse(payload);
      offlineWatchman.routingPolicy = structuredClone(parsed);
      return parsed;
    },
    () => {
      offlineWatchman.routingPolicy = structuredClone(validated);
      return structuredClone(validated);
    }
  );
}

export async function openActivePosition(
  input: OpenActivePositionInput
): Promise<ApiResult<AccountState>> {
  const openedAt = input.opened_at_utc ?? new Date().toISOString();
  return fetchJsonOrOffline(
    "/api/watchman/positions/open",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ ...input, opened_at_utc: openedAt }),
    },
    (payload) => {
      const parsed = AccountStateSchema.parse(payload);
      if (parsed.account_id === offlineWatchman.activeAccount.account_id) {
        offlineWatchman.activeAccount = structuredClone(parsed);
      }
      const idx = offlineWatchman.accounts.findIndex((a) => a.account_id === parsed.account_id);
      if (idx >= 0) offlineWatchman.accounts[idx] = structuredClone(parsed);
      return parsed;
    },
    () => {
      const target =
        offlineWatchman.accounts.find((a) => a.account_id === input.plan.account_id) ??
        offlineWatchman.activeAccount;
      const updated = AccountStateSchema.parse({
        ...target,
        open_positions_count: Math.max(1, target.open_positions_count + 1),
        active_position: {
          plan_id: input.plan.plan_id,
          setup_id: input.plan.setup_id,
          proof_id: input.proof_id,
          pattern_id: input.pattern_id,
          setup_grade: input.setup_grade,
          predicted_probability: input.predicted_probability,
          symbol: input.symbol,
          execution_symbol: input.plan.execution_symbol,
          direction: input.direction,
          contracts: input.plan.recommended_contracts,
          entry_price: input.plan.entry_price,
          stop_loss_price: input.plan.stop_loss_price,
          take_profit_price: input.plan.take_profit_price,
          applied_r_multiple: input.plan.applied_r_multiple,
          dollar_risk_usd: input.plan.dollar_risk_usd,
          projected_reward_usd: input.plan.projected_reward_usd,
          opened_at_utc: openedAt,
          peak_favorable_price: input.plan.entry_price,
          peak_unrealized_pnl_usd: 0,
          current_unrealized_pnl_usd: 0,
          bracket_hit_status: "OPEN",
        },
      });
      const idx = offlineWatchman.accounts.findIndex((a) => a.account_id === updated.account_id);
      if (idx >= 0) offlineWatchman.accounts[idx] = structuredClone(updated);
      if (updated.account_id === offlineWatchman.activeAccount.account_id) {
        offlineWatchman.activeAccount = structuredClone(updated);
      }
      return structuredClone(updated);
    }
  );
}

// ---------------------------------------------------------------------------
// Slice 6: AI Provider Diagnostics & On-Demand Connection Testing
// ---------------------------------------------------------------------------

function buildOfflineAiStatuses(): AIProviderStatusItem[] {
  const routes = offlineState.routing;
  const meta: ReadonlyArray<{
    provider_id: AIProviderStatusItem["provider_id"];
    display_name: string;
    api_key_env_var: string | null;
    default_model_id: string;
    endpoint_hint: string;
  }> = [
    {
      provider_id: "openrouter",
      display_name: "OpenRouter",
      api_key_env_var: "OPENROUTER_API_KEY",
      default_model_id: "anthropic/claude-sonnet-4.6",
      endpoint_hint: "openrouter.ai/api/v1",
    },
    {
      provider_id: "gemini",
      display_name: "Google Gemini",
      api_key_env_var: "GEMINI_API_KEY",
      default_model_id: "gemini-2.0-flash",
      endpoint_hint: "generativelanguage.googleapis.com",
    },
    {
      provider_id: "anthropic",
      display_name: "Anthropic Claude",
      api_key_env_var: "ANTHROPIC_API_KEY",
      default_model_id: "claude-3-5-haiku-latest",
      endpoint_hint: "api.anthropic.com",
    },
    {
      provider_id: "openai",
      display_name: "OpenAI",
      api_key_env_var: "OPENAI_API_KEY",
      default_model_id: "gpt-4o-mini",
      endpoint_hint: "api.openai.com/v1",
    },
    {
      provider_id: "ollama",
      display_name: "Ollama (Local)",
      api_key_env_var: null,
      default_model_id: "llama3.2",
      endpoint_hint: "127.0.0.1:11434 (local)",
    },
    {
      provider_id: "mock",
      display_name: "Built-In Deterministic Engine",
      api_key_env_var: null,
      default_model_id: "mock/rockson-triage-v1",
      endpoint_hint: "in-process deterministic engine",
    },
  ];

  return meta.map((item) => {
    const activeTasks = routes
      .filter((r) => r.provider === item.provider_id)
      .map((r) => r.task_type);
    if (item.provider_id === "mock") {
      return AIProviderStatusItemSchema.parse({
        ...item,
        env_var_present: true,
        active_for_tasks: activeTasks,
        status: "offline_mock",
        last_tested_at_utc: null,
        latency_ms: null,
        status_detail: "Built-in deterministic fallback is always ready (0 API cost).",
      });
    }
    if (item.provider_id === "ollama") {
      return AIProviderStatusItemSchema.parse({
        ...item,
        env_var_present: true,
        active_for_tasks: activeTasks,
        status: "unreachable",
        last_tested_at_utc: null,
        latency_ms: null,
        status_detail: "Backend offline — start FastAPI locally to probe Ollama.",
      });
    }
    return AIProviderStatusItemSchema.parse({
      ...item,
      env_var_present: false,
      active_for_tasks: activeTasks,
      status: "missing_env_var",
      last_tested_at_utc: null,
      latency_ms: null,
      status_detail: `Backend offline — ${item.api_key_env_var} cannot be verified in browser-only mode.`,
    });
  });
}

export async function fetchAiProviderStatuses(): Promise<ApiResult<AIProviderStatusItem[]>> {
  return fetchJsonOrOffline(
    "/api/providers/ai-status",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => AIProviderStatusItemSchema.array().parse(payload),
    () => buildOfflineAiStatuses()
  );
}

export async function testAiProviderConnection(
  request: AIProviderTestRequest
): Promise<ApiResult<AIProviderTestResponse>> {
  const validated = AIProviderTestRequestSchema.parse(request);
  return fetchJsonOrOffline(
    "/api/providers/ai-test",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(validated),
    },
    (payload) => AIProviderTestResponseSchema.parse(payload),
    () => {
      const nowIso = new Date().toISOString();
      if (validated.provider_id === "mock") {
        return AIProviderTestResponseSchema.parse({
          provider_id: "mock",
          ok: true,
          status: "offline_mock",
          latency_ms: 0.4,
          tested_at_utc: nowIso,
          model_tested: validated.model_id ?? "mock/rockson-triage-v1",
          env_var_checked: null,
          env_var_present: true,
          message: "Built-in deterministic engine responded cleanly in browser-offline mode.",
        });
      }
      const envMap: Record<string, string | null> = {
        openrouter: "OPENROUTER_API_KEY",
        gemini: "GEMINI_API_KEY",
        anthropic: "ANTHROPIC_API_KEY",
        openai: "OPENAI_API_KEY",
        ollama: null,
      };
      const envVar = validated.api_key_env_var ?? envMap[validated.provider_id] ?? null;
      return AIProviderTestResponseSchema.parse({
        provider_id: validated.provider_id,
        ok: false,
        status: validated.provider_id === "ollama" ? "unreachable" : "missing_env_var",
        latency_ms: 0.2,
        tested_at_utc: nowIso,
        model_tested: validated.model_id ?? `${validated.provider_id}/default`,
        env_var_checked: envVar,
        env_var_present: validated.provider_id === "ollama",
        message:
          validated.provider_id === "ollama"
            ? "Backend offline — start FastAPI locally beside Ollama to test connectivity."
            : `Backend offline — ${envVar ?? "API key"} is checked on the FastAPI server.`,
      });
    }
  );
}

const OFFLINE_OPENROUTER_CATALOG: OpenRouterModelCatalog =
  OpenRouterModelCatalogSchema.parse({
    source: "fallback_curated",
    fetched_at_utc: "2026-12-25T00:00:00Z",
    system1_models: [
      {
        model_id: "typesafe/jev-1.16",
        display_name: "TypeSafe: Jev 1.16 (Decision Engine)",
        category: "system1_decision",
      },
      {
        model_id: "typesafe/jev-1.14",
        display_name: "TypeSafe: Jev 1.14 (Decision Engine)",
        category: "system1_decision",
      },
      {
        model_id: "google/gemini-decision-2",
        display_name: "Google: Gemini Decision 2 (Decisions API)",
        category: "system1_decision",
      },
      {
        model_id: "google/gemini-decision-1",
        display_name: "Google: Gemini Decision 1 (Decisions API)",
        category: "system1_decision",
      },
      {
        model_id: "liquid/d1.2",
        display_name: "Liquid: D1.2 (Decision Engine)",
        category: "system1_decision",
      },
      {
        model_id: "cloudflare/clef-flash",
        display_name: "Cloudflare: Clef Flash (Decision Engine)",
        category: "system1_decision",
      },
    ],
    system2_models: [
      {
        model_id: "anthropic/claude-sonnet-4.6",
        display_name: "Anthropic: Claude Sonnet 4.6",
        category: "system2_llm",
      },
      {
        model_id: "google/gemini-3-flash-preview",
        display_name: "Google: Gemini 3 Flash",
        category: "system2_llm",
      },
      {
        model_id: "anthropic/claude-sonnet-4.5",
        display_name: "Anthropic: Claude Sonnet 4.5",
        category: "system2_llm",
      },
      {
        model_id: "openrouter/auto",
        display_name: "OpenRouter: Auto Router",
        category: "system2_llm",
      },
    ],
  });

export async function fetchOpenRouterModelCatalog(): Promise<
  ApiResult<OpenRouterModelCatalog>
> {
  return fetchJsonOrOffline(
    "/api/providers/openrouter-models",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => OpenRouterModelCatalogSchema.parse(payload),
    () => structuredClone(OFFLINE_OPENROUTER_CATALOG)
  );
}

// ---------------------------------------------------------------------------
// Live Market Data Feed Configuration & Minimal Local IBKR Bridge Helpers
// ---------------------------------------------------------------------------

export function getApiBaseOrigin(): string {
  const env = import.meta.env as Record<string, string | undefined>;
  const configured = (env?.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, "");
  if (configured) {
    return configured;
  }
  if (typeof window !== "undefined" && window.location?.origin) {
    return window.location.origin;
  }
  return "http://127.0.0.1:8000";
}

export const BridgeLatestResponseSchema = z
  .object({
    has_evaluation: z.boolean(),
    evaluation: EvaluateCloseResponseSchema.nullable().optional(),
    bridge: BridgeHeartbeatStateSchema,
  })
  .strict();
export type BridgeLatestResponse = z.infer<typeof BridgeLatestResponseSchema>;

export const DEFAULT_MARKET_DATA_CONFIG: MarketDataFeedConfig = {
  source_mode: "replay_fixtures",
  ibkr_host: "127.0.0.1",
  ibkr_port: 7497,
  ibkr_client_id: 41,
  poll_interval_sec: 15,
  bar_count: 24,
  auto_evaluate_on_close: true,
  bridge_token_configured: false,
};

function offlineMarketDataStatus(
  cfg: MarketDataFeedConfig = DEFAULT_MARKET_DATA_CONFIG
): MarketDataStatusResponse {
  return {
    config: cfg,
    bridge: {
      connected: false,
      connection_state: "disconnected",
      bridge_id: null,
      account_id_masked: "unconfigured",
      host: cfg.ibkr_host,
      port: cfg.ibkr_port,
      last_heartbeat_utc: null,
      last_bar_timestamp_utc: null,
      last_symbol: null,
      last_timeframe: null,
      bars_received_count: 0,
      last_evaluation_proof_id: null,
      last_error: null,
    },
    direct_ibkr_connected: false,
    direct_ibkr_account_masked: "unconfigured",
    direct_ibkr_notes:
      "Backend offline — connect to FastPath API to configure live IBKR Paper bridge or direct TWS.",
  };
}

export async function fetchMarketDataStatus(): Promise<
  ApiResult<MarketDataStatusResponse>
> {
  return fetchJsonOrOffline(
    "/api/watchman/market-data",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => MarketDataStatusResponseSchema.parse(payload),
    () => offlineMarketDataStatus()
  );
}

export async function updateMarketDataConfig(
  config: MarketDataFeedConfig
): Promise<ApiResult<MarketDataStatusResponse>> {
  const validated = MarketDataFeedConfigSchema.parse(config);
  return fetchJsonOrOffline(
    "/api/watchman/market-data",
    {
      method: "PUT",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(validated),
    },
    (payload) => MarketDataStatusResponseSchema.parse(payload),
    () => offlineMarketDataStatus(validated)
  );
}

export async function connectDirectIbkr(params: {
  account_id: string;
  host: string;
  port: number;
  client_id: number;
}): Promise<IBKRStatusResponse> {
  const response = await fetch(apiUrl("/api/watchman/ibkr/connect"), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(params),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new Error(body.detail ?? `IBKR Paper connect failed (${response.status}).`);
  }
  return IBKRStatusResponseSchema.parse((await response.json()) as unknown);
}

export async function disconnectDirectIbkr(): Promise<IBKRStatusResponse> {
  const response = await fetch(apiUrl("/api/watchman/ibkr/disconnect"), {
    method: "POST",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new Error(body.detail ?? `IBKR Paper disconnect failed (${response.status}).`);
  }
  return IBKRStatusResponseSchema.parse((await response.json()) as unknown);
}

export async function pollDirectIbkrClose(params: {
  symbol: FuturesRootSymbol;
  timeframe: SetupTimeframe;
  pattern_id: ClassicPatternId;
  min_grade: SetupGrade;
  slack_enabled: boolean;
  bar_count: number;
}): Promise<EvaluateCloseResponse> {
  const response = await fetch(apiUrl("/api/watchman/ibkr/poll-close"), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(params),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new Error(body.detail ?? `IBKR Paper bar poll failed (${response.status}).`);
  }
  return EvaluateCloseResponseSchema.parse((await response.json()) as unknown);
}

export async function fetchBridgeLatest(): Promise<ApiResult<BridgeLatestResponse>> {
  return fetchJsonOrOffline(
    "/api/watchman/bridge/latest",
    { method: "GET", headers: { Accept: "application/json" } },
    (payload) => BridgeLatestResponseSchema.parse(payload),
    () => ({
      has_evaluation: false,
      evaluation: null,
      bridge: offlineMarketDataStatus().bridge,
    })
  );
}




