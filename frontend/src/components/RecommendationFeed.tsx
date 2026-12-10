import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  ClipboardCheck,
  FileSpreadsheet,
  Lock,
  Minus,
  Play,
  ShieldAlert,
} from "lucide-react";
import type {
  EODReviewSummary,
  RecommendationStatus,
  TradeDirection,
  TradeRecommendationCard,
} from "../types/contracts";

interface RecommendationFeedProps {
  recommendations: TradeRecommendationCard[];
  canDraftOrders: boolean;
  draftingCardId: string | null;
  isSimulating: boolean;
  isRunningEod: boolean;
  eodReview: EODReviewSummary | null;
  activeStrategyName: string;
  activeRiskProfileName: string;
  actionError: string | null;
  onSimulateWebhook: () => void;
  onDraftTicket: (cardId: string) => void;
  onRunEodReview: () => void;
}

function formatUsd(amount: number): string {
  const sign = amount < 0 ? "-" : "";
  return `${sign}$${Math.abs(amount).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function getDirectionMeta(direction: TradeDirection): {
  label: string;
  className: string;
  icon: "long" | "short" | "flat";
} {
  switch (direction) {
    case "long":
      return {
        label: "LONG",
        className: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
        icon: "long",
      };
    case "short":
      return {
        label: "SHORT",
        className: "border-rose-500/35 bg-rose-500/10 text-rose-300",
        icon: "short",
      };
    case "flat_stand_aside":
      return {
        label: "FLAT",
        className: "border-slate-700 bg-slate-800/80 text-slate-300",
        icon: "flat",
      };
  }
}

function getStatusBadgeClass(status: RecommendationStatus): string {
  switch (status) {
    case "PENDING_HUMAN_REVIEW":
      return "border-slate-700 bg-slate-800/70 text-slate-200";
    case "BLOCKED_BY_RISK_ENGINE":
      return "border-rose-500/40 bg-rose-500/15 text-rose-300";
    case "DRAFTED_NON_EXECUTING":
      return "border-amber-500/40 bg-amber-500/15 text-amber-300";
    case "DISMISSED":
      return "border-slate-800 bg-slate-900 text-slate-400";
  }
}

function getConfidenceBarColor(score: number): string {
  if (score >= 0.7) {
    return "bg-emerald-500";
  }
  if (score >= 0.55) {
    return "bg-amber-500";
  }
  return "bg-rose-500";
}

export function RecommendationFeed({
  recommendations,
  canDraftOrders,
  draftingCardId,
  isSimulating,
  isRunningEod,
  eodReview,
  activeStrategyName,
  activeRiskProfileName,
  actionError,
  onSimulateWebhook,
  onDraftTicket,
  onRunEodReview,
}: RecommendationFeedProps) {
  return (
    <section
      aria-label="Intraday Recommendation Queue"
      className="flex flex-col gap-4"
    >
      {/* Queue Toolbar */}
      <div className="flex flex-col gap-3 rounded-md border border-slate-800 bg-slate-900/50 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            Intraday Signal &amp; FastPath Feed
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Active Evaluation:{" "}
            <span className="font-medium text-slate-200">{activeStrategyName}</span>{" "}
            ·{" "}
            <span className="font-medium text-slate-200">{activeRiskProfileName}</span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            id="btn-simulate-webhook"
            type="button"
            disabled={isSimulating}
            onClick={onSimulateWebhook}
            className="inline-flex items-center gap-1.5 rounded border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-200 transition-colors hover:bg-emerald-500/25 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            {isSimulating ? "Evaluating Setup..." : "Simulate TradingView Setup"}
          </button>

          <button
            id="btn-run-eod-review"
            type="button"
            disabled={isRunningEod}
            onClick={onRunEodReview}
            className="inline-flex items-center gap-1.5 rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-slate-600 hover:bg-slate-700/80 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
            {isRunningEod ? "Synthesizing Review..." : "Run EOD Review"}
          </button>
        </div>
      </div>

      {actionError ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-md border border-rose-500/40 bg-rose-950/30 px-4 py-2.5 text-xs text-rose-200"
        >
          <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
          <span>{actionError}</span>
        </div>
      ) : null}

      {!canDraftOrders ? (
        <div className="flex items-center gap-2 rounded-md border border-amber-500/35 bg-amber-950/20 px-4 py-2.5 text-xs text-amber-200">
          <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
          <span>
            Broker ticket staging unavailable: no active broker adapter reports{" "}
            <code className="font-mono text-amber-100">can_draft_orders = true</code>.
            Workstation degraded to signal analysis only.
          </span>
        </div>
      ) : null}

      {/* Recommendation Cards */}
      {recommendations.length === 0 ? (
        <div className="rounded-md border border-slate-800 bg-slate-900/30 px-4 py-8 text-center text-sm text-slate-400">
          No active setups in queue. Trigger a simulated TradingView alert or await live webhook.
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          {recommendations.map((card) => {
            const dirMeta = getDirectionMeta(card.direction);
            const isBlocked = card.action_status === "BLOCKED_BY_RISK_ENGINE";
            const isDrafted =
              card.action_status === "DRAFTED_NON_EXECUTING" ||
              Boolean(card.order_ticket_draft);
            const isDraftingThis = draftingCardId === card.card_id;
            const draftDisabled = isBlocked || !canDraftOrders || isDrafted || isDraftingThis;
            const confidencePct = Math.round(card.confidence_score * 100);

            return (
              <article
                key={card.card_id}
                data-card-id={card.card_id}
                className="rounded-md border border-slate-800 bg-slate-900/50"
              >
                {/* Card Header Row */}
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-3">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="font-mono text-base font-semibold tracking-tight text-slate-50">
                      {card.symbol}
                    </span>

                    <span
                      className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[11px] font-semibold uppercase ${dirMeta.className}`}
                    >
                      {dirMeta.icon === "long" ? (
                        <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                      ) : dirMeta.icon === "short" ? (
                        <ArrowDownRight className="h-3 w-3" aria-hidden="true" />
                      ) : (
                        <Minus className="h-3 w-3" aria-hidden="true" />
                      )}
                      {dirMeta.label}
                    </span>

                    <span
                      className={`rounded border px-2 py-0.5 font-mono text-[11px] ${getStatusBadgeClass(
                        card.action_status
                      )}`}
                    >
                      {card.action_status}
                    </span>

                    {card.hitl_locked ? (
                      <span className="inline-flex items-center gap-1 rounded border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 font-mono text-[11px] font-medium text-amber-300">
                        <Lock className="h-3 w-3" aria-hidden="true" />
                        HITL LOCKED
                      </span>
                    ) : null}
                  </div>

                  <div className="flex items-center gap-3 font-mono text-[11px] text-slate-400">
                    <span>{card.strategy_id}</span>
                    <span>·</span>
                    <span>{card.risk_profile_id}</span>
                  </div>
                </div>

                {/* Calibrated Confidence Meter & Key Price Specs */}
                <div className="grid grid-cols-1 gap-4 px-4 py-3 md:grid-cols-12 md:items-center">
                  {/* FastPath Score Bar */}
                  <div className="md:col-span-4">
                    <div className="flex items-baseline justify-between">
                      <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                        Calibrated Confidence
                      </span>
                      <span className="font-mono text-sm font-semibold tabular-nums text-slate-100">
                        {card.confidence_score.toFixed(2)}
                        <span className="text-xs font-normal text-slate-500"> / 1.00</span>
                      </span>
                    </div>
                    <div
                      role="progressbar"
                      aria-label={`${card.symbol} calibrated confidence`}
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={confidencePct}
                      className="mt-1.5 h-2 w-full overflow-hidden rounded-sm bg-slate-800"
                    >
                      <div
                        className={`h-full transition-all ${getConfidenceBarColor(
                          card.confidence_score
                        )}`}
                        style={{ width: `${confidencePct}%` }}
                      />
                    </div>
                  </div>

                  {/* Price & Sizing Telemetry Grid */}
                  <dl className="grid grid-cols-3 gap-x-4 gap-y-2 sm:grid-cols-6 md:col-span-8">
                    <div>
                      <dt className="text-[11px] text-slate-400">Entry</dt>
                      <dd className="font-mono text-xs font-medium tabular-nums text-slate-100">
                        {card.entry_price.toFixed(2)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] text-slate-400">Stop</dt>
                      <dd className="font-mono text-xs font-medium tabular-nums text-rose-300">
                        {card.stop_loss_price.toFixed(2)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] text-slate-400">Targets</dt>
                      <dd className="font-mono text-xs font-medium tabular-nums text-emerald-300">
                        {card.take_profit_targets.map((tp) => tp.toFixed(2)).join(" / ")}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] text-slate-400">R:R</dt>
                      <dd className="font-mono text-xs font-medium tabular-nums text-slate-100">
                        {card.reward_to_risk.toFixed(2)}R
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] text-slate-400">Size</dt>
                      <dd className="font-mono text-xs font-medium tabular-nums text-slate-100">
                        {card.recommended_quantity}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[11px] text-slate-400">Dollar Risk</dt>
                      <dd className="font-mono text-xs font-medium tabular-nums text-slate-100">
                        {formatUsd(card.dollar_risk_usd)}
                      </dd>
                    </div>
                  </dl>
                </div>

                {/* Risk Buffers + Circuit Breaker Strip */}
                <div className="border-t border-slate-800/80 bg-slate-950/50 px-4 py-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
                    <div className="flex flex-wrap items-center gap-5">
                      <span className="text-slate-400">
                        Daily Loss Buffer:{" "}
                        <span
                          className={`font-mono font-medium tabular-nums ${
                            card.risk_check.remaining_daily_loss_buffer_usd > 0 &&
                            !card.risk_check.circuit_breaker_triggered
                              ? "text-emerald-300"
                              : "text-rose-400"
                          }`}
                        >
                          {formatUsd(card.risk_check.remaining_daily_loss_buffer_usd)}
                        </span>
                      </span>

                      <span className="text-slate-400">
                        Trailing DD Buffer:{" "}
                        <span
                          className={`font-mono font-medium tabular-nums ${
                            card.risk_check.remaining_trailing_dd_buffer_usd === null ||
                            card.risk_check.remaining_trailing_dd_buffer_usd === undefined
                              ? "text-slate-300"
                              : card.risk_check.remaining_trailing_dd_buffer_usd > 0 &&
                                  !card.risk_check.circuit_breaker_triggered
                                ? "text-emerald-300"
                                : "text-rose-400"
                          }`}
                        >
                          {card.risk_check.remaining_trailing_dd_buffer_usd !== null &&
                          card.risk_check.remaining_trailing_dd_buffer_usd !== undefined
                            ? formatUsd(card.risk_check.remaining_trailing_dd_buffer_usd)
                            : "N/A (Personal)"}
                        </span>
                      </span>
                    </div>

                    <span className="font-mono text-[11px] text-slate-500">
                      Route: {card.llm_route_used}
                    </span>
                  </div>

                  {card.risk_check.circuit_breaker_triggered ||
                  card.risk_check.rejection_reasons.length > 0 ? (
                    <div className="mt-2 flex items-start gap-2 border-t border-rose-500/25 pt-2 text-xs text-rose-300">
                      <AlertTriangle
                        className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-400"
                        aria-hidden="true"
                      />
                      <div>
                        <span className="font-semibold">Risk Engine Guardrail Triggered: </span>
                        <span>
                          {card.risk_check.rejection_reasons.length > 0
                            ? card.risk_check.rejection_reasons.join(" · ")
                            : "Setup blocked by deterministic drawdown rules."}
                        </span>
                      </div>
                    </div>
                  ) : null}
                </div>

                {/* Thesis & Invalidation Details */}
                <div className="grid grid-cols-1 gap-3 border-t border-slate-800 px-4 py-3 text-xs md:grid-cols-2">
                  <div>
                    <span className="font-medium uppercase tracking-wider text-slate-400">
                      Thesis Summary
                    </span>
                    <p className="mt-1 leading-relaxed text-slate-200">{card.thesis_summary}</p>
                  </div>
                  <div>
                    <span className="font-medium uppercase tracking-wider text-slate-400">
                      Invalidation Criteria
                    </span>
                    <p className="mt-1 leading-relaxed text-slate-300">
                      {card.invalidation_reason}
                    </p>
                  </div>
                </div>

                {/* HITL Draft Ticket Preview (when staged) */}
                {card.order_ticket_draft ? (
                  <div
                    data-draft-id={card.order_ticket_draft.draft_id}
                    className="border-t border-amber-500/35 bg-amber-950/20 px-4 py-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold text-amber-200">
                        <ClipboardCheck className="h-4 w-4 text-amber-400" aria-hidden="true" />
                        <span>Staged Order Ticket Draft</span>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                        <span className="rounded border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-amber-200">
                          execution_mode: {card.order_ticket_draft.execution_mode}
                        </span>
                        <span className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-slate-300">
                          auto_execute: {String(card.order_ticket_draft.auto_execute)}
                        </span>
                      </div>
                    </div>

                    <dl className="mt-2.5 grid grid-cols-2 gap-3 border-y border-amber-500/20 py-2 font-mono text-xs tabular-nums sm:grid-cols-6">
                      <div>
                        <dt className="text-[11px] text-slate-400">Broker</dt>
                        <dd className="text-slate-100">
                          {card.order_ticket_draft.broker_provider_id}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[11px] text-slate-400">Side / Qty</dt>
                        <dd className="text-slate-100">
                          {card.order_ticket_draft.side} {card.order_ticket_draft.quantity}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[11px] text-slate-400">Order Type</dt>
                        <dd className="text-slate-100">{card.order_ticket_draft.entry_type}</dd>
                      </div>
                      <div>
                        <dt className="text-[11px] text-slate-400">Limit</dt>
                        <dd className="text-slate-100">
                          {card.order_ticket_draft.limit_price.toFixed(2)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[11px] text-slate-400">Stop</dt>
                        <dd className="text-rose-300">
                          {card.order_ticket_draft.stop_loss_price.toFixed(2)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[11px] text-slate-400">Target</dt>
                        <dd className="text-emerald-300">
                          {card.order_ticket_draft.take_profit_price.toFixed(2)}
                        </dd>
                      </div>
                    </dl>

                    <p className="mt-2 text-xs leading-relaxed text-amber-100/90">
                      {card.order_ticket_draft.human_confirmation_instructions}
                    </p>
                  </div>
                ) : null}

                {/* Action Footer */}
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 px-4 py-2.5">
                  <span className="font-mono text-[11px] text-slate-500">
                    Card {card.card_id} · {card.created_at_utc}
                  </span>

                  <button
                    id={`btn-draft-ticket-${card.card_id}`}
                    type="button"
                    disabled={draftDisabled}
                    onClick={() => onDraftTicket(card.card_id)}
                    className="inline-flex items-center gap-1.5 rounded border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-200 transition-colors hover:bg-amber-500/25 disabled:cursor-not-allowed disabled:border-slate-800 disabled:bg-slate-900 disabled:text-slate-500"
                  >
                    <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                    {isDraftingThis
                      ? "Staging Draft..."
                      : isDrafted
                        ? "Ticket Staged (Non-Executing)"
                        : isBlocked
                          ? "Blocked by Risk Engine"
                          : "Stage Non-Executing Ticket"}
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {/* Structured EOD Review Summary Panel */}
      {eodReview ? (
        <div
          aria-label="End of Day Review Summary"
          className="rounded-md border border-slate-800 bg-slate-900/60"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-3">
            <div>
              <h3 className="text-sm font-semibold text-slate-100">
                End-of-Day Discipline &amp; Edge Review
              </h3>
              <span className="font-mono text-[11px] text-slate-400">
                Session Date: {eodReview.session_date}
              </span>
            </div>
            <div className="flex items-baseline gap-2">
              <span className="text-xs text-slate-400">Discipline Score</span>
              <span className="font-mono text-base font-semibold tabular-nums text-emerald-300">
                {eodReview.discipline_score.toFixed(2)}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 px-4 py-3 text-xs md:grid-cols-2">
            <div>
              <h4 className="font-medium uppercase tracking-wider text-slate-400">
                Edge Observations
              </h4>
              <ul className="mt-1.5 list-disc space-y-1 pl-4 text-slate-200">
                {eodReview.edge_observations.map((obs, idx) => (
                  <li key={idx}>{obs}</li>
                ))}
              </ul>
            </div>
            <div>
              <h4 className="font-medium uppercase tracking-wider text-slate-400">
                Risk Adherence Notes
              </h4>
              <ul className="mt-1.5 list-disc space-y-1 pl-4 text-slate-200">
                {eodReview.risk_adherence_notes.map((note, idx) => (
                  <li key={idx}>{note}</li>
                ))}
              </ul>
            </div>
          </div>

          <div className="border-t border-slate-800 px-4 py-2.5 text-xs">
            <span className="font-medium uppercase tracking-wider text-slate-400">
              Next Session Focus:{" "}
            </span>
            <span className="text-slate-100">{eodReview.next_session_focus}</span>
          </div>
        </div>
      ) : null}
    </section>
  );
}
