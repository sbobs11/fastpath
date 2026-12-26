import { useEffect, useState } from "react";
import { IBKRStatusResponse, getApiBaseOrigin } from "../lib/apiClient";
import {
  AIProviderStatusItem,
  AccountStage,
  AccountState,
  ClassicPatternId,
  ConflictResolutionPolicy,
  FuturesRootSymbol,
  LLMProviderName,
  LLMRouteConfig,
  MarketDataFeedConfig,
  MarketDataSourceMode,
  MarketDataStatusResponse,
  OpenRouterModelCatalog,
  PortfolioRoutingPolicy,
  RuleProfile,
  SessionPlaybookPreset,
  SetupGrade,
  SetupTimeframe,
  TaskType,
} from "../types/contracts";

interface ConfigureViewProps {
  symbol: FuturesRootSymbol;
  timeframe: SetupTimeframe;
  patternId: ClassicPatternId;
  activePatternIds?: ClassicPatternId[];
  playbookPreset?: SessionPlaybookPreset;
  conflictPolicy?: ConflictResolutionPolicy;
  requireSessionAnchor?: boolean;
  minGrade: SetupGrade;
  htfEnabled: boolean;
  pushEnabled: boolean;
  slackEnabled: boolean;
  ruleProfiles: RuleProfile[];
  activeAccount: AccountState;
  activeProfile: RuleProfile;
  yamlStatus: { message: string; isError: boolean } | null;
  ibkrStatus?: IBKRStatusResponse | null;
  marketDataStatus?: MarketDataStatusResponse | null;
  accounts?: AccountState[];
  routingPolicy?: PortfolioRoutingPolicy;
  aiStatuses?: AIProviderStatusItem[];
  llmRoutes?: LLMRouteConfig[];
  openRouterCatalog?: OpenRouterModelCatalog | null;
  testingProviderId?: LLMProviderName | "all" | null;
  onChangeSymbol: (symbol: FuturesRootSymbol) => void;
  onChangeTimeframe: (timeframe: SetupTimeframe) => void;
  onChangePattern?: (patternId: ClassicPatternId) => void;
  onTogglePatternId?: (patternId: ClassicPatternId) => void;
  onSelectPlaybookPreset?: (preset: SessionPlaybookPreset) => void;
  onChangeConflictPolicy?: (policy: ConflictResolutionPolicy) => void;
  onToggleRequireSessionAnchor?: () => void;
  onChangeMinGrade: (grade: SetupGrade) => void;
  onToggleHtf: () => void;
  onTogglePush: () => void;
  onToggleSlack: () => void;
  onToggleCad: () => void;
  onSelectRuleProfile: (profileId: string) => void;
  onChangeAccountStage: (stage: AccountStage) => void;
  onUpdateAccountNumbers: (patch: Partial<AccountState>) => void;
  onImportYaml: (yamlText: string) => Promise<void>;
  onUpsertAccount?: (account: AccountState) => Promise<void>;
  onDeleteAccount?: (accountId: string) => Promise<void>;
  onSeedDemoPortfolio?: () => Promise<void>;
  onResetSingleAccount?: () => Promise<void>;
  onLaunchFourAccountMatrixDemo?: () => Promise<void>;
  onUpdateRoutingPolicy?: (policy: PortfolioRoutingPolicy) => Promise<void>;
  onTestAiProvider?: (providerId: LLMProviderName) => Promise<void>;
  onTestAllAiProviders?: () => Promise<void>;
  onUpdateLlmRoute?: (
    taskType: TaskType,
    provider: LLMProviderName,
    modelIdOverride?: string
  ) => Promise<void>;
  onUpdateMarketDataConfig?: (config: MarketDataFeedConfig) => Promise<void>;
  onRefreshMarketDataStatus?: () => Promise<void>;
  onConnectDirectIbkr?: (params: {
    account_id: string;
    host: string;
    port: number;
    client_id: number;
  }) => Promise<void>;
  onDisconnectDirectIbkr?: () => Promise<void>;
  onPollDirectIbkr?: () => Promise<void>;
}

const PATTERN_OPTIONS: ReadonlyArray<{ id: ClassicPatternId; label: string; hint: string }> = [
  { id: "orb_15m", label: "15m ORB", hint: "RVOL ≥ 1.3x" },
  { id: "vwap_reclaim", label: "VWAP Reclaim", hint: "Pullback cross" },
  { id: "bull_flag", label: "Bull Flag", hint: "Above VWAP" },
  { id: "opening_drive_bos", label: "Opening Drive BOS", hint: "25/38 or 50/76" },
  { id: "fair_price_reversion", label: "Fair Price Reversion", hint: "09:30 Anchor" },
];

const FALLBACK_S1_MODELS: ReadonlyArray<{ model_id: string; display_name: string }> = [
  { model_id: "typesafe/jev-1.16", display_name: "TypeSafe: Jev 1.16 (Decision Engine)" },
  { model_id: "typesafe/jev-1.14", display_name: "TypeSafe: Jev 1.14 (Decision Engine)" },
  { model_id: "google/gemini-decision-2", display_name: "Google: Gemini Decision 2 (Decisions API)" },
  { model_id: "google/gemini-decision-1", display_name: "Google: Gemini Decision 1 (Decisions API)" },
  { model_id: "liquid/d1.2", display_name: "Liquid: D1.2 (Decision Engine)" },
  { model_id: "cloudflare/clef-flash", display_name: "Cloudflare: Clef Flash (Decision Engine)" },
];

const FALLBACK_S2_MODELS: ReadonlyArray<{ model_id: string; display_name: string }> = [
  { model_id: "anthropic/claude-sonnet-4.6", display_name: "Anthropic: Claude Sonnet 4.6" },
  { model_id: "google/gemini-3-flash-preview", display_name: "Google: Gemini 3 Flash" },
  { model_id: "anthropic/claude-sonnet-4.5", display_name: "Anthropic: Claude Sonnet 4.5" },
  { model_id: "openrouter/auto", display_name: "OpenRouter: Auto Router" },
];

function serializeRuleProfileYaml(profile: RuleProfile): string {
  const lines = [
    `profile_id: "${profile.profile_id}"`,
    `firm_name: "${profile.firm_name}"`,
    `display_name: "${profile.display_name}"`,
    `profile_type: "${profile.profile_type}"`,
    `platform_target: "${profile.platform_target}"`,
    `account_currency: "${profile.account_currency}"`,
    `starting_equity_usd: ${profile.starting_equity_usd}`,
    `trailing_drawdown_mode: "${profile.trailing_drawdown_mode}"`,
    `max_trailing_drawdown_usd: ${profile.max_trailing_drawdown_usd ?? "null"}`,
    `max_daily_loss_usd: ${profile.max_daily_loss_usd}`,
    `daily_loss_mode: "${profile.daily_loss_mode}"`,
    `default_risk_per_trade_usd: ${profile.default_risk_per_trade_usd}`,
    `mandatory_flatten_time_et: "${profile.mandatory_flatten_time_et ?? "16:45"}"`,
  ];
  if (profile.profit_target_usd != null) {
    lines.push(`profit_target_usd: ${profile.profit_target_usd}`);
  }
  if (profile.consistency_cap_pct != null) {
    lines.push(`consistency_cap_pct: ${profile.consistency_cap_pct}`);
  }
  return lines.join("\n");
}

