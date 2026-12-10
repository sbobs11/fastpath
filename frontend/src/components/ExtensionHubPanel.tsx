import { useState } from "react";
import {
  Activity,
  Blocks,
  Check,
  KeyRound,
  PlugZap,
  RefreshCw,
  Terminal,
} from "lucide-react";
import {
  ConnectionState,
  ExtensionManifest,
  ExtensionManifestSchema,
  ExtensionPort,
  ExtensionTransport,
  VisualizationOverlayPayload,
  VisualizationPoint,
} from "../types/contracts";

interface ExtensionHubPanelProps {
  extensions: ExtensionManifest[];
  selectedScorerId: string;
  overlay: VisualizationOverlayPayload | null;
  activeSymbol: string;
  activeCardId: string | null;
  isRefreshingOverlay: boolean;
  isRegistering: boolean;
  serverError: string | null;
  onSelectScorer: (extensionId: string) => void;
  onRefreshOverlay: () => void;
  onRegisterExtension: (manifest: ExtensionManifest) => Promise<void>;
}

const PORT_ORDER: readonly ExtensionPort[] = [
  "model_scorer",
  "data",
  "visualization",
  "broker",
  "charting",
];

const PORT_LABELS: Record<ExtensionPort, string> = {
  model_scorer: "model_scorer",
  data: "data",
  visualization: "visualization",
  broker: "broker",
  charting: "charting",
};

const TRANSPORT_PILL_STYLES: Record<ExtensionTransport, string> = {
  builtin: "border-slate-700 bg-slate-900 text-slate-300",
  python_entrypoint: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
  http_webhook: "border-amber-500/35 bg-amber-500/10 text-amber-300",
  cli_subprocess: "border-slate-600 bg-slate-800 text-slate-200",
  mcp: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
};

const CONNECTION_DOT_STYLES: Record<ConnectionState, string> = {
  connected: "bg-emerald-400",
  mock: "bg-amber-400",
  degraded: "bg-amber-400",
  disconnected: "bg-rose-400",
};

function parseRMultiple(x: string | number): number {
  if (typeof x === "number") {
    return x;
  }
  const cleaned = x.replace(/r$/i, "").trim();
  const parsed = Number.parseFloat(cleaned);
  return Number.isFinite(parsed) ? parsed : 0;
}

function getLevelClass(labelOrX: string): string {
  const lower = labelOrX.toLowerCase();
  if (lower.includes("stop")) {
    return "text-rose-300 border-rose-500/30 bg-rose-500/10";
  }
  if (lower.includes("target")) {
    return "text-emerald-300 border-emerald-500/30 bg-emerald-500/10";
  }
  return "text-slate-100 border-slate-700 bg-slate-900";
}

function formatMetricNumber(value: unknown, digits = 2): string {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value.toFixed(digits);
  }
  if (typeof value === "string" && value.trim() !== "") {
    return value;
  }
  return "—";
}

