import { useEffect, useState } from "react";
import { MultiAccountMatrix } from "./MultiAccountMatrix";
import { IBKRStatusResponse, WatchmanFixtureId } from "../lib/apiClient";
import {
  AccountState,
  ClassicPatternId,
  FuturesRootSymbol,
  OHLCVBar,
  RuleProfile,
  SetupEvaluationEnvelope,
  SetupGrade,
  SetupTimeframe,
  TailoredOrderPlan,
} from "../types/contracts";

interface LiveWatchViewProps {
  symbol: FuturesRootSymbol;
  timeframe: SetupTimeframe;
  patternId: ClassicPatternId;
  minGrade: SetupGrade;
  htfEnabled: boolean;
  pushEnabled: boolean;
  slackEnabled: boolean;
  isLive: boolean;
  isEvaluating: boolean;
  activeAccount: AccountState;
  activeProfile: RuleProfile;
  envelope: SetupEvaluationEnvelope | null;
  inputBars: OHLCVBar[];
  heartbeatMessage: string;
  alertTimeEt: string;
  whyOpen: boolean;
  ibkrStatus?: IBKRStatusResponse | null;
  ibkrStageMessage?: string | null;
  onTogglePause: () => void;
  onToggleWhy: () => void;
  onBackToWatch: () => void;
  onOpenProof: (proofId: string) => void;
  onOpenConfig: () => void;
  onEvaluateFixture: (fixtureId: WatchmanFixtureId) => void;
  onLogOutcome: (kind: "WIN" | "LOSS" | "SKIP", planOverride?: TailoredOrderPlan) => void;
  onStageIbkr?: (planOverride?: TailoredOrderPlan) => void;
}

