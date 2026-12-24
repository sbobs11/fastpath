import { useEffect, useState } from "react";
import { IBKRStatusResponse } from "../lib/apiClient";
import {
  AccountStage,
  AccountState,
  ClassicPatternId,
  ConflictResolutionPolicy,
  FuturesRootSymbol,
  PortfolioRoutingPolicy,
  RuleProfile,
  SessionPlaybookPreset,
  SetupGrade,
  SetupTimeframe,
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
  accounts?: AccountState[];
  routingPolicy?: PortfolioRoutingPolicy;
  onChangeSymbol: (symbol: FuturesRootSymbol) => void;
  onChangeTimeframe: (timeframe: SetupTimeframe) => void;
  onChangePattern: (patternId: ClassicPatternId) => void;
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
  onUpdateRoutingPolicy?: (policy: PortfolioRoutingPolicy) => Promise<void>;
}

const PATTERN_OPTIONS: ReadonlyArray<{ id: ClassicPatternId; label: string; hint: string }> = [
  { id: "orb_15m", label: "15m ORB Breakout", hint: "RVOL ≥ 1.3x · VWAP align" },
  { id: "vwap_reclaim", label: "VWAP Reclaim", hint: "RVOL ≥ 1.2x · Pullback cross" },
  { id: "bull_flag", label: "Bull Flag Continuation", hint: "RVOL ≥ 1.2x · Above VWAP" },
  { id: "opening_drive_bos", label: "Opening Drive BOS", hint: "First 15m · 25/38 or 50/76" },
  { id: "fair_price_reversion", label: "Fair Price Reversion", hint: "Session Anchor · 2×BOS >11 ET" },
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
  accounts = [],
  routingPolicy,
  onChangeSymbol,
  onChangeTimeframe,
  onChangePattern,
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
  onUpdateRoutingPolicy,
}: ConfigureViewProps) {
  const armedIds = activePatternIds && activePatternIds.length > 0 ? activePatternIds : [patternId];
  const [yamlOpen, setYamlOpen] = useState(false);
  const [yamlText, setYamlText] = useState(() => serializeRuleProfileYaml(activeProfile));
  const [isApplying, setIsApplying] = useState(false);
  const [apiEnvVar, setApiEnvVar] = useState("OPENROUTER_API_KEY");
  const [stage1Driver, setStage1Driver] = useState("jev_openrouter");
  const [stage2Driver, setStage2Driver] = useState("claude_sonnet");
  const [newAccLabel, setNewAccLabel] = useState("");
  const [newAccProfile, setNewAccProfile] = useState(activeProfile.profile_id);
  const [newAccStage, setNewAccStage] = useState<AccountStage>("EVAL_FRESH");

  useEffect(() => {
    setYamlText(serializeRuleProfileYaml(activeProfile));
  }, [activeProfile]);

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
      {/* SECTION 1: MARKET SCOPE, GRANULARITY & ALERTS */}
      <section className="space-y-5 rounded-xl border border-slate-800 bg-[#0c121e] p-6">
        <div>
          <h2 className="text-sm font-semibold text-slate-50">
            Market Scope, Granularity &amp; Alerts
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Futures root symbols have no options lettering. Active front month metadata:{" "}
            <span className="font-mono text-slate-200">Mar 2027 (H27)</span>.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 text-xs sm:grid-cols-2">
          <div>
            <label htmlFor="cfg-symbol" className="mb-1 block font-medium text-slate-400">
              Market / Root Symbol
            </label>
            <select
              id="cfg-symbol"
              value={symbol}
              onChange={(ev) => onChangeSymbol(ev.target.value as FuturesRootSymbol)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            >
              <option value="MNQ">MNQ — Micro Nasdaq ($2/pt)</option>
              <option value="NQ">NQ — E-mini Nasdaq ($20/pt · Auto-Micro)</option>
              <option value="MES">MES — Micro S&amp;P ($5/pt)</option>
              <option value="ES">ES — E-mini S&amp;P ($50/pt · Auto-Micro)</option>
            </select>
          </div>

          <div>
            <label htmlFor="cfg-granularity" className="mb-1 block font-medium text-slate-400">
              Scan Granularity (Bar Close)
            </label>
            <select
              id="cfg-granularity"
              value={timeframe}
              onChange={(ev) => onChangeTimeframe(ev.target.value as SetupTimeframe)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            >
              <option value="1m">1m candle close</option>
              <option value="5m">5m candle close</option>
              <option value="15m">15m candle close</option>
            </select>
          </div>

          <div>
            <label htmlFor="cfg-pattern" className="mb-1 block font-medium text-slate-400">
              Active Pattern Setup
            </label>
            <select
              id="cfg-pattern"
              value={patternId}
              onChange={(ev) => onChangePattern(ev.target.value as ClassicPatternId)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            >
              <option value="orb_15m">15m ORB Breakout</option>
              <option value="vwap_reclaim">VWAP Reclaim</option>
              <option value="bull_flag">Bull Flag Continuation</option>
              <option value="opening_drive_bos">Opening Drive BOS (25/38 · 50/76)</option>
              <option value="fair_price_reversion">Fair Price Anchor Reversion</option>
            </select>
          </div>

          <div>
            <label htmlFor="cfg-min-grade" className="mb-1 block font-medium text-slate-400">
              Minimum Alert Grade
            </label>
            <select
              id="cfg-min-grade"
              value={minGrade}
              onChange={(ev) => onChangeMinGrade(ev.target.value as SetupGrade)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="A+">A+ Only</option>
              <option value="A">A &amp; A+ (Recommended)</option>
              <option value="B+">B+ &amp; Above</option>
            </select>
          </div>

          <div className="flex flex-col justify-end">
            <button
              id="cfg-htf-toggle"
              type="button"
              aria-pressed={htfEnabled}
              onClick={onToggleHtf}
              className={`flex w-full items-center justify-between rounded-full border px-3.5 py-2 text-left text-xs font-medium ${
                htfEnabled
                  ? "border-emerald-500 bg-emerald-500/15 text-slate-100"
                  : "border-slate-700 bg-slate-950 text-slate-400"
              }`}
            >
              <span>Include 15m / 1h HTF Levels</span>
              <span className="font-mono">{htfEnabled ? "ON" : "OFF"}</span>
            </button>
          </div>
        </div>

        {/* Multi-Detector Session Playbook Selector */}
        <div
          id="cfg-playbook-panel"
          className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="font-semibold text-slate-100">
                Session Playbook (Multi-Detector Tracking)
              </div>
              <p className="mt-0.5 text-slate-400">
                Arm one or more Stage 0 detectors simultaneously (<span className="font-mono">0</span> extra LLM tokens).
                JJ Simon&apos;s session hands off naturally from Opening Drive (09:30–09:45 ET) to Fair Price Reversion.
              </p>
            </div>
            <span className="rounded-full border border-slate-700 bg-slate-900 px-2.5 py-0.5 font-mono text-[11px] text-slate-200">
              {armedIds.length} armed · {playbookPreset}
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
              All 5 Detectors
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
                  className={`flex cursor-pointer items-start gap-2.5 rounded-lg border px-3 py-2 ${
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
                    className="mt-0.5 accent-emerald-500"
                  />
                  <span className="space-y-0.5">
                    <span className="block font-medium text-slate-100">{opt.label}</span>
                    <span className="block font-mono text-[11px] text-slate-400">{opt.hint}</span>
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
                Opposing Signal Policy
              </label>
              <select
                id="cfg-conflict-policy"
                value={conflictPolicy}
                onChange={(ev) =>
                  onChangeConflictPolicy?.(ev.target.value as ConflictResolutionPolicy)
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
              >
                <option value="stand_aside">Stand aside on conflicting signals (Safest)</option>
                <option value="priority_order">Resolve by armed detector priority order</option>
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
                <span>Strict 09:30 ET Session Anchor Guard</span>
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

        <div className="flex flex-wrap items-center gap-2 border-t border-slate-800 pt-4">
          <button
            id="cfg-push-toggle"
            type="button"
            aria-pressed={pushEnabled}
            onClick={onTogglePush}
            className={`rounded-full border px-3.5 py-1.5 text-xs font-medium ${
              pushEnabled
                ? "border-emerald-500 bg-emerald-500/15 text-slate-100"
                : "border-slate-700 bg-slate-950 text-slate-400"
            }`}
          >
            Browser Push &amp; Chime: {pushEnabled ? "ON" : "OFF"}
          </button>
          <button
            id="cfg-slack-toggle"
            type="button"
            aria-pressed={slackEnabled}
            onClick={onToggleSlack}
            className={`rounded-full border px-3.5 py-1.5 text-xs font-medium ${
              slackEnabled
                ? "border-emerald-500 bg-emerald-500/15 text-slate-100"
                : "border-slate-700 bg-slate-950 text-slate-400"
            }`}
          >
            Slack Webhook: {slackEnabled ? "ON" : "OFF"}
          </button>
          <button
            id="cfg-cad-toggle"
            type="button"
            aria-pressed={showCad}
            onClick={onToggleCad}
            className={`rounded-full border px-3.5 py-1.5 font-mono text-xs font-medium ${
              showCad
                ? "border-emerald-500 bg-emerald-500/15 text-slate-100"
                : "border-slate-700 bg-slate-950 text-slate-400"
            }`}
          >
            Show ≈ CAD ({activeAccount.fx_usd_to_cad_display.toFixed(2)}):{" "}
            {showCad ? "ON" : "OFF"}
          </button>
        </div>
      </section>

      {/* SECTION 2: RULEPROFILE & LIVE ACCOUNT STAGE */}
      <section
        id="section-prop-rules"
        className="space-y-5 rounded-xl border border-slate-800 bg-[#0c121e] p-6"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-50">
              Account RuleProfile &amp; Live Stage
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Decoupled from <code className="text-emerald-300">TradeSetup</code> so V1 runs 1
              account and Phase 2 scales to N.
            </p>
          </div>
          <button
            id="btn-toggle-yaml"
            type="button"
            onClick={() => setYamlOpen((prev) => !prev)}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-emerald-500"
          >
            {yamlOpen ? "Hide YAML Editor" : "Import / Edit Raw Rule YAML"}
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
              <option value="PAPER_LEARNING">PAPER_LEARNING (Full 2.0R)</option>
              <option value="EVAL_FRESH">EVAL_FRESH (Full 2.0R)</option>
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

      {/* SECTION 2B: PHASE 2 MULTI-ACCOUNT PORTFOLIO & ANTI-CORRELATION GUARD */}
      <section
        id="section-multi-account"
        className="space-y-5 rounded-xl border border-slate-800 bg-[#0c121e] p-6"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-50">
              Multi-Account Portfolio &amp; Anti-Correlation Guard
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Fan 1 <code className="text-emerald-300">TradeSetup</code> across N prop accounts with
              stage-aware sizing and rotation queuing.
            </p>
          </div>
          {onSeedDemoPortfolio ? (
            <button
              id="btn-seed-portfolio"
              type="button"
              onClick={() => void onSeedDemoPortfolio()}
              className="rounded-lg border border-emerald-500/60 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20"
            >
              Load 4-Account Prop Portfolio
            </button>
          ) : null}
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

      {/* SECTION 3: AI PROVIDERS & PLATFORM ROUTING */}
      <section className="space-y-5 rounded-xl border border-slate-800 bg-[#0c121e] p-6">
        <div>
          <h2 className="text-sm font-semibold text-slate-50">
            AI Providers &amp; Platform Routing
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            References environment variable names only — raw API keys are never persisted.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 text-xs sm:grid-cols-2">
          <div>
            <label htmlFor="cfg-stage1-model" className="mb-1 block font-medium text-slate-400">
              Stage 1 Decision Model
            </label>
            <select
              id="cfg-stage1-model"
              value={stage1Driver}
              onChange={(ev) => setStage1Driver(ev.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="jev_openrouter">TypeSafe Jev 1.14 (OpenRouter)</option>
              <option value="neohorse_local">Local NeoHorse-Jev-4B (localhost)</option>
              <option value="flash_fallback">Gemini Flash-Lite Fallback</option>
            </select>
          </div>

          <div>
            <label htmlFor="cfg-stage2-model" className="mb-1 block font-medium text-slate-400">
              Stage 2 Bear Critique LLM
            </label>
            <select
              id="cfg-stage2-model"
              value={stage2Driver}
              onChange={(ev) => setStage2Driver(ev.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-100"
            >
              <option value="claude_sonnet">Claude Sonnet (OpenRouter)</option>
              <option value="gemini_pro">Gemini Pro</option>
              <option value="local_ollama">Local Ollama</option>
            </select>
          </div>

          <div className="sm:col-span-2">
            <label htmlFor="cfg-api-env" className="mb-1 block font-medium text-slate-400">
              API Key Env Var Name
            </label>
            <input
              id="cfg-api-env"
              type="text"
              value={apiEnvVar}
              onChange={(ev) => setApiEnvVar(ev.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-slate-100"
            />
          </div>

          <div
            id="cfg-ibkr-status"
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950 px-3.5 py-2.5 sm:col-span-2"
          >
            <span className="font-medium text-slate-300">IBKR Paper Bridge</span>
            <span
              className={`font-mono text-xs ${
                ibkrStatus?.connected ? "text-emerald-300" : "text-slate-400"
              }`}
            >
              {ibkrStatus?.connected
                ? `Connected (${ibkrStatus.account_id_masked} · transmit=False)`
                : `Disconnected (local TWS port ${ibkrStatus?.port ?? 7497})`}
            </span>
          </div>
        </div>
      </section>
    </div>
  );
}
