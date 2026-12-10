import { Check, Minus } from "lucide-react";
import type { CapabilitiesManifest, ConnectionState } from "../types/contracts";

interface ProviderCapabilitiesBarProps {
  providers: CapabilitiesManifest[];
  isLoading?: boolean;
}

interface CapabilityDescriptor {
  key: keyof Pick<
    CapabilitiesManifest,
    | "can_stream_quotes"
    | "can_receive_webhooks"
    | "can_read_positions"
    | "can_draft_orders"
    | "supports_mcp"
  >;
  label: string;
}

const CAPABILITY_ITEMS: readonly CapabilityDescriptor[] = [
  { key: "can_stream_quotes", label: "Quotes" },
  { key: "can_receive_webhooks", label: "Webhooks" },
  { key: "can_read_positions", label: "Positions" },
  { key: "can_draft_orders", label: "Draft Ticket" },
  { key: "supports_mcp", label: "MCP" },
];

const CONNECTION_BADGE_STYLES: Record<
  ConnectionState,
  { badge: string; dot: string; label: string }
> = {
  connected: {
    badge: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
    dot: "bg-emerald-400",
    label: "connected",
  },
  mock: {
    badge: "border-amber-500/35 bg-amber-500/10 text-amber-300",
    dot: "bg-amber-400",
    label: "mock",
  },
  degraded: {
    badge: "border-amber-500/40 bg-amber-500/15 text-amber-300",
    dot: "bg-amber-400",
    label: "degraded",
  },
  disconnected: {
    badge: "border-rose-500/35 bg-rose-500/10 text-rose-300",
    dot: "bg-rose-400",
    label: "disconnected",
  },
};

export function ProviderCapabilitiesBar({
  providers,
  isLoading = false,
}: ProviderCapabilitiesBarProps) {
  return (
    <section
      aria-label="Provider Capabilities"
      className="rounded-md border border-slate-800 bg-slate-900/40"
    >
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Provider Capabilities &amp; Telemetry Matrix
        </h2>
        <span className="font-mono text-[11px] tabular-nums text-slate-400">
          {isLoading ? "Syncing adapters..." : `${providers.length} adapters registered`}
        </span>
      </div>

      {providers.length === 0 ? (
        <div className="px-4 py-3 text-xs text-slate-400">
          No broker or charting adapters reporting capabilities.
        </div>
      ) : (
        <div className="grid grid-cols-1 divide-y divide-slate-800 lg:grid-cols-3 lg:divide-x lg:divide-y-0">
          {providers.map((provider) => {
            const stateStyle = CONNECTION_BADGE_STYLES[provider.connection_state];
            return (
              <div
                key={provider.provider_id}
                data-provider-id={provider.provider_id}
                className="flex flex-col justify-between gap-2.5 px-4 py-3"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-sm font-medium text-slate-100">
                        {provider.display_name}
                      </span>
                    </div>
                    <span className="font-mono text-[11px] uppercase tracking-wide text-slate-400">
                      {provider.adapter_type} · {provider.provider_id}
                    </span>
                  </div>

                  <span
                    className={`inline-flex shrink-0 items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[11px] uppercase tracking-wide ${stateStyle.badge}`}
                  >
                    <span className={`h-1.5 w-1.5 rounded-full ${stateStyle.dot}`} />
                    {stateStyle.label}
                  </span>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {CAPABILITY_ITEMS.map(({ key, label }) => {
                    const enabled = provider[key];
                    return (
                      <span
                        key={key}
                        data-capability={label}
                        data-capability-enabled={enabled ? "true" : "false"}
                        aria-label={`${provider.display_name} ${label}: ${
                          enabled ? "supported" : "unsupported"
                        }`}
                        className={
                          enabled
                            ? "inline-flex items-center gap-1 rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-300"
                            : "inline-flex items-center gap-1 rounded border border-slate-800 bg-slate-950/70 px-2 py-0.5 text-[11px] font-medium text-slate-500 line-through"
                        }
                      >
                        {enabled ? (
                          <Check className="h-3 w-3 text-emerald-400" aria-hidden="true" />
                        ) : (
                          <Minus className="h-3 w-3 text-slate-600" aria-hidden="true" />
                        )}
                        {label}
                      </span>
                    );
                  })}
                </div>

                {provider.notes ? (
                  <p className="text-[11px] leading-relaxed text-slate-400">{provider.notes}</p>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
