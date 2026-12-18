export interface SessionLogEntry {
  entryId: string;
  label: string;
  setup: string;
  deltaUsd: number;
  proofId: string;
}

interface HistoryModalProps {
  isOpen: boolean;
  entries: SessionLogEntry[];
  showCad: boolean;
  fxRate: number;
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
  entries,
  showCad,
  fxRate,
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
      <div className="max-h-[85vh] w-full max-w-lg space-y-4 overflow-y-auto rounded-xl border border-slate-800 bg-[#0c121e] p-6 text-slate-100">
        <div className="flex items-center justify-between gap-3">
          <h2 id="history-modal-title" className="text-base font-semibold text-slate-50">
            Session Log
          </h2>
          <div className="flex items-center gap-2">
            <button
              id="btn-reset-session"
              type="button"
              onClick={onReset}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-emerald-500"
            >
              Reset Session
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

        <div className="divide-y divide-slate-800 text-xs">
          {entries.length === 0 ? (
            <div className="py-6 text-center text-slate-400">
              No outcomes logged yet in this session.
            </div>
          ) : (
            entries.map((item) => (
              <div
                key={item.entryId}
                className="flex items-center justify-between gap-3 py-3"
              >
                <div>
                  <div className="font-medium text-slate-100">{item.label}</div>
                  <div className="font-mono text-slate-400">
                    {item.setup} · {item.proofId}
                  </div>
                </div>
                <div
                  className={`font-mono font-semibold tabular-nums ${
                    item.deltaUsd > 0
                      ? "text-emerald-400"
                      : item.deltaUsd < 0
                        ? "text-rose-400"
                        : "text-slate-400"
                  }`}
                >
                  {fmtSigned(item.deltaUsd, showCad, fxRate)}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