export function ConfigureView({
  symbol,
  timeframe,
  patternId,
  activePatternIds,
  playbookPreset = "single_custom",
  conflictPolicy = "stand_aside",
  requireSessionAnchor = false,
  minGrade,
  htfEnabled,
  pushEnabled,
  slackEnabled,
  ruleProfiles,
  activeAccount,
  activeProfile,
  yamlStatus,
  ibkrStatus,
  marketDataStatus,
  accounts = [],
  routingPolicy,
  aiStatuses = [],
  llmRoutes = [],
  openRouterCatalog = null,
  testingProviderId = null,
  onChangeSymbol,
  onChangeTimeframe,
  onTogglePatternId,
  onSelectPlaybookPreset,
  onChangeConflictPolicy,
  onToggleRequireSessionAnchor,
  onChangeMinGrade,
  onToggleHtf,
  onTogglePush,
  onToggleSlack,
  onToggleCad,
  onSelectRuleProfile,
  onChangeAccountStage,
  onUpdateAccountNumbers,
  onImportYaml,
  onUpsertAccount,
  onDeleteAccount,
  onSeedDemoPortfolio,
  onResetSingleAccount,
  onLaunchFourAccountMatrixDemo,
  onUpdateRoutingPolicy,
  onTestAiProvider,
  onTestAllAiProviders,
  onUpdateLlmRoute,
  onUpdateMarketDataConfig,
  onRefreshMarketDataStatus,
  onConnectDirectIbkr,
  onDisconnectDirectIbkr,
  onPollDirectIbkr,
}: ConfigureViewProps) {
  const armedIds = activePatternIds && activePatternIds.length > 0 ? activePatternIds : [patternId];
  const [configUnlocked, setConfigUnlocked] = useState(false);
  const [yamlOpen, setYamlOpen] = useState(false);
  const [advancedAiOpen, setAdvancedAiOpen] = useState(false);
  const [yamlText, setYamlText] = useState(() => serializeRuleProfileYaml(activeProfile));
  const [isApplying, setIsApplying] = useState(false);
  const [newAccLabel, setNewAccLabel] = useState("");
  const [newAccProfile, setNewAccProfile] = useState(activeProfile.profile_id);
  const [newAccStage, setNewAccStage] = useState<AccountStage>("EVAL_FRESH");
  const [feedDraft, setFeedDraft] = useState<MarketDataFeedConfig>(
    () =>
      marketDataStatus?.config ?? {
        source_mode: "replay_fixtures",
        ibkr_host: "127.0.0.1",
        ibkr_port: 7497,
        ibkr_client_id: 41,
        poll_interval_sec: 15,
        bar_count: 24,
        auto_evaluate_on_close: true,
        bridge_token_configured: false,
      }
  );
  const [feedMessage, setFeedMessage] = useState<{ text: string; isError: boolean } | null>(null);
  const [isSavingFeed, setIsSavingFeed] = useState(false);
  const [copiedBridgeCmd, setCopiedBridgeCmd] = useState(false);
  const [directAccountInput, setDirectAccountInput] = useState("");

  useEffect(() => {
    setYamlText(serializeRuleProfileYaml(activeProfile));
  }, [activeProfile]);

  useEffect(() => {
    if (marketDataStatus?.config) {
      setFeedDraft(marketDataStatus.config);
    }
  }, [marketDataStatus?.config]);

  const showCad = activeAccount.display_currency === "USD_WITH_CAD";

  const handleApplyYaml = async () => {
    setIsApplying(true);
    try {
      await onImportYaml(yamlText);
    } finally {
      setIsApplying(false);
    }
  };

  return (
    <div id="view-config" className="space-y-5">
      {/* CONFIGURATION EDIT GUARD BANNER */}
      <div
        id="cfg-edit-guard-banner"
        data-config-locked={configUnlocked ? "false" : "true"}
        className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-2.5 text-xs sm:px-5 ${
          configUnlocked
            ? "border-emerald-500/55 bg-emerald-500/10 text-emerald-100"
            : "border-amber-500/45 bg-amber-500/10 text-amber-100"
        }`}
      >
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono font-semibold uppercase tracking-wide">
            {configUnlocked ? "Editing Unlocked" : "Settings Locked"}
          </span>
          <span className="text-slate-300">
            {configUnlocked
              ? "Changes save immediately."
              : "Unlock to edit strategy, account, or model choices."}
          </span>
        </div>
        {configUnlocked ? (
          <button
            id="btn-lock-config"
            type="button"
            onClick={() => setConfigUnlocked(false)}
            className="shrink-0 rounded-lg border border-slate-600 bg-slate-900 px-3 py-1.5 text-xs font-semibold text-slate-100 hover:border-amber-400 hover:text-amber-200"
          >
            Lock
          </button>
        ) : (
          <button
            id="btn-unlock-config"
            type="button"
            onClick={() => setConfigUnlocked(true)}
            className="shrink-0 rounded-lg border border-emerald-400 bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
          >
            Unlock
          </button>
        )}
      </div>

      {/* SECTION 1–2B: LOCKED UNTIL UNLOCK BUTTON IS CLICKED */}
      <fieldset
        disabled={!configUnlocked}
        className={`m-0 space-y-4 border-0 p-0 transition-opacity ${
          configUnlocked ? "opacity-100" : "opacity-65"
        }`}
      >
        <legend className="sr-only">Editable trading and account configuration</legend>

      {/* SECTION 1: MARKET & PLAYBOOK */}
      <section className="space-y-4 rounded-xl border border-slate-800 bg-[#0c121e] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-50">Market &amp; Playbook</h2>
          <span className="rounded-full border border-slate-800 bg-slate-950 px-2.5 py-0.5 font-mono text-[11px] text-slate-400">
            Mar 2027 (H27)
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
          <div>
            <label htmlFor="cfg-symbol" className="mb-1 block font-medium text-slate-400">
              Symbol
            </label>
            <select
              id="cfg-symbol"
              value={symbol}
              onChange={(ev) => onChangeSymbol(ev.target.value as FuturesRootSymbol)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            >
              <option value="MNQ">MNQ ($2/pt)</option>
              <option value="NQ">NQ ($20/pt · Auto-Micro)</option>
              <option value="MES">MES ($5/pt)</option>
              <option value="ES">ES ($50/pt · Auto-Micro)</option>
            </select>
          </div>

          <div>
            <label htmlFor="cfg-granularity" className="mb-1 block font-medium text-slate-400">
              Bar Close
            </label>
            <select
              id="cfg-granularity"
              value={timeframe}
              onChange={(ev) => onChangeTimeframe(ev.target.value as SetupTimeframe)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            >
              <option value="1m">1m close</option>
              <option value="5m">5m close</option>
              <option value="15m">15m close</option>
            </select>
          </div>

          <div>
            <label htmlFor="cfg-min-grade" className="mb-1 block font-medium text-slate-400">
              Min Grade
            </label>
            <select
              id="cfg-min-grade"
              value={minGrade}
              onChange={(ev) => onChangeMinGrade(ev.target.value as SetupGrade)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="A+">A+ Only</option>
              <option value="A">A &amp; A+</option>
              <option value="B+">B+ &amp; Above</option>
            </select>
          </div>
        </div>

        {/* Single Source of Truth for Pattern Selection */}
        <div
          id="cfg-playbook-panel"
          className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="font-semibold text-slate-100">Playbook Setups</div>
            <span className="rounded-full border border-slate-700 bg-slate-900 px-2.5 py-0.5 font-mono text-[11px] text-slate-300">
              {armedIds.length} armed
            </span>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              id="btn-preset-jjsimon"
              type="button"
              onClick={() => onSelectPlaybookPreset?.("jjsimon_full_session")}
              className={`rounded-lg border px-3 py-1.5 font-medium ${
                playbookPreset === "jjsimon_full_session"
                  ? "border-emerald-500 bg-emerald-500/15 text-emerald-200"
                  : "border-slate-700 bg-slate-900 text-slate-300 hover:border-emerald-500/60"
              }`}
            >
              JJ Simon Full Session (2)
            </button>
            <button
              id="btn-preset-momentum"
              type="button"
              onClick={() => onSelectPlaybookPreset?.("classic_momentum")}
              className={`rounded-lg border px-3 py-1.5 font-medium ${
                playbookPreset === "classic_momentum"
                  ? "border-sky-500 bg-sky-500/15 text-sky-200"
                  : "border-slate-700 bg-slate-900 text-slate-300 hover:border-sky-500/60"
              }`}
            >
              Classic Momentum (3)
            </button>
            <button
              id="btn-preset-all"
              type="button"
              onClick={() => onSelectPlaybookPreset?.("all_patterns")}
              className={`rounded-lg border px-3 py-1.5 font-medium ${
                playbookPreset === "all_patterns"
                  ? "border-amber-500 bg-amber-500/15 text-amber-200"
                  : "border-slate-700 bg-slate-900 text-slate-300 hover:border-amber-500/60"
              }`}
            >
              All 5
            </button>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {PATTERN_OPTIONS.map((opt) => {
              const checked = armedIds.includes(opt.id);
              const onlyOneLeft = checked && armedIds.length <= 1;
              return (
                <label
                  key={opt.id}
                  htmlFor={`chk-pattern-${opt.id}`}
                  className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2 ${
                    checked
                      ? "border-emerald-500/50 bg-emerald-500/10 text-slate-100"
                      : "border-slate-800 bg-slate-900/70 text-slate-400"
                  }`}
                >
                  <input
                    id={`chk-pattern-${opt.id}`}
                    type="checkbox"
                    checked={checked}
                    disabled={onlyOneLeft}
                    onChange={() => onTogglePatternId?.(opt.id)}
                    className="accent-emerald-500"
                  />
                  <span className="min-w-0">
                    <span className="block font-medium text-slate-100">{opt.label}</span>
                    <span className="block font-mono text-[10px] text-slate-400">{opt.hint}</span>
                  </span>
                </label>
              );
            })}
          </div>

          <div className="grid grid-cols-1 gap-3 border-t border-slate-800 pt-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="cfg-conflict-policy"
                className="mb-1 block font-medium text-slate-400"
              >
                Conflict Policy
              </label>
              <select
                id="cfg-conflict-policy"
                value={conflictPolicy}
                onChange={(ev) =>
                  onChangeConflictPolicy?.(ev.target.value as ConflictResolutionPolicy)
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
              >
                <option value="stand_aside">Stand aside (Safest)</option>
                <option value="priority_order">Priority order</option>
              </select>
            </div>
            <div className="flex flex-col justify-end">
              <label
                htmlFor="chk-require-session-anchor"
                className={`flex cursor-pointer items-center justify-between rounded-lg border px-3 py-2 ${
                  requireSessionAnchor
                    ? "border-amber-500/60 bg-amber-500/10 text-amber-100"
                    : "border-slate-700 bg-slate-950 text-slate-300"
                }`}
              >
                <span>Require 09:30 Anchor</span>
                <input
                  id="chk-require-session-anchor"
                  type="checkbox"
                  checked={requireSessionAnchor}
                  onChange={() => onToggleRequireSessionAnchor?.()}
                  className="accent-amber-500"
                />
              </label>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 border-t border-slate-800 pt-3">
          <button
            id="cfg-htf-toggle"
            type="button"
            aria-pressed={htfEnabled}
            onClick={onToggleHtf}
            className={`rounded-full border px-3 py-1 text-xs font-medium ${
              htfEnabled
                ? "border-emerald-500 bg-emerald-500/15 text-slate-100"
                : "border-slate-700 bg-slate-950 text-slate-400"
            }`}
          >
            15m/1h HTF: {htfEnabled ? "ON" : "OFF"}
          </button>
          <button
            id="cfg-push-toggle"
            type="button"
            aria-pressed={pushEnabled}
            onClick={onTogglePush}
            className={`rounded-full border px-3 py-1 text-xs font-medium ${
              pushEnabled
                ? "border-emerald-500 bg-emerald-500/15 text-slate-100"
                : "border-slate-700 bg-slate-950 text-slate-400"
            }`}
          >
            Browser Push: {pushEnabled ? "ON" : "OFF"}
          </button>
          <button
            id="cfg-slack-toggle"
            type="button"
            aria-pressed={slackEnabled}
            onClick={onToggleSlack}
            className={`rounded-full border px-3 py-1 text-xs font-medium ${
              slackEnabled
                ? "border-emerald-500 bg-emerald-500/15 text-slate-100"
                : "border-slate-700 bg-slate-950 text-slate-400"
            }`}
          >
            Slack: {slackEnabled ? "ON" : "OFF"}
          </button>
          <button
            id="cfg-cad-toggle"
            type="button"
            aria-pressed={showCad}
            onClick={onToggleCad}
            className={`rounded-full border px-3 py-1 font-mono text-xs font-medium ${
              showCad
                ? "border-emerald-500 bg-emerald-500/15 text-slate-100"
                : "border-slate-700 bg-slate-950 text-slate-400"
            }`}
          >
            ≈ CAD ({activeAccount.fx_usd_to_cad_display.toFixed(2)}): {showCad ? "ON" : "OFF"}
          </button>
        </div>
      </section>

      {/* SECTION 2: ACCOUNT & RISK RULES */}
      <section
        id="section-prop-rules"
        className="space-y-4 rounded-xl border border-slate-800 bg-[#0c121e] p-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-50">Account &amp; Risk Rules</h2>
          <button
            id="btn-toggle-yaml"
            type="button"
            onClick={() => setYamlOpen((prev) => !prev)}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-emerald-500"
          >
            {yamlOpen ? "Hide YAML" : "Edit YAML"}
          </button>
        </div>

        <div className="grid grid-cols-1 gap-4 text-xs sm:grid-cols-2">
          <div>
            <label htmlFor="cfg-prop-preset" className="mb-1 block font-medium text-slate-400">
              RuleProfile Preset
            </label>
            <select
              id="cfg-prop-preset"
              value={activeAccount.rule_profile_id}
              onChange={(ev) => onSelectRuleProfile(ev.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              {ruleProfiles.map((rp) => (
                <option key={rp.profile_id} value={rp.profile_id}>
                  {rp.display_name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="cfg-account-stage" className="mb-1 block font-medium text-slate-400">
              Account Lifecycle Stage
            </label>
            <select
              id="cfg-account-stage"
              value={activeAccount.account_stage}
              onChange={(ev) => onChangeAccountStage(ev.target.value as AccountStage)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            >
              <option value="PAPER_LEARNING">
                PAPER_LEARNING (Full {activeProfile.eval_target_r_multiple.toFixed(1)}R)
              </option>
              <option value="EVAL_FRESH">
                EVAL_FRESH (Full {activeProfile.eval_target_r_multiple.toFixed(1)}R)
              </option>
              <option value="EVAL_NEAR_TARGET">EVAL_NEAR_TARGET (Consistency Cap)</option>
              <option value="FUNDED_NEAR_FLOOR">FUNDED_NEAR_FLOOR (Min Size Shield)</option>
              <option value="FUNDED_BUILDING_BUFFER">FUNDED_BUILDING_BUFFER</option>
              <option value="FUNDED_PAYOUT_READY">FUNDED_PAYOUT_READY (Protect Payout)</option>
            </select>
          </div>

          <div>
            <label htmlFor="cfg-daily-pnl" className="mb-1 block font-medium text-slate-400">
              Today&apos;s Session PnL ($ USD)
            </label>
            <input
              id="cfg-daily-pnl"
              type="number"
              step={25}
              value={activeAccount.realized_daily_pnl_usd}
              onChange={(ev) => {
                const v = Number(ev.target.value);
                if (!Number.isNaN(v)) {
                  onUpdateAccountNumbers({
                    realized_daily_pnl_usd: v,
                    remaining_daily_loss_usd: Math.round(activeProfile.max_daily_loss_usd + v),
                  });
                }
              }}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100 tabular-nums"
            />
          </div>

          <div>
            <label htmlFor="cfg-risk-override" className="mb-1 block font-medium text-slate-400">
              Target Risk / Trade ($ USD)
            </label>
            <input
              id="cfg-risk-override"
              type="number"
              min={25}
              step={25}
              value={
                activeAccount.risk_per_trade_override_usd ??
                activeProfile.default_risk_per_trade_usd
              }
              onChange={(ev) => {
                const v = Number(ev.target.value);
                if (v > 0) {
                  onUpdateAccountNumbers({ risk_per_trade_override_usd: v });
                }
              }}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100 tabular-nums"
            />
          </div>
        </div>

        <div className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs text-slate-400">
          <span>mode={activeProfile.trailing_drawdown_mode}</span>
          <span>max_dd=${activeProfile.max_trailing_drawdown_usd ?? 0}</span>
          <span>max_daily=${activeProfile.max_daily_loss_usd}</span>
          <span>flatten={activeProfile.mandatory_flatten_time_et ?? "none"} ET</span>
        </div>

        {yamlOpen ? (
          <div className="space-y-3 border-t border-slate-800 pt-4">
            <label htmlFor="cfg-yaml-editor" className="block text-xs font-medium text-slate-200">
              Declarative RuleProfile YAML (credentials &amp; account IDs are rejected)
            </label>
            <textarea
              id="cfg-yaml-editor"
              rows={10}
              value={yamlText}
              onChange={(ev) => setYamlText(ev.target.value)}
              spellCheck={false}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-100"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span
                id="cfg-yaml-status"
                className={`text-xs ${
                  yamlStatus?.isError
                    ? "text-rose-300"
                    : yamlStatus
                      ? "text-emerald-300"
                      : "text-slate-400"
                }`}
              >
                {yamlStatus?.message ?? "Ready to validate YAML rules."}
              </span>
              <button
                id="btn-apply-yaml"
                type="button"
                disabled={isApplying}
                onClick={() => void handleApplyYaml()}
                className="rounded-lg border border-emerald-500 bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-40"
              >
                {isApplying ? "Validating…" : "Validate & Load YAML"}
              </button>
            </div>
          </div>
        ) : null}
      </section>

      {/* SECTION 2B: MULTI-ACCOUNT PORTFOLIO */}
      <section
        id="section-multi-account"
        className="space-y-4 rounded-xl border border-slate-800 bg-[#0c121e] p-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-50">Multi-Account Portfolio</h2>
          <div className="flex flex-wrap items-center gap-2">
            {onSeedDemoPortfolio ? (
              <button
                id="btn-seed-portfolio"
                type="button"
                onClick={() => void onSeedDemoPortfolio()}
                className="rounded-lg border border-emerald-500/60 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20"
              >
                Load 4 Accounts
              </button>
            ) : null}
            {onResetSingleAccount && accounts.length > 1 ? (
              <button
                id="btn-reset-single-account"
                type="button"
                onClick={() => void onResetSingleAccount()}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-300 hover:border-amber-400 hover:text-amber-200"
              >
                Reset to 1 Account
              </button>
            ) : null}
          </div>
        </div>

        {routingPolicy && onUpdateRoutingPolicy ? (
          <div className="grid grid-cols-1 gap-4 text-xs sm:grid-cols-2">
            <div>
              <label htmlFor="cfg-routing-mode" className="mb-1 block font-medium text-slate-400">
                Routing Mode
              </label>
              <select
                id="cfg-routing-mode"
                value={routingPolicy.mode}
                onChange={(ev) =>
                  void onUpdateRoutingPolicy({
                    ...routingPolicy,
                    mode: ev.target.value as PortfolioRoutingPolicy["mode"],
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
              >
                <option value="single_active">single_active (V1 Single Card)</option>
                <option value="multi_account_tailored">
                  multi_account_tailored (Phase 2 Matrix)
                </option>
              </select>
            </div>

            <div>
              <label htmlFor="cfg-max-correlated" className="mb-1 block font-medium text-slate-400">
                Max Correlated Accounts / Setup
              </label>
              <input
                id="cfg-max-correlated"
                type="number"
                min={1}
                max={20}
                value={routingPolicy.max_correlated_accounts_per_setup}
                onChange={(ev) => {
                  const v = Math.max(1, Number(ev.target.value) || 1);
                  void onUpdateRoutingPolicy({
                    ...routingPolicy,
                    max_correlated_accounts_per_setup: v,
                  });
                }}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100 tabular-nums"
              />
            </div>

            <div>
              <label
                htmlFor="cfg-max-portfolio-risk"
                className="mb-1 block font-medium text-slate-400"
              >
                Max Portfolio Risk / Setup ($ USD)
              </label>
              <input
                id="cfg-max-portfolio-risk"
                type="number"
                min={50}
                step={50}
                value={routingPolicy.max_portfolio_dollar_risk_usd ?? 350}
                onChange={(ev) => {
                  const v = Number(ev.target.value);
                  if (v > 0) {
                    void onUpdateRoutingPolicy({
                      ...routingPolicy,
                      max_portfolio_dollar_risk_usd: v,
                    });
                  }
                }}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100 tabular-nums"
              />
            </div>

            <div className="flex flex-col justify-end">
              <button
                id="cfg-rotation-toggle"
                type="button"
                aria-pressed={routingPolicy.enable_rotation_queue}
                onClick={() =>
                  void onUpdateRoutingPolicy({
                    ...routingPolicy,
                    enable_rotation_queue: !routingPolicy.enable_rotation_queue,
                  })
                }
                className={`flex w-full items-center justify-between rounded-full border px-3.5 py-2 text-left text-xs font-medium ${
                  routingPolicy.enable_rotation_queue
                    ? "border-emerald-500 bg-emerald-500/15 text-slate-100"
                    : "border-slate-700 bg-slate-950 text-slate-400"
                }`}
              >
                <span>Account Rotation Queue</span>
                <span className="font-mono">
                  {routingPolicy.enable_rotation_queue ? "ON" : "OFF"}
                </span>
              </button>
            </div>
          </div>
        ) : null}

        {accounts.length > 0 ? (
          <div className="divide-y divide-slate-800 rounded-lg border border-slate-800 bg-slate-950/80 text-xs">
            {accounts.map((acc) => (
              <div
                key={acc.account_id}
                className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5"
              >
                <label className="flex min-w-0 items-center gap-2">
                  <input
                    type="checkbox"
                    checked={acc.enabled_for_scanning}
                    onChange={() => {
                      if (onUpsertAccount) {
                        void onUpsertAccount({
                          ...acc,
                          enabled_for_scanning: !acc.enabled_for_scanning,
                        });
                      }
                    }}
                    className="accent-emerald-500"
                  />
                  <span className="truncate font-medium text-slate-100">{acc.label}</span>
                  <span className="font-mono text-[11px] text-slate-500">#{acc.priority_rank}</span>
                  <span className="font-mono text-[11px] text-slate-400">
                    {acc.trades_taken_today}t · {acc.consecutive_losses_today ?? 0}L
                  </span>
                  {acc.active_position ? (
                    <span className="rounded bg-sky-500/15 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">
                      {acc.active_position.bracket_hit_status}
                    </span>
                  ) : null}
                </label>
                <div className="flex items-center gap-2">
                  <select
                    aria-label={`Stage for ${acc.label}`}
                    value={acc.account_stage}
                    onChange={(ev) => {
                      if (onUpsertAccount) {
                        void onUpsertAccount({
                          ...acc,
                          account_stage: ev.target.value as AccountStage,
                          auto_lifecycle_stage: false,
                        });
                      }
                    }}
                    className="rounded border border-slate-700 bg-slate-900 px-2 py-1 font-mono text-[11px] text-slate-200"
                  >
                    <option value="PAPER_LEARNING">PAPER_LEARNING</option>
                    <option value="EVAL_FRESH">EVAL_FRESH</option>
                    <option value="EVAL_NEAR_TARGET">EVAL_NEAR_TARGET</option>
                    <option value="FUNDED_NEAR_FLOOR">FUNDED_NEAR_FLOOR</option>
                    <option value="FUNDED_BUILDING_BUFFER">FUNDED_BUILDING_BUFFER</option>
                    <option value="FUNDED_PAYOUT_READY">FUNDED_PAYOUT_READY</option>
                  </select>
                  {onDeleteAccount ? (
                    <button
                      type="button"
                      disabled={accounts.length <= 1}
                      onClick={() => void onDeleteAccount(acc.account_id)}
                      className="rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-400 hover:border-rose-500 hover:text-rose-300 disabled:opacity-30"
                    >
                      Remove
                    </button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        ) : null}

        {onUpsertAccount ? (
          <div className="grid grid-cols-1 gap-2 border-t border-slate-800 pt-4 text-xs sm:grid-cols-4">
            <input
              id="cfg-new-account-label"
              type="text"
              placeholder="Account label (e.g. Apex 50K)"
              value={newAccLabel}
              onChange={(ev) => setNewAccLabel(ev.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-100 sm:col-span-2"
            />
            <select
              id="cfg-new-account-profile"
              value={newAccProfile}
              onChange={(ev) => setNewAccProfile(ev.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100"
            >
              {ruleProfiles.map((rp) => (
                <option key={rp.profile_id} value={rp.profile_id}>
                  {rp.display_name}
                </option>
              ))}
            </select>
            <button
              id="btn-add-account"
              type="button"
              onClick={() => {
                const trimmed = newAccLabel.trim();
                if (!trimmed) return;
                const prof =
                  ruleProfiles.find((r) => r.profile_id === newAccProfile) ?? activeProfile;
                void onUpsertAccount({
                  account_id: `acc-${Date.now().toString(36)}`,
                  label: trimmed,
                  rule_profile_id: prof.profile_id,
                  account_stage: newAccStage,
                  enabled_for_scanning: true,
                  priority_rank: accounts.length + 1,
                  current_balance_usd: prof.starting_equity_usd,
                  high_water_mark_usd: prof.starting_equity_usd,
                  realized_daily_pnl_usd: 0,
                  unrealized_open_pnl_usd: 0,
                  distance_to_drawdown_floor_usd: prof.max_trailing_drawdown_usd ?? 2000,
                  remaining_daily_loss_usd: prof.max_daily_loss_usd,
                  remaining_to_target_usd: prof.profit_target_usd ?? null,
                  display_currency: activeAccount.display_currency,
                  fx_rate_to_account: 1.0,
                  fx_usd_to_cad_display: activeAccount.fx_usd_to_cad_display,
                  open_positions_count: 0,
                  trades_taken_today: 0,
                  auto_lifecycle_stage: true,
                  consecutive_losses_today: 0,
                  qualifying_winning_days: 0,
                });
                setNewAccLabel("");
                setNewAccStage("EVAL_FRESH");
              }}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-100 hover:border-emerald-500"
            >
              Add Account
            </button>
          </div>
        ) : null}
      </section>
      </fieldset>

      {/* SLIM 4-ACCOUNT MATRIX PREVIEW SHORTCUT */}
      {onLaunchFourAccountMatrixDemo ? (
        <div
          id="cfg-matrix-preview-card"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-4 py-2.5 text-xs sm:px-5"
        >
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <span className="font-semibold text-emerald-100">4-Account Matrix Preview</span>
            <span className="text-slate-300">
              Loads 4 prop stages and runs an Opening Drive test.
            </span>
          </div>
          <button
            id="btn-preview-4acc-matrix"
            type="button"
            onClick={() => void onLaunchFourAccountMatrixDemo()}
            className="shrink-0 rounded-lg border border-emerald-400 bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
          >
            Preview 4-Account Matrix →
          </button>
        </div>
      ) : null}

      {/* SECTION 3: UNIFIED AI CONNECTION & MODELS */}
      <section
        id="section-ai-providers"
        aria-label="AI connection and models"
        className="space-y-3 rounded-xl border border-slate-800 bg-[#0c121e] p-5 sm:p-6"
      >
        <h2 className="text-sm font-semibold text-slate-50">AI Connection &amp; Models</h2>

        {(() => {
          const openrouterStatus = aiStatuses.find((s) => s.provider_id === "openrouter");
          const directStatuses = aiStatuses.filter(
            (s) => s.provider_id !== "openrouter" && s.provider_id !== "mock"
          );
          const triageRoute = llmRoutes.find((r) => r.task_type === "triage");
          const visionRoute = llmRoutes.find((r) => r.task_type === "chart_vision");
          const system1Provider = triageRoute?.provider ?? "mock";
          const system2Provider = visionRoute?.provider ?? "mock";
          const system1On = system1Provider !== "mock";
          const system2On = system2Provider !== "mock";
          const system1Model =
            triageRoute?.model_id ??
            (system1Provider === "openrouter" ? "typesafe/jev-1.16" : "mock/rockson-triage-v1");
          const system2Model =
            visionRoute?.model_id ??
            (system2Provider === "openrouter"
              ? "anthropic/claude-sonnet-4.6"
              : "mock/rockson-vision-v1");

          const s1Options = openRouterCatalog?.system1_models?.length
            ? openRouterCatalog.system1_models
            : FALLBACK_S1_MODELS;
          const s2Options = openRouterCatalog?.system2_models?.length
            ? openRouterCatalog.system2_models
            : FALLBACK_S2_MODELS;

          const statusMetaFor = (item: AIProviderStatusItem): { label: string; cls: string } =>
            item.status === "verified"
              ? {
                  label:
                    item.latency_ms != null
                      ? `Verified · ${Math.round(item.latency_ms)}ms`
                      : "Verified",
                  cls: "border-emerald-500/50 bg-emerald-500/15 text-emerald-200",
                }
              : item.status === "configured_untested"
                ? {
                    label: "Key Present · Untested",
                    cls: "border-amber-500/50 bg-amber-500/15 text-amber-200",
                  }
                : item.status === "offline_mock"
                  ? {
                      label: "Built-In Offline Ready",
                      cls: "border-sky-500/50 bg-sky-500/15 text-sky-200",
                    }
                  : item.status === "unreachable"
                    ? {
                        label: "Unreachable",
                        cls: "border-rose-500/50 bg-rose-500/15 text-rose-200",
                      }
                    : {
                        label: "Env Var Not Set",
                        cls: "border-slate-700 bg-slate-900 text-slate-400",
                      };

          const s1Value =
            system1Provider === "openrouter"
              ? `openrouter::${system1Model}`
              : system1Provider === "mock"
                ? "mock::mock/rockson-triage-v1"
                : `${system1Provider}::${system1Model}`;
          const s2Value =
            system2Provider === "openrouter"
              ? `openrouter::${system2Model}`
              : system2Provider === "mock"
                ? "mock::mock/rockson-vision-v1"
                : `${system2Provider}::${system2Model}`;

          const renderDirectCard = (item: AIProviderStatusItem) => {
            const isTesting =
              testingProviderId === "all" || testingProviderId === item.provider_id;
            const badgeMeta = statusMetaFor(item);
            return (
              <div
                key={item.provider_id}
                id={`ai-card-${item.provider_id}`}
                className="flex flex-col justify-between gap-2.5 rounded-xl border border-slate-800 bg-slate-950/75 p-3.5"
              >
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="font-semibold text-slate-100">{item.display_name}</div>
                      <div className="font-mono text-[10px] text-slate-500">
                        {item.endpoint_hint}
                      </div>
                    </div>
                    <span
                      data-testid={`ai-status-${item.provider_id}`}
                      className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${badgeMeta.cls}`}
                    >
                      {badgeMeta.label}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-400">{item.status_detail}</p>
                </div>
                <div className="flex items-center justify-between gap-2 border-t border-slate-800/80 pt-2">
                  <span className="font-mono text-[10px] text-slate-500">
                    {item.api_key_env_var
                      ? `${item.api_key_env_var}: ${item.env_var_present ? "SET" : "NOT SET"}`
                      : "Local endpoint"}
                  </span>
                  {onTestAiProvider ? (
                    <button
                      id={`btn-test-ai-${item.provider_id}`}
                      type="button"
                      disabled={testingProviderId !== null}
                      onClick={() => void onTestAiProvider(item.provider_id)}
                      className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-100 hover:border-emerald-500 disabled:opacity-40"
                    >
                      {isTesting ? "Testing…" : "Test Connection"}
                    </button>
                  ) : null}
                </div>
              </div>
            );
          };

          const orBadgeMeta = openrouterStatus
            ? statusMetaFor(openrouterStatus)
            : {
                label: "Env Var Not Set",
                cls: "border-slate-700 bg-slate-900 text-slate-400",
              };
          const orTesting =
            testingProviderId === "all" || testingProviderId === "openrouter";

          return (
            <>
              {/* SINGLE UNIFIED OPENROUTER CARD */}
              <div
                id="ai-card-openrouter"
                className="space-y-4 rounded-xl border border-slate-800 bg-slate-950/75 p-4 text-xs"
              >
                {/* CONNECTION HEADER */}
                <div className="space-y-2 border-b border-slate-800/80 pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-slate-100">OpenRouter</span>
                      <span
                        className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                          openrouterStatus?.env_var_present
                            ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                            : "border-slate-700 bg-slate-900 text-slate-400"
                        }`}
                      >
                        OPENROUTER_API_KEY: {openrouterStatus?.env_var_present ? "SET" : "NOT SET"}
                      </span>
                      {openRouterCatalog?.source === "live_catalog" ? (
                        <span className="rounded border border-sky-500/40 bg-sky-500/10 px-1.5 py-0.5 font-mono text-[10px] text-sky-200">
                          Live catalog
                        </span>
                      ) : null}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        data-testid="ai-status-openrouter"
                        className={`rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-semibold ${orBadgeMeta.cls}`}
                      >
                        {orBadgeMeta.label}
                      </span>
                      {onTestAiProvider ? (
                        <button
                          id="btn-test-ai-openrouter"
                          type="button"
                          disabled={testingProviderId !== null}
                          onClick={() => void onTestAiProvider("openrouter")}
                          className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1 text-[11px] font-medium text-slate-100 hover:border-emerald-500 disabled:opacity-40"
                        >
                          {orTesting ? "Testing…" : "Test Connection"}
                        </button>
                      ) : null}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                    <span>
                      {openrouterStatus?.status_detail ??
                        "Set OPENROUTER_API_KEY on the server to enable live models."}
                    </span>
                    {openrouterStatus?.last_tested_at_utc ? (
                      <span className="shrink-0 font-mono text-[10px] text-slate-500">
                        Tested{" "}
                        {new Date(openrouterStatus.last_tested_at_utc).toLocaleTimeString([], {
                          hour: "2-digit",
                          minute: "2-digit",
                          second: "2-digit",
                        })}
                      </span>
                    ) : null}
                  </div>
                </div>

                {/* SYSTEM 1 & SYSTEM 2 MODEL PICKERS INSIDE THE SAME CARD */}
                <fieldset
                  disabled={!configUnlocked}
                  className={`m-0 grid grid-cols-1 gap-3 border-0 p-0 sm:grid-cols-2 ${
                    configUnlocked ? "opacity-100" : "opacity-65"
                  }`}
                >
                  {/* SYSTEM 1 — DECISION ENGINE */}
                  <div
                    id="ai-system1-card"
                    className={`space-y-2 rounded-lg border p-3 ${
                      system1On
                        ? "border-emerald-500/45 bg-emerald-500/5"
                        : "border-slate-800 bg-slate-950/60"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="font-semibold text-slate-100">
                          System 1 · Decision Engine
                        </div>
                        <div className="text-[11px] text-slate-400">Fast trap &amp; regime filter</div>
                      </div>
                      <span
                        data-testid="ai-system1-status"
                        className={`shrink-0 rounded-full border px-2 py-0.5 font-mono text-[10px] font-bold ${
                          system1On
                            ? "border-emerald-400/50 bg-emerald-500/20 text-emerald-200"
                            : "border-slate-700 bg-slate-900 text-slate-400"
                        }`}
                      >
                        {system1On ? "ON" : "OFF"}
                      </span>
                    </div>
                    <label htmlFor="cfg-system1-select" className="sr-only">
                      System 1 Decision Engine model
                    </label>
                    <select
                      id="cfg-system1-select"
                      value={s1Value}
                      onChange={(ev) => {
                        const [prov, ...rest] = ev.target.value.split("::");
                        const mod = rest.join("::");
                        void onUpdateLlmRoute?.("triage", prov as LLMProviderName, mod);
                      }}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 font-mono text-[11px] text-slate-100"
                    >
                      <option value="mock::mock/rockson-triage-v1">
                        Off — Built-In Math (0 tokens)
                      </option>
                      {s1Options.map((m) => (
                        <option key={m.model_id} value={`openrouter::${m.model_id}`}>
                          {m.display_name}
                        </option>
                      ))}
                      {system1Provider === "openrouter" &&
                      !s1Options.some((m) => m.model_id === system1Model) ? (
                        <option value={s1Value}>{system1Model} (saved)</option>
                      ) : null}
                      {system1Provider !== "openrouter" && system1Provider !== "mock" ? (
                        <option value={s1Value}>
                          Direct {system1Provider} — {system1Model}
                        </option>
                      ) : null}
                    </select>
                  </div>

                  {/* SYSTEM 2 — CRITIQUE & VISION LLM */}
                  <div
                    id="ai-system2-card"
                    className={`space-y-2 rounded-lg border p-3 ${
                      system2On
                        ? "border-emerald-500/45 bg-emerald-500/5"
                        : "border-slate-800 bg-slate-950/60"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="font-semibold text-slate-100">
                          System 2 · Critique &amp; Vision LLM
                        </div>
                        <div className="text-[11px] text-slate-400">Bear-case &amp; chart check</div>
                      </div>
                      <span
                        data-testid="ai-system2-status"
                        className={`shrink-0 rounded-full border px-2 py-0.5 font-mono text-[10px] font-bold ${
                          system2On
                            ? "border-emerald-400/50 bg-emerald-500/20 text-emerald-200"
                            : "border-slate-700 bg-slate-900 text-slate-400"
                        }`}
                      >
                        {system2On ? "ON" : "OFF"}
                      </span>
                    </div>
                    <label htmlFor="cfg-system2-select" className="sr-only">
                      System 2 Critique and Vision LLM
                    </label>
                    <select
                      id="cfg-system2-select"
                      value={s2Value}
                      onChange={(ev) => {
                        const [prov, ...rest] = ev.target.value.split("::");
                        const mod = rest.join("::");
                        void onUpdateLlmRoute?.("chart_vision", prov as LLMProviderName, mod);
                      }}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 font-mono text-[11px] text-slate-100"
                    >
                      <option value="mock::mock/rockson-vision-v1">
                        Off — Built-In Rules (0 tokens)
                      </option>
                      {s2Options.map((m) => (
                        <option key={m.model_id} value={`openrouter::${m.model_id}`}>
                          {m.display_name}
                        </option>
                      ))}
                      {system2Provider === "openrouter" &&
                      !s2Options.some((m) => m.model_id === system2Model) ? (
                        <option value={s2Value}>{system2Model} (saved)</option>
                      ) : null}
                      {system2Provider !== "openrouter" && system2Provider !== "mock" ? (
                        <option value={s2Value}>
                          Direct {system2Provider} — {system2Model}
                        </option>
                      ) : null}
                    </select>
                  </div>
                </fieldset>

                {/* QUIET FOOTER NOTE + COLLAPSED DIRECT PROVIDERS */}
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-2.5 text-[11px] text-slate-400">
                  <span>Falls back to built-in math (0 tokens) when Off or disconnected.</span>
                  <button
                    id="btn-toggle-advanced-ai"
                    type="button"
                    onClick={() => setAdvancedAiOpen((prev) => !prev)}
                    className="font-medium text-slate-300 underline decoration-slate-700 underline-offset-4 hover:text-slate-100"
                  >
                    {advancedAiOpen ? "Hide other providers" : "Other providers"}
                  </button>
                </div>
              </div>

              {/* COLLAPSED DIRECT PROVIDERS & RAW ROUTES */}
              {advancedAiOpen ? (
                <div
                  id="ai-advanced-panel"
                  className="space-y-4 rounded-xl border border-slate-800/80 bg-slate-950/50 p-4 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-slate-400">
                      Direct keys bypass OpenRouter (Gemini, Anthropic, OpenAI, or local Ollama).
                    </span>
                    {onTestAllAiProviders ? (
                      <button
                        id="btn-test-all-ai"
                        type="button"
                        disabled={testingProviderId !== null}
                        onClick={() => void onTestAllAiProviders()}
                        className="shrink-0 rounded-lg border border-sky-500/70 bg-sky-500/15 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-500/25 disabled:opacity-40"
                      >
                        {testingProviderId === "all" ? "Testing All…" : "Test All Providers"}
                      </button>
                    ) : null}
                  </div>

                  {directStatuses.length > 0 ? (
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      {directStatuses.map((item) => renderDirectCard(item))}
                    </div>
                  ) : null}

                  <fieldset
                    disabled={!configUnlocked}
                    className={`m-0 space-y-3 border-t border-slate-800 pt-3 ${
                      configUnlocked ? "opacity-100" : "opacity-65"
                    }`}
                  >
                    <legend className="mb-1 text-xs font-medium text-slate-300">
                      Raw Task Routing {configUnlocked ? "" : "(Unlock to edit)"}
                    </legend>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                      {(["triage", "chart_vision", "eod_review"] as const).map((task) => {
                        const current =
                          llmRoutes.find((r) => r.task_type === task)?.provider ?? "mock";
                        const label =
                          task === "triage"
                            ? "Stage 1 Triage"
                            : task === "chart_vision"
                              ? "Stage 2 Chart Vision"
                              : "EOD Review";
                        return (
                          <div key={task}>
                            <label
                              htmlFor={`cfg-route-${task}`}
                              className="mb-1 block font-medium text-slate-400"
                            >
                              {label}
                            </label>
                            <select
                              id={`cfg-route-${task}`}
                              value={current}
                              onChange={(ev) =>
                                void onUpdateLlmRoute?.(task, ev.target.value as LLMProviderName)
                              }
                              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
                            >
                              <option value="mock">mock</option>
                              <option value="openrouter">openrouter</option>
                              <option value="gemini">gemini</option>
                              <option value="anthropic">anthropic</option>
                              <option value="openai">openai</option>
                              <option value="ollama">ollama</option>
                            </select>
                          </div>
                        );
                      })}
                    </div>
                  </fieldset>
                </div>
              ) : null}
            </>
          );
        })()}

        {(() => {
          const bridge = marketDataStatus?.bridge;
          const directConnected = Boolean(
            marketDataStatus?.direct_ibkr_connected || ibkrStatus?.connected
          );
          const directMasked =
            marketDataStatus?.direct_ibkr_account_masked ??
            ibkrStatus?.account_id_masked ??
            "unconfigured";
          const bridgeConnected = Boolean(bridge?.connected);
          const targetOrigin = getApiBaseOrigin();
          const bridgeCommand = [
            `./fastpath ibkr-bridge`,
            `--target ${targetOrigin}`,
            `--symbol ${symbol}`,
            `--timeframe ${timeframe}`,
            `--host ${feedDraft.ibkr_host}`,
            `--port ${feedDraft.ibkr_port}`,
            `--client-id ${feedDraft.ibkr_client_id}`,
            `--interval ${feedDraft.poll_interval_sec}`,
          ].join(" ");

          const activeBadgeText =
            feedDraft.source_mode === "ibkr_local_bridge"
              ? bridgeConnected
                ? `Bridge Connected (${bridge?.account_id_masked ?? "DU***"} · port ${bridge?.port ?? feedDraft.ibkr_port})`
                : `Bridge Waiting (local TWS/Gateway port ${feedDraft.ibkr_port})`
              : directConnected
                ? `Connected (${directMasked} · transmit=False)`
                : `Disconnected (local TWS port ${ibkrStatus?.port ?? feedDraft.ibkr_port})`;

          const handleSaveFeed = async () => {
            if (!onUpdateMarketDataConfig) return;
            if (feedDraft.ibkr_port === 7496 || feedDraft.ibkr_port === 4001) {
              setFeedMessage({
                text: `Port ${feedDraft.ibkr_port} is a live IBKR port and is permanently blocked. Use 7497 or 4002.`,
                isError: true,
              });
              return;
            }
            setIsSavingFeed(true);
            setFeedMessage(null);
            try {
              await onUpdateMarketDataConfig(feedDraft);
              setFeedMessage({ text: "Market data settings saved.", isError: false });
            } catch (err) {
              setFeedMessage({
                text: err instanceof Error ? err.message : "Failed to save market data settings.",
                isError: true,
              });
            } finally {
              setIsSavingFeed(false);
            }
          };

          const handleConnectDirect = async () => {
            if (!onConnectDirectIbkr) return;
            if (!directAccountInput.trim().toUpperCase().startsWith("DU")) {
              setFeedMessage({
                text: "Paper account ID must start with 'DU...' (live accounts are hard-blocked).",
                isError: true,
              });
              return;
            }
            setIsSavingFeed(true);
            setFeedMessage(null);
            try {
              await onConnectDirectIbkr({
                account_id: directAccountInput.trim().toUpperCase(),
                host: feedDraft.ibkr_host,
                port: feedDraft.ibkr_port,
                client_id: feedDraft.ibkr_client_id,
              });
              setFeedMessage({
                text: "Connected to local IBKR Paper (transmit=False).",
                isError: false,
              });
            } catch (err) {
              setFeedMessage({
                text: err instanceof Error ? err.message : "Direct IBKR connect failed.",
                isError: true,
              });
            } finally {
              setIsSavingFeed(false);
            }
          };

          const handleDisconnectDirect = async () => {
            if (!onDisconnectDirectIbkr) return;
            setIsSavingFeed(true);
            setFeedMessage(null);
            try {
              await onDisconnectDirectIbkr();
              setFeedMessage({ text: "Disconnected local IBKR Paper.", isError: false });
            } catch (err) {
              setFeedMessage({
                text: err instanceof Error ? err.message : "Disconnect failed.",
                isError: true,
              });
            } finally {
              setIsSavingFeed(false);
            }
          };

          const handlePollDirect = async () => {
            if (!onPollDirectIbkr) return;
            setIsSavingFeed(true);
            setFeedMessage(null);
            try {
              await onPollDirectIbkr();
              setFeedMessage({ text: "Polled closed bars from IBKR Paper.", isError: false });
            } catch (err) {
              setFeedMessage({
                text: err instanceof Error ? err.message : "Poll failed.",
                isError: true,
              });
            } finally {
              setIsSavingFeed(false);
            }
          };

          const handleCopyCommand = () => {
            if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
              navigator.clipboard.writeText(bridgeCommand).catch(() => undefined);
            }
            setCopiedBridgeCmd(true);
            window.setTimeout(() => setCopiedBridgeCmd(false), 1600);
          };

          return (
            <div
              id="cfg-market-data-section"
              className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/70 p-4 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-slate-100">
                    Market Data &amp; Broker Feed
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    Paper-only (`DU...` accounts). Live IBKR ports 7496 / 4001 are permanently
                    blocked.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span
                    id="cfg-ibkr-status"
                    className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-semibold ${
                      bridgeConnected || directConnected
                        ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-200"
                        : "border-slate-700 bg-slate-900 text-slate-300"
                    }`}
                  >
                    {activeBadgeText}
                  </span>
                  {onRefreshMarketDataStatus ? (
                    <button
                      id="btn-refresh-market-data"
                      type="button"
                      onClick={() => void onRefreshMarketDataStatus()}
                      className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:border-sky-400 hover:text-sky-200"
                    >
                      Refresh
                    </button>
                  ) : null}
                </div>
              </div>

              <fieldset
                disabled={!configUnlocked}
                className={`m-0 space-y-3 border-0 p-0 ${
                  configUnlocked ? "opacity-100" : "opacity-65"
                }`}
              >
                <legend className="sr-only">Market data source and IBKR paper settings</legend>
                <div>
                  <label
                    htmlFor="cfg-data-source-mode"
                    className="mb-1 block text-[11px] font-medium text-slate-300"
                  >
                    Data Source Mode
                  </label>
                  <select
                    id="cfg-data-source-mode"
                    value={feedDraft.source_mode}
                    onChange={(ev) =>
                      setFeedDraft((prev) => ({
                        ...prev,
                        source_mode: ev.target.value as MarketDataSourceMode,
                      }))
                    }
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                  >
                    <option value="replay_fixtures">Replay Fixtures (Offline Sandbox)</option>
                    <option value="ibkr_local_bridge">
                      IBKR Paper · Local Bridge (Cloud-First)
                    </option>
                    <option value="ibkr_direct_local">IBKR Paper · Direct Local TWS</option>
                  </select>
                </div>

                {feedDraft.source_mode !== "replay_fixtures" ? (
                  <>
                    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                      <div>
                        <label
                          htmlFor="cfg-ibkr-host"
                          className="mb-1 block text-[11px] font-medium text-slate-400"
                        >
                          IBKR Host
                        </label>
                        <input
                          id="cfg-ibkr-host"
                          type="text"
                          value={feedDraft.ibkr_host}
                          onChange={(ev) =>
                            setFeedDraft((prev) => ({ ...prev, ibkr_host: ev.target.value }))
                          }
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="cfg-ibkr-port"
                          className="mb-1 block text-[11px] font-medium text-slate-400"
                        >
                          Paper Port
                        </label>
                        <input
                          id="cfg-ibkr-port"
                          type="number"
                          value={feedDraft.ibkr_port}
                          onChange={(ev) =>
                            setFeedDraft((prev) => ({
                              ...prev,
                              ibkr_port: Number(ev.target.value) || 7497,
                            }))
                          }
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="cfg-ibkr-client-id"
                          className="mb-1 block text-[11px] font-medium text-slate-400"
                        >
                          Client ID
                        </label>
                        <input
                          id="cfg-ibkr-client-id"
                          type="number"
                          min={1}
                          max={9999}
                          value={feedDraft.ibkr_client_id}
                          onChange={(ev) =>
                            setFeedDraft((prev) => ({
                              ...prev,
                              ibkr_client_id: Math.max(1, Number(ev.target.value) || 41),
                            }))
                          }
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                        />
                      </div>
                      <div>
                        <label
                          htmlFor="cfg-ibkr-poll-interval"
                          className="mb-1 block text-[11px] font-medium text-slate-400"
                        >
                          Poll Interval (s)
                        </label>
                        <input
                          id="cfg-ibkr-poll-interval"
                          type="number"
                          min={5}
                          max={300}
                          value={feedDraft.poll_interval_sec}
                          onChange={(ev) =>
                            setFeedDraft((prev) => ({
                              ...prev,
                              poll_interval_sec: Math.min(
                                300,
                                Math.max(5, Number(ev.target.value) || 15)
                              ),
                            }))
                          }
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                        />
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 text-[11px]">
                      <span className="text-slate-400">Quick port:</span>
                      <button
                        id="btn-port-tws-paper"
                        type="button"
                        onClick={() => setFeedDraft((prev) => ({ ...prev, ibkr_port: 7497 }))}
                        className={`rounded border px-2 py-0.5 font-mono ${
                          feedDraft.ibkr_port === 7497
                            ? "border-sky-400/70 bg-sky-500/20 text-sky-200"
                            : "border-slate-700 bg-slate-900 text-slate-300"
                        }`}
                      >
                        7497 TWS Paper
                      </button>
                      <button
                        id="btn-port-gateway-paper"
                        type="button"
                        onClick={() => setFeedDraft((prev) => ({ ...prev, ibkr_port: 4002 }))}
                        className={`rounded border px-2 py-0.5 font-mono ${
                          feedDraft.ibkr_port === 4002
                            ? "border-sky-400/70 bg-sky-500/20 text-sky-200"
                            : "border-slate-700 bg-slate-900 text-slate-300"
                        }`}
                      >
                        4002 Gateway Paper
                      </button>
                    </div>
                  </>
                ) : null}

                {onUpdateMarketDataConfig ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      id="btn-save-market-data"
                      type="button"
                      disabled={isSavingFeed}
                      onClick={() => void handleSaveFeed()}
                      className="rounded-lg border border-emerald-500/60 bg-emerald-500/20 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/30 disabled:opacity-40"
                    >
                      {isSavingFeed ? "Saving…" : "Save Feed Settings"}
                    </button>
                    {!configUnlocked ? (
                      <span className="text-[11px] text-slate-500">Unlock above to edit.</span>
                    ) : null}
                  </div>
                ) : null}
              </fieldset>

              {feedDraft.source_mode === "ibkr_local_bridge" ? (
                <div
                  id="cfg-bridge-command-box"
                  className="space-y-2.5 rounded-lg border border-slate-800 bg-[#070b14] p-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-slate-200">
                      Local Bridge Quick-Start (run beside TWS/Gateway Paper)
                    </span>
                    <button
                      id="btn-copy-bridge-cmd"
                      type="button"
                      onClick={handleCopyCommand}
                      className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-sky-200 hover:border-sky-400"
                    >
                      {copiedBridgeCmd ? "Copied!" : "Copy Command"}
                    </button>
                  </div>
                  <pre className="overflow-x-auto rounded border border-slate-800/80 bg-slate-950 p-2.5 font-mono text-[11px] text-emerald-200">
                    {`export IBKR_ACCOUNT_ID="DU1234567"\n${bridgeCommand}`}
                  </pre>
                  <div className="grid grid-cols-2 gap-2 text-[11px] text-slate-400 sm:grid-cols-4">
                    <div>
                      <span className="block text-slate-500">Bridge Auth Token</span>
                      <span className="font-mono text-slate-200">
                        {marketDataStatus?.config.bridge_token_configured
                          ? "FASTPATH_BRIDGE_TOKEN set"
                          : "Optional (unset)"}
                      </span>
                    </div>
                    <div>
                      <span className="block text-slate-500">Last Heartbeat</span>
                      <span className="font-mono text-slate-200">
                        {bridge?.last_heartbeat_utc
                          ? new Date(bridge.last_heartbeat_utc).toLocaleTimeString()
                          : "—"}
                      </span>
                    </div>
                    <div>
                      <span className="block text-slate-500">Last Closed Bar</span>
                      <span className="font-mono text-slate-200">
                        {bridge?.last_bar_timestamp_utc
                          ? `${bridge.last_symbol ?? symbol} ${new Date(
                              bridge.last_bar_timestamp_utc
                            ).toLocaleTimeString()}`
                          : "—"}
                      </span>
                    </div>
                    <div>
                      <span className="block text-slate-500">Bars Received</span>
                      <span className="font-mono text-slate-200">
                        {bridge?.bars_received_count ?? 0}
                      </span>
                    </div>
                  </div>
                  {bridge?.last_error ? (
                    <p className="font-mono text-[11px] text-rose-300">{bridge.last_error}</p>
                  ) : null}
                </div>
              ) : null}

              {feedDraft.source_mode === "ibkr_direct_local" ? (
                <div className="space-y-2.5 rounded-lg border border-slate-800 bg-[#070b14] p-3">
                  <div className="text-[11px] text-slate-400">
                    Use only when the FastPath backend itself runs on the same PC as TWS/Gateway
                    Paper. The `DU...` ID is kept in memory only and never saved to disk.
                  </div>
                  <div className="flex flex-wrap items-end gap-2">
                    <div className="min-w-[180px] flex-1">
                      <label
                        htmlFor="cfg-ibkr-account-input"
                        className="mb-1 block text-[11px] font-medium text-slate-300"
                      >
                        Paper Account ID (DU...)
                      </label>
                      <input
                        id="cfg-ibkr-account-input"
                        type="text"
                        placeholder="DU1234567"
                        value={directAccountInput}
                        onChange={(ev) => setDirectAccountInput(ev.target.value)}
                        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100"
                      />
                    </div>
                    <button
                      id="btn-connect-ibkr"
                      type="button"
                      disabled={isSavingFeed || !onConnectDirectIbkr}
                      onClick={() => void handleConnectDirect()}
                      className="rounded-lg border border-sky-500/70 bg-sky-500/20 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-500/30 disabled:opacity-40"
                    >
                      Connect TWS
                    </button>
                    <button
                      id="btn-disconnect-ibkr"
                      type="button"
                      disabled={isSavingFeed || !directConnected || !onDisconnectDirectIbkr}
                      onClick={() => void handleDisconnectDirect()}
                      className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-rose-400 hover:text-rose-200 disabled:opacity-40"
                    >
                      Disconnect
                    </button>
                    <button
                      id="btn-poll-ibkr-now"
                      type="button"
                      disabled={isSavingFeed || !directConnected || !onPollDirectIbkr}
                      onClick={() => void handlePollDirect()}
                      className="rounded-lg border border-emerald-500/60 bg-emerald-500/15 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-40"
                    >
                      Poll Closed Bars Now
                    </button>
                  </div>
                </div>
              ) : null}

              {feedMessage ? (
                <p
                  id="cfg-market-data-message"
                  className={`font-mono text-[11px] ${
                    feedMessage.isError ? "text-rose-300" : "text-emerald-300"
                  }`}
                >
                  {feedMessage.text}
                </p>
              ) : null}
            </div>
          );
        })()}
      </section>
    </div>
  );
}
