import { useEffect, useState } from "react";
import { ProvenanceRecord } from "../types/contracts";

interface ProofModalProps {
  isOpen: boolean;
  record: ProvenanceRecord | null;
  error: string | null;
  isLiveApi?: boolean;
  onClose: () => void;
}

export function ProofModal({ isOpen, record, error, isLiveApi = false, onClose }: ProofModalProps) {
  const [imgFailed, setImgFailed] = useState(false);

  useEffect(() => {
    setImgFailed(false);
  }, [record?.proof_id]);

  if (!isOpen) {
    return null;
  }

  return (
    <div
      id="modal-proof"
      role="dialog"
      aria-modal="true"
      aria-labelledby="proof-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm"
      onClick={(ev) => {
        if (ev.target === ev.currentTarget) {
          onClose();
        }
      }}
    >
      <div className="max-h-[88vh] w-full max-w-2xl space-y-5 overflow-y-auto rounded-xl border border-slate-800 bg-[#0c121e] p-6 text-slate-100">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="proof-modal-title" className="text-base font-semibold text-slate-50">
              Proof &amp; Audit Trace
            </h2>
            {record ? (
              <p className="mt-0.5 font-mono text-xs text-slate-400">
                proof_id: {record.proof_id} · {record.symbol} {record.timeframe} ·{" "}
                {record.tokens_spent} tokens
              </p>
            ) : null}
          </div>
          <button
            id="btn-close-proof"
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-emerald-500"
          >
            Close
          </button>
        </div>

        {error ? (
          <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
            {error}
          </div>
        ) : null}

        {record ? (
          <>
            <div className="space-y-1.5">
              <div className="text-xs font-medium text-slate-400">
                Stage 0 Deterministic Evaluation Trace
              </div>
              <pre className="overflow-x-auto whitespace-pre-wrap rounded-lg border border-slate-800 bg-slate-950 p-3.5 font-mono text-xs text-emerald-300">
                {record.stage0_trace}
              </pre>
            </div>

            {record.stage1_decision ? (
              <div className="space-y-1.5" data-testid="proof-stage1-section">
                <div className="text-xs font-medium text-slate-400">
                  Stage 1 DecisionEngine ({record.stage1_decision.provider_used} ·{" "}
                  {record.stage1_decision.latency_ms.toFixed(1)} ms ·{" "}
                  {record.stage1_decision.input_tokens} in-tok)
                </div>
                <pre className="overflow-x-auto whitespace-pre-wrap rounded-lg border border-slate-800 bg-slate-950 p-3.5 font-mono text-xs text-sky-300">
                  {record.stage1_decision.answers
                    .map((ans) =>
                      ans.probability_true != null
                        ? `${ans.question_id}: p=${ans.probability_true.toFixed(3)}`
                        : `${ans.question_id}: ${ans.selected_option ?? "n/a"} (${ans.confidence.toFixed(2)})`
                    )
                    .join("\n")}
                </pre>
              </div>
            ) : null}

            {record.stage2_prompt_sha256 ? (
              <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3.5 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-slate-300">
                    Stage 2 Chart Vision &amp; Bear Critique
                  </span>
                  {record.stage2_vision_verdict ? (
                    <span
                      className={`rounded-full px-2 py-0.5 font-mono text-[11px] font-medium ${
                        record.stage2_vision_verdict === "VETO_VISUAL_TRAP"
                          ? "bg-rose-500/15 text-rose-300"
                          : record.stage2_vision_verdict === "WEAK_STRUCTURE_CAUTION"
                            ? "bg-amber-500/15 text-amber-300"
                            : "bg-emerald-500/15 text-emerald-300"
                      }`}
                    >
                      {record.stage2_vision_verdict}
                    </span>
                  ) : null}
                </div>
                <div className="font-mono text-[11px] text-slate-400">
                  stage2_prompt_sha256: {record.stage2_prompt_sha256.slice(0, 16)}…
                  {record.stage2_chart_sha256
                    ? ` · chart_sha256: ${record.stage2_chart_sha256.slice(0, 12)}…`
                    : ""}
                </div>
                {record.stage2_vision_notes ? (
                  <p className="text-xs leading-relaxed text-slate-300">
                    {record.stage2_vision_notes}
                  </p>
                ) : null}
                {isLiveApi && !imgFailed ? (
                  <img
                    src={`/api/proof/${encodeURIComponent(record.proof_id)}/chart.png`}
                    alt="Annotated Stage 2 setup chart"
                    onError={() => setImgFailed(true)}
                    className="mt-2 w-full rounded border border-slate-800"
                  />
                ) : null}
              </div>
            ) : null}

            {record.account_evaluation_traces.length > 0 ? (
              <div className="space-y-1.5">
                <div className="text-xs font-medium text-slate-400">
                  AccountEvaluator Sizing Trace (0 Extra AI Tokens)
                </div>
                <pre className="overflow-x-auto whitespace-pre-wrap rounded-lg border border-slate-800 bg-slate-950 p-3.5 font-mono text-xs text-slate-200">
                  {record.account_evaluation_traces.join("\n")}
                </pre>
              </div>
            ) : null}

            <div className="space-y-1.5">
              <div className="text-xs font-medium text-slate-400">
                Audited Closed Bars ({record.input_bars.length})
              </div>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left font-mono text-xs tabular-nums">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-400">
                      <th className="py-1.5 pr-2 font-medium">Timestamp (UTC)</th>
                      <th className="px-2 py-1.5 font-medium">Open</th>
                      <th className="px-2 py-1.5 font-medium">High</th>
                      <th className="px-2 py-1.5 font-medium">Low</th>
                      <th className="px-2 py-1.5 font-medium">Close</th>
                      <th className="py-1.5 pl-2 text-right font-medium">Vol</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {record.input_bars.slice(-5).map((bar) => (
                      <tr key={bar.timestamp_utc}>
                        <td className="py-1.5 pr-2 text-slate-300">
                          {bar.timestamp_utc.slice(11, 16)}
                        </td>
                        <td className="px-2 py-1.5">{bar.open.toFixed(2)}</td>
                        <td className="px-2 py-1.5">{bar.high.toFixed(2)}</td>
                        <td className="px-2 py-1.5">{bar.low.toFixed(2)}</td>
                        <td className="px-2 py-1.5">{bar.close.toFixed(2)}</td>
                        <td className="py-1.5 pl-2 text-right">{bar.volume}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        ) : !error ? (
          <div className="py-6 text-center text-xs text-slate-400">Loading proof record…</div>
        ) : null}
      </div>
    </div>
  );
}