function getEtClockParts(): { h: number; m: number; s: number; text: string } {
  const now = new Date();
  const pad2 = (n: number) => (n < 10 ? `0${n}` : `${n}`);
  try {
    const fmt = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      hour12: false,
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    const map: Record<string, string> = {};
    for (const part of fmt.formatToParts(now)) {
      map[part.type] = part.value;
    }
    const h = Number(map.hour ?? 0) % 24;
    const m = Number(map.minute ?? 0);
    const s = Number(map.second ?? 0);
    return { h, m, s, text: `${pad2(h)}:${pad2(m)}:${pad2(s)} ET` };
  } catch {
    const h = now.getHours();
    const m = now.getMinutes();
    const s = now.getSeconds();
    return { h, m, s, text: `${pad2(h)}:${pad2(m)}:${pad2(s)} ET` };
  }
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
  minGrade,
  htfEnabled,
  pushEnabled,
  slackEnabled,
  isLive,
  isEvaluating,
  activeAccount,
  activeProfile,
  envelope,
  inputBars,
  heartbeatMessage,
  alertTimeEt,
  whyOpen,
  ibkrStatus,
  ibkrStageMessage,
  onTogglePause,
  onToggleWhy,
  onBackToWatch,
  onOpenProof,
  onOpenConfig,
  onEvaluateFixture,
  onLogOutcome,
  onStageIbkr,
}: LiveWatchViewProps) {
  const [clock, setClock] = useState(() => getEtClockParts());
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const timer = window.setInterval(() => {
      setClock(getEtClockParts());
    }, 1000);
    return () => window.clearInterval(timer);
  }, []);

  const periodMin = Number(timeframe.replace("m", "")) || 5;
  const periodSec = periodMin * 60;
  const elapsed = (clock.m % periodMin) * 60 + clock.s;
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

  const alertChannels: string[] = [];
  if (pushEnabled) alertChannels.push("Browser Push & Chime");
  if (slackEnabled) alertChannels.push("Slack Webhook");

  const handleCopy = () => {
    if (!plan || !actionable) return;
    const text = `[${activeProfile.platform_target.toUpperCase()}] ${
      setup?.direction === "short" ? "SELL" : "BUY"
    } ${plan.recommended_contracts} ${plan.execution_symbol} @ ${plan.entry_price.toFixed(
      2
    )} | Stop ${plan.stop_loss_price.toFixed(2)} (-${plan.stop_ticks}t) | Target ${plan.take_profit_price.toFixed(
      2
    )} (+${plan.target_ticks}t)`;
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(text).catch(() => undefined);
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  return (
    <div id="view-live" className="space-y-5">
      {/* SURFACE 1: PROMINENT CLOCK, SCOPE & PAUSE/RESUME */}
      <section
        aria-label="Live watch status"
        className="overflow-hidden rounded-xl border border-slate-800 bg-[#0c121e]"
      >
        <div
          className={`flex flex-wrap items-center justify-between gap-4 px-5 py-4 transition-opacity sm:px-6 sm:py-5 ${
            isLive && !isLocked ? "opacity-100" : "opacity-70"
          }`}
        >
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span
                id="live-scope-title"
                className="font-mono text-lg font-semibold tracking-tight text-slate-50 sm:text-xl"
              >
                {symbol} · {timeframe}
              </span>
              <span
                id="live-mode-tag"
                className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                  isLocked
                    ? "bg-rose-500/15 text-rose-300"
                    : isLive
                      ? "bg-emerald-500/15 text-emerald-300"
                      : "bg-slate-800 text-slate-300"
                }`}
              >
                {isLocked ? "Locked" : isLive ? "Live" : "Paused"}
              </span>
            </div>
            <p id="live-scope-subtitle" className="text-xs text-slate-400">
              {patternId === "vwap_reclaim"
                ? "VWAP Reclaim"
                : patternId === "bull_flag"
                  ? "Bull Flag"
                  : "15m ORB"}
              {htfEnabled ? " · +15m/1h context" : ""} · Alert &gt;= {minGrade}
            </p>
          </div>

          <div className="flex items-center gap-4">
            <div className="text-left sm:text-right">
              <div
                id="live-et-clock"
                className="font-mono text-xl font-semibold tracking-tight text-slate-50 tabular-nums sm:text-2xl"
              >
                {clock.text}
              </div>
              <div
                id="live-countdown"
                className="mt-0.5 font-mono text-xs text-slate-400 tabular-nums"
              >
                {isLocked
                  ? "Locked for session"
                  : isLive
                    ? `Next ${timeframe} close in ${pad2(rm)}:${pad2(rs)}`
                    : "Live monitoring paused"}
              </div>
            </div>
            <button
              id="btn-pause-resume"
              type="button"
              disabled={isLocked}
              onClick={onTogglePause}
              className="shrink-0 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-100 hover:border-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {isLocked ? "Locked" : isLive ? "Pause" : "Resume Live"}
            </button>
          </div>
        </div>
        <div className="h-0.5 w-full bg-slate-900">
          <div
            id="live-progress-bar"
            className={`h-full transition-all ${
              isLocked ? "bg-rose-500" : isLive ? "bg-emerald-500" : "bg-slate-700"
            }`}
            style={{ width: isLocked ? "100%" : `${progressPct.toFixed(1)}%` }}
          />
        </div>
      </section>

      {/* SURFACE 2: MUTUALLY EXCLUSIVE FOCAL CARD */}
      {isLocked ? (
        <section
          id="card-state-locked"
          aria-label="Guardrail locked state"
          className="space-y-4 rounded-xl border border-slate-800 bg-[#0c121e] px-6 py-10 text-center sm:px-10"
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
        <MultiAccountMatrix
          envelope={envelope}
          alertTimeEt={alertTimeEt}
          timeframe={timeframe}
          showCad={showCad}
          fxRate={fx}
          ibkrStatus={ibkrStatus}
          onBackToWatch={onBackToWatch}
          onOpenProof={onOpenProof}
          onLogOutcome={(kind, planOverride) => onLogOutcome(kind, planOverride)}
          onStageIbkr={onStageIbkr ? (planOverride) => onStageIbkr(planOverride) : undefined}
        />
      ) : envelope && setup && plan ? (
        <article
          id="card-state-verdict"
          aria-label="Triggered setup verdict card"
          className="space-y-6 rounded-xl border border-slate-800 bg-[#0c121e] p-6 sm:p-8"
        >
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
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
              <button
                id="btn-back-to-watch"
                type="button"
                onClick={onBackToWatch}
                className="text-xs text-slate-400 underline decoration-slate-700 underline-offset-4 hover:text-slate-100"
              >
                Back to watch
              </button>
            </div>
            <h2
              id="verdict-headline"
              className="pt-1 text-2xl font-semibold tracking-tight text-slate-50 sm:text-3xl"
            >
              {actionable
                ? `${setup.direction === "short" ? "Sell" : "Buy"} ${
                    plan.recommended_contracts
                  } ${plan.execution_symbol} at ${plan.entry_price.toFixed(2)}`
                : plan.routing_decision === "SKIP_BUFFER_PRESERVATION"
                  ? "Skip — Protect Payout"
                  : "Stand Aside — Risk Guardrail"}
            </h2>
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
                disabled={!actionable}
                onClick={handleCopy}
                className="rounded-lg border border-emerald-500 bg-emerald-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-40"
              >
                {copied ? "Copied" : "Copy Bracket"}
              </button>
              {ibkrStatus?.can_stage_untransmitted && onStageIbkr ? (
                <button
                  id="btn-stage-ibkr"
                  type="button"
                  disabled={!actionable}
                  onClick={() => onStageIbkr()}
                  className="rounded-lg border border-sky-500/70 bg-sky-500/15 px-3 py-2 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {ibkrStageMessage ?? "Stage to IBKR Paper"}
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
          className="space-y-5 rounded-xl border border-slate-800 bg-[#0c121e] px-6 py-10 text-center sm:px-10 sm:py-12"
        >
          <div className="mx-auto max-w-md space-y-2">
            <h2
              id="watching-headline"
              className="text-xl font-semibold tracking-tight text-slate-50 sm:text-2xl"
            >
              {isLive
                ? `Watching ${symbol} on ${timeframe} candle closes`
                : `Monitoring paused for ${symbol} · ${timeframe}`}
            </h2>
            <p className="text-xs leading-relaxed text-slate-400">
              {isLive
                ? `You'll only be interrupted when a closed bar qualifies at Grade ${minGrade} or higher. Everything else is filtered quietly.`
                : "No background evaluations or alerts will fire until you press Resume Live."}
            </p>
          </div>

          <div className="mx-auto flex max-w-lg flex-wrap items-center justify-center gap-2 pt-1">
            <button
              id="btn-eval-clean-orb"
              type="button"
              disabled={isEvaluating}
              onClick={() => onEvaluateFixture("mnq_5m_orb_clean")}
              className="rounded-lg border border-emerald-500/60 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-40"
            >
              {isEvaluating ? "Evaluating…" : "Replay Clean MNQ ORB"}
            </button>
            <button
              id="btn-eval-wick-trap"
              type="button"
              disabled={isEvaluating}
              onClick={() => onEvaluateFixture("mnq_5m_wick_trap_chop")}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-amber-500 disabled:opacity-40"
            >
              Replay Wick Trap
            </button>
            <button
              id="btn-eval-wide-nq"
              type="button"
              disabled={isEvaluating}
              onClick={() => onEvaluateFixture("nq_5m_wide_atr_downshift")}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-sky-500 disabled:opacity-40"
            >
              Replay Wide NQ (Downshift)
            </button>
            <button
              id="btn-eval-vwap-reclaim"
              type="button"
              disabled={isEvaluating}
              onClick={() => onEvaluateFixture("mnq_5m_vwap_reclaim")}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-emerald-500 disabled:opacity-40"
            >
              Replay VWAP Reclaim
            </button>
            <button
              id="btn-eval-bull-flag"
              type="button"
              disabled={isEvaluating}
              onClick={() => onEvaluateFixture("mnq_5m_bull_flag")}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-emerald-500 disabled:opacity-40"
            >
              Replay Bull Flag
            </button>
          </div>

          <div className="mx-auto flex max-w-md flex-col gap-1.5 border-t border-slate-800 pt-4 text-xs">
            <div id="live-last-heartbeat" className="font-mono text-slate-300">
              {heartbeatMessage}
            </div>
            <div className="text-slate-400">
              Alerts: {alertChannels.length > 0 ? alertChannels.join(" + ") : "In-app only"} ·{" "}
              {activeAccount.label} ({activeAccount.account_stage})
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
