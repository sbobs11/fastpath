import { useState } from "react";
import { IBKRStatusResponse } from "../lib/apiClient";
import { SetupEvaluationEnvelope, TailoredOrderPlan } from "../types/contracts";

interface MultiAccountMatrixProps {
  envelope: SetupEvaluationEnvelope;
  alertTimeEt: string;
  timeframe: string;
  showCad: boolean;
  fxRate: number;
  ibkrStatus?: IBKRStatusResponse | null;
  onBackToWatch: () => void;
  onOpenProof: (proofId: string) => void;
  onLogOutcome: (kind: "WIN" | "LOSS" | "SKIP", plan: TailoredOrderPlan) => void;
  onStageIbkr?: (plan: TailoredOrderPlan) => void;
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
  if (decision === "BLOCKED_CIRCUIT_BREAKER") return "bg-rose-500/15 text-rose-300";
  return "bg-amber-500/15 text-amber-300";
}

export function MultiAccountMatrix({
  envelope,
  alertTimeEt,
  timeframe,
  showCad,
  fxRate,
  ibkrStatus,
  onBackToWatch,
  onOpenProof,
  onLogOutcome,
  onStageIbkr,
}: MultiAccountMatrixProps) {
  const [copiedPlanId, setCopiedPlanId] = useState<string | null>(null);
  const setup = envelope.setup;

  const handleCopy = (plan: TailoredOrderPlan) => {
    const action = setup.direction === "short" ? "SELL" : "BUY";
    const text = `[${plan.account_label}] ${action} ${plan.recommended_contracts} ${plan.execution_symbol} @ ${plan.entry_price.toFixed(
      2
    )} | Stop ${plan.stop_loss_price.toFixed(2)} (-${plan.stop_ticks}t) | Target ${plan.take_profit_price.toFixed(
      2
    )} (+${plan.target_ticks}t)`;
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
          <span className="rounded-full bg-emerald-500/15 px-2.5 py-1 text-xs font-medium text-emerald-300">
            Grade {setup.setup_grade} · {setup.symbol} {timeframe} ({setup.pattern_id}) ·{" "}
            {Math.round(setup.calibrated_probability * 100)}% conf · {alertTimeEt}
          </span>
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

              <div className="flex flex-wrap items-center gap-2 border-t border-slate-800/80 pt-3">
                <button
                  id={`btn-copy-${plan.account_id}`}
                  type="button"
                  disabled={!actionable}
                  onClick={() => handleCopy(plan)}
                  className="rounded-md border border-emerald-500/70 bg-emerald-500/15 px-2.5 py-1 text-xs font-medium text-emerald-200 hover:bg-emerald-500/25 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {copiedPlanId === plan.plan_id ? "Copied" : "Copy"}
                </button>
                {ibkrStatus?.can_stage_untransmitted && onStageIbkr ? (
                  <button
                    id={`btn-stage-${plan.account_id}`}
                    type="button"
                    disabled={!actionable}
                    onClick={() => onStageIbkr(plan)}
                    className="rounded-md border border-sky-500/70 bg-sky-500/15 px-2.5 py-1 text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Stage IBKR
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
