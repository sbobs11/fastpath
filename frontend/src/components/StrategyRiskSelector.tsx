import { useState } from "react";
import { Check, Copy, Download, ShieldCheck, SlidersHorizontal } from "lucide-react";
import type { StrategyExportResult } from "../lib/apiClient";
import type { AccountRiskProfile, StrategyDefinition } from "../types/contracts";

interface StrategyRiskSelectorProps {
  strategies: StrategyDefinition[];
  riskProfiles: AccountRiskProfile[];
  selectedStrategyId: string;
  selectedRiskProfileId: string;
  onSelectStrategy: (strategyId: string) => void;
  onSelectRiskProfile: (profileId: string) => void;
  onExportStrategy: () => void;
  exportedYaml: StrategyExportResult | null;
  isExporting: boolean;
}

function formatUsdWhole(amount: number): string {
  return `$${amount.toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  })}`;
}

export function StrategyRiskSelector({
  strategies,
  riskProfiles,
  selectedStrategyId,
  selectedRiskProfileId,
  onSelectStrategy,
  onSelectRiskProfile,
  onExportStrategy,
  exportedYaml,
  isExporting,
}: StrategyRiskSelectorProps) {
  const [copied, setCopied] = useState(false);

  const activeStrategy =
    strategies.find((item) => item.strategy_id === selectedStrategyId) ?? strategies[0];
  const activeRiskProfile =
    riskProfiles.find((item) => item.profile_id === selectedRiskProfileId) ?? riskProfiles[0];

  const handleCopyYaml = async () => {
    if (!exportedYaml || typeof navigator === "undefined" || !navigator.clipboard) {
      return;
    }
    try {
      await navigator.clipboard.writeText(exportedYaml.yaml_text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  return (
    <section
      aria-label="Strategy and Account Risk Guardrails"
      className="rounded-md border border-slate-800 bg-slate-900/50"
    >
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
        <div>
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">
            Strategy &amp; Risk Guardrails
          </h2>
          <p className="mt-0.5 text-[11px] text-slate-400">
            Portable signal filters decoupled from account ruin caps
          </p>
        </div>

        <button
          id="btn-export-strategy"
          type="button"
          disabled={!activeStrategy || isExporting}
          onClick={onExportStrategy}
          className="inline-flex items-center gap-1.5 rounded border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-slate-600 hover:bg-slate-700/80 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Download className="h-3.5 w-3.5" aria-hidden="true" />
          {isExporting ? "Exporting..." : "Export Sanitized YAML"}
        </button>
      </div>

      {/* Decoupled Selectors */}
      <div className="grid grid-cols-1 gap-3 border-b border-slate-800 px-4 py-3">
        <div>
          <label
            htmlFor="select-strategy"
            className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
          >
            Portable Strategy Definition
          </label>
          <select
            id="select-strategy"
            value={activeStrategy?.strategy_id ?? ""}
            onChange={(event) => onSelectStrategy(event.target.value)}
            className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100 focus:border-emerald-500 focus:outline-none"
          >
            {strategies.map((strategy) => (
              <option key={strategy.strategy_id} value={strategy.strategy_id}>
                {strategy.name} ({strategy.strategy_id})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label
            htmlFor="select-risk-profile"
            className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
          >
            Account Risk Profile
          </label>
          <select
            id="select-risk-profile"
            value={activeRiskProfile?.profile_id ?? ""}
            onChange={(event) => onSelectRiskProfile(event.target.value)}
            className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100 focus:border-emerald-500 focus:outline-none"
          >
            {riskProfiles.map((profile) => (
              <option key={profile.profile_id} value={profile.profile_id}>
                {profile.name} ({profile.profile_id})
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Separated Strategy Signal Filters + LLM Rubric */}
      {activeStrategy ? (
        <div className="border-b border-slate-800 px-4 py-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
              <SlidersHorizontal className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
              <span>Signal Filters &amp; LLM Criteria</span>
            </div>
            <span className="font-mono text-[11px] text-slate-400">
              v{activeStrategy.version}
            </span>
          </div>

          <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
            {activeStrategy.description}
          </p>

          <dl className="mt-2.5 grid grid-cols-2 gap-x-3 gap-y-2 border-t border-slate-800/80 pt-2.5 text-xs">
            <div>
              <dt className="text-[11px] text-slate-400">Instruments</dt>
              <dd className="font-mono text-xs text-slate-100">
                {activeStrategy.instruments.join(", ")}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-slate-400">Timeframes</dt>
              <dd className="font-mono text-xs text-slate-100">
                {activeStrategy.timeframes.join(", ")}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-slate-400">Min RVOL / VWAP</dt>
              <dd className="font-mono text-xs tabular-nums text-slate-100">
                {activeStrategy.quantitative_filters.min_rvol.toFixed(2)}x ·{" "}
                {activeStrategy.quantitative_filters.vwap_relation}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-slate-400">Min Confidence</dt>
              <dd className="font-mono text-xs tabular-nums text-emerald-300">
                {activeStrategy.llm_criteria.min_confidence_score.toFixed(2)}
                {activeStrategy.llm_criteria.require_chart_vision ? " (Vision)" : ""}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-slate-400">ORB Window</dt>
              <dd className="font-mono text-xs tabular-nums text-slate-100">
                {activeStrategy.quantitative_filters.orb_window_minutes !== null &&
                activeStrategy.quantitative_filters.orb_window_minutes !== undefined
                  ? `${activeStrategy.quantitative_filters.orb_window_minutes}m`
                  : "N/A"}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-slate-400">Sessions</dt>
              <dd className="font-mono text-xs text-slate-100">
                {activeStrategy.quantitative_filters.allowed_sessions.join(", ")}
              </dd>
            </div>
          </dl>

          <div className="mt-2.5 border-t border-slate-800/80 pt-2 text-xs">
            <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
              AI Evaluation Rubric
            </span>
            <p className="mt-1 text-xs leading-relaxed text-slate-300">
              {activeStrategy.llm_criteria.setup_rubric}
            </p>
          </div>
        </div>
      ) : null}

      {/* Separated Account Risk Guardrails */}
      {activeRiskProfile ? (
        <div
          data-risk-profile-id={activeRiskProfile.profile_id}
          className="px-4 py-3"
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-200">
              <ShieldCheck className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
              <span>Account Risk Guardrails</span>
            </div>
            <span
              className={`rounded border px-2 py-0.5 font-mono text-[11px] ${
                activeRiskProfile.profile_type === "prop_firm_guardrails"
                  ? "border-amber-500/35 bg-amber-500/10 text-amber-300"
                  : "border-emerald-500/35 bg-emerald-500/10 text-emerald-300"
              }`}
            >
              {activeRiskProfile.profile_type}
            </span>
          </div>

          <dl className="mt-2.5 grid grid-cols-2 gap-x-3 gap-y-2 text-xs">
            <div>
              <dt className="text-[11px] text-slate-400">Starting Equity</dt>
              <dd className="font-mono text-xs font-medium tabular-nums text-slate-100">
                {formatUsdWhole(activeRiskProfile.starting_equity_usd)}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-slate-400">Risk / Trade</dt>
              <dd className="font-mono text-xs font-medium tabular-nums text-slate-100">
                {activeRiskProfile.risk_per_trade_pct.toFixed(2)}%
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-slate-400">Max Daily Loss</dt>
              <dd className="font-mono text-xs font-medium tabular-nums text-rose-300">
                {formatUsdWhole(activeRiskProfile.max_daily_loss_usd)}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-slate-400">Trailing Drawdown</dt>
              <dd className="font-mono text-xs font-medium tabular-nums text-amber-300">
                {activeRiskProfile.max_trailing_drawdown_usd !== null &&
                activeRiskProfile.max_trailing_drawdown_usd !== undefined
                  ? formatUsdWhole(activeRiskProfile.max_trailing_drawdown_usd)
                  : "None"}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-slate-400">Trailing Mode</dt>
              <dd className="font-mono text-xs text-slate-100">
                {activeRiskProfile.trailing_drawdown_mode}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-slate-400">Min R:R / Max Size</dt>
              <dd className="font-mono text-xs tabular-nums text-slate-100">
                {activeRiskProfile.min_reward_to_risk.toFixed(1)}R ·{" "}
                {activeRiskProfile.max_contracts_or_shares} max
              </dd>
            </div>
          </dl>
        </div>
      ) : null}

      {/* Sanitized YAML Preview */}
      {exportedYaml ? (
        <div
          aria-label="Sanitized YAML Export Preview"
          className="border-t border-slate-800 bg-slate-950/70 px-4 py-3"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-emerald-300">
              Sanitized Portable Strategy YAML
            </span>
            <button
              id="btn-copy-yaml"
              type="button"
              onClick={handleCopyYaml}
              className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-300 hover:border-slate-600"
            >
              {copied ? (
                <>
                  <Check className="h-3 w-3 text-emerald-400" aria-hidden="true" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" aria-hidden="true" />
                  Copy YAML
                </>
              )}
            </button>
          </div>

          <div className="mt-2">
            <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
              Stripped Sensitive Fields
            </span>
            {exportedYaml.stripped_fields.length > 0 ? (
              <div className="mt-1 flex flex-wrap gap-1">
                {exportedYaml.stripped_fields.map((field) => (
                  <span
                    key={field}
                    className="rounded border border-slate-800 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-400"
                  >
                    {field}
                  </span>
                ))}
              </div>
            ) : (
              <p className="mt-1 font-mono text-[11px] text-emerald-400">
                0 sensitive fields detected — strict allowlist enforced
              </p>
            )}
          </div>

          <pre className="mt-2 max-h-60 overflow-auto rounded border border-slate-800 bg-[#06090f] p-2.5 font-mono text-[11px] leading-relaxed text-slate-200">
            {exportedYaml.yaml_text}
          </pre>
        </div>
      ) : null}
    </section>
  );
}
