import { useState } from "react";
import { IBKRStatusResponse } from "../lib/apiClient";
import { AccountState, SetupEvaluationEnvelope, TailoredOrderPlan } from "../types/contracts";

interface MultiAccountMatrixProps {
  envelope: SetupEvaluationEnvelope;
  accounts?: AccountState[];
  alertTimeEt: string;
  timeframe: string;
  showCad: boolean;
  fxRate: number;
  remainingValiditySec?: number;
  expiredUnlocked?: boolean;
  ibkrStatus?: IBKRStatusResponse | null;
  onBackToWatch: () => void;
  onOpenProof: (proofId: string) => void;
  onLogOutcome: (kind: "WIN" | "LOSS" | "SKIP", plan: TailoredOrderPlan) => void;
  onMarkTaken?: (plan: TailoredOrderPlan) => void;
  onStageIbkr?: (plan: TailoredOrderPlan) => void;
  onUnlockExpired?: () => void;
}

function fmtMoney(val: number, showSign: boolean, showCad: boolean, fxRate: number): string {
  const abs = Math.abs(val);
  const sign = val < 0 ? "-" : showSign && val > 0 ? "+" : "";
  const usd = `${sign}$${abs.toLocaleString("en-US", {
    minimumFractionDigits: abs % 1 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  })}`;
  if (!showCad) return usd;
  const cad = Math.round(abs * fxRate).toLocaleString("en-US");
  return `${usd} (≈ ${sign}CA$${cad})`;
}

function badgeClass(decision: TailoredOrderPlan["routing_decision"]): string {
  if (decision === "EXECUTE_MANUAL") return "bg-emerald-500/15 text-emerald-300";
  if (decision === "DOWNSIZED_FOR_STATE") return "bg-sky-500/15 text-sky-300";
  if (decision === "QUEUED_ROTATION_GUARD") return "bg-violet-500/15 text-violet-300";
  if (decision === "SKIP_SETUP_GRADE_FOR_STAGE") return "bg-amber-500/15 text-amber-300";
  if (decision === "BLOCKED_CIRCUIT_BREAKER") return "bg-rose-500/15 text-rose-300";
  return "bg-amber-500/15 text-amber-300";
}