function RDistributionChart({ points }: { points: VisualizationPoint[] }) {
  const svgWidth = 420;
  const svgHeight = 156;
  const padX = 12;
  const baselineY = 128;
  const plotHeight = 104;
  const plotWidth = svgWidth - padX * 2;
  const count = Math.max(points.length, 1);
  const slotWidth = plotWidth / count;
  const barWidth = Math.min(36, Math.max(18, slotWidth * 0.6));
  const maxProb = Math.max(...points.map((pt) => pt.y), 0.35);

  return (
    <svg
      role="img"
      aria-label="Expected R-Distribution Chart"
      viewBox={`0 0 ${svgWidth} ${svgHeight}`}
      className="h-40 w-full select-none"
    >
      <line
        x1={padX - 2}
        y1={baselineY}
        x2={svgWidth - padX + 2}
        y2={baselineY}
        stroke="#334155"
        strokeWidth="1"
      />
      {points.map((point, index) => {
        const rVal = parseRMultiple(point.x);
        const tone = rVal > 0 ? "positive" : rVal < 0 ? "negative" : "neutral";
        const fillColor =
          tone === "positive" ? "#10b981" : tone === "negative" ? "#f43f5e" : "#64748b";
        const labelColor =
          tone === "positive" ? "#6ee7b7" : tone === "negative" ? "#fda4af" : "#94a3b8";

        const barHeight = Math.max(4, (Math.max(0, point.y) / maxProb) * plotHeight);
        const xPos = padX + index * slotWidth + (slotWidth - barWidth) / 2;
        const yPos = baselineY - barHeight;
        const centerX = xPos + barWidth / 2;
        const pctLabel = `${Math.round(point.y * 100)}%`;

        return (
          <g key={`${String(point.x)}-${index}`}>
            <rect
              x={xPos}
              y={yPos}
              width={barWidth}
              height={barHeight}
              rx={2}
              fill={fillColor}
              data-r-bucket={String(point.x)}
              data-bar-tone={tone}
            >
              <title>{`${String(point.x)}: ${pctLabel}`}</title>
            </rect>
            <text
              x={centerX}
              y={Math.max(12, yPos - 5)}
              textAnchor="middle"
              fill="#cbd5e1"
              fontSize="10"
              fontFamily="JetBrains Mono, monospace"
            >
              {pctLabel}
            </text>
            <text
              x={centerX}
              y={baselineY + 16}
              textAnchor="middle"
              fill={labelColor}
              fontSize="10"
              fontFamily="JetBrains Mono, monospace"
            >
              {String(point.x)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function ExtensionHubPanel({
  extensions,
  selectedScorerId,
  overlay,
  activeSymbol,
  activeCardId,
  isRefreshingOverlay,
  isRegistering,
  serverError,
  onSelectScorer,
  onRefreshOverlay,
  onRegisterExtension,
}: ExtensionHubPanelProps) {
  const [extId, setExtId] = useState("");
  const [extDisplayName, setExtDisplayName] = useState("");
  const [extEndpoint, setExtEndpoint] = useState("");
  const [extAuthEnv, setExtAuthEnv] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [registeredNotice, setRegisteredNotice] = useState<string | null>(null);

  const modelScorers = extensions.filter((ext) => ext.port === "model_scorer");
  const sortedExtensions = [...extensions].sort((a, b) => {
    const portDiff = PORT_ORDER.indexOf(a.port) - PORT_ORDER.indexOf(b.port);
    if (portDiff !== 0) {
      return portDiff;
    }
    return a.extension_id.localeCompare(b.extension_id);
  });

  const densitySeries = overlay?.series.find((s) => s.kind === "probability_density");
  const levelSeries = overlay?.series.find((s) => s.kind === "level");

  const expectedValueR = overlay?.summary_metrics?.expected_value_r;
  const confidenceMetric = overlay?.summary_metrics?.confidence_score;
  const rrMetric = overlay?.summary_metrics?.reward_to_risk;
  const directionMetric = overlay?.summary_metrics?.direction;

  const formattedEv =
    typeof expectedValueR === "number" && Number.isFinite(expectedValueR)
      ? `${expectedValueR >= 0 ? "+" : ""}${expectedValueR.toFixed(2)}R`
      : formatMetricNumber(expectedValueR);

  const formattedConfidence =
    typeof confidenceMetric === "number" && Number.isFinite(confidenceMetric)
      ? `${confidenceMetric.toFixed(2)} (${Math.round(confidenceMetric * 100)}%)`
      : "—";

  const handleRegisterSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setValidationError(null);
    setRegisteredNotice(null);

    const trimmedId = extId.trim();
    const trimmedDisplayName = extDisplayName.trim() || trimmedId;
    const trimmedEndpoint = extEndpoint.trim();
    const trimmedAuthEnv = extAuthEnv.trim();

    if (trimmedEndpoint.length === 0) {
      setValidationError("HTTP endpoint URL is required for an external ML scorer.");
      return;
    }

    if (
      trimmedAuthEnv.length > 0 &&
      (trimmedAuthEnv.toLowerCase().startsWith("sk-") ||
        trimmedAuthEnv.toLowerCase().startsWith("bearer"))
    ) {
      setValidationError(
        "auth_env_var must be an uppercase environment variable identifier, never a raw secret token."
      );
      return;
    }

    const candidate = {
      extension_id: trimmedId,
      display_name: trimmedDisplayName,
      port: "model_scorer" as const,
      transport: "http_webhook" as const,
      version: "0.1.0",
      enabled: true,
      connection_state: "connected" as const,
      description: `External HTTP ML scorer (${trimmedEndpoint})`,
      endpoint_or_command: trimmedEndpoint,
      auth_env_var: trimmedAuthEnv === "" ? null : trimmedAuthEnv,
      input_schema_name: "MarketContextPayload+StrategyDefinition",
      output_schema_name: "LLMSetupAssessment",
      capabilities: ["http_webhook", "external_ml_scorer"],
    };

    const parsed = ExtensionManifestSchema.safeParse(candidate);
    if (!parsed.success) {
      const firstIssue = parsed.error.issues[0];
      setValidationError(firstIssue?.message ?? "Invalid ML scorer extension manifest.");
      return;
    }

    try {
      await onRegisterExtension(parsed.data);
      setExtId("");
      setExtDisplayName("");
      setExtEndpoint("");
      setExtAuthEnv("");
      setRegisteredNotice(`Registered ${parsed.data.extension_id}`);
    } catch {
      // Server error is surfaced cleanly via `serverError`.
    }
  };

  return (
    <section
      aria-label="Extensions, ML Scorers and Visualization"
      className="rounded-md border border-slate-800 bg-[#0b111d]"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-3">
        <div className="flex items-center gap-2">
          <Blocks className="h-4 w-4 text-emerald-400" aria-hidden="true" />
          <div>
            <h2 className="text-sm font-semibold tracking-tight text-slate-100">
              Extension Hub, ML Scorers &amp; Payoff Visualization
            </h2>
            <p className="text-[11px] text-slate-400">
              Pluggable data, model scorer, visualization, CLI, and read-only MCP ports
            </p>
          </div>
        </div>

        <span className="font-mono text-[11px] tabular-nums text-slate-400">
          {extensions.length} ports active · {modelScorers.length} scorers
        </span>
      </div>

      {serverError ? (
        <div
          role="alert"
          className="border-b border-rose-500/30 bg-rose-950/30 px-4 py-2 text-xs text-rose-200"
        >
          {serverError}
        </div>
      ) : null}

      {/* Main 2-column split: Scorer + Visualization on left, Register + Ports on right */}
      <div className="grid grid-cols-1 divide-y divide-slate-800 lg:grid-cols-12 lg:divide-x lg:divide-y-0">
        {/* Left: Active Scorer & Declarative Visualization Overlay */}
        <div className="flex flex-col gap-3 px-4 py-3 lg:col-span-7">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="min-w-[220px] flex-1">
              <label
                htmlFor="select-scorer-extension"
                className="block text-[11px] font-medium uppercase tracking-wider text-slate-400"
              >
                Active Setup Scorer
              </label>
              <select
                id="select-scorer-extension"
                value={selectedScorerId}
                onChange={(event) => onSelectScorer(event.target.value)}
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-emerald-500 focus:outline-none"
              >
                {modelScorers.map((scorer) => (
                  <option key={scorer.extension_id} value={scorer.extension_id}>
                    {scorer.display_name} ({scorer.extension_id})
                  </option>
                ))}
              </select>
            </div>

            <button
              id="btn-refresh-overlay"
              type="button"
              disabled={isRefreshingOverlay}
              onClick={onRefreshOverlay}
              className="inline-flex items-center gap-1.5 rounded border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-emerald-500/50 hover:text-emerald-200 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isRefreshingOverlay ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              {isRefreshingOverlay ? "Refreshing..." : "Refresh Overlay"}
            </button>
          </div>

          <div className="rounded border border-slate-800 bg-slate-950/60 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-2">
              <div className="flex items-center gap-1.5">
                <Activity className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                  {overlay ? `${overlay.symbol} · ${overlay.title}` : `${activeSymbol} · Payoff Overlay`}
                </h3>
              </div>
              <span className="font-mono text-[11px] text-slate-400">
                {overlay?.source_extension_id ?? "fastpath_payoff_band"}
                {activeCardId ? ` · ${activeCardId}` : ""}
              </span>
            </div>

            {/* Summary Metrics Chips */}
            <dl className="mt-2.5 grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div className="rounded border border-slate-800 bg-[#0b111d] px-2.5 py-1.5">
                <dt className="text-[10px] uppercase tracking-wider text-slate-400">
                  Expected Value (R)
                </dt>
                <dd
                  className={`font-mono text-xs font-semibold tabular-nums ${
                    typeof expectedValueR === "number" && expectedValueR > 0
                      ? "text-emerald-300"
                      : typeof expectedValueR === "number" && expectedValueR < 0
                        ? "text-rose-300"
                        : "text-slate-100"
                  }`}
                >
                  {formattedEv}
                </dd>
              </div>

              <div className="rounded border border-slate-800 bg-[#0b111d] px-2.5 py-1.5">
                <dt className="text-[10px] uppercase tracking-wider text-slate-400">Confidence</dt>
                <dd className="font-mono text-xs font-semibold tabular-nums text-slate-100">
                  {formattedConfidence}
                </dd>
              </div>

              <div className="rounded border border-slate-800 bg-[#0b111d] px-2.5 py-1.5">
                <dt className="text-[10px] uppercase tracking-wider text-slate-400">R:R</dt>
                <dd className="font-mono text-xs font-semibold tabular-nums text-slate-100">
                  {typeof rrMetric === "number" ? `${rrMetric.toFixed(2)}R` : "—"}
                </dd>
              </div>

              <div className="rounded border border-slate-800 bg-[#0b111d] px-2.5 py-1.5">
                <dt className="text-[10px] uppercase tracking-wider text-slate-400">Direction</dt>
                <dd className="font-mono text-xs font-semibold uppercase text-slate-200">
                  {typeof directionMetric === "string" ? directionMetric : "—"}
                </dd>
              </div>
            </dl>

            {/* R-Distribution SVG */}
            <div className="mt-3">
              {densitySeries && densitySeries.points.length > 0 ? (
                <RDistributionChart points={densitySeries.points} />
              ) : (
                <div className="py-8 text-center text-xs text-slate-400">
                  No probability density series loaded.
                </div>
              )}
            </div>

            {/* Structural Levels Strip */}
            {levelSeries && levelSeries.points.length > 0 ? (
              <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-slate-800/80 pt-2">
                <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                  Structural Levels:
                </span>
                {levelSeries.points.map((pt) => (
                  <span
                    key={String(pt.x)}
                    className={`rounded border px-2 py-0.5 font-mono text-[11px] tabular-nums ${getLevelClass(
                      String(pt.x)
                    )}`}
                  >
                    {String(pt.x)}: {pt.y.toFixed(2)}
                  </span>
                ))}
              </div>
            ) : null}
          </div>
        </div>

        {/* Right: Plug In External ML Scorer + Connected Ports */}
        <div className="flex flex-col divide-y divide-slate-800 lg:col-span-5">
          {/* Plug In External ML Scorer */}
          <form onSubmit={(e) => void handleRegisterSubmit(e)} className="space-y-2.5 px-4 py-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <PlugZap className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                  Plug In External ML Scorer (HTTP Webhook)
                </h3>
              </div>
              {registeredNotice ? (
                <span className="inline-flex items-center gap-1 font-mono text-[11px] text-emerald-300">
                  <Check className="h-3 w-3" aria-hidden="true" />
                  {registeredNotice}
                </span>
              ) : null}
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div>
                <label htmlFor="input-ext-id" className="block text-[11px] text-slate-400">
                  Extension ID
                </label>
                <input
                  id="input-ext-id"
                  type="text"
                  value={extId}
                  placeholder="xgb_momentum_v1"
                  onChange={(event) => {
                    setExtId(event.target.value);
                    setValidationError(null);
                  }}
                  className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-emerald-500 focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="input-ext-display-name"
                  className="block text-[11px] text-slate-400"
                >
                  Display Name
                </label>
                <input
                  id="input-ext-display-name"
                  type="text"
                  value={extDisplayName}
                  placeholder="XGBoost Momentum Scorer"
                  onChange={(event) => {
                    setExtDisplayName(event.target.value);
                    setValidationError(null);
                  }}
                  className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-600 focus:border-emerald-500 focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label htmlFor="input-ext-endpoint" className="block text-[11px] text-slate-400">
                HTTP Endpoint URL
              </label>
              <input
                id="input-ext-endpoint"
                type="text"
                value={extEndpoint}
                placeholder="http://127.0.0.1:9100/score"
                onChange={(event) => {
                  setExtEndpoint(event.target.value);
                  setValidationError(null);
                }}
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-emerald-500 focus:outline-none"
              />
            </div>

            <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
              <div className="flex-1">
                <label
                  htmlFor="input-ext-auth-env"
                  className="flex items-center gap-1 text-[11px] text-slate-400"
                >
                  <KeyRound className="h-3 w-3 text-slate-500" aria-hidden="true" />
                  Auth Env Var Name Only (Uppercase, Never Raw Secret)
                </label>
                <input
                  id="input-ext-auth-env"
                  type="text"
                  value={extAuthEnv}
                  placeholder="XGB_SCORER_TOKEN"
                  onChange={(event) => {
                    setExtAuthEnv(event.target.value);
                    setValidationError(null);
                  }}
                  className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-emerald-500 focus:outline-none"
                />
              </div>

              <button
                id="btn-register-scorer"
                type="submit"
                disabled={isRegistering}
                className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-200 transition-colors hover:bg-emerald-500/25 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isRegistering ? "Registering..." : "Register ML Scorer"}
              </button>
            </div>

            {validationError ? (
              <p role="alert" className="text-[11px] text-rose-400">
                {validationError}
              </p>
            ) : null}
          </form>

          {/* Connected Ports List */}
          <div className="px-4 py-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Connected Ports &amp; Transports
            </h3>
            <ul className="mt-2 max-h-44 space-y-1.5 overflow-y-auto pr-1">
              {sortedExtensions.map((ext) => (
                <li
                  key={ext.extension_id}
                  data-extension-id={ext.extension_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-800 bg-slate-950/60 px-2.5 py-1.5 text-[11px]"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <span
                      className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                        CONNECTION_DOT_STYLES[ext.connection_state]
                      }`}
                    />
                    <span className="truncate font-medium text-slate-200">
                      {ext.display_name}
                    </span>
                    <span className="font-mono text-[10px] text-slate-400">
                      {ext.extension_id}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
                    <span className="rounded border border-slate-800 bg-slate-900 px-1.5 py-0.5 text-slate-300">
                      {PORT_LABELS[ext.port]}
                    </span>
                    <span
                      className={`rounded border px-1.5 py-0.5 ${
                        TRANSPORT_PILL_STYLES[ext.transport]
                      }`}
                    >
                      {ext.transport}
                    </span>
                    {ext.auth_env_var ? (
                      <span className="rounded border border-slate-800 bg-slate-900 px-1.5 py-0.5 text-amber-300">
                        {ext.auth_env_var}
                      </span>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>

      {/* Harness Bridges Quick-Commands Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 bg-slate-950/60 px-4 py-2.5 text-[11px]">
        <div className="flex items-center gap-1.5 font-medium text-slate-300">
          <Terminal className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
          <span>CLI &amp; Inbound MCP Harness Bridges:</span>
        </div>
        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
          <code className="rounded border border-slate-800 bg-[#0b111d] px-2 py-0.5 text-slate-200">
            ./fastpath batch-score --input setups.ndjson --json
          </code>
          <code className="rounded border border-slate-800 bg-[#0b111d] px-2 py-0.5 text-emerald-300">
            ./fastpath mcp-serve
          </code>
        </div>
      </div>
    </section>
  );
}
