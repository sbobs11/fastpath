import { AnalyticsSummary, TradeOutcome } from "../types/contracts";

interface HistoryModalProps {
  isOpen: boolean;
  outcomes: TradeOutcome[];
  analytics: AnalyticsSummary | null;
  showCad: boolean;
  fxRate: number;
  onExportCsv: () => void;
  onReset: () => void;
  onClose: () => void;
}

function fmtSigned(val: number, showCad: boolean, fxRate: number): string {
  const abs = Math.abs(val);
  const sign = val < 0 ? "-" : val > 0 ? "+" : "";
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

export function HistoryModal({
  isOpen,
  outcomes,
  analytics,
  showCad,
  fxRate,
  onExportCsv,
  onReset,
  onClose,
}: HistoryModalProps) {
  if (!isOpen) {
    return null;
  }

  return (
    <div
      id="modal-history"
      role="dialog"
      aria-modal="true"
      aria-labelledby="history-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm"
      onClick={(ev) => {
        if (ev.target === ev.currentTarget) {
          onClose();
        }
      }}
    >
      <div className="max-h-[85vh] w-full max-w-2xl space-y-4 overflow-y-auto rounded-xl border border-slate-800 bg-[#0c121e] p-6 text-slate-100">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="history-modal-title" className="text-base font-semibold text-slate-50">
            Outcome Log &amp; Analytics
          </h2>
          <div className="flex items-center gap-2">
            <button
              id="btn-export-csv"
              type="button"
              onClick={onExportCsv}
              className="rounded-lg border border-emerald-500/60 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20"
            >
              Export CSV
            </button>
            <button
              id="btn-reset-session"
              type="button"
              onClick={onReset}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-emerald-500"
            >
              Reset View
            </button>
            <button
              id="btn-close-history"
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-emerald-500"
            >
              Close
            </button>
          </div>
        </div>

        {analytics ? (
          <div
            id="analytics-kpi-strip"
            className="grid grid-cols-2 gap-3 rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs sm:grid-cols-5"
          >
            <div>
              <div className="text-slate-400">Win Rate</div>
              <div className="mt-0.5 font-mono font-semibold text-slate-50 tabular-nums">
                {Math.round(analytics.win_rate * 100)}%
              </div>
            </div>
            <div>
              <div className="text-slate-400">Avg R</div>
              <div className="mt-0.5 font-mono font-semibold text-slate-50 tabular-nums">
                {analytics.avg_realized_r.toFixed(2)}R
              </div>
            </div>
            <div>
              <div className="text-slate-400">Net PnL</div>
              <div
                className={`mt-0.5 font-mono font-semibold tabular-nums ${
                  analytics.net_realized_pnl_usd >= 0 ? "text-emerald-400" : "text-rose-400"
                }`}
              >
                {fmtSigned(analytics.net_realized_pnl_usd, showCad, fxRate)}
              </div>
            </div>
            <div>
              <div className="text-slate-400">Brier</div>
              <div className="mt-0.5 font-mono font-semibold text-slate-50 tabular-nums">
                {analytics.brier_score != null ? analytics.brier_score.toFixed(3) : "n/a"}
              </div>
            </div>
            <div>
              <div className="text-slate-400">S1 Vetoes</div>
              <div className="mt-0.5 font-mono font-semibold text-sky-300 tabular-nums">
                {analytics.stage1_veto_count}
              </div>
            </div>
          </div>
        ) : null}

        <div className="divide-y divide-slate-800 text-xs">
          {outcomes.length === 0 ? (
            <div className="py-6 text-center text-slate-400">
              No outcomes logged yet in this session.
            </div>
          ) : (
            outcomes.map((item) => (
              <div
                key={item.outcome_id}
                className="flex items-center justify-between gap-3 py-3"
              >
                <div>
                  <div className="font-medium text-slate-100">
                    {item.status} · {item.setup_grade} ({Math.round(item.predicted_probability * 100)}%)
                  </div>
                  <div className="font-mono text-slate-400">
                    {item.contracts}x {item.execution_symbol} · {item.pattern_id} · {item.proof_id}
                  </div>
                </div>
                <div
                  className={`font-mono font-semibold tabular-nums ${
                    item.realized_pnl_usd > 0
                      ? "text-emerald-400"
                      : item.realized_pnl_usd < 0
                        ? "text-rose-400"
                        : "text-slate-400"
                  }`}
                >
                  {fmtSigned(item.realized_pnl_usd, showCad, fxRate)}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
