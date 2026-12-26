import { useEffect, useMemo, useRef, useState } from "react";
import { ConfigureView } from "./components/ConfigureView";
import { HistoryModal } from "./components/HistoryModal";
import { LiveWatchView } from "./components/LiveWatchView";
import { ProofModal } from "./components/ProofModal";
import {
  ApiDataSource,
  IBKRStatusResponse,
  WatchmanFixtureId,
  connectDirectIbkr,
  deleteWatchmanAccount,
  disconnectDirectIbkr,
  evaluateBarClose,
  exportOutcomesCsv,
  fetchAiProviderStatuses,
  fetchAnalyticsSummary,
  fetchBridgeLatest,
  fetchIbkrPaperStatus,
  fetchMarketDataStatus,
  fetchOpenRouterModelCatalog,
  fetchProofRecord,
  fetchRoutingConfigs,
  fetchTradeOutcomes,
  fetchWatchmanState,
  importRuleProfileYaml,
  openActivePosition,
  pollDirectIbkrClose,
  recordTradeOutcome,
  resetSingleDefaultAccount,
  seedDemoPortfolio,
  stageIbkrPaperPlan,
  testAiProviderConnection,
  updateActiveAccount,
  updateMarketDataConfig,
  updateRoutingConfig,
  updateRoutingPolicy,
  upsertWatchmanAccount,
} from "./lib/apiClient";
import {
  AIProviderStatusItem,
  AccountStage,
  AccountState,
  AnalyticsSummary,
  ClassicPatternId,
  ConflictResolutionPolicy,
  FuturesRootSymbol,
  LLMProviderName,
  LLMRouteConfig,
  MarketDataFeedConfig,
  MarketDataStatusResponse,
  OHLCVBar,
  OpenRouterModelCatalog,
  PortfolioRoutingPolicy,
  ProvenanceRecord,
  RuleProfile,
  SessionAnchorOverride,
  SessionContextTelemetry,
  SessionPlaybookPreset,
  SetupEvaluationEnvelope,
  SetupGrade,
  SetupTimeframe,
  TailoredOrderPlan,
  TaskType,
  TradeOutcome,
} from "./types/contracts";

export interface SimulationSummary {
  fixtureId: WatchmanFixtureId;
  scenarioLabel: string;
  scopeUsed: "scenario_detector" | "armed_playbook";
  detected: boolean;
  accountPlansCount: number;
  actionablePlansCount: number;
  headline: string;
  detail: string;
}

const FIXTURE_LABELS: Record<WatchmanFixtureId, string> = {
  mnq_5m_opening_drive_high_vol: "09:40 ET · High-Vol Opening Drive BOS",
  mnq_5m_fair_price_reversion: "10:05 ET · Fair Price Anchor Reversion",
  mnq_5m_wick_trap_chop: "09:50 ET · 55% Rejection Wick Trap",
  nq_5m_wide_atr_downshift: "Wide ATR E-mini NQ → Micro MNQ Downshift",
  mnq_5m_orb_clean: "10:05 ET · Clean 15m ORB Breakout",
  mnq_5m_vwap_reclaim: "10:05 ET · VWAP Reclaim",
  mnq_5m_bull_flag: "10:05 ET · Bull Flag Continuation",
};

const PLAYBOOK_PRESETS: Record<SessionPlaybookPreset, ClassicPatternId[]> = {
  jjsimon_full_session: ["opening_drive_bos", "fair_price_reversion"],
  classic_momentum: ["orb_15m", "vwap_reclaim", "bull_flag"],
  all_patterns: [
    "orb_15m",
    "opening_drive_bos",
    "vwap_reclaim",
    "bull_flag",
    "fair_price_reversion",
  ],
  single_custom: ["orb_15m"],
};

const FALLBACK_PROFILE: RuleProfile = {
  profile_id: "prop_jjsimon_50k_eval",
  firm_name: "Topstep / EOD 50K",
  display_name: "JJ Simon 50K Eval (1.5R Pass-Speed)",
  profile_type: "prop_firm_guardrails",
  platform_target: "topstepx",
  account_currency: "USD",
  starting_equity_usd: 50000.0,
  trailing_drawdown_mode: "eod_realized",
  max_trailing_drawdown_usd: 2000.0,
  max_daily_loss_usd: 1000.0,
  daily_loss_mode: "soft_daily_pause",
  profit_target_usd: 3000.0,
  consistency_cap_pct: 50.0,
  default_risk_per_trade_usd: 500.0,
  eval_target_r_multiple: 1.5,
  min_reward_to_risk: 1.2,
  min_contracts: 1,
  max_micro_contracts: 15,
  max_mini_contracts: 2,
  max_concurrent_positions: 1,
  scaling_tiers: [],
  mandatory_flatten_time_et: "16:45",
  session_cutoff_time_et: "11:00",
  max_trades_per_day: 4,
  max_consecutive_losses_per_day: 2,
  near_target_threshold_usd: 500.0,
  funded_near_floor_buffer_usd: 1000.0,
  min_winning_days_for_payout: 0,
  min_winning_day_profit_usd: 150.0,
  news_blackout_minutes: 5,
  execution_constraint: "hitl_manual_only",
};

const FALLBACK_ACCOUNT: AccountState = {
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
  fx_rate_to_account: 1.0,
  fx_usd_to_cad_display: 1.38,
  open_positions_count: 0,
  trades_taken_today: 0,
  auto_lifecycle_stage: true,
  consecutive_losses_today: 0,
  qualifying_winning_days: 0,
};

function fmtPillMoney(val: number, showCad: boolean, fx: number): string {
  const abs = Math.round(Math.abs(val));
  const usd = `$${abs.toLocaleString("en-US")}`;
  if (!showCad) return `${usd} left`;
  const cad = Math.round(abs * fx).toLocaleString("en-US");
  return `${usd} left (≈ CA$${cad})`;
}

