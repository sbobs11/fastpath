import { useEffect, useState } from "react";
import { MultiAccountMatrix } from "./MultiAccountMatrix";
import type { SimulationSummary } from "../App";
import { IBKRStatusResponse, WatchmanFixtureId } from "../lib/apiClient";
import { classifyCmeSession } from "../lib/marketSession";
import {
  AccountState,
  ClassicPatternId,
  FuturesRootSymbol,
  MarketDataStatusResponse,
  OHLCVBar,
  PortfolioRoutingPolicy,
  RuleProfile,
  SessionAnchorOverride,
  SessionContextTelemetry,
  SessionPlaybookPreset,
  SetupEvaluationEnvelope,
  SetupGrade,
  SetupTimeframe,
  TailoredOrderPlan,
} from "../types/contracts";

interface LiveWatchViewProps {
  symbol: FuturesRootSymbol;
  timeframe: SetupTimeframe;
  patternId: ClassicPatternId;
  activePatternIds?: ClassicPatternId[];
  playbookPreset?: SessionPlaybookPreset;
  sessionContext?: SessionContextTelemetry | null;
  anchorOverride?: SessionAnchorOverride | null;
  minGrade: SetupGrade;
  htfEnabled: boolean;
  pushEnabled: boolean;
  slackEnabled: boolean;
  isLive: boolean;
  isEvaluating: boolean;
  activeAccount: AccountState;
  activeProfile: RuleProfile;
  accounts?: AccountState[];
  routingPolicy?: PortfolioRoutingPolicy;
  envelope: SetupEvaluationEnvelope | null;
  inputBars: OHLCVBar[];
  heartbeatMessage: string;
  alertTimeEt: string;
  whyOpen: boolean;
  newsDriftActive?: boolean;
  simScope?: "scenario_detector" | "armed_playbook";
  lastSimSummary?: SimulationSummary | null;
  sandboxOpenNonce?: number;
  remainingValiditySec?: number;
  expiredUnlocked?: boolean;
  ibkrStatus?: IBKRStatusResponse | null;
  marketDataStatus?: MarketDataStatusResponse | null;
  ibkrStageMessage?: string | null;
  onTogglePause: () => void;
  onToggleWhy: () => void;
  onToggleNewsDrift?: () => void;
  onChangeSimScope?: (scope: "scenario_detector" | "armed_playbook") => void;
  onSeedDemoPortfolio?: () => void;
  onResetSingleAccount?: () => void;
  onLaunchFourAccountMatrixDemo?: (fixtureId?: WatchmanFixtureId) => void;
  onApplyAnchorOverride?: (override: SessionAnchorOverride) => void;
  onClearAnchorOverride?: () => void;
  onSimulateLateStart?: () => void;
  onUnlockExpired?: () => void;
  onBackToWatch: () => void;
  onOpenProof: (proofId: string) => void;
  onOpenConfig: () => void;
  onEvaluateFixture: (fixtureId: WatchmanFixtureId) => void;
  onLogOutcome: (kind: "WIN" | "LOSS" | "SKIP", planOverride?: TailoredOrderPlan) => void;
  onCloseActivePosition?: (kind: "WIN" | "LOSS") => void;
  onMarkTaken?: (planOverride?: TailoredOrderPlan) => void;
  onStageIbkr?: (planOverride?: TailoredOrderPlan) => void;
}

function fmtMoney(
  val: number,
  showSign: boolean,
  showCad: boolean,
  fxRate: number
): string {
  const abs = Math.abs(val);
  const sign = val < 0 ? "-" : showSign && val > 0 ? "+" : "";
  const usd = `${sign}$${abs.toLocaleString("en-US", {
    minimumFractionDigits: abs % 1 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  })}`;
  if (!showCad) {
    return usd;
  }
  const cad = Math.round(abs * fxRate).toLocaleString("en-US");
  return `${usd} (≈ ${sign}CA$${cad})`;
}