export function MultiAccountMatrix({
  envelope,
  accounts = [],
  alertTimeEt,
  timeframe,
  showCad,
  fxRate,
  remainingValiditySec = 180,
  expiredUnlocked = false,
  ibkrStatus,
  onBackToWatch,
  onOpenProof,
  onLogOutcome,
  onMarkTaken,
  onStageIbkr,
  onUnlockExpired,
}: MultiAccountMatrixProps) {
  const [copiedPlanId, setCopiedPlanId] = useState<string | null>(null);
  const [copiedFieldKey, setCopiedFieldKey] = useState<string | null>(null);
  const setup = envelope.setup;
  const isExpiredLocked = remainingValiditySec <= 0 && !expiredUnlocked;
  const pad2 = (n: number) => (n < 10 ? `0${n}` : `${n}`);
  const vm = Math.floor(Math.max(0, remainingValiditySec) / 60);
  const vs = Math.max(0, remainingValiditySec) % 60;

  const copyBare = (key: string, value: number) => {
    const bare = value.toFixed(2);
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(bare).catch(() => undefined);
    }
    setCopiedFieldKey(key);
    window.setTimeout(() => setCopiedFieldKey(null), 1400);
  };

  const handleCopy = (plan: TailoredOrderPlan) => {
    const action = setup.direction === "short" ? "SELL" : "BUY";
    const isAtmPlatform =
      plan.platform_target === "topstepx" ||
      plan.platform_target === "tradovate" ||
      plan.platform_target === "ninjatrader";
    const suffix = isAtmPlatform
      ? `ATM ${plan.stop_ticks}t/${plan.target_ticks}t`
      : `SL ${plan.stop_loss_price.toFixed(2)} / TP ${plan.take_profit_price.toFixed(2)}`;
    const text = `[${plan.account_label} · ${plan.platform_target.toUpperCase()}] ${action} ${plan.recommended_contracts} ${plan.execution_symbol} (${plan.contract_tier}) @ ${plan.entry_price.toFixed(
      2
    )} | ${suffix}`;
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(text).catch(() => undefined);
    }
    setCopiedPlanId(plan.plan_id);
    window.setTimeout(() => setCopiedPlanId(null), 1500);
  };

  return (
    <article
      id="card-state-verdict"
      aria-label="Multi-account setup evaluation matrix"
      className="space-y-5 rounded-xl border border-slate-800 bg-[#0c121e] p-5 sm:p-6"
    >
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-emerald-500/15 px-2.5 py-1 text-xs font-medium text-emerald-300">
              Grade {setup.setup_grade} · {setup.symbol} {timeframe} ({setup.pattern_id}) ·{" "}
              {Math.round(setup.calibrated_probability * 100)}% conf · {alertTimeEt}
            </span>
            {setup.confluence_patterns && setup.confluence_patterns.length > 0 ? (
              <span
                id="verdict-confluence-badge"
                className="rounded-full border border-sky-500/50 bg-sky-500/15 px-2 py-0.5 font-mono text-[11px] font-medium text-sky-200"
              >
                +{setup.confluence_patterns.join(", +")} confluence
              </span>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              id="signal-validity-pill"
              className={`rounded-full px-2.5 py-0.5 font-mono text-[11px] font-medium tabular-nums ${
                remainingValiditySec <= 0
                  ? "bg-rose-500/15 text-rose-300"
                  : remainingValiditySec <= 30
                    ? "bg-amber-500/15 text-amber-300"
                    : "bg-emerald-500/15 text-emerald-300"
              }`}
            >
              {remainingValiditySec <= 0
                ? "Signal Expired"
                : remainingValiditySec <= 30
                  ? `Aging · 00:${pad2(vs)} left`
                  : `Entry window · ${pad2(vm)}:${pad2(vs)}`}
            </span>
            {remainingValiditySec <= 0 && !expiredUnlocked && onUnlockExpired ? (
              <button
                id="btn-unlock-expired"
                type="button"
                onClick={onUnlockExpired}
                className="text-[11px] text-amber-300 underline underline-offset-2"
              >
                Unlock
              </button>
            ) : null}
          </div>
          <div className="flex items-center gap-3">
            <button
              id="btn-open-proof"
              type="button"
              onClick={() => onOpenProof(setup.proof_id)}
              className="text-xs text-slate-400 underline decoration-slate-700 underline-offset-4 hover:text-slate-100"
            >
              Proof
            </button>
            <button
              id="btn-back-to-watch"
              type="button"
              onClick={onBackToWatch}
              className="text-xs text-slate-400 underline decoration-slate-700 underline-offset-4 hover:text-slate-100"
            >
              Back to watch
            </button>
          </div>
        </div>
        <h2
          id="verdict-headline"
          className="text-xl font-semibold tracking-tight text-slate-50 sm:text-2xl"
        >
          1 setup → {envelope.account_plans.length} tailored account plans
        </h2>
        <p className="text-xs text-slate-400">
          {setup.direction === "short" ? "Short" : "Long"} @ {setup.reference_entry_price.toFixed(2)}{" "}
          · Stop {setup.structural_stop_price.toFixed(2)} ({setup.stop_ticks}t) · 0 extra AI tokens
        </p>
      </div>

      {envelope.portfolio_warnings.length > 0 ? (
        <div
          id="portfolio-warnings-banner"
          className="rounded-lg border border-violet-500/40 bg-violet-500/10 px-3.5 py-2.5 text-xs text-violet-200"
        >
          {envelope.portfolio_warnings.join(" ")}
        </div>
      ) : null}

      <div id="multi-account-matrix" className="space-y-3">
        {envelope.account_plans.map((plan) => {
          const actionable =
            (plan.routing_decision === "EXECUTE_MANUAL" ||
              plan.routing_decision === "DOWNSIZED_FOR_STATE") &&
            plan.recommended_contracts >= 1;
          const matchingAcc = accounts.find((a) => a.account_id === plan.account_id);
          const activePos = matchingAcc?.active_position ?? null;
          return (
            <div
              key={plan.plan_id}
              data-testid={`matrix-row-${plan.account_id}`}
              className="space-y-3 rounded-lg border border-slate-800 bg-slate-950/90 p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-slate-50">{plan.account_label}</span>
                  <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                    {plan.account_stage}
                  </span>
                  <span
                    className={`rounded px-2 py-0.5 font-mono text-[11px] font-semibold ${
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
                  {activePos ? (
                    <span
                      className={`rounded px-2 py-0.5 font-mono text-[11px] ${
                        activePos.bracket_hit_status === "STOP_HIT"
                          ? "bg-rose-500/15 text-rose-300"
                          : activePos.bracket_hit_status === "TARGET_HIT"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-sky-500/15 text-sky-300"
                      }`}
                    >
                      {activePos.bracket_hit_status === "STOP_HIT"
                        ? "Stop Hit"
                        : activePos.bracket_hit_status === "TARGET_HIT"
                          ? "Target Hit"
                          : "In-Flight (OPEN)"}
                    </span>
                  ) : null}
                </div>
                <span
                  className={`rounded-full px-2.5 py-0.5 font-mono text-[11px] font-medium ${badgeClass(
                    plan.routing_decision
                  )}`}
                >
                  {plan.routing_decision}
                </span>
              </div>

              <div className="grid grid-cols-2 gap-3 font-mono text-xs tabular-nums sm:grid-cols-4">
                <div>
                  <div className="font-sans text-slate-400">Size</div>
                  <div className="mt-0.5 font-semibold text-slate-100">
                    {plan.recommended_contracts}x {plan.execution_symbol}
                  </div>
                </div>
                <div>
                  <div className="font-sans text-slate-400">Target R</div>
                  <div className="mt-0.5 font-semibold text-emerald-400">
                    +{plan.applied_r_multiple.toFixed(2)}R
                  </div>
                </div>
                <div>
                  <div className="font-sans text-slate-400">Risk</div>
                  <div className="mt-0.5 font-semibold text-slate-100">
                    {actionable ? fmtMoney(-plan.dollar_risk_usd, true, showCad, fxRate) : "$0"}
                  </div>
                </div>
                <div>
                  <div className="font-sans text-slate-400">DD Risked</div>
                  <div className="mt-0.5 font-semibold text-slate-100">
                    {plan.pct_of_dd_floor_risked.toFixed(1)}%
                  </div>
                </div>
              </div>

              <p className="text-xs leading-relaxed text-slate-400">{plan.tailoring_rationale}</p>

              {actionable ? (
                <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-300">
                  {plan.atm_template_hint ? (
                    <span className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-slate-200">
                      {plan.atm_template_hint}
                    </span>
                  ) : null}
                  {plan.worst_acceptable_entry_price != null ? (
                    <span className="text-amber-300">
                      Max fill {setup.direction === "short" ? ">=" : "<="}{" "}
                      {plan.worst_acceptable_entry_price.toFixed(2)}
                    </span>
                  ) : null}
                </div>
              ) : null}

              <div className="flex flex-wrap items-center gap-2 border-t border-slate-800/80 pt-3">
                <button
                  id={`btn-copy-${plan.account_id}`}
                  type="button"
                  disabled={!actionable || isExpiredLocked}
                  onClick={() => handleCopy(plan)}
                  className="rounded-md border border-emerald-500/70 bg-emerald-500/15 px-2.5 py-1 text-xs font-medium text-emerald-200 hover:bg-emerald-500/25 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {copiedPlanId === plan.plan_id ? "Copied" : "Copy"}
                </button>
                <button
                  id={`btn-copy-entry-${plan.account_id}`}
                  type="button"
                  disabled={!actionable || isExpiredLocked}
                  onClick={() => copyBare(`en-${plan.plan_id}`, plan.entry_price)}
                  className="rounded-md border border-slate-700 bg-slate-900 px-2 py-1 font-mono text-[11px] text-sky-200 hover:border-sky-500 disabled:opacity-40"
                >
                  {copiedFieldKey === `en-${plan.plan_id}` ? "Copied" : `EN ${plan.entry_price.toFixed(2)}`}
                </button>
                <button
                  id={`btn-copy-sl-${plan.account_id}`}
                  type="button"
                  disabled={!actionable || isExpiredLocked}
                  onClick={() => copyBare(`sl-${plan.plan_id}`, plan.stop_loss_price)}
                  className="rounded-md border border-slate-700 bg-slate-900 px-2 py-1 font-mono text-[11px] text-rose-200 hover:border-rose-500 disabled:opacity-40"
                >
                  {copiedFieldKey === `sl-${plan.plan_id}` ? "Copied" : `SL ${plan.stop_loss_price.toFixed(2)}`}
                </button>
                <button
                  id={`btn-copy-tp-${plan.account_id}`}
                  type="button"
                  disabled={!actionable || isExpiredLocked}
                  onClick={() => copyBare(`tp-${plan.plan_id}`, plan.take_profit_price)}
                  className="rounded-md border border-slate-700 bg-slate-900 px-2 py-1 font-mono text-[11px] text-emerald-200 hover:border-emerald-500 disabled:opacity-40"
                >
                  {copiedFieldKey === `tp-${plan.plan_id}` ? "Copied" : `TP ${plan.take_profit_price.toFixed(2)}`}
                </button>
                {ibkrStatus?.can_stage_untransmitted && onStageIbkr ? (
                  <button
                    id={`btn-stage-${plan.account_id}`}
                    type="button"
                    disabled={!actionable || isExpiredLocked}
                    onClick={() => onStageIbkr(plan)}
                    className="rounded-md border border-sky-500/70 bg-sky-500/15 px-2.5 py-1 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Stage IBKR
                  </button>
                ) : null}
                {onMarkTaken ? (
                  <button
                    id={`btn-take-${plan.account_id}`}
                    type="button"
                    disabled={!actionable || Boolean(activePos) || isExpiredLocked}
                    onClick={() => onMarkTaken(plan)}
                    className="rounded-md border border-sky-500/60 bg-sky-500/10 px-2.5 py-1 text-xs font-medium text-sky-200 hover:bg-sky-500/20 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    {activePos ? "In-Flight" : "Taken"}
                  </button>
                ) : null}
                <button
                  id={`btn-win-${plan.account_id}`}
                  type="button"
                  disabled={!actionable}
                  onClick={() => onLogOutcome("WIN", plan)}
                  className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 font-mono text-xs text-slate-200 hover:border-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Won
                </button>
                <button
                  id={`btn-loss-${plan.account_id}`}
                  type="button"
                  disabled={!actionable}
                  onClick={() => onLogOutcome("LOSS", plan)}
                  className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 font-mono text-xs text-slate-200 hover:border-rose-500 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Lost
                </button>
                <button
                  id={`btn-skip-${plan.account_id}`}
                  type="button"
                  onClick={() => onLogOutcome("SKIP", plan)}
                  className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-300 hover:border-slate-500"
                >
                  Skip
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </article>
  );
}