export function App() {
  const [activeTab, setActiveTab] = useState<"live" | "config">("live");
  const [dataSource, setDataSource] = useState<ApiDataSource>("offline");
  const [ruleProfiles, setRuleProfiles] = useState<RuleProfile[]>([FALLBACK_PROFILE]);
  const [activeAccount, setActiveAccount] = useState<AccountState>(FALLBACK_ACCOUNT);

  const [symbol, setSymbol] = useState<FuturesRootSymbol>("MNQ");
  const [timeframe, setTimeframe] = useState<SetupTimeframe>("5m");
  const [patternId, setPatternId] = useState<ClassicPatternId>("opening_drive_bos");
  const [playbookPreset, setPlaybookPreset] =
    useState<SessionPlaybookPreset>("jjsimon_full_session");
  const [activePatternIds, setActivePatternIds] = useState<ClassicPatternId[]>([
    "opening_drive_bos",
    "fair_price_reversion",
  ]);
  const [conflictPolicy, setConflictPolicy] = useState<ConflictResolutionPolicy>("stand_aside");
  const [requireSessionAnchor, setRequireSessionAnchor] = useState(false);
  const [anchorOverride, setAnchorOverride] = useState<SessionAnchorOverride | null>(null);
  const [sessionContext, setSessionContext] = useState<SessionContextTelemetry | null>(null);
  const [lastStartIdx, setLastStartIdx] = useState<number>(0);
  const [minGrade, setMinGrade] = useState<SetupGrade>("A");
  const [htfEnabled, setHtfEnabled] = useState(true);
  const [pushEnabled, setPushEnabled] = useState(true);
  const [slackEnabled, setSlackEnabled] = useState(false);
  const [isLive, setIsLive] = useState(true);
  const [isEvaluating, setIsEvaluating] = useState(false);
  const [whyOpen, setWhyOpen] = useState(false);
  const [newsDriftActive, setNewsDriftActive] = useState(false);
  const [simScope, setSimScope] = useState<"scenario_detector" | "armed_playbook">(
    "scenario_detector"
  );
  const [lastSimSummary, setLastSimSummary] = useState<SimulationSummary | null>(null);
  const [sandboxOpenNonce, setSandboxOpenNonce] = useState(0);
  const [envelopeReceivedAtMs, setEnvelopeReceivedAtMs] = useState<number>(() => Date.now());
  const [nowTickMs, setNowTickMs] = useState<number>(() => Date.now());
  const [expiredUnlocked, setExpiredUnlocked] = useState(false);

  const [envelope, setEnvelope] = useState<SetupEvaluationEnvelope | null>(null);
  const [inputBars, setInputBars] = useState<OHLCVBar[]>([]);
  const [heartbeat, setHeartbeat] = useState(
    "Armed on JJ Simon Full Session (Opening Drive BOS + Fair Price Reversion) — waiting for next bar close."
  );
  const [alertTimeEt, setAlertTimeEt] = useState("10:15 ET");
  const [lastFixtureId, setLastFixtureId] = useState<WatchmanFixtureId | null>(null);

  const [yamlStatus, setYamlStatus] = useState<{ message: string; isError: boolean } | null>(
    null
  );
  const [outcomes, setOutcomes] = useState<TradeOutcome[]>([]);
  const [analytics, setAnalytics] = useState<AnalyticsSummary | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);

  const [proofOpen, setProofOpen] = useState(false);
  const [proofRecord, setProofRecord] = useState<ProvenanceRecord | null>(null);
  const [proofError, setProofError] = useState<string | null>(null);
  const [ibkrStatus, setIbkrStatus] = useState<IBKRStatusResponse | null>(null);
  const [marketDataStatus, setMarketDataStatus] = useState<MarketDataStatusResponse | null>(null);
  const [ibkrStageMessage, setIbkrStageMessage] = useState<string | null>(null);
  const lastSeenBridgeProofRef = useRef<string | null>(null);
  const [accounts, setAccounts] = useState<AccountState[]>([FALLBACK_ACCOUNT]);
  const [routingPolicy, setRoutingPolicy] = useState<PortfolioRoutingPolicy>({
    mode: "single_active",
    max_correlated_accounts_per_setup: 1,
    enable_rotation_queue: false,
    prefer_funded_on_a_plus: true,
  });
  const [aiStatuses, setAiStatuses] = useState<AIProviderStatusItem[]>([]);
  const [llmRoutes, setLlmRoutes] = useState<LLMRouteConfig[]>([]);
  const [openRouterCatalog, setOpenRouterCatalog] = useState<OpenRouterModelCatalog | null>(null);
  const [testingProviderId, setTestingProviderId] = useState<LLMProviderName | "all" | null>(null);

  useEffect(() => {
    if (!envelope) return;
    const id = window.setInterval(() => {
      setNowTickMs(Date.now());
    }, 1000);
    return () => window.clearInterval(id);
  }, [envelope]);

  const refreshOutcomesAndAnalytics = async () => {
    const [outRes, anaRes] = await Promise.all([
      fetchTradeOutcomes(),
      fetchAnalyticsSummary(),
    ]);
    setOutcomes(outRes.data);
    setAnalytics(anaRes.data);
  };

  useEffect(() => {
    let active = true;
    async function hydrate() {
      const [stateRes, outRes, anaRes, ibkrRes, mdRes, aiRes, routesRes, catalogRes] =
        await Promise.all([
          fetchWatchmanState(),
          fetchTradeOutcomes(),
          fetchAnalyticsSummary(),
          fetchIbkrPaperStatus(),
          fetchMarketDataStatus(),
          fetchAiProviderStatuses(),
          fetchRoutingConfigs(),
          fetchOpenRouterModelCatalog(),
        ]);
      if (!active) return;
      if (stateRes.data.rule_profiles.length > 0) {
        setRuleProfiles(stateRes.data.rule_profiles);
      }
      setActiveAccount(stateRes.data.active_account);
      if (stateRes.data.accounts && stateRes.data.accounts.length > 0) {
        setAccounts(stateRes.data.accounts);
      } else {
        setAccounts([stateRes.data.active_account]);
      }
      if (stateRes.data.routing_policy) {
        setRoutingPolicy(stateRes.data.routing_policy);
      }
      setDataSource(stateRes.source);
      setOutcomes(outRes.data);
      setAnalytics(anaRes.data);
      setIbkrStatus(ibkrRes.data);
      setMarketDataStatus(mdRes.data);
      setAiStatuses(aiRes.data);
      setLlmRoutes(routesRes.data);
      setOpenRouterCatalog(catalogRes.data);
    }
    void hydrate();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!isLive || marketDataStatus?.config.source_mode !== "ibkr_local_bridge") {
      return;
    }
    let cancelled = false;
    const intervalMs = Math.max(5, marketDataStatus.config.poll_interval_sec) * 1000;
    const pollBridge = async () => {
      const res = await fetchBridgeLatest();
      if (cancelled || res.source !== "live") return;
      setMarketDataStatus((prev) => (prev ? { ...prev, bridge: res.data.bridge } : prev));
      const latestEval = res.data.evaluation;
      if (
        res.data.has_evaluation &&
        latestEval &&
        latestEval.proof_id !== lastSeenBridgeProofRef.current
      ) {
        lastSeenBridgeProofRef.current = latestEval.proof_id;
        setInputBars(latestEval.input_bars);
        setSessionContext(latestEval.session_context ?? null);
        setHeartbeat(latestEval.heartbeat_message);
        if (latestEval.envelope) {
          setEnvelope(latestEval.envelope);
          const lastBar = latestEval.input_bars[latestEval.input_bars.length - 1];
          if (lastBar) {
            setAlertTimeEt(
              new Date(lastBar.timestamp_utc).toLocaleTimeString("en-US", {
                timeZone: "America/New_York",
                hour: "2-digit",
                minute: "2-digit",
                hour12: false,
              }) + " ET"
            );
          }
        }
      }
    };
    const timerId = window.setInterval(() => {
      void pollBridge();
    }, intervalMs);
    return () => {
      cancelled = true;
      window.clearInterval(timerId);
    };
  }, [isLive, marketDataStatus?.config.source_mode, marketDataStatus?.config.poll_interval_sec]);

  const activeProfile = useMemo(
    () =>
      ruleProfiles.find((p) => p.profile_id === activeAccount.rule_profile_id) ??
      ruleProfiles[0] ??
      FALLBACK_PROFILE,
    [ruleProfiles, activeAccount.rule_profile_id]
  );

  const persistAccount = async (next: AccountState) => {
    setActiveAccount(next);
    setAccounts((prev) => {
      const idx = prev.findIndex((a) => a.account_id === next.account_id);
      if (idx >= 0) return prev.map((a) => (a.account_id === next.account_id ? next : a));
      return [...prev, next];
    });
    const res = await updateActiveAccount(next);
    setActiveAccount(res.data);
    setAccounts((prev) => {
      const idx = prev.findIndex((a) => a.account_id === res.data.account_id);
      if (idx >= 0) return prev.map((a) => (a.account_id === res.data.account_id ? res.data : a));
      return [...prev, res.data];
    });
    setDataSource(res.source);
    return res.data;
  };

  const handleSelectPlaybookPreset = (preset: SessionPlaybookPreset) => {
    const ids = [...PLAYBOOK_PRESETS[preset]];
    setPlaybookPreset(preset);
    setActivePatternIds(ids);
    if (ids[0]) setPatternId(ids[0]);
  };

  const handleTogglePatternId = (pid: ClassicPatternId) => {
    setActivePatternIds((prev) => {
      const exists = prev.includes(pid);
      if (exists && prev.length <= 1) return prev;
      const next = exists ? prev.filter((item) => item !== pid) : [...prev, pid];
      setPlaybookPreset("single_custom");
      if (next[0]) setPatternId(next[0]);
      return next;
    });
  };

  const handleChangeSinglePattern = (pid: ClassicPatternId) => {
    setPatternId(pid);
    setPlaybookPreset("single_custom");
    setActivePatternIds([pid]);
  };

  const handleEvaluateFixture = async (
    fixtureId: WatchmanFixtureId,
    accountOverride?: AccountState,
    opts?: {
      startIdx?: number;
      forcePlaybook?: boolean;
      requireAnchorOverride?: boolean;
      overridePatch?: SessionAnchorOverride | null;
      routingPolicyOverride?: PortfolioRoutingPolicy;
      scopeOverride?: "scenario_detector" | "armed_playbook";
    }
  ) => {
    setIsEvaluating(true);
    setLastFixtureId(fixtureId);
    const effectiveStartIdx = opts?.startIdx ?? 0;
    setLastStartIdx(effectiveStartIdx);
    const effectivePolicy = opts?.routingPolicyOverride ?? routingPolicy;
    const effectiveScope = opts?.scopeOverride ?? simScope;
    const reqSymbol: FuturesRootSymbol =
      fixtureId === "nq_5m_wide_atr_downshift" ? "NQ" : symbol === "NQ" ? "MNQ" : symbol;
    const reqPattern: ClassicPatternId =
      fixtureId === "mnq_5m_vwap_reclaim"
        ? "vwap_reclaim"
        : fixtureId === "mnq_5m_bull_flag"
          ? "bull_flag"
          : fixtureId === "mnq_5m_opening_drive_high_vol"
            ? "opening_drive_bos"
            : fixtureId === "mnq_5m_fair_price_reversion"
              ? "fair_price_reversion"
              : fixtureId === "mnq_5m_orb_clean" ||
                  fixtureId === "mnq_5m_wick_trap_chop" ||
                  fixtureId === "nq_5m_wide_atr_downshift"
                ? "orb_15m"
                : patternId;
    const usePlaybookMode =
      Boolean(opts?.forcePlaybook) ||
      (effectiveScope === "armed_playbook" && activePatternIds.length > 1);
    const defaultSliceLen = fixtureId === "mnq_5m_opening_drive_high_vol" ? 3 : 8;
    const useMultiAccount =
      !accountOverride && effectivePolicy.mode === "multi_account_tailored";
    const resolvedOverride =
      opts?.overridePatch !== undefined ? opts.overridePatch : anchorOverride;
    const resolvedRequireAnchor = opts?.requireAnchorOverride ?? requireSessionAnchor;
    const scenarioLabel = FIXTURE_LABELS[fixtureId];
    try {
      const res = await evaluateBarClose({
        symbol: reqSymbol,
        timeframe,
        pattern_id: reqPattern,
        ...(usePlaybookMode
          ? { pattern_ids: activePatternIds, conflict_policy: conflictPolicy }
          : {}),
        anchor_override: resolvedOverride,
        require_session_anchor: resolvedRequireAnchor,
        start_idx: effectiveStartIdx,
        min_grade: minGrade,
        slack_enabled: slackEnabled,
        unexpected_news_repricing: newsDriftActive,
        fixture_id: fixtureId,
        slice_len: defaultSliceLen,
        ...(useMultiAccount
          ? { routing_policy: effectivePolicy }
          : { account_state: accountOverride ?? activeAccount }),
      });
      setDataSource(res.source);
      setHeartbeat(res.data.heartbeat_message);
      setInputBars(res.data.input_bars);
      setSessionContext(res.data.session_context ?? null);
      if (!usePlaybookMode) {
        setPatternId(reqPattern);
      } else if (res.data.envelope) {
        setPatternId(res.data.envelope.setup.pattern_id);
      }
      if (res.data.detected && res.data.envelope) {
        const nowMs = Date.now();
        const env = res.data.envelope;
        const plans = env.account_plans;
        const actionablePlansCount = plans.filter(
          (p) =>
            (p.routing_decision === "EXECUTE_MANUAL" ||
              p.routing_decision === "DOWNSIZED_FOR_STATE") &&
            p.recommended_contracts >= 1
        ).length;
        setEnvelope(env);
        setEnvelopeReceivedAtMs(nowMs);
        setNowTickMs(nowMs);
        setExpiredUnlocked(false);
        setAlertTimeEt(fixtureId === "mnq_5m_opening_drive_high_vol" ? "09:40 ET" : "10:05 ET");
        setSymbol(reqSymbol);
        setLastSimSummary({
          fixtureId,
          scenarioLabel,
          scopeUsed: usePlaybookMode ? "armed_playbook" : "scenario_detector",
          detected: true,
          accountPlansCount: plans.length,
          actionablePlansCount,
          headline:
            plans.length >= 2
              ? `${plans.length}-Account Fan-Out Complete · Multi-Copy Matrix Ready Above`
              : `Setup Triggered (${env.setup.setup_grade}) · Verdict Card Ready Above`,
          detail:
            plans.length >= 2
              ? `${actionablePlansCount} of ${plans.length} accounts actionable (${plans.length - actionablePlansCount} queued, skipped, or shielded) on ${env.setup.direction.toUpperCase()} ${env.setup.symbol}.`
              : `${env.setup.direction.toUpperCase()} ${plans[0]?.recommended_contracts ?? 0}x ${plans[0]?.execution_symbol ?? env.setup.symbol} (${plans[0]?.routing_decision ?? "EVALUATED"}) — ${env.setup.pattern_id}.`,
        });
        if (useMultiAccount || effectivePolicy.enable_rotation_queue) {
          const stateRes = await fetchWatchmanState();
          if (stateRes.data.accounts && stateRes.data.accounts.length > 0) {
            setAccounts(stateRes.data.accounts);
          }
          setActiveAccount(stateRes.data.active_account);
        }
        if (
          pushEnabled &&
          res.data.alert_dispatched &&
          typeof window !== "undefined" &&
          "Notification" in window &&
          window.Notification.permission === "granted"
        ) {
          new window.Notification("FastPath Alert", {
            body: res.data.alert_preview ?? res.data.heartbeat_message,
          });
        }
      } else {
        setEnvelope(null);
        const patternMismatchNote =
          usePlaybookMode && !activePatternIds.includes(reqPattern)
            ? ` Note: your armed playbook (${activePatternIds.join(", ")}) does not include ${reqPattern}. Switch mode to "Test Scenario's Own Detector" to preview it.`
            : "";
        setLastSimSummary({
          fixtureId,
          scenarioLabel,
          scopeUsed: usePlaybookMode ? "armed_playbook" : "scenario_detector",
          detected: false,
          accountPlansCount: 0,
          actionablePlansCount: 0,
          headline: "Guardrail / Veto Confirmed — Stood Aside (0 Contracts)",
          detail: `${res.data.heartbeat_message}${patternMismatchNote}`,
        });
      }
      await refreshOutcomesAndAnalytics();
    } finally {
      setIsEvaluating(false);
    }
  };

  const handleSimulateLateStart = () => {
    setIbkrStageMessage(null);
    setRequireSessionAnchor(true);
    setAnchorOverride(null);
    void handleEvaluateFixture("mnq_5m_fair_price_reversion", undefined, {
      startIdx: 3,
      requireAnchorOverride: true,
      overridePatch: null,
    });
  };

  const handleApplyAnchorOverride = (override: SessionAnchorOverride) => {
    setAnchorOverride(override);
    const targetFixture = lastFixtureId ?? "mnq_5m_fair_price_reversion";
    void handleEvaluateFixture(targetFixture, undefined, {
      startIdx: lastStartIdx,
      overridePatch: override,
    });
  };

  const handleClearAnchorOverride = () => {
    setAnchorOverride(null);
    if (lastFixtureId) {
      void handleEvaluateFixture(lastFixtureId, undefined, {
        startIdx: lastStartIdx,
        overridePatch: null,
      });
    }
  };

  const handleSelectRuleProfile = async (profileId: string) => {
    const profile = ruleProfiles.find((p) => p.profile_id === profileId);
    if (!profile) return;
    const nextDailyRemaining = Math.round(
      profile.max_daily_loss_usd + activeAccount.realized_daily_pnl_usd
    );
    const rawFloor =
      activeAccount.high_water_mark_usd - (profile.max_trailing_drawdown_usd ?? 2000);
    const next: AccountState = {
      ...activeAccount,
      label: profile.display_name,
      rule_profile_id: profile.profile_id,
      remaining_daily_loss_usd: nextDailyRemaining,
      distance_to_drawdown_floor_usd: Math.round(activeAccount.current_balance_usd - rawFloor),
    };
    const saved = await persistAccount(next);
    if (envelope && lastFixtureId) {
      await handleEvaluateFixture(lastFixtureId, saved);
    }
  };

  const handleChangeAccountStage = async (stage: AccountStage) => {
    const next: AccountState = {
      ...activeAccount,
      account_stage: stage,
      auto_lifecycle_stage: false,
    };
    const saved = await persistAccount(next);
    if (envelope && lastFixtureId) {
      await handleEvaluateFixture(lastFixtureId, saved);
    }
  };

  const handleUpdateAccountNumbers = async (patch: Partial<AccountState>) => {
    const next: AccountState = { ...activeAccount, ...patch };
    const saved = await persistAccount(next);
    if (envelope && lastFixtureId) {
      await handleEvaluateFixture(lastFixtureId, saved);
    }
  };

  const handleImportYaml = async (yamlText: string) => {
    try {
      const res = await importRuleProfileYaml(yamlText);
      setDataSource(res.source);
      setRuleProfiles((prev) => {
        const exists = prev.some((p) => p.profile_id === res.data.profile_id);
        return exists
          ? prev.map((p) => (p.profile_id === res.data.profile_id ? res.data : p))
          : [...prev, res.data];
      });
      await persistAccount({
        ...activeAccount,
        label: res.data.display_name,
        rule_profile_id: res.data.profile_id,
      });
      setYamlStatus({
        message: `Validated & loaded '${res.data.display_name}' (${res.data.trailing_drawdown_mode}).`,
        isError: false,
      });
    } catch (err) {
      setYamlStatus({
        message: err instanceof Error ? err.message : "Failed to validate RuleProfile YAML.",
        isError: true,
      });
    }
  };

  const handleOpenProof = async (proofId: string) => {
    setProofOpen(true);
    setProofError(null);
    setProofRecord(null);
    try {
      const res = await fetchProofRecord(proofId);
      setProofRecord(res.data);
      setDataSource(res.source);
    } catch (err) {
      setProofError(err instanceof Error ? err.message : "Failed to load proof record.");
    }
  };

  const handleLogOutcome = async (
    kind: "WIN" | "LOSS" | "SKIP",
    planOverride?: TailoredOrderPlan
  ) => {
    const plan = planOverride ?? envelope?.account_plans[0];
    if (!plan || !envelope) return;
    const targetAccount =
      accounts.find((a) => a.account_id === plan.account_id) ?? activeAccount;
    const targetProfile =
      ruleProfiles.find((p) => p.profile_id === targetAccount.rule_profile_id) ??
      activeProfile;
    const delta =
      kind === "WIN"
        ? plan.projected_reward_usd
        : kind === "LOSS"
          ? -plan.dollar_risk_usd
          : 0;
    const realizedR =
      kind === "WIN" ? plan.applied_r_multiple : kind === "LOSS" ? -1.0 : 0.0;
    const status =
      kind === "WIN" ? "TAKEN_WIN" : kind === "LOSS" ? "TAKEN_LOSS" : "SKIPPED";
    const label =
      kind === "WIN"
        ? `Won +${plan.applied_r_multiple.toFixed(1)}R`
        : kind === "LOSS"
          ? "Lost -1R"
          : "Skipped";

    const outRes = await recordTradeOutcome({
      account_id: targetAccount.account_id,
      setup_id: envelope.setup.setup_id,
      plan_id: plan.plan_id,
      proof_id: envelope.setup.proof_id,
      symbol: envelope.setup.symbol,
      execution_symbol: plan.execution_symbol,
      pattern_id: envelope.setup.pattern_id,
      setup_grade: envelope.setup.setup_grade,
      predicted_probability: envelope.setup.calibrated_probability,
      status,
      contracts: kind === "SKIP" ? 0 : plan.recommended_contracts,
      planned_entry_price: plan.entry_price,
      actual_fill_price: kind === "SKIP" ? null : plan.entry_price,
      actual_exit_price:
        kind === "WIN"
          ? plan.take_profit_price
          : kind === "LOSS"
            ? plan.stop_loss_price
            : null,
      slippage_ticks: 0,
      fees_usd: 0,
      realized_pnl_usd: delta,
      realized_r_multiple: realizedR,
      adherence_tags: kind === "SKIP" ? ["manual_skip"] : ["followed_plan"],
    });
    setDataSource(outRes.source);

    const nextDaily = Math.round((targetAccount.realized_daily_pnl_usd + delta) * 100) / 100;
    const nextBalance = Math.max(
      1,
      Math.round((targetAccount.current_balance_usd + delta) * 100) / 100
    );
    const nextHwm = Math.max(targetAccount.high_water_mark_usd, nextBalance);
    const floor =
      targetProfile.trailing_drawdown_mode === "static"
        ? targetProfile.starting_equity_usd - (targetProfile.max_trailing_drawdown_usd ?? 2500)
        : (() => {
            const rawFloor = nextHwm - (targetProfile.max_trailing_drawdown_usd ?? 2000);
            return targetProfile.drawdown_lock_equity_usd != null
              ? Math.min(rawFloor, targetProfile.drawdown_lock_equity_usd)
              : rawFloor;
          })();
    const nextOpen =
      kind !== "SKIP" && targetAccount.active_position
        ? Math.max(0, targetAccount.open_positions_count - 1)
        : targetAccount.open_positions_count;
    const nextStreak =
      kind === "LOSS"
        ? (targetAccount.consecutive_losses_today ?? 0) + 1
        : kind === "WIN"
          ? 0
          : (targetAccount.consecutive_losses_today ?? 0);
    const next: AccountState = {
      ...targetAccount,
      current_balance_usd: nextBalance,
      high_water_mark_usd: nextHwm,
      realized_daily_pnl_usd: nextDaily,
      unrealized_open_pnl_usd: nextOpen === 0 ? 0 : targetAccount.unrealized_open_pnl_usd,
      open_positions_count: nextOpen,
      active_position: kind === "SKIP" ? targetAccount.active_position : null,
      remaining_daily_loss_usd: Math.round(targetProfile.max_daily_loss_usd + nextDaily),
      distance_to_drawdown_floor_usd: Math.round(nextBalance - floor),
      trades_taken_today: targetAccount.trades_taken_today + (kind === "SKIP" ? 0 : 1),
      consecutive_losses_today: nextStreak,
    };
    if (outRes.source === "offline") {
      if (targetAccount.account_id === activeAccount.account_id) {
        await persistAccount(next);
      } else {
        const upRes = await upsertWatchmanAccount(next);
        setAccounts((prev) =>
          prev.map((a) => (a.account_id === upRes.data.account_id ? upRes.data : a))
        );
      }
    } else {
      const stateRes = await fetchWatchmanState();
      setActiveAccount(stateRes.data.active_account);
      if (stateRes.data.accounts && stateRes.data.accounts.length > 0) {
        setAccounts(stateRes.data.accounts);
      }
    }
    await refreshOutcomesAndAnalytics();
    if (envelope.account_plans.length <= 1) {
      setEnvelope(null);
      setHeartbeat(`Outcome logged (${label}) — back on watch.`);
    } else {
      setHeartbeat(`Outcome logged for ${plan.account_label} (${label}).`);
    }
  };

  const handleExportCsv = async () => {
    const csvText = await exportOutcomesCsv();
    if (typeof URL.createObjectURL !== "function") {
      return;
    }
    const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "fastpath_outcomes.csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const handleMarkTaken = async (planOverride?: TailoredOrderPlan) => {
    const plan = planOverride ?? envelope?.account_plans[0];
    if (!plan || !envelope) return;
    const res = await openActivePosition({
      plan,
      proof_id: envelope.setup.proof_id,
      pattern_id: envelope.setup.pattern_id,
      setup_grade: envelope.setup.setup_grade,
      predicted_probability: envelope.setup.calibrated_probability,
      symbol: envelope.setup.symbol,
      direction: envelope.setup.direction === "short" ? "short" : "long",
    });
    setDataSource(res.source);
    setAccounts((prev) =>
      prev.map((a) => (a.account_id === res.data.account_id ? res.data : a))
    );
    if (res.data.account_id === activeAccount.account_id) {
      setActiveAccount(res.data);
    }
    setHeartbeat(`Marked ${plan.account_label} in-flight (${plan.recommended_contracts}x ${plan.execution_symbol}).`);
  };

  const handleCloseActivePosition = async (kind: "WIN" | "LOSS") => {
    const pos = activeAccount.active_position;
    if (!pos) return;
    const delta = kind === "WIN" ? pos.projected_reward_usd : -pos.dollar_risk_usd;
    const realizedR = kind === "WIN" ? pos.applied_r_multiple : -1.0;
    const status = kind === "WIN" ? "TAKEN_WIN" : "TAKEN_LOSS";
    const outRes = await recordTradeOutcome({
      account_id: activeAccount.account_id,
      setup_id: pos.setup_id,
      plan_id: pos.plan_id,
      proof_id: pos.proof_id,
      symbol: pos.symbol,
      execution_symbol: pos.execution_symbol,
      pattern_id: pos.pattern_id,
      setup_grade: pos.setup_grade,
      predicted_probability: pos.predicted_probability,
      status,
      contracts: pos.contracts,
      planned_entry_price: pos.entry_price,
      actual_fill_price: pos.entry_price,
      actual_exit_price: kind === "WIN" ? pos.take_profit_price : pos.stop_loss_price,
      slippage_ticks: 0,
      fees_usd: 0,
      realized_pnl_usd: delta,
      realized_r_multiple: realizedR,
      adherence_tags: ["followed_plan"],
    });
    setDataSource(outRes.source);
    if (outRes.source === "offline") {
      const nextDaily = Math.round((activeAccount.realized_daily_pnl_usd + delta) * 100) / 100;
      const nextBalance = Math.max(
        1,
        Math.round((activeAccount.current_balance_usd + delta) * 100) / 100
      );
      const nextHwm = Math.max(activeAccount.high_water_mark_usd, nextBalance);
      const floor =
        activeProfile.trailing_drawdown_mode === "static"
          ? activeProfile.starting_equity_usd - (activeProfile.max_trailing_drawdown_usd ?? 2500)
          : nextHwm - (activeProfile.max_trailing_drawdown_usd ?? 2000);
      await persistAccount({
        ...activeAccount,
        current_balance_usd: nextBalance,
        high_water_mark_usd: nextHwm,
        realized_daily_pnl_usd: nextDaily,
        unrealized_open_pnl_usd: 0,
        open_positions_count: Math.max(0, activeAccount.open_positions_count - 1),
        active_position: null,
        remaining_daily_loss_usd: Math.round(activeProfile.max_daily_loss_usd + nextDaily),
        distance_to_drawdown_floor_usd: Math.round(nextBalance - floor),
        trades_taken_today: activeAccount.trades_taken_today + 1,
        consecutive_losses_today:
          kind === "LOSS" ? (activeAccount.consecutive_losses_today ?? 0) + 1 : 0,
      });
    } else {
      const stateRes = await fetchWatchmanState();
      setActiveAccount(stateRes.data.active_account);
      if (stateRes.data.accounts && stateRes.data.accounts.length > 0) {
        setAccounts(stateRes.data.accounts);
      }
    }
    await refreshOutcomesAndAnalytics();
    setEnvelope(null);
    setHeartbeat(
      `Closed open ${pos.contracts}x ${pos.execution_symbol} (${kind === "WIN" ? "Won" : "Lost"}) — back on watch.`
    );
  };

  const remainingValiditySec = useMemo(() => {
    if (!envelope) return 180;
    const setup = envelope.setup;
    const windowSec = setup.validity_window_seconds ?? 180;
    const evalMs = Date.parse(setup.evaluated_at_utc);
    const deadlineMs =
      !Number.isNaN(evalMs) && Math.abs(envelopeReceivedAtMs - evalMs) <= windowSec * 4 * 1000
        ? setup.valid_until_utc
          ? Date.parse(setup.valid_until_utc)
          : evalMs + windowSec * 1000
        : envelopeReceivedAtMs + windowSec * 1000;
    return Math.max(0, Math.ceil((deadlineMs - nowTickMs) / 1000));
  }, [envelope, envelopeReceivedAtMs, nowTickMs]);

  const handleStageIbkr = async (planOverride?: TailoredOrderPlan) => {
    const plan = planOverride ?? envelope?.account_plans[0];
    if (!plan || !envelope) return;
    try {
      const draft = await stageIbkrPaperPlan({
        plan,
        direction: envelope.setup.direction,
        front_month_code: envelope.setup.front_month_code ?? null,
      });
      setIbkrStageMessage(
        envelope.account_plans.length > 1
          ? `Staged untransmitted (${plan.account_label}: ${draft.draft_id})`
          : `Staged untransmitted (${draft.draft_id})`
      );
    } catch (err) {
      setIbkrStageMessage(err instanceof Error ? err.message : "Staging failed");
    }
  };

  const handleUpsertAccount = async (account: AccountState) => {
    const res = await upsertWatchmanAccount(account);
    setDataSource(res.source);
    setAccounts((prev) => {
      const exists = prev.some((a) => a.account_id === res.data.account_id);
      return exists
        ? prev.map((a) => (a.account_id === res.data.account_id ? res.data : a))
        : [...prev, res.data];
    });
    if (res.data.account_id === activeAccount.account_id) {
      setActiveAccount(res.data);
    }
  };

  const handleDeleteAccount = async (accountId: string) => {
    const res = await deleteWatchmanAccount(accountId);
    setDataSource(res.source);
    setAccounts((prev) => {
      if (prev.length <= 1) return prev;
      const next = prev.filter((a) => a.account_id !== accountId);
      if (activeAccount.account_id === accountId && next[0]) {
        setActiveAccount(next[0]);
      }
      return next;
    });
  };

  const handleSeedDemoPortfolio = async (): Promise<PortfolioRoutingPolicy | null> => {
    const res = await seedDemoPortfolio();
    setDataSource(res.source);
    if (res.data.rule_profiles.length > 0) {
      setRuleProfiles(res.data.rule_profiles);
    }
    setActiveAccount(res.data.active_account);
    if (res.data.accounts && res.data.accounts.length > 0) {
      setAccounts(res.data.accounts);
    }
    if (res.data.routing_policy) {
      setRoutingPolicy(res.data.routing_policy);
      return res.data.routing_policy;
    }
    return null;
  };

  const handleResetSingleAccount = async () => {
    const res = await resetSingleDefaultAccount();
    setDataSource(res.source);
    if (res.data.rule_profiles.length > 0) {
      setRuleProfiles(res.data.rule_profiles);
    }
    setActiveAccount(res.data.active_account);
    if (res.data.accounts && res.data.accounts.length > 0) {
      setAccounts(res.data.accounts);
    }
    if (res.data.routing_policy) {
      setRoutingPolicy(res.data.routing_policy);
    }
    setEnvelope(null);
    setLastSimSummary(null);
    setHeartbeat(
      "Switched back to single JJ Simon 50K Evaluation account — waiting for next bar close."
    );
  };

  const handleLaunchFourAccountMatrixDemo = async (
    fixtureId: WatchmanFixtureId = "mnq_5m_opening_drive_high_vol"
  ) => {
    setIbkrStageMessage(null);
    const enabledCount = accounts.filter((a) => a.enabled_for_scanning).length;
    let effectivePolicy = routingPolicy;
    if (routingPolicy.mode !== "multi_account_tailored" || enabledCount < 2) {
      const seededPolicy = await handleSeedDemoPortfolio();
      if (seededPolicy) {
        effectivePolicy = seededPolicy;
      }
    }
    setActiveTab("live");
    setSandboxOpenNonce((prev) => prev + 1);
    await handleEvaluateFixture(fixtureId, undefined, {
      routingPolicyOverride: effectivePolicy,
      scopeOverride: "scenario_detector",
    });
  };

  const handleUpdateRoutingPolicy = async (policy: PortfolioRoutingPolicy) => {
    const res = await updateRoutingPolicy(policy);
    setDataSource(res.source);
    setRoutingPolicy(res.data);
  };

  const applyProbeResultToStatuses = (result: {
    provider_id: LLMProviderName;
    status: AIProviderStatusItem["status"];
    tested_at_utc: string;
    latency_ms: number;
    env_var_present: boolean;
    message: string;
  }) => {
    setAiStatuses((prev) =>
      prev.map((item) =>
        item.provider_id === result.provider_id
          ? {
              ...item,
              status: result.status,
              env_var_present: result.env_var_present,
              last_tested_at_utc: result.tested_at_utc,
              latency_ms: result.latency_ms,
              status_detail: result.message,
            }
          : item
      )
    );
  };

  const handleTestAiProvider = async (providerId: LLMProviderName) => {
    setTestingProviderId(providerId);
    try {
      const routeForProvider = llmRoutes.find((r) => r.provider === providerId);
      const res = await testAiProviderConnection({
        provider_id: providerId,
        model_id: providerId === "openrouter" ? null : routeForProvider?.model_id ?? null,
        api_key_env_var: routeForProvider?.api_key_env_var ?? null,
        api_base: routeForProvider?.api_base ?? null,
      });
      setDataSource(res.source);
      applyProbeResultToStatuses(res.data);
      if (providerId === "openrouter") {
        const [routesRes, catalogRes] = await Promise.all([
          fetchRoutingConfigs(),
          fetchOpenRouterModelCatalog(),
        ]);
        setLlmRoutes(routesRes.data);
        setOpenRouterCatalog(catalogRes.data);
      }
    } finally {
      setTestingProviderId(null);
    }
  };

  const handleTestAllAiProviders = async () => {
    setTestingProviderId("all");
    try {
      const targets: LLMProviderName[] =
        aiStatuses.length > 0
          ? aiStatuses.map((s) => s.provider_id)
          : ["openrouter", "gemini", "anthropic", "openai", "ollama", "mock"];
      for (const providerId of targets) {
        const routeForProvider = llmRoutes.find((r) => r.provider === providerId);
        const res = await testAiProviderConnection({
          provider_id: providerId,
          model_id: providerId === "openrouter" ? null : routeForProvider?.model_id ?? null,
          api_key_env_var: routeForProvider?.api_key_env_var ?? null,
          api_base: routeForProvider?.api_base ?? null,
        });
        setDataSource(res.source);
        applyProbeResultToStatuses(res.data);
      }
      const [routesRes, catalogRes] = await Promise.all([
        fetchRoutingConfigs(),
        fetchOpenRouterModelCatalog(),
      ]);
      setLlmRoutes(routesRes.data);
      setOpenRouterCatalog(catalogRes.data);
    } finally {
      setTestingProviderId(null);
    }
  };

  const handleUpdateLlmRoute = async (
    taskType: TaskType,
    provider: LLMProviderName,
    modelIdOverride?: string
  ) => {
    const existing = llmRoutes.find((r) => r.task_type === taskType);
    const defaultS1Model =
      openRouterCatalog?.system1_models[0]?.model_id ?? "typesafe/jev-1.16";
    const defaultS2Model =
      openRouterCatalog?.system2_models[0]?.model_id ?? "anthropic/claude-sonnet-4.6";
    const defaultModelMap: Record<LLMProviderName, string> = {
      mock:
        taskType === "chart_vision"
          ? "mock/rockson-vision-v1"
          : taskType === "eod_review"
            ? "mock/rockson-eod-v1"
            : "mock/rockson-triage-v1",
      openrouter: taskType === "triage" ? defaultS1Model : defaultS2Model,
      gemini: "gemini-2.0-flash",
      anthropic: "claude-3-5-haiku-latest",
      openai: "gpt-4o-mini",
      ollama: "llama3.2",
    };
    const envVarMap: Record<LLMProviderName, string | null> = {
      mock: null,
      openrouter: "OPENROUTER_API_KEY",
      gemini: "GEMINI_API_KEY",
      anthropic: "ANTHROPIC_API_KEY",
      openai: "OPENAI_API_KEY",
      ollama: null,
    };
    const resolvedModelId = modelIdOverride ?? defaultModelMap[provider];
    const nextRoute: LLMRouteConfig = {
      task_type: taskType,
      provider,
      model_id: resolvedModelId,
      temperature:
        taskType === "triage" && provider === "openrouter"
          ? 0.0
          : existing?.temperature ?? (taskType === "eod_review" ? 0.2 : 0.1),
      max_tokens:
        taskType === "triage" && provider === "openrouter"
          ? 64
          : existing?.max_tokens ?? (taskType === "eod_review" ? 1536 : 1024),
      timeout_seconds: existing?.timeout_seconds ?? 15.0,
      api_base: provider === "ollama" ? existing?.api_base ?? null : null,
      api_key_env_var: envVarMap[provider],
    };
    const res = await updateRoutingConfig(nextRoute);
    setDataSource(res.source);
    setLlmRoutes(res.data);
    // Keep EOD Review aligned when user switches System 2 model/provider directly.
    if (taskType === "chart_vision") {
      const eodModel =
        provider === "mock" ? "mock/rockson-eod-v1" : resolvedModelId;
      const eodRes = await updateRoutingConfig({
        task_type: "eod_review",
        provider,
        model_id: eodModel,
        temperature: 0.2,
        max_tokens: 1536,
        timeout_seconds: 20.0,
        api_base: provider === "ollama" ? existing?.api_base ?? null : null,
        api_key_env_var: envVarMap[provider],
      });
      setLlmRoutes(eodRes.data);
    }
    const refreshed = await fetchAiProviderStatuses();
    setAiStatuses(refreshed.data);
  };

  const handleUpdateMarketDataConfig = async (config: MarketDataFeedConfig) => {
    const res = await updateMarketDataConfig(config);
    setDataSource(res.source);
    setMarketDataStatus(res.data);
  };

  const handleRefreshMarketDataStatus = async () => {
    const [mdRes, ibkrRes] = await Promise.all([
      fetchMarketDataStatus(),
      fetchIbkrPaperStatus(),
    ]);
    setMarketDataStatus(mdRes.data);
    setIbkrStatus(ibkrRes.data);
  };

  const handleConnectDirectIbkr = async (params: {
    account_id: string;
    host: string;
    port: number;
    client_id: number;
  }) => {
    const nextStatus = await connectDirectIbkr(params);
    setIbkrStatus(nextStatus);
    const mdRes = await fetchMarketDataStatus();
    setMarketDataStatus(mdRes.data);
  };

  const handleDisconnectDirectIbkr = async () => {
    const nextStatus = await disconnectDirectIbkr();
    setIbkrStatus(nextStatus);
    const mdRes = await fetchMarketDataStatus();
    setMarketDataStatus(mdRes.data);
  };

  const handlePollDirectIbkr = async () => {
    const latestEval = await pollDirectIbkrClose({
      symbol,
      timeframe,
      pattern_id: patternId,
      min_grade: minGrade,
      slack_enabled: slackEnabled,
      bar_count: marketDataStatus?.config.bar_count ?? 24,
    });
    setInputBars(latestEval.input_bars);
    setSessionContext(latestEval.session_context ?? null);
    setHeartbeat(latestEval.heartbeat_message);
    if (latestEval.envelope) {
      setEnvelope(latestEval.envelope);
      const lastBar = latestEval.input_bars[latestEval.input_bars.length - 1];
      if (lastBar) {
        setAlertTimeEt(
          new Date(lastBar.timestamp_utc).toLocaleTimeString("en-US", {
            timeZone: "America/New_York",
            hour: "2-digit",
            minute: "2-digit",
            hour12: false,
          }) + " ET"
        );
      }
    }
  };

  const remainingDaily = Math.round(
    activeProfile.max_daily_loss_usd + activeAccount.realized_daily_pnl_usd
  );
  const showCad = activeAccount.display_currency === "USD_WITH_CAD";
  const shortProfileName = activeProfile.display_name
    .replace(" Combine", "")
    .replace(" (V1 Learning)", "");
  const enabledAccountsCount = accounts.filter((a) => a.enabled_for_scanning).length;
  const isMultiAccountHeader =
    routingPolicy.mode === "multi_account_tailored" && enabledAccountsCount >= 2;

  return (
    <div className="min-h-screen bg-[#06090f] text-slate-100">
      <header className="border-b border-slate-800/80">
        <div className="mx-auto flex max-w-[680px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex min-w-0 flex-wrap items-center gap-3">
            <h1 className="flex items-center">
              <img
                id="brand-fastpath-logo"
                src="/branding/fastpath-trading-logo-w-name-landscape-transparent.png"
                alt="FastPath Trading"
                className="h-9 w-auto select-none sm:h-10"
              />
              <span className="sr-only">FastPath Trading</span>
            </h1>
            <button
              id="btn-header-prop-pill"
              type="button"
              onClick={() => setActiveTab("config")}
              className="max-w-[290px] truncate rounded-full border border-slate-700 bg-slate-900 px-3 py-1 font-mono text-xs text-slate-300 tabular-nums hover:border-emerald-500 hover:text-slate-100"
            >
              {isMultiAccountHeader ? (
                `Portfolio · ${enabledAccountsCount} accounts`
              ) : (
                <>
                  {shortProfileName} ·{" "}
                  {remainingDaily <= 0
                    ? "Limit reached"
                    : fmtPillMoney(remainingDaily, showCad, activeAccount.fx_usd_to_cad_display)}
                </>
              )}
            </button>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1" role="tablist" aria-label="Workspace views">
              <button
                id="btn-tab-live"
                type="button"
                role="tab"
                aria-selected={activeTab === "live"}
                onClick={() => setActiveTab("live")}
                className={`rounded-full border px-3 py-1 text-xs font-medium ${
                  activeTab === "live"
                    ? "border-emerald-500 bg-emerald-500/15 text-slate-50"
                    : "border-slate-700 bg-slate-900 text-slate-400 hover:text-slate-100"
                }`}
              >
                Live Watch
              </button>
              <button
                id="btn-tab-config"
                type="button"
                role="tab"
                aria-selected={activeTab === "config"}
                onClick={() => setActiveTab("config")}
                className={`rounded-full border px-3 py-1 text-xs font-medium ${
                  activeTab === "config"
                    ? "border-emerald-500 bg-emerald-500/15 text-slate-50"
                    : "border-slate-700 bg-slate-900 text-slate-400 hover:text-slate-100"
                }`}
              >
                Configure
              </button>
            </div>
            <button
              id="btn-open-history"
              type="button"
              onClick={() => setHistoryOpen(true)}
              className="whitespace-nowrap text-xs text-slate-400 underline decoration-slate-700 underline-offset-4 hover:text-slate-100"
            >
              History ({outcomes.length})
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[680px] px-4 pt-6 pb-10 sm:px-6 sm:pt-8">
        {activeTab === "live" ? (
          <LiveWatchView
            symbol={symbol}
            timeframe={timeframe}
            patternId={patternId}
            activePatternIds={activePatternIds}
            playbookPreset={playbookPreset}
            sessionContext={sessionContext}
            anchorOverride={anchorOverride}
            minGrade={minGrade}
            htfEnabled={htfEnabled}
            pushEnabled={pushEnabled}
            slackEnabled={slackEnabled}
            isLive={isLive}
            isEvaluating={isEvaluating}
            activeAccount={activeAccount}
            activeProfile={activeProfile}
            accounts={accounts}
            routingPolicy={routingPolicy}
            envelope={envelope}
            inputBars={inputBars}
            heartbeatMessage={heartbeat}
            alertTimeEt={alertTimeEt}
            whyOpen={whyOpen}
            newsDriftActive={newsDriftActive}
            simScope={simScope}
            lastSimSummary={lastSimSummary}
            sandboxOpenNonce={sandboxOpenNonce}
            remainingValiditySec={remainingValiditySec}
            expiredUnlocked={expiredUnlocked}
            ibkrStatus={ibkrStatus}
            marketDataStatus={marketDataStatus}
            ibkrStageMessage={ibkrStageMessage}
            onTogglePause={() => setIsLive((prev) => !prev)}
            onToggleWhy={() => setWhyOpen((prev) => !prev)}
            onToggleNewsDrift={() => setNewsDriftActive((prev) => !prev)}
            onChangeSimScope={setSimScope}
            onSeedDemoPortfolio={() => void handleSeedDemoPortfolio()}
            onResetSingleAccount={() => void handleResetSingleAccount()}
            onLaunchFourAccountMatrixDemo={(fid) => void handleLaunchFourAccountMatrixDemo(fid)}
            onApplyAnchorOverride={handleApplyAnchorOverride}
            onClearAnchorOverride={handleClearAnchorOverride}
            onSimulateLateStart={handleSimulateLateStart}
            onUnlockExpired={() => setExpiredUnlocked(true)}
            onBackToWatch={() => {
              setIbkrStageMessage(null);
              setEnvelope(null);
            }}
            onOpenProof={(proofId) => void handleOpenProof(proofId)}
            onOpenConfig={() => setActiveTab("config")}
            onEvaluateFixture={(fid) => {
              setIbkrStageMessage(null);
              void handleEvaluateFixture(fid);
            }}
            onLogOutcome={(kind, planOverride) => {
              setIbkrStageMessage(null);
              void handleLogOutcome(kind, planOverride);
            }}
            onCloseActivePosition={(kind) => void handleCloseActivePosition(kind)}
            onMarkTaken={(planOverride) => void handleMarkTaken(planOverride)}
            onStageIbkr={(planOverride) => void handleStageIbkr(planOverride)}
          />
        ) : (
          <ConfigureView
            symbol={symbol}
            timeframe={timeframe}
            patternId={patternId}
            activePatternIds={activePatternIds}
            playbookPreset={playbookPreset}
            conflictPolicy={conflictPolicy}
            requireSessionAnchor={requireSessionAnchor}
            minGrade={minGrade}
            htfEnabled={htfEnabled}
            pushEnabled={pushEnabled}
            slackEnabled={slackEnabled}
            ruleProfiles={ruleProfiles}
            activeAccount={activeAccount}
            activeProfile={activeProfile}
            yamlStatus={yamlStatus}
            ibkrStatus={ibkrStatus}
            marketDataStatus={marketDataStatus}
            accounts={accounts}
            routingPolicy={routingPolicy}
            aiStatuses={aiStatuses}
            llmRoutes={llmRoutes}
            openRouterCatalog={openRouterCatalog}
            testingProviderId={testingProviderId}
            onChangeSymbol={setSymbol}
            onChangeTimeframe={setTimeframe}
            onChangePattern={handleChangeSinglePattern}
            onTogglePatternId={handleTogglePatternId}
            onSelectPlaybookPreset={handleSelectPlaybookPreset}
            onChangeConflictPolicy={setConflictPolicy}
            onToggleRequireSessionAnchor={() => setRequireSessionAnchor((prev) => !prev)}
            onChangeMinGrade={setMinGrade}
            onToggleHtf={() => setHtfEnabled((prev) => !prev)}
            onTogglePush={() => setPushEnabled((prev) => !prev)}
            onToggleSlack={() => setSlackEnabled((prev) => !prev)}
            onToggleCad={() =>
              void persistAccount({
                ...activeAccount,
                display_currency: showCad ? "USD_ONLY" : "USD_WITH_CAD",
              })
            }
            onSelectRuleProfile={(id) => void handleSelectRuleProfile(id)}
            onChangeAccountStage={(stage) => void handleChangeAccountStage(stage)}
            onUpdateAccountNumbers={(patch) => void handleUpdateAccountNumbers(patch)}
            onImportYaml={handleImportYaml}
            onUpsertAccount={handleUpsertAccount}
            onDeleteAccount={handleDeleteAccount}
            onSeedDemoPortfolio={async () => {
              await handleSeedDemoPortfolio();
            }}
            onResetSingleAccount={handleResetSingleAccount}
            onLaunchFourAccountMatrixDemo={handleLaunchFourAccountMatrixDemo}
            onUpdateRoutingPolicy={handleUpdateRoutingPolicy}
            onTestAiProvider={handleTestAiProvider}
            onTestAllAiProviders={handleTestAllAiProviders}
            onUpdateLlmRoute={handleUpdateLlmRoute}
            onUpdateMarketDataConfig={handleUpdateMarketDataConfig}
            onRefreshMarketDataStatus={handleRefreshMarketDataStatus}
            onConnectDirectIbkr={handleConnectDirectIbkr}
            onDisconnectDirectIbkr={handleDisconnectDirectIbkr}
            onPollDirectIbkr={handlePollDirectIbkr}
          />
        )}
      </main>

      <footer className="mx-auto flex max-w-[680px] items-center justify-between border-t border-slate-900 px-4 py-5 sm:px-6">
        <img
          id="brand-rockson-logo"
          src="/branding/rock-prob-logo-w-name-landscape-transparent.png"
          alt="Rockson Probabilities"
          className="h-5 w-auto select-none opacity-60 transition-opacity hover:opacity-90"
        />
        {dataSource === "offline" ? (
          <span
            data-testid="watchman-mode-badge"
            className="font-mono text-xs text-slate-500"
          >
            Standalone Offline
          </span>
        ) : null}
      </footer>

      <ProofModal
        isOpen={proofOpen}
        record={proofRecord}
        error={proofError}
        isLiveApi={dataSource === "live"}
        onClose={() => setProofOpen(false)}
      />

      <HistoryModal
        isOpen={historyOpen}
        outcomes={outcomes}
        analytics={analytics}
        showCad={showCad}
        fxRate={activeAccount.fx_usd_to_cad_display}
        onExportCsv={() => void handleExportCsv()}
        onReset={() => {
          setEnvelope(null);
          setLastSimSummary(null);
          void persistAccount({
            ...FALLBACK_ACCOUNT,
            rule_profile_id: activeAccount.rule_profile_id,
            label: activeProfile.display_name,
            remaining_daily_loss_usd: Math.round(activeProfile.max_daily_loss_usd),
          });
        }}
        onClose={() => setHistoryOpen(false)}
      />
    </div>
  );
}

export default App;