function SparkCandleStrip({
  bars,
  entry,
  stop,
  target,
  appliedR,
  orbHigh,
  orbLow,
}: {
  bars: OHLCVBar[];
  entry: number;
  stop: number;
  target: number;
  appliedR: number;
  orbHigh: number;
  orbLow: number;
}) {
  const width = 560;
  const height = 150;
  const padLeft = 10;
  const padRight = 136;
  const padTop = 14;
  const padBottom = 22;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const prices = [stop, target, orbLow, orbHigh];
  for (const bar of bars) {
    prices.push(bar.high, bar.low);
  }
  let minP = Math.min(...prices);
  let maxP = Math.max(...prices);
  const padP = (maxP - minP) * 0.08 || 2;
  minP -= padP;
  maxP += padP;
  const yOf = (p: number) => padTop + ((maxP - p) / (maxP - minP)) * plotH;

  const step = plotW / Math.max(1, bars.length);
  const vwapPoints: string[] = [];
  let vwapNum = 0;
  let vwapDen = 0;
  bars.forEach((b, idx) => {
    vwapNum += ((b.high + b.low + b.close) / 3) * b.volume;
    vwapDen += b.volume;
    const vwap = vwapDen > 0 ? vwapNum / vwapDen : b.close;
    vwapPoints.push(`${(padLeft + idx * step + step * 0.5).toFixed(1)},${yOf(vwap).toFixed(1)}`);
  });

  const orbTop = yOf(orbHigh);
  const orbHeight = Math.max(4, yOf(orbLow) - orbTop);
  const levels = [
    { label: `+${appliedR.toFixed(1)}R ${target.toFixed(2)}`, price: target, color: "#10b981" },
    { label: `Buy ${entry.toFixed(2)}`, price: entry, color: "#60a5fa" },
    { label: `Stop ${stop.toFixed(2)}`, price: stop, color: "#f43f5e" },
  ];

  return (
    <div className="w-full overflow-x-auto">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="block h-auto w-full min-w-[440px]"
        role="img"
        aria-label="Minimalist 5m candlestick setup strip with entry, stop, and target levels"
      >
        <rect
          x={padLeft + 2}
          y={orbTop}
          width={Math.max(10, step * Math.min(3, bars.length) - 6)}
          height={orbHeight}
          fill="#3b82f6"
          fillOpacity={0.09}
          stroke="#60a5fa"
          strokeOpacity={0.4}
          strokeDasharray="3 3"
          rx={2}
        />
        <polyline
          fill="none"
          stroke="#38bdf8"
          strokeWidth={1.6}
          strokeOpacity={0.85}
          points={vwapPoints.join(" ")}
        />
        {bars.map((b, idx) => {
          const cx = padLeft + idx * step + step * 0.5;
          const color = b.close >= b.open ? "#10b981" : "#f43f5e";
          const yO = yOf(b.open);
          const yC = yOf(b.close);
          const bodyTop = Math.min(yO, yC);
          const bodyH = Math.max(3, Math.abs(yO - yC));
          const barW = Math.min(18, step * 0.5);
          return (
            <g key={b.timestamp_utc}>
              <line
                x1={cx}
                y1={yOf(b.high)}
                x2={cx}
                y2={yOf(b.low)}
                stroke={color}
                strokeWidth={1.5}
              />
              <rect
                x={cx - barW / 2}
                y={bodyTop}
                width={barW}
                height={bodyH}
                fill={color}
                rx={1}
              />
            </g>
          );
        })}
        {levels.map((lvl) => {
          const y = yOf(lvl.price);
          return (
            <g key={lvl.label}>
              <line
                x1={padLeft}
                y1={y}
                x2={width - padRight}
                y2={y}
                stroke={lvl.color}
                strokeWidth={1.3}
                strokeDasharray="4 3"
              />
              <text
                x={width - padRight + 8}
                y={y + 4}
                fontSize={12}
                fontFamily="monospace"
                fill={lvl.color}
              >
                {lvl.label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function LiveWatchView({
  symbol,
  timeframe,
  patternId,
  activePatternIds,
  playbookPreset = "single_custom",
  sessionContext = null,
  anchorOverride = null,
  minGrade,
  htfEnabled,
  pushEnabled,
  slackEnabled,
  isLive,
  isEvaluating,
  activeAccount,
  activeProfile,
  accounts = [],
  routingPolicy,
  envelope,
  inputBars,
  heartbeatMessage,
  alertTimeEt,
  whyOpen,
  newsDriftActive = false,
  simScope = "scenario_detector",
  lastSimSummary = null,
  sandboxOpenNonce = 0,
  remainingValiditySec = 180,
  expiredUnlocked = false,
  ibkrStatus,
  marketDataStatus,
  ibkrStageMessage,
  onTogglePause,
  onToggleWhy,
  onToggleNewsDrift,
  onChangeSimScope,
  onSeedDemoPortfolio,
  onResetSingleAccount,
  onLaunchFourAccountMatrixDemo,
  onApplyAnchorOverride,
  onClearAnchorOverride,
  onSimulateLateStart,
  onUnlockExpired,
  onBackToWatch,
  onOpenProof,
  onOpenConfig,
  onEvaluateFixture,
  onLogOutcome,
  onCloseActivePosition,
  onMarkTaken,
  onStageIbkr,
}: LiveWatchViewProps) {
  const [sessionInfo, setSessionInfo] = useState(() => classifyCmeSession());
  const [copied, setCopied] = useState(false);
  const [copiedField, setCopiedField] = useState<string | null>(null);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [sandboxOpen, setSandboxOpen] = useState(false);
  const [anchorDrawerOpen, setAnchorDrawerOpen] = useState(false);
  const [ovFairPrice, setOvFairPrice] = useState(
    anchorOverride?.fair_price_anchor != null ? String(anchorOverride.fair_price_anchor) : ""
  );
  const [ovOpenRange, setOvOpenRange] = useState(
    anchorOverride?.opening_candle_range_pts != null
      ? String(anchorOverride.opening_candle_range_pts)
      : ""
  );
  const [ovOrbLow, setOvOrbLow] = useState(
    anchorOverride?.orb_15m_low != null ? String(anchorOverride.orb_15m_low) : ""
  );
  const [ovOrbHigh, setOvOrbHigh] = useState(
    anchorOverride?.orb_15m_high != null ? String(anchorOverride.orb_15m_high) : ""
  );
  const armedIds = activePatternIds && activePatternIds.length > 0 ? activePatternIds : [patternId];
  const enabledAccounts = accounts.filter((a) => a.enabled_for_scanning);
  const isMultiAccountActive =
    routingPolicy?.mode === "multi_account_tailored" && enabledAccounts.length >= 2;

  useEffect(() => {
    const timer = window.setInterval(() => {
      setSessionInfo(classifyCmeSession());
    }, 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (sessionContext?.anchor_status === "SESSION_ANCHOR_MISSING") {
      setDetailsOpen(true);
      setAnchorDrawerOpen(true);
    }
  }, [sessionContext?.anchor_status]);

  useEffect(() => {
    if (sandboxOpenNonce > 0) {
      setSandboxOpen(true);
    }
  }, [sandboxOpenNonce]);

  const periodMin = Number(timeframe.replace("m", "")) || 5;
  const periodSec = periodMin * 60;
  const elapsed = (sessionInfo.etMinute % periodMin) * 60 + sessionInfo.etSecond;
  const remaining = periodSec - elapsed === periodSec ? 0 : periodSec - elapsed;
  const rm = Math.floor(remaining / 60);
  const rs = remaining % 60;
  const progressPct = Math.max(2, Math.min(100, (elapsed / periodSec) * 100));
  const pad2 = (n: number) => (n < 10 ? `0${n}` : `${n}`);

  const remainingDaily = Math.round(
    activeProfile.max_daily_loss_usd + activeAccount.realized_daily_pnl_usd
  );
  const isLocked =
    remainingDaily <= 0 || activeAccount.distance_to_drawdown_floor_usd <= 0;

  const plan = envelope?.account_plans[0] ?? null;
  const setup = envelope?.setup ?? null;
  const showCad = activeAccount.display_currency === "USD_WITH_CAD";
  const fx = activeAccount.fx_usd_to_cad_display;
  const actionable =
    plan !== null &&
    (plan.routing_decision === "EXECUTE_MANUAL" ||
      plan.routing_decision === "DOWNSIZED_FOR_STATE") &&
    plan.recommended_contracts >= 1;
  const isExpiredLocked = remainingValiditySec <= 0 && !expiredUnlocked;
  const vm = Math.floor(Math.max(0, remainingValiditySec) / 60);
  const vs = Math.max(0, remainingValiditySec) % 60;

  const alertChannels: string[] = [];
  if (pushEnabled) alertChannels.push("Browser Push & Chime");
  if (slackEnabled) alertChannels.push("Slack Webhook");

  const copyBare = (field: string, value: number) => {
    const bare = value.toFixed(2);
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(bare).catch(() => undefined);
    }
    setCopiedField(field);
    window.setTimeout(() => setCopiedField(null), 1400);
  };

  const handleCopy = () => {
    if (!plan || !actionable) return;
    const isAtmPlatform =
      plan.platform_target === "topstepx" ||
      plan.platform_target === "tradovate" ||
      plan.platform_target === "ninjatrader";
    const bracketText = isAtmPlatform
      ? `ATM ${plan.stop_ticks}t/${plan.target_ticks}t`
      : `Stop ${plan.stop_loss_price.toFixed(2)} (-${plan.stop_ticks}t) | Target ${plan.take_profit_price.toFixed(2)} (+${plan.target_ticks}t)`;
    const text = `[${plan.platform_target.toUpperCase()}] ${
      setup?.direction === "short" ? "SELL" : "BUY"
    } ${plan.recommended_contracts} ${plan.execution_symbol} (${plan.contract_tier}) @ ${plan.entry_price.toFixed(
      2
    )} | ${bracketText}`;
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(text).catch(() => undefined);
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  const watchState = isLocked ? "locked" : isLive ? "armed" : "paused";
  const perimeterClass = isLocked
    ? "border-2 border-rose-500/75 bg-[#140b12] shadow-[0_0_28px_-8px_rgba(244,63,94,0.35)]"
    : isLive
      ? "border-2 border-emerald-500/75 bg-[#0b1320] shadow-[0_0_32px_-8px_rgba(16,185,129,0.4)] ring-1 ring-emerald-400/20"
      : "border-2 border-dashed border-amber-500/60 bg-slate-950/95";

  const bannerClass = isLocked
    ? "border-rose-500/40 bg-rose-500/15 text-rose-200"
    : isLive
      ? "border-emerald-500/35 bg-emerald-500/12 text-emerald-200"
      : "border-amber-500/35 bg-amber-500/10 text-amber-200";

  const sessionPillClass =
    sessionInfo.tone === "emerald"
      ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-200"
      : sessionInfo.tone === "sky"
        ? "border-sky-500/50 bg-sky-500/15 text-sky-200"
        : sessionInfo.tone === "rose"
          ? "border-rose-500/50 bg-rose-500/15 text-rose-200"
          : "border-amber-500/50 bg-amber-500/15 text-amber-200";

  const countdownText = isLocked
    ? "Locked for session"
    : !isLive
      ? "Live monitoring paused"
      : !sessionInfo.isMarketOpen && sessionInfo.countdownLabel
        ? sessionInfo.countdownLabel
        : `Next ${timeframe} close in ${pad2(rm)}:${pad2(rs)}`;

  return (
    <div id="view-live" className="space-y-4">
      <div
        id="live-watch-perimeter"
        data-watch-state={watchState}
        className={`overflow-hidden rounded-2xl transition-all duration-200 ${perimeterClass}`}
      >
        {/* TOP PERIMETER STATUS BANNER */}
        <div
          id="live-armed-banner"
          className={`flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2.5 sm:px-6 ${bannerClass}`}
        >
          <div className="flex flex-wrap items-center gap-2.5">
            <span
              className={`inline-block h-2.5 w-2.5 rounded-full ${
                isLocked
                  ? "bg-rose-400"
                  : isLive
                    ? "animate-pulse bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.9)]"
                    : "bg-amber-400"
              }`}
              aria-hidden="true"
            />
            <span className="font-mono text-xs font-bold tracking-wide uppercase">
              {isLocked
                ? "LOCKED · RISK GUARDRAIL REACHED"
                : isLive
                  ? "ARMED · MONITORING BAR CLOSES"
                  : "DISARMED · PAUSED — NO ALERTS WILL FIRE"}
            </span>
            <span
              id="live-mode-tag"
              className={`rounded-full border px-2 py-0.5 font-mono text-[11px] font-semibold ${
                isLocked
                  ? "border-rose-400/50 bg-rose-500/20 text-rose-100"
                  : isLive
                    ? "border-emerald-400/50 bg-emerald-500/20 text-emerald-100"
                    : "border-amber-400/50 bg-amber-500/20 text-amber-100"
              }`}
            >
              {isLocked ? "Locked" : isLive ? "Armed" : "Disarmed"}
            </span>
          </div>

          <button
            id="btn-pause-resume"
            type="button"
            disabled={isLocked}
            onClick={onTogglePause}
            className={`shrink-0 rounded-lg border px-3.5 py-1.5 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
              isLocked
                ? "border-rose-500/40 bg-slate-950/60 text-rose-200"
                : isLive
                  ? "border-slate-700 bg-slate-950/80 text-slate-100 hover:border-amber-400 hover:text-amber-200"
                  : "border-emerald-400 bg-emerald-500 text-slate-950 hover:bg-emerald-400"
            }`}
          >
            {isLocked ? "Locked" : isLive ? "Disarm / Pause" : "Arm Live Watch"}
          </button>
        </div>

        {/* HEADER: SCOPE, SESSION CONTEXT & ET CLOCK */}
        <section
          aria-label="Live watch status"
          className="border-b border-slate-800/80"
        >
          <div
            className={`flex flex-wrap items-center justify-between gap-4 px-5 py-4 transition-opacity sm:px-6 ${
              isLive && !isLocked ? "opacity-100" : "opacity-80"
            }`}
          >
            <div className="min-w-0 space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  id="live-scope-title"
                  className="font-mono text-lg font-semibold tracking-tight text-slate-50 sm:text-xl"
                >
                  {symbol} · {timeframe}
                </span>
                <span
                  id="live-market-session-badge"
                  data-session-phase={sessionInfo.phase}
                  className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-semibold ${sessionPillClass}`}
                >
                  {sessionInfo.badgeLabel}
                </span>
                {(() => {
                  const mode = marketDataStatus?.config.source_mode ?? "replay_fixtures";
                  const bridgeLive = Boolean(marketDataStatus?.bridge.connected);
                  const directLive = Boolean(
                    marketDataStatus?.direct_ibkr_connected || ibkrStatus?.connected
                  );
                  let label = "Feed: Replay Sandbox";
                  let cls = "border-slate-700 bg-slate-900 text-slate-300 hover:border-sky-400";
                  if (mode === "ibkr_local_bridge") {
                    if (bridgeLive) {
                      label = `Feed: IBKR Bridge · Live (${marketDataStatus?.bridge.account_id_masked ?? "DU***"})`;
                      cls = "border-emerald-500/50 bg-emerald-500/15 text-emerald-200 hover:border-emerald-300";
                    } else {
                      label = "Feed: IBKR Bridge · Waiting";
                      cls = "border-amber-500/50 bg-amber-500/15 text-amber-200 hover:border-amber-300";
                    }
                  } else if (mode === "ibkr_direct_local") {
                    if (directLive) {
                      label = `Feed: IBKR Direct · Connected (${marketDataStatus?.direct_ibkr_account_masked ?? ibkrStatus?.account_id_masked ?? "DU***"})`;
                      cls = "border-emerald-500/50 bg-emerald-500/15 text-emerald-200 hover:border-emerald-300";
                    } else {
                      label = "Feed: IBKR Direct · Disconnected";
                      cls = "border-amber-500/50 bg-amber-500/15 text-amber-200 hover:border-amber-300";
                    }
                  }
                  return (
                    <button
                      id="live-feed-source-badge"
                      type="button"
                      onClick={onOpenConfig}
                      title="Open Configure → Market Data & Broker Feed"
                      className={`rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-semibold transition-colors ${cls}`}
                    >
                      {label}
                    </button>
                  );
                })()}
              </div>
              <p id="live-scope-subtitle" className="text-xs text-slate-400">
                {armedIds.length > 1
                  ? playbookPreset === "jjsimon_full_session"
                    ? `Playbook: JJ Simon Full Session (${armedIds.length} armed)`
                    : playbookPreset === "classic_momentum"
                      ? `Playbook: Classic Momentum (${armedIds.length} armed)`
                      : playbookPreset === "all_patterns"
                        ? `Playbook: All 5 Detectors (${armedIds.length} armed)`
                        : `Playbook: ${armedIds.length} armed`
                  : patternId === "vwap_reclaim"
                    ? "VWAP Reclaim"
                    : patternId === "bull_flag"
                      ? "Bull Flag"
                      : patternId === "opening_drive_bos"
                        ? "Opening Drive BOS"
                        : patternId === "fair_price_reversion"
                          ? "Fair Price Reversion"
                          : "15m ORB"}
                {htfEnabled ? " · +15m/1h context" : ""} · Alert &gt;= {minGrade}
                {envelope
                  ? ` · Active: ${
                      envelope.setup.pattern_id === "vwap_reclaim"
                        ? "VWAP Reclaim"
                        : envelope.setup.pattern_id === "bull_flag"
                          ? "Bull Flag"
                          : envelope.setup.pattern_id === "opening_drive_bos"
                            ? "Opening Drive BOS"
                            : envelope.setup.pattern_id === "fair_price_reversion"
                              ? "Fair Price Reversion"
                              : "15m ORB"
                    }`
                  : ""}
              </p>
            </div>

            <div className="text-left sm:text-right">
              <div
                id="live-et-clock"
                className="font-mono text-xl font-semibold tracking-tight text-slate-50 tabular-nums sm:text-2xl"
              >
                {sessionInfo.etClockText}
              </div>
              <div
                id="live-countdown"
                className="mt-0.5 font-mono text-xs text-slate-400 tabular-nums"
              >
                {countdownText}
              </div>
            </div>
          </div>

          <div className="h-0.5 w-full bg-slate-900">
            <div
              id="live-progress-bar"
              className={`h-full transition-all ${
                isLocked
                  ? "bg-rose-500"
                  : !isLive
                    ? "bg-amber-500/40"
                    : !sessionInfo.isMarketOpen
                      ? "bg-slate-600"
                      : "bg-emerald-500"
              }`}
              style={{
                width:
                  isLocked || !sessionInfo.isMarketOpen ? "100%" : `${progressPct.toFixed(1)}%`,
              }}
            />
          </div>
        </section>

        {/* ACTIVE MULTI-ACCOUNT PORTFOLIO ROSTER STRIP */}
        {isMultiAccountActive ? (
          <section
            id="live-portfolio-strip"
            aria-label="Active multi-account portfolio"
            className="space-y-2 border-b border-emerald-500/30 bg-emerald-500/5 px-5 py-3 text-xs sm:px-6"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono font-semibold text-emerald-200">
                  Multi-Account Fan-Out Armed ({enabledAccounts.length} Accounts)
                </span>
                <span className="font-mono text-[11px] text-slate-400">
                  Max {routingPolicy?.max_correlated_accounts_per_setup ?? 2} correlated · Risk cap
                  ${routingPolicy?.max_portfolio_dollar_risk_usd ?? 350}
                </span>
              </div>
              {!envelope && onLaunchFourAccountMatrixDemo ? (
                <button
                  id="btn-strip-sim-4acc"
                  type="button"
                  disabled={isEvaluating}
                  onClick={() => onLaunchFourAccountMatrixDemo("mnq_5m_opening_drive_high_vol")}
                  className="rounded-md border border-emerald-500/60 bg-emerald-500/15 px-2.5 py-1 font-mono text-[11px] font-semibold text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-40"
                >
                  Simulate 4-Account Fan-Out →
                </button>
              ) : null}
            </div>
            <div className="flex flex-wrap gap-1.5">
              {enabledAccounts.map((acc) => (
                <span
                  key={acc.account_id}
                  data-testid={`portfolio-chip-${acc.account_id}`}
                  className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-950/90 px-2.5 py-0.5 font-mono text-[10px] text-slate-200"
                >
                  <span className="font-semibold text-slate-100">{acc.label}</span>
                  <span className="text-slate-400">{acc.account_stage}</span>
                </span>
              ))}
            </div>
          </section>
        ) : null}

        {/* ACTIVE IN-FLIGHT POSITION STRIP (SHOWN ONLY WHEN OPEN) */}
        {activeAccount.active_position ? (
          <section
            id="active-position-strip"
            aria-label="Open in-flight position"
            className="flex flex-wrap items-center justify-between gap-3 border-b border-sky-500/40 bg-sky-500/10 px-5 py-3 text-xs sm:px-6"
          >
            <div className="space-y-0.5 font-mono">
              <div className="font-semibold text-sky-200">
                OPEN: {activeAccount.active_position.direction.toUpperCase()}{" "}
                {activeAccount.active_position.contracts}x{" "}
                {activeAccount.active_position.execution_symbol} @{" "}
                {activeAccount.active_position.entry_price.toFixed(2)} ·{" "}
                <span
                  className={
                    activeAccount.active_position.bracket_hit_status === "STOP_HIT"
                      ? "text-rose-300"
                      : activeAccount.active_position.bracket_hit_status === "TARGET_HIT"
                        ? "text-emerald-300"
                        : "text-sky-300"
                  }
                >
                  {activeAccount.active_position.bracket_hit_status}
                </span>
              </div>
              <div className="text-[11px] text-slate-300">
                SL {activeAccount.active_position.stop_loss_price.toFixed(2)} · TP{" "}
                {activeAccount.active_position.take_profit_price.toFixed(2)} · Peak{" "}
                {activeAccount.active_position.peak_favorable_price.toFixed(2)}
              </div>
            </div>
            {onCloseActivePosition ? (
              <div className="flex items-center gap-2">
                <button
                  id="btn-close-active-win"
                  type="button"
                  onClick={() => onCloseActivePosition("WIN")}
                  className="rounded-md border border-emerald-500/70 bg-emerald-500/15 px-2.5 py-1 font-mono text-xs text-emerald-200 hover:bg-emerald-500/25"
                >
                  Close Won
                </button>
                <button
                  id="btn-close-active-loss"
                  type="button"
                  onClick={() => onCloseActivePosition("LOSS")}
                  className="rounded-md border border-rose-500/70 bg-rose-500/15 px-2.5 py-1 font-mono text-xs text-rose-200 hover:bg-rose-500/25"
                >
                  Close Lost
                </button>
              </div>
            ) : null}
          </section>
        ) : null}

        {/* FOCAL CONTENT: LOCKED / MATRIX / VERDICT / CALM WATCH */}
        {isLocked ? (
          <section
            id="card-state-locked"
            aria-label="Guardrail locked state"
            className="space-y-4 px-6 py-10 text-center sm:px-10"
          >
            <div className="mx-auto max-w-md space-y-2">
              <span className="inline-block rounded-full bg-rose-500/15 px-2.5 py-1 text-xs font-medium text-rose-300">
                Protective Lockout
              </span>
              <h2
                id="locked-headline"
                className="text-xl font-semibold tracking-tight text-slate-50 sm:text-2xl"
              >
                {remainingDaily <= 0
                  ? "Daily loss guardrail reached"
                  : "Trailing drawdown floor reached"}
              </h2>
              <p className="text-xs leading-relaxed text-slate-400">
                Live scanning and alerts are paused for this session to protect your account buffer.
              </p>
            </div>
            <button
              id="btn-locked-open-config"
              type="button"
              onClick={onOpenConfig}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-200 hover:border-emerald-500"
            >
              Review Account Rules in Configure
            </button>
          </section>
        ) : envelope && setup && envelope.account_plans.length > 1 ? (
          <div className="p-4 sm:p-5">
            <MultiAccountMatrix
              envelope={envelope}
              accounts={accounts}
              alertTimeEt={alertTimeEt}
              timeframe={timeframe}
              showCad={showCad}
              fxRate={fx}
              remainingValiditySec={remainingValiditySec}
              expiredUnlocked={expiredUnlocked}
              ibkrStatus={ibkrStatus}
              onBackToWatch={onBackToWatch}
              onOpenProof={onOpenProof}
              onLogOutcome={(kind, planOverride) => onLogOutcome(kind, planOverride)}
              onMarkTaken={onMarkTaken ? (planOverride) => onMarkTaken(planOverride) : undefined}
              onStageIbkr={onStageIbkr ? (planOverride) => onStageIbkr(planOverride) : undefined}
              onUnlockExpired={onUnlockExpired}
            />
          </div>
        ) : envelope && setup && plan ? (
          <article
            id="card-state-verdict"
            aria-label="Triggered setup verdict card"
            className="space-y-6 p-6 sm:p-8"
          >
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    id="verdict-alert-badge"
                    className={`rounded-full px-2.5 py-1 text-xs font-medium ${
                      actionable
                        ? "bg-emerald-500/15 text-emerald-300"
                        : "bg-amber-500/15 text-amber-300"
                    }`}
                  >
                    Grade {setup.setup_grade} Alert · {alertTimeEt} {timeframe} close ·{" "}
                    {Math.round(setup.calibrated_probability * 100)}% calibrated confidence
                  </span>
                  {setup.confluence_patterns && setup.confluence_patterns.length > 0 ? (
                    <span
                      id="verdict-confluence-badge"
                      className="rounded-full border border-sky-500/50 bg-sky-500/15 px-2.5 py-1 font-mono text-xs font-medium text-sky-200"
                    >
                      +{setup.confluence_patterns.join(", +")} confluence
                    </span>
                  ) : null}
                  <span
                    id="signal-validity-pill"
                    className={`rounded-full px-2.5 py-1 font-mono text-xs font-medium tabular-nums ${
                      remainingValiditySec <= 0
                        ? "bg-rose-500/15 text-rose-300"
                        : remainingValiditySec <= 30
                          ? "bg-amber-500/15 text-amber-300"
                          : "bg-emerald-500/15 text-emerald-300"
                    }`}
                  >
                    {remainingValiditySec <= 0
                      ? "Signal Expired — wait for next bar close"
                      : remainingValiditySec <= 30
                        ? `Aging · 00:${pad2(vs)} left`
                        : `Entry window · ${pad2(vm)}:${pad2(vs)} left`}
                  </span>
                  {remainingValiditySec <= 0 && !expiredUnlocked && onUnlockExpired ? (
                    <button
                      id="btn-unlock-expired"
                      type="button"
                      onClick={onUnlockExpired}
                      className="text-xs text-amber-300 underline underline-offset-4 hover:text-amber-200"
                    >
                      Unlock
                    </button>
                  ) : null}
                </div>
                <button
                  id="btn-back-to-watch"
                  type="button"
                  onClick={onBackToWatch}
                  className="text-xs text-slate-400 underline decoration-slate-700 underline-offset-4 hover:text-slate-100"
                >
                  Back to watch
                </button>
              </div>
              <div className="flex flex-wrap items-center gap-2.5 pt-1">
                <h2
                  id="verdict-headline"
                  className="text-2xl font-semibold tracking-tight text-slate-50 sm:text-3xl"
                >
                  {actionable
                    ? `${setup.direction === "short" ? "Sell" : "Buy"} ${
                        plan.recommended_contracts
                      } ${plan.execution_symbol} at ${plan.entry_price.toFixed(2)}`
                    : plan.routing_decision === "SKIP_BUFFER_PRESERVATION"
                      ? "Skip — Protect Payout"
                      : "Stand Aside — Risk Guardrail"}
                </h2>
                {actionable ? (
                  <span
                    id="verdict-contract-tier-badge"
                    className={`rounded-md px-2 py-0.5 font-mono text-xs font-semibold ${
                      plan.downshifted_from_symbol
                        ? "bg-amber-500/20 text-amber-200"
                        : plan.contract_tier === "MINI"
                          ? "bg-rose-500/20 text-rose-200"
                          : "bg-sky-500/15 text-sky-300"
                    }`}
                  >
                    {plan.downshifted_from_symbol
                      ? `DOWNSHIFTED ${plan.downshifted_from_symbol} -> MICRO ${plan.execution_symbol}`
                      : `${plan.contract_tier} · ${plan.execution_symbol}`}
                  </span>
                ) : null}
              </div>
              {actionable ? (
                <div className="flex flex-wrap items-center gap-2 font-mono text-xs">
                  {plan.atm_template_hint ? (
                    <span
                      id="verdict-atm-hint"
                      className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-slate-200"
                    >
                      {plan.atm_template_hint}
                    </span>
                  ) : null}
                  {plan.worst_acceptable_entry_price != null ? (
                    <span id="verdict-max-fill" className="text-amber-300">
                      Max fill {setup.direction === "short" ? ">=" : "<="}{" "}
                      {plan.worst_acceptable_entry_price.toFixed(2)}
                    </span>
                  ) : null}
                </div>
              ) : null}
              <p id="verdict-rationale" className="text-xs leading-relaxed text-slate-400">
                {plan.tailoring_rationale}
              </p>
            </div>

            <SparkCandleStrip
              bars={inputBars}
              entry={plan.entry_price}
              stop={plan.stop_loss_price}
              target={plan.take_profit_price}
              appliedR={plan.applied_r_multiple}
              orbHigh={setup.htf_context?.orb_15m_high ?? plan.entry_price + 2}
              orbLow={setup.htf_context?.orb_15m_low ?? plan.stop_loss_price}
            />

            <div className="grid grid-cols-1 gap-5 border-t border-slate-800 pt-5 sm:grid-cols-3">
              <div>
                <div className="text-xs text-slate-400">Risk (-1R)</div>
                <div
                  id="verdict-risk"
                  className="mt-0.5 font-mono text-base font-semibold text-slate-50 tabular-nums"
                >
                  {actionable ? fmtMoney(-plan.dollar_risk_usd, true, showCad, fx) : "$0"}
                </div>
                <div className="mt-0.5 font-mono text-xs text-slate-400 tabular-nums">
                  {plan.stop_ticks} ticks · {plan.stop_loss_price.toFixed(2)}
                </div>
              </div>
              <div>
                <div id="verdict-target-label" className="text-xs text-slate-400">
                  Target (+{plan.applied_r_multiple.toFixed(2)}R)
                </div>
                <div
                  id="verdict-target"
                  className="mt-0.5 font-mono text-base font-semibold text-emerald-400 tabular-nums"
                >
                  {actionable ? fmtMoney(plan.projected_reward_usd, true, showCad, fx) : "$0"}
                </div>
                <div className="mt-0.5 font-mono text-xs text-slate-400 tabular-nums">
                  {plan.target_ticks} ticks · {plan.take_profit_price.toFixed(2)}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-400">Buffer if stopped</div>
                <div className="mt-0.5 font-mono text-base font-semibold text-slate-50 tabular-nums">
                  {fmtMoney(Math.max(0, plan.post_stop_daily_buffer_usd), false, false, fx)} daily
                </div>
                <div className="mt-0.5 font-mono text-xs text-slate-400 tabular-nums">
                  {fmtMoney(Math.max(0, plan.post_stop_dd_buffer_usd), false, false, fx)} drawdown left
                </div>
              </div>
            </div>

            <div className="space-y-1.5 border-t border-slate-800 pt-5">
              <div className="text-xs font-medium text-slate-400">Watch out for</div>
              <p className="text-xs leading-relaxed text-slate-100">
                {setup.bear_risks.join(" ")}
              </p>
            </div>

            {whyOpen ? (
              <div
                id="verdict-why-panel"
                className="space-y-1.5 border-t border-slate-800 pt-4"
              >
                <div className="text-xs font-medium text-emerald-400">Why this setup works</div>
                <p className="text-xs leading-relaxed text-slate-400">{setup.thesis_summary}</p>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-800 pt-4">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  id="btn-copy-bracket"
                  type="button"
                  disabled={!actionable || isExpiredLocked}
                  onClick={handleCopy}
                  className="rounded-lg border border-emerald-500 bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {copied ? "Copied" : "Copy Bracket"}
                </button>
                <button
                  id="btn-copy-entry"
                  type="button"
                  disabled={!actionable || isExpiredLocked}
                  onClick={() => copyBare("entry", plan.entry_price)}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 font-mono text-xs text-sky-200 hover:border-sky-500 disabled:opacity-40"
                >
                  {copiedField === "entry" ? "Copied" : `EN ${plan.entry_price.toFixed(2)}`}
                </button>
                <button
                  id="btn-copy-sl"
                  type="button"
                  disabled={!actionable || isExpiredLocked}
                  onClick={() => copyBare("sl", plan.stop_loss_price)}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 font-mono text-xs text-rose-200 hover:border-rose-500 disabled:opacity-40"
                >
                  {copiedField === "sl" ? "Copied" : `SL ${plan.stop_loss_price.toFixed(2)}`}
                </button>
                <button
                  id="btn-copy-tp"
                  type="button"
                  disabled={!actionable || isExpiredLocked}
                  onClick={() => copyBare("tp", plan.take_profit_price)}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 font-mono text-xs text-emerald-200 hover:border-emerald-500 disabled:opacity-40"
                >
                  {copiedField === "tp" ? "Copied" : `TP ${plan.take_profit_price.toFixed(2)}`}
                </button>
                {ibkrStatus?.can_stage_untransmitted && onStageIbkr ? (
                  <button
                    id="btn-stage-ibkr"
                    type="button"
                    disabled={!actionable || isExpiredLocked}
                    onClick={() => onStageIbkr()}
                    className="rounded-lg border border-sky-500/70 bg-sky-500/15 px-3 py-2 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    {ibkrStageMessage ?? "Stage to IBKR Paper"}
                  </button>
                ) : null}
                {onMarkTaken ? (
                  <button
                    id="btn-take-position"
                    type="button"
                    disabled={!actionable || Boolean(activeAccount.active_position) || isExpiredLocked}
                    onClick={() => onMarkTaken()}
                    className="rounded-lg border border-sky-500/70 bg-sky-500/15 px-3 py-2 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    {activeAccount.active_position
                      ? activeAccount.active_position.bracket_hit_status === "STOP_HIT"
                        ? "Stop Hit"
                        : activeAccount.active_position.bracket_hit_status === "TARGET_HIT"
                          ? "Target Hit"
                          : "In-Flight (OPEN)"
                      : "Taken"}
                  </button>
                ) : null}
                <button
                  id="btn-log-win"
                  type="button"
                  disabled={!actionable}
                  onClick={() => onLogOutcome("WIN")}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 font-mono text-xs text-slate-200 hover:border-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Won
                </button>
                <button
                  id="btn-log-loss"
                  type="button"
                  disabled={!actionable}
                  onClick={() => onLogOutcome("LOSS")}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 font-mono text-xs text-slate-200 hover:border-rose-500 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Lost
                </button>
                <button
                  id="btn-log-skip"
                  type="button"
                  onClick={() => onLogOutcome("SKIP")}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-200 hover:border-slate-500"
                >
                  Skip
                </button>
              </div>
              <div className="flex items-center gap-3">
                <button
                  id="btn-toggle-why"
                  type="button"
                  onClick={onToggleWhy}
                  className="text-xs text-slate-400 underline decoration-slate-700 underline-offset-4 hover:text-slate-100"
                >
                  {whyOpen ? "Hide explanation" : "Why this works"}
                </button>
                <button
                  id="btn-open-proof"
                  type="button"
                  onClick={() => onOpenProof(setup.proof_id)}
                  className="text-xs text-slate-400 underline decoration-slate-700 underline-offset-4 hover:text-slate-100"
                >
                  Proof
                </button>
              </div>
            </div>
          </article>
        ) : (
          <section
            id="card-state-watching"
            aria-label="Armed watching state"
            className="space-y-4 px-6 py-10 text-center sm:px-10 sm:py-12"
          >
            <div className="mx-auto max-w-md space-y-2.5">
              <h2
                id="watching-headline"
                className="text-xl font-semibold tracking-tight text-slate-50 sm:text-2xl"
              >
                {isLive
                  ? !sessionInfo.isMarketOpen
                    ? `Armed — Waiting for CME reopen (${symbol} · ${timeframe})`
                    : `Watching ${symbol} on ${timeframe} candle closes`
                  : `Disarmed — ${symbol} · ${timeframe} paused`}
              </h2>
              <p id="live-market-session-note" className="text-xs leading-relaxed text-slate-300">
                {sessionInfo.referenceNote}
              </p>
              <p className="text-xs leading-relaxed text-slate-500">
                {isLive
                  ? `Only Grade ${minGrade} or higher bar closes will trigger an alert.`
                  : "Press Arm Live Watch above to resume bar-close monitoring."}
              </p>
            </div>
          </section>
        )}

        {/* QUIET PROGRESSIVE-DISCLOSURE FOOTER LINKS */}
        <div className="flex flex-wrap items-center justify-center gap-x-5 gap-y-2 border-t border-slate-800/80 bg-slate-950/40 px-4 py-3 text-xs">
          <button
            id="btn-toggle-details"
            type="button"
            aria-expanded={detailsOpen}
            onClick={() => setDetailsOpen((prev) => !prev)}
            className="text-slate-400 underline decoration-slate-700 underline-offset-4 hover:text-slate-100"
          >
            {detailsOpen ? "Hide session & scan details" : "Show session & scan details"}
          </button>
          <button
            id="btn-toggle-sandbox"
            type="button"
            aria-expanded={sandboxOpen}
            onClick={() => setSandboxOpen((prev) => !prev)}
            className="text-slate-400 underline decoration-slate-700 underline-offset-4 hover:text-slate-100"
          >
            {sandboxOpen ? "Hide simulation & override tools" : "Simulation & override tools"}
          </button>
          <button
            id="btn-inline-open-config"
            type="button"
            onClick={onOpenConfig}
            className="text-slate-400 underline decoration-slate-700 underline-offset-4 hover:text-emerald-300"
          >
            Change configuration &rarr;
          </button>
        </div>
      </div>

      {/* EXPANDABLE PANEL 1: SESSION CONTEXT, ANCHORS, HEARTBEAT & ALERT DETAILS */}
      {detailsOpen ? (
        <section
          id="live-details-panel"
          aria-label="Session and scan details"
          className="space-y-4 rounded-xl border border-slate-800 bg-[#0c121e] p-4 text-xs sm:p-5"
        >
          <div id="session-context-strip" className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  id="session-anchor-badge"
                  className={`rounded-full px-2.5 py-0.5 font-mono text-[11px] font-semibold ${
                    sessionContext?.anchor_status === "SESSION_ANCHOR_MISSING"
                      ? "border border-amber-500/50 bg-amber-500/15 text-amber-200"
                      : sessionContext?.anchor_status === "ANCHORED_FROM_OVERRIDE" || anchorOverride
                        ? "border border-sky-500/50 bg-sky-500/15 text-sky-200"
                        : "border border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                  }`}
                >
                  {sessionContext?.anchor_status === "SESSION_ANCHOR_MISSING"
                    ? "Anchor Missing (Late Start)"
                    : sessionContext?.anchor_status === "ANCHORED_FROM_OVERRIDE" || anchorOverride
                      ? "Override Anchored"
                      : "09:30 Open Anchored"}
                </span>
                <span className="font-mono text-slate-300">
                  Fair Price:{" "}
                  <strong className="text-slate-100">
                    {sessionContext?.fair_price_anchor != null
                      ? sessionContext.fair_price_anchor.toFixed(2)
                      : anchorOverride?.fair_price_anchor != null
                        ? anchorOverride.fair_price_anchor.toFixed(2)
                        : "—"}
                  </strong>
                  {sessionContext?.fair_price_relocated ? (
                    <span className="ml-1.5 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-200">
                      Relocated Box
                    </span>
                  ) : null}
                </span>
                <span className="font-mono text-slate-300">
                  Bracket:{" "}
                  <strong className="text-slate-100">
                    {sessionContext?.volatility_bracket_tier === "expanded_50_76"
                      ? "50/76"
                      : sessionContext?.volatility_bracket_tier === "standard_25_38"
                        ? "25/38"
                        : "—"}
                  </strong>
                  {sessionContext?.opening_candle_range_pts != null
                    ? ` (${sessionContext.opening_candle_range_pts.toFixed(1)}pt open)`
                    : ""}
                </span>
                <span className="font-mono text-slate-300">
                  15m ORB:{" "}
                  <strong className="text-slate-100">
                    {sessionContext?.orb_15m_low != null && sessionContext?.orb_15m_high != null
                      ? `${sessionContext.orb_15m_low.toFixed(0)}–${sessionContext.orb_15m_high.toFixed(0)}`
                      : "—"}
                  </strong>
                </span>
              </div>
              <button
                id="btn-toggle-anchor-drawer"
                type="button"
                aria-expanded={anchorDrawerOpen}
                onClick={() => setAnchorDrawerOpen((prev) => !prev)}
                className={`rounded-lg border px-2.5 py-1 text-xs font-medium ${
                  sessionContext?.anchor_status === "SESSION_ANCHOR_MISSING"
                    ? "border-amber-500/70 bg-amber-500/15 text-amber-200"
                    : anchorOverride
                      ? "border-sky-500/60 bg-sky-500/15 text-sky-200"
                      : "border-slate-700 bg-slate-900 text-slate-300 hover:border-slate-500"
                }`}
              >
                {anchorDrawerOpen ? "Hide Anchor Override" : "Edit Session Anchors"}
              </button>
            </div>

            {sessionContext ? (
              <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] text-slate-400">
                <span>
                  VWAP <strong className="text-sky-300">{sessionContext.session_vwap.toFixed(2)}</strong>
                </span>
                <span>
                  RVOL <strong className="text-emerald-300">{sessionContext.rvol.toFixed(2)}x</strong>
                </span>
                <span>{sessionContext.bar_count} bars</span>
              </div>
            ) : null}

            {anchorDrawerOpen ? (
              <div
                id="session-anchor-drawer"
                className="space-y-3 border-t border-slate-800 pt-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-slate-400">
                    Joining after <span className="font-mono text-slate-200">09:30 ET</span>? Enter the
                    morning anchors off your chart so Fair Price Reversion and ORB stay accurate.
                  </p>
                  <button
                    id="btn-prefill-morning-anchors"
                    type="button"
                    onClick={() => {
                      setOvFairPrice("21430.00");
                      setOvOpenRange("18.0");
                      setOvOrbLow("21426.00");
                      setOvOrbHigh("21466.00");
                    }}
                    className="rounded-md border border-sky-500/60 bg-sky-500/10 px-2.5 py-1 font-mono text-[11px] text-sky-200 hover:bg-sky-500/20"
                  >
                    Fill 09:30 Chart Values (21430 / 18pt / ORB)
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                  <div>
                    <label
                      htmlFor="inp-override-fair-price"
                      className="mb-1 block text-[11px] text-slate-400"
                    >
                      09:30 Fair Price
                    </label>
                    <input
                      id="inp-override-fair-price"
                      type="number"
                      step="0.25"
                      placeholder="21430.00"
                      value={ovFairPrice}
                      onChange={(e) => setOvFairPrice(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-100"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="inp-override-open-range"
                      className="mb-1 block text-[11px] text-slate-400"
                    >
                      09:30 Bar Range (pts)
                    </label>
                    <input
                      id="inp-override-open-range"
                      type="number"
                      step="0.25"
                      placeholder="18.0"
                      value={ovOpenRange}
                      onChange={(e) => setOvOpenRange(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-100"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="inp-override-orb-low"
                      className="mb-1 block text-[11px] text-slate-400"
                    >
                      15m ORB Low
                    </label>
                    <input
                      id="inp-override-orb-low"
                      type="number"
                      step="0.25"
                      placeholder="21426.00"
                      value={ovOrbLow}
                      onChange={(e) => setOvOrbLow(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-100"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="inp-override-orb-high"
                      className="mb-1 block text-[11px] text-slate-400"
                    >
                      15m ORB High
                    </label>
                    <input
                      id="inp-override-orb-high"
                      type="number"
                      step="0.25"
                      placeholder="21466.00"
                      value={ovOrbHigh}
                      onChange={(e) => setOvOrbHigh(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-100"
                    />
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    id="btn-apply-anchor-override"
                    type="button"
                    onClick={() => {
                      const fp = Number(ovFairPrice);
                      const rng = Number(ovOpenRange);
                      const lo = Number(ovOrbLow);
                      const hi = Number(ovOrbHigh);
                      const override: SessionAnchorOverride = {
                        fair_price_anchor: Number.isFinite(fp) && fp > 0 ? fp : null,
                        opening_candle_range_pts: Number.isFinite(rng) && rng >= 0 ? rng : null,
                        orb_15m_low: Number.isFinite(lo) && lo > 0 ? lo : null,
                        orb_15m_high: Number.isFinite(hi) && hi > 0 ? hi : null,
                      };
                      onApplyAnchorOverride?.(override);
                    }}
                    className="rounded-lg border border-emerald-500 bg-emerald-500 px-3 py-1.5 font-semibold text-slate-950 hover:bg-emerald-400"
                  >
                    Apply Anchors &amp; Re-Scan
                  </button>
                  <button
                    id="btn-clear-anchor-override"
                    type="button"
                    onClick={() => {
                      setOvFairPrice("");
                      setOvOpenRange("");
                      setOvOrbLow("");
                      setOvOrbHigh("");
                      onClearAnchorOverride?.();
                    }}
                    className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-slate-300 hover:border-slate-500"
                  >
                    Clear Override
                  </button>
                </div>
              </div>
            ) : null}
          </div>

          <div className="flex flex-col gap-1 border-t border-slate-800 pt-3">
            <div id="live-last-heartbeat" className="font-mono text-slate-300">
              {heartbeatMessage}
            </div>
            <div className="text-slate-400">
              Alerts: {alertChannels.length > 0 ? alertChannels.join(" + ") : "In-app only"} ·{" "}
              {activeAccount.label} ({activeAccount.account_stage})
            </div>
          </div>
        </section>
      ) : null}

      {/* EXPANDABLE PANEL 2: GUIDED SIMULATION LAB */}
      {sandboxOpen ? (
        <section
          id="live-sandbox-panel"
          aria-label="Simulation and override sandbox"
          className="space-y-4 rounded-xl border border-amber-500/35 bg-[#101219] p-4 text-xs sm:p-5"
        >
          {/* HEADER */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="rounded-full border border-amber-500/50 bg-amber-500/15 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-amber-200">
              Simulation Lab
            </span>
            <span className="font-mono text-[11px] text-slate-400">
              Safe offline replays
            </span>
          </div>

          {/* STEP 1: PORTFOLIO MODE & 1-CLICK 4-ACCOUNT MATRIX */}
          <div
            id="sandbox-portfolio-bar"
            className="space-y-2.5 rounded-lg border border-slate-800 bg-slate-950/75 p-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono text-[11px] font-semibold uppercase tracking-wide text-slate-300">
                Step 1 · Account Mode
              </span>
              <span className="font-mono text-[11px] text-slate-400">
                Active:{" "}
                <strong className={isMultiAccountActive ? "text-emerald-300" : "text-slate-200"}>
                  {isMultiAccountActive
                    ? `${enabledAccounts.length} Accounts (Multi-Copy Matrix)`
                    : "1 Account (JJ Simon 50K Eval)"}
                </strong>
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {onResetSingleAccount ? (
                <button
                  id="btn-sandbox-1acc"
                  type="button"
                  onClick={onResetSingleAccount}
                  className={`rounded-lg border px-3 py-1.5 font-medium ${
                    !isMultiAccountActive
                      ? "border-emerald-500 bg-emerald-500/15 text-emerald-200"
                      : "border-slate-700 bg-slate-900 text-slate-300 hover:border-slate-500"
                  }`}
                >
                  1 Account (JJ Simon 50K)
                </button>
              ) : null}
              {onSeedDemoPortfolio ? (
                <button
                  id="btn-sandbox-4acc"
                  type="button"
                  onClick={onSeedDemoPortfolio}
                  className={`rounded-lg border px-3 py-1.5 font-medium ${
                    isMultiAccountActive
                      ? "border-emerald-500 bg-emerald-500/15 text-emerald-200"
                      : "border-slate-700 bg-slate-900 text-slate-300 hover:border-emerald-500"
                  }`}
                >
                  4-Account Prop Portfolio
                </button>
              ) : null}
              {onLaunchFourAccountMatrixDemo ? (
                <button
                  id="btn-sandbox-run-4acc-demo"
                  type="button"
                  disabled={isEvaluating}
                  onClick={() =>
                    onLaunchFourAccountMatrixDemo("mnq_5m_opening_drive_high_vol")
                  }
                  className="rounded-lg border border-emerald-400 bg-emerald-500 px-3 py-1.5 font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-40"
                >
                  1-Click: Load 4 Accounts &amp; Run Opening Drive →
                </button>
              ) : null}
            </div>

            {onChangeSimScope ? (
              <div className="flex flex-wrap items-center gap-2 border-t border-slate-800/80 pt-2">
                <span className="text-[11px] text-slate-400">Detector scope:</span>
                <button
                  id="btn-sim-scope-detector"
                  type="button"
                  aria-pressed={simScope === "scenario_detector"}
                  onClick={() => onChangeSimScope("scenario_detector")}
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                    simScope === "scenario_detector"
                      ? "border-sky-500 bg-sky-500/15 text-sky-200"
                      : "border-slate-700 bg-slate-900 text-slate-400 hover:text-slate-200"
                  }`}
                >
                  Test Scenario&apos;s Own Detector (Default)
                </button>
                <button
                  id="btn-sim-scope-playbook"
                  type="button"
                  aria-pressed={simScope === "armed_playbook"}
                  onClick={() => onChangeSimScope("armed_playbook")}
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                    simScope === "armed_playbook"
                      ? "border-amber-500 bg-amber-500/15 text-amber-200"
                      : "border-slate-700 bg-slate-900 text-slate-400 hover:text-slate-200"
                  }`}
                >
                  Filter Against Armed Playbook ({armedIds.length})
                </button>
              </div>
            ) : null}
          </div>

          {/* INLINE FEEDBACK: LAST SIMULATION RESULT BANNER */}
          {lastSimSummary ? (
            <div
              id="sim-result-banner"
              data-sim-detected={lastSimSummary.detected ? "true" : "false"}
              className={`rounded-lg border px-3.5 py-2.5 ${
                lastSimSummary.detected
                  ? "border-emerald-500/50 bg-emerald-500/10 text-emerald-100"
                  : "border-amber-500/50 bg-amber-500/10 text-amber-100"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono font-semibold">{lastSimSummary.headline}</span>
                <span className="font-mono text-[10px] opacity-80">
                  {lastSimSummary.scenarioLabel}
                </span>
              </div>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-200">
                {lastSimSummary.detail}
              </p>
            </div>
          ) : null}

          {/* GROUP A: JJ SIMON CORE PLAYBOOK SCENARIOS */}
          <div className="space-y-2">
            <div className="font-mono text-[11px] font-semibold uppercase tracking-wide text-emerald-300">
              Step 2A · JJ Simon Session Scenarios (Recommended)
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <button
                id="btn-eval-opening-drive"
                type="button"
                disabled={isEvaluating}
                onClick={() => onEvaluateFixture("mnq_5m_opening_drive_high_vol")}
                className="flex flex-col items-start gap-1 rounded-lg border border-emerald-500/50 bg-emerald-500/10 p-3 text-left hover:bg-emerald-500/20 disabled:opacity-40"
              >
                <span className="font-semibold text-emerald-200">
                  {isEvaluating ? "Evaluating…" : "Replay High-Vol Opening Drive (50/76)"}
                </span>
                <span className="font-mono text-[10px] text-slate-300">
                  09:40 ET · BUY · 50/76 bracket
                </span>
              </button>
              <button
                id="btn-eval-fair-price-rev"
                type="button"
                disabled={isEvaluating}
                onClick={() => onEvaluateFixture("mnq_5m_fair_price_reversion")}
                className="flex flex-col items-start gap-1 rounded-lg border border-emerald-500/50 bg-emerald-500/10 p-3 text-left hover:bg-emerald-500/20 disabled:opacity-40"
              >
                <span className="font-semibold text-emerald-200">
                  Replay Fair Price Reversion (25/38)
                </span>
                <span className="font-mono text-[10px] text-slate-300">
                  10:05 ET · SELL · 25/38 to Fair Price
                </span>
              </button>
              {onSimulateLateStart ? (
                <button
                  id="btn-sim-late-start"
                  type="button"
                  disabled={isEvaluating}
                  onClick={() => {
                    setDetailsOpen(true);
                    setAnchorDrawerOpen(true);
                    onSimulateLateStart();
                  }}
                  className="flex flex-col items-start gap-1 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-left hover:bg-amber-500/20 disabled:opacity-40 sm:col-span-2"
                >
                  <span className="font-semibold text-amber-200">
                    Simulate 09:45 ET Late Start
                  </span>
                  <span className="font-mono text-[10px] text-slate-300">
                    09:45 ET · Halts until 09:30 anchors set
                  </span>
                </button>
              ) : null}
            </div>
          </div>

          {/* GROUP B: SAFETY VETO & GUARDRAIL STRESS TESTS */}
          <div className="space-y-2 border-t border-slate-800/80 pt-3">
            <div className="font-mono text-[11px] font-semibold uppercase tracking-wide text-amber-300">
              Step 2B · Guardrail &amp; Veto Stress Tests
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <button
                id="btn-eval-wick-trap"
                type="button"
                disabled={isEvaluating}
                onClick={() => {
                  setDetailsOpen(true);
                  onEvaluateFixture("mnq_5m_wick_trap_chop");
                }}
                className="flex flex-col items-start gap-1 rounded-lg border border-slate-700 bg-slate-900 p-3 text-left hover:border-amber-500 disabled:opacity-40"
              >
                <span className="font-semibold text-slate-100">Replay Wick Trap</span>
                <span className="font-mono text-[10px] text-amber-300">
                  09:50 ET · Vetoed (0 tokens)
                </span>
              </button>
              <button
                id="btn-eval-wide-nq"
                type="button"
                disabled={isEvaluating}
                onClick={() => onEvaluateFixture("nq_5m_wide_atr_downshift")}
                className="flex flex-col items-start gap-1 rounded-lg border border-slate-700 bg-slate-900 p-3 text-left hover:border-sky-500 disabled:opacity-40"
              >
                <span className="font-semibold text-slate-100">Replay Wide NQ (Downshift)</span>
                <span className="font-mono text-[10px] text-sky-300">
                  Wide stop · Auto NQ → MNQ
                </span>
              </button>
              {onToggleNewsDrift ? (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/80 px-3 py-2 sm:col-span-2">
                  <span className="text-[11px] text-slate-300">
                    Blocks Fair Price fade when ON
                  </span>
                  <button
                    id="btn-toggle-news-drift"
                    type="button"
                    aria-pressed={newsDriftActive}
                    onClick={onToggleNewsDrift}
                    className={`shrink-0 rounded-full border px-3 py-1 font-medium ${
                      newsDriftActive
                        ? "border-amber-500 bg-amber-500/15 text-amber-200"
                        : "border-slate-700 bg-slate-900 text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    Simulate Shock News Drift: {newsDriftActive ? "ON" : "OFF"}
                  </button>
                </div>
              ) : null}
            </div>
          </div>

          {/* GROUP C: CLASSIC INTRADAY MOMENTUM FIXTURES */}
          <div className="space-y-2 border-t border-slate-800/80 pt-3">
            <div className="font-mono text-[11px] font-semibold uppercase tracking-wide text-slate-400">
              Step 2C · Classic Intraday Momentum Fixtures
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                id="btn-eval-clean-orb"
                type="button"
                disabled={isEvaluating}
                onClick={() => onEvaluateFixture("mnq_5m_orb_clean")}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 hover:border-emerald-500 disabled:opacity-40"
              >
                Replay Clean MNQ ORB
              </button>
              <button
                id="btn-eval-vwap-reclaim"
                type="button"
                disabled={isEvaluating}
                onClick={() => onEvaluateFixture("mnq_5m_vwap_reclaim")}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 hover:border-emerald-500 disabled:opacity-40"
              >
                Replay VWAP Reclaim
              </button>
              <button
                id="btn-eval-bull-flag"
                type="button"
                disabled={isEvaluating}
                onClick={() => onEvaluateFixture("mnq_5m_bull_flag")}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 hover:border-emerald-500 disabled:opacity-40"
              >
                Replay Bull Flag
              </button>
            </div>
          </div>
        </section>
      ) : null}
    </div>
  );
}
