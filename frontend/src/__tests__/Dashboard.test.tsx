import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../components/LegacyWorkstation";
import { OFFLINE_SEED_DATA, resetOfflineSeedState } from "../lib/apiClient";
import {
  ExtensionManifest,
  ExtensionManifestSchema,
  LLMRouteConfigSchema,
  TradeRecommendationCardSchema,
  VisualizationOverlayPayloadSchema,
} from "../types/contracts";

function mockJsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function createLiveFetchMock(overrides?: {
  providers?: unknown;
  catalog?: unknown;
  routing?: unknown;
  recommendations?: unknown;
  extensions?: unknown;
  visualizationOverlay?: unknown;
  onPutRouting?: (body: unknown) => unknown;
  onDraftTicket?: (url: string, body: unknown) => unknown;
  onSimulateWebhook?: (url: string, body: unknown) => unknown;
  onExportStrategy?: (body: unknown) => unknown;
  onEodReview?: (body: unknown) => unknown;
  onRegisterExtension?: (body: unknown) => unknown;
  onVisualizationOverlay?: (body: unknown) => unknown;
}) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const parsedBody =
      typeof init?.body === "string" && init.body.length > 0
        ? (JSON.parse(init.body) as unknown)
        : undefined;

    if (url.startsWith("/api/providers/capabilities") && method === "GET") {
      return mockJsonResponse(overrides?.providers ?? OFFLINE_SEED_DATA.providers);
    }
    if (url.startsWith("/api/strategies/export") && method === "POST") {
      if (overrides?.onExportStrategy) {
        return mockJsonResponse(overrides.onExportStrategy(parsedBody));
      }
      return new Response("Unavailable", { status: 503 });
    }
    if (url.startsWith("/api/strategies") && method === "GET") {
      return mockJsonResponse(overrides?.catalog ?? OFFLINE_SEED_DATA.catalog);
    }
    if (url.startsWith("/api/routing") && method === "GET") {
      return mockJsonResponse(overrides?.routing ?? OFFLINE_SEED_DATA.routing);
    }
    if (url.startsWith("/api/routing") && method === "PUT") {
      if (overrides?.onPutRouting) {
        return mockJsonResponse(overrides.onPutRouting(parsedBody));
      }
      const validated = LLMRouteConfigSchema.parse(parsedBody);
      return mockJsonResponse(validated);
    }
    if (url.startsWith("/api/recommendations/") && url.endsWith("/draft-ticket") && method === "POST") {
      if (overrides?.onDraftTicket) {
        return mockJsonResponse(overrides.onDraftTicket(url, parsedBody));
      }
      return new Response("Unavailable", { status: 503 });
    }
    if (url.startsWith("/api/recommendations") && method === "GET") {
      return mockJsonResponse(overrides?.recommendations ?? OFFLINE_SEED_DATA.recommendations);
    }
    if (url.startsWith("/api/webhooks/tradingview") && method === "POST") {
      if (overrides?.onSimulateWebhook) {
        return mockJsonResponse(overrides.onSimulateWebhook(url, parsedBody));
      }
      return new Response("Unavailable", { status: 503 });
    }
    if (url.startsWith("/api/review/eod") && method === "POST") {
      if (overrides?.onEodReview) {
        return mockJsonResponse(overrides.onEodReview(parsedBody));
      }
      return mockJsonResponse(OFFLINE_SEED_DATA.eodReview);
    }
    if (url.startsWith("/api/extensions/register") && method === "POST") {
      if (overrides?.onRegisterExtension) {
        return mockJsonResponse(overrides.onRegisterExtension(parsedBody));
      }
      const validated = ExtensionManifestSchema.parse(parsedBody);
      return mockJsonResponse(validated);
    }
    if (url.startsWith("/api/extensions") && method === "GET") {
      const parsedUrl = new URL(url, "http://localhost");
      const portFilter = parsedUrl.searchParams.get("port");
      const baseExtensions = (overrides?.extensions ??
        OFFLINE_SEED_DATA.extensions) as ExtensionManifest[];
      const filtered = portFilter
        ? baseExtensions.filter((ext) => ext.port === portFilter)
        : baseExtensions;
      return mockJsonResponse(filtered);
    }
    if (url.startsWith("/api/visualizations/overlay") && method === "POST") {
      if (overrides?.onVisualizationOverlay) {
        return mockJsonResponse(overrides.onVisualizationOverlay(parsedBody));
      }
      const baseOverlay = VisualizationOverlayPayloadSchema.parse(
        overrides?.visualizationOverlay ?? OFFLINE_SEED_DATA.visualizationOverlay
      );
      const reqBody = (parsedBody ?? {}) as { symbol?: string; extension_id?: string };
      return mockJsonResponse({
        ...baseOverlay,
        symbol: reqBody.symbol ?? baseOverlay.symbol,
        source_extension_id: reqBody.extension_id ?? baseOverlay.source_extension_id,
      });
    }

    return new Response("Not Found", { status: 404 });
  });
}

describe("FastPath Intraday Workstation", () => {
  beforeEach(() => {
    resetOfflineSeedState();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("renders a single h1 with FastPath branding, Rockson Probabilities attribution, and semantic landmarks", async () => {
    vi.stubGlobal("fetch", createLiveFetchMock());

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("connection-mode-badge")).toHaveAttribute("data-mode", "live");
    });

    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(within(headings[0]).getByAltText("FastPath Trading")).toHaveAttribute(
      "src",
      "/branding/fastpath-trading-logo-w-name-landscape-transparent.png"
    );
    expect(screen.getByAltText("Rockson Probabilities")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/by Rockson Probabilities/i);
    expect(document.body.textContent).not.toMatch(/FastAPI Live/i);
    expect(document.body.textContent).not.toMatch(/TradePilot/i);

    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("main")).toBeInTheDocument();
    expect(screen.getAllByRole("region").length).toBeGreaterThanOrEqual(4);
  });

  it("displays ProviderCapabilitiesBar badges accurately and degrades gracefully when ticket drafting is unsupported", async () => {
    const noDraftProviders = OFFLINE_SEED_DATA.providers.map((provider) => ({
      ...provider,
      can_draft_orders: false,
    }));

    vi.stubGlobal(
      "fetch",
      createLiveFetchMock({
        providers: noDraftProviders,
      })
    );

    render(<App />);

    const capRegion = screen.getByRole("region", { name: "Provider Capabilities" });
    await waitFor(() => {
      expect(screen.getByTestId("connection-mode-badge")).toHaveAttribute("data-mode", "live");
    });

    expect(within(capRegion).getAllByText("Draft Ticket")).toHaveLength(3);
    expect(within(capRegion).getAllByText("Webhooks")).toHaveLength(3);
    expect(within(capRegion).getAllByText("Positions")).toHaveLength(3);
    expect(within(capRegion).getAllByText("MCP")).toHaveLength(3);
    expect(within(capRegion).getAllByText("Quotes")).toHaveLength(3);

    const tvCard = capRegion.querySelector('[data-provider-id="tradingview_webhook"]');
    expect(tvCard).not.toBeNull();
    const tvWebhooks = tvCard?.querySelector('[data-capability="Webhooks"]');
    const tvDraft = tvCard?.querySelector('[data-capability="Draft Ticket"]');
    expect(tvWebhooks).toHaveAttribute("data-capability-enabled", "true");
    expect(tvDraft).toHaveAttribute("data-capability-enabled", "false");

    // Verify graceful degradation when no broker supports drafting
    expect(
      screen.getByText(/Broker ticket staging unavailable/i)
    ).toBeInTheDocument();
    const draftButton = document.getElementById("btn-draft-ticket-card_es_orb_001");
    expect(draftButton).toBeDisabled();
  });

  it("switches strategy (vwap_rebound) and risk profile (personal_compounding vs prop_firm_50k) and updates displayed guardrails", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", createLiveFetchMock());

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId("connection-mode-badge")).toHaveAttribute("data-mode", "live");
    });

    const strategySelect = document.getElementById("select-strategy") as HTMLSelectElement;
    const riskSelect = document.getElementById("select-risk-profile") as HTMLSelectElement;
    expect(strategySelect).toBeInTheDocument();
    expect(riskSelect).toBeInTheDocument();

    // Initially prop_firm_50k is selected
    const guardrailsSection = screen.getByRole("region", {
      name: "Strategy and Account Risk Guardrails",
    });
    expect(within(guardrailsSection).getByText("prop_firm_guardrails")).toBeInTheDocument();
    expect(within(guardrailsSection).getByText("$50,000")).toBeInTheDocument();
    expect(within(guardrailsSection).getByText("$2,000")).toBeInTheDocument();
    expect(within(guardrailsSection).getByText("intraday_unrealized")).toBeInTheDocument();

    // Switch strategy to vwap_rebound
    await user.selectOptions(strategySelect, "vwap_rebound");
    expect(strategySelect.value).toBe("vwap_rebound");
    expect(
      within(guardrailsSection).getByText(/Controlled retrace into session VWAP/i)
    ).toBeInTheDocument();

    // Switch risk profile to personal_compounding
    await user.selectOptions(riskSelect, "personal_compounding");
    expect(riskSelect.value).toBe("personal_compounding");
    expect(within(guardrailsSection).getByText("personal_compounding")).toBeInTheDocument();
    expect(within(guardrailsSection).getByText("$100,000")).toBeInTheDocument();
    expect(within(guardrailsSection).getByText("1.00%")).toBeInTheDocument();
    expect(within(guardrailsSection).getByText("$2,500")).toBeInTheDocument();
    expect(within(guardrailsSection).getByText("None")).toBeInTheDocument();
  });

  it("stages a non-executing ticket showing NON_EXECUTING_DRAFT and HITL instructions, while blocked cards remain disabled", async () => {
    const user = userEvent.setup();
    // Use offline fallback (fetch rejects) to also verify seamless standalone fallback
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("Backend offline");
      })
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("connection-mode-badge")).toHaveTextContent(
        "Standalone Offline Mode"
      );
    });

    // Risk-blocked card must remain disabled
    const blockedDraftButton = document.getElementById("btn-draft-ticket-card_nq_vwap_002");
    expect(blockedDraftButton).toBeDisabled();

    // Stage ticket for approved card
    const stageButton = document.getElementById("btn-draft-ticket-card_es_orb_001");
    expect(stageButton).not.toBeDisabled();
    await user.click(stageButton!);

    await waitFor(() => {
      expect(screen.getByText(/execution_mode: NON_EXECUTING_DRAFT/i)).toBeInTheDocument();
    });

    expect(screen.getByText(/auto_execute: false/i)).toBeInTheDocument();
    expect(screen.getByText(/HITL NON-EXECUTING DRAFT/i)).toBeInTheDocument();
    expect(document.getElementById("btn-draft-ticket-card_es_orb_001")).toBeDisabled();
  });

  it("updates a LiteLLM route (triage -> gemini), validates via Zod, and rejects raw secret strings", async () => {
    const user = userEvent.setup();
    const putBodies: unknown[] = [];

    vi.stubGlobal(
      "fetch",
      createLiveFetchMock({
        onPutRouting: (body) => {
          putBodies.push(body);
          return LLMRouteConfigSchema.parse(body);
        },
      })
    );

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId("connection-mode-badge")).toHaveAttribute("data-mode", "live");
    });

    const providerSelect = document.getElementById("select-provider-triage") as HTMLSelectElement;
    const modelInput = document.getElementById("input-model-triage") as HTMLInputElement;
    const envInput = document.getElementById("input-env-triage") as HTMLInputElement;
    const saveButton = document.getElementById("btn-save-route-triage") as HTMLButtonElement;

    // First verify raw secret format is blocked before network call
    await user.selectOptions(providerSelect, "gemini");
    await user.clear(envInput);
    await user.type(envInput, "sk-raw-secret-123");
    await user.click(saveButton);

    expect(
      screen.getByText(/api_key_env_var must be an uppercase env var identifier/i)
    ).toBeInTheDocument();
    expect(putBodies).toHaveLength(0);

    // Fix env var name to valid uppercase identifier and save
    await user.clear(envInput);
    await user.type(envInput, "GEMINI_API_KEY");
    await user.clear(modelInput);
    await user.type(modelInput, "gemini/gemini-2.5-flash");
    await user.click(saveButton);

    await waitFor(() => {
      expect(putBodies).toHaveLength(1);
    });

    const savedPayload = LLMRouteConfigSchema.parse(putBodies[0]);
    expect(savedPayload.task_type).toBe("triage");
    expect(savedPayload.provider).toBe("gemini");
    expect(savedPayload.model_id).toBe("gemini/gemini-2.5-flash");
    expect(savedPayload.api_key_env_var).toBe("GEMINI_API_KEY");
  });

  it("exports sanitized YAML with zero credentials, tokens, or account balances", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("Offline");
      })
    );

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId("connection-mode-badge")).toHaveTextContent(
        "Standalone Offline Mode"
      );
    });

    const exportBtn = document.getElementById("btn-export-strategy") as HTMLButtonElement;
    await user.click(exportBtn);

    const preview = await screen.findByLabelText("Sanitized YAML Export Preview");
    const preBlock = preview.querySelector("pre");
    expect(preBlock).not.toBeNull();
    const yamlText = preBlock?.textContent ?? "";

    expect(yamlText).toContain('exported_by: "FastPath"');
    expect(yamlText).toContain('strategy_id: "orb_breakout"');
    expect(yamlText).toContain("risk_profile: null");
    expect(yamlText).not.toMatch(/GEMINI_API_KEY|ANTHROPIC_API_KEY|sk-|Bearer/i);
    expect(yamlText).not.toMatch(/current_equity_usd|high_water_mark_usd|account_alias/);

    expect(within(preview).getByText("bearer_token")).toBeInTheDocument();
    expect(within(preview).getByText("high_water_mark_usd")).toBeInTheDocument();
  });

  it("parses live backend ExportResult (yaml_content, sanitized_fields_removed, bundle) with Zod", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      createLiveFetchMock({
        onExportStrategy: () => ({
          yaml_content:
            "bundle_version: '1.0'\nexported_by: FastPath\nstrategy:\n  strategy_id: orb_breakout\n",
          sanitized_fields_removed: ["api_key", "account_alias", "high_water_mark_usd"],
          bundle: {
            bundle_version: "1.0",
            exported_by: "FastPath",
            strategy: OFFLINE_SEED_DATA.catalog.strategies[0],
            risk_profile: null,
          },
        }),
      })
    );

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId("connection-mode-badge")).toHaveAttribute("data-mode", "live");
    });

    const exportBtn = document.getElementById("btn-export-strategy") as HTMLButtonElement;
    await user.click(exportBtn);

    const preview = await screen.findByLabelText("Sanitized YAML Export Preview");
    const preBlock = preview.querySelector("pre");
    expect(preBlock?.textContent).toContain("exported_by: FastPath");
    expect(within(preview).getByText("api_key")).toBeInTheDocument();
    expect(within(preview).getByText("account_alias")).toBeInTheDocument();
    expect(within(preview).getByText("high_water_mark_usd")).toBeInTheDocument();
  });

  it("simulates a TradingView setup and runs structured EOD review with Zod validation", async () => {
    const user = userEvent.setup();
    const simulatedCard = TradeRecommendationCardSchema.parse({
      card_id: "card_live_tv_999",
      created_at_utc: "2026-12-05T15:30:00Z",
      symbol: "SPY",
      strategy_id: "orb_breakout",
      risk_profile_id: "prop_firm_50k",
      direction: "long",
      action_status: "PENDING_HUMAN_REVIEW",
      hitl_locked: true,
      entry_price: 598.4,
      stop_loss_price: 597.2,
      take_profit_targets: [600.8, 602.0],
      reward_to_risk: 2.0,
      recommended_quantity: 4,
      dollar_risk_usd: 240.0,
      confidence_score: 0.87,
      thesis_summary: "SPY cleared 15m opening range with broad sector participation.",
      invalidation_reason: "Loss of 597.20 invalidates breakout thesis.",
      risk_check: {
        approved: true,
        circuit_breaker_triggered: false,
        recommended_quantity: 4,
        dollar_risk_usd: 240.0,
        reward_to_risk: 2.0,
        remaining_daily_loss_buffer_usd: 820.0,
        remaining_trailing_dd_buffer_usd: 1640.0,
        rejection_reasons: [],
      },
      order_ticket_draft: null,
      llm_route_used: "mock/mock-triage-v1",
    });

    vi.stubGlobal(
      "fetch",
      createLiveFetchMock({
        onSimulateWebhook: () => simulatedCard,
      })
    );

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId("connection-mode-badge")).toHaveAttribute("data-mode", "live");
    });

    await user.click(document.getElementById("btn-simulate-webhook")!);

    await waitFor(() => {
      expect(screen.getByText("SPY")).toBeInTheDocument();
    });
    expect(screen.getByText("0.87")).toBeInTheDocument();

    await user.click(document.getElementById("btn-run-eod-review")!);
    const eodSection = await screen.findByLabelText("End of Day Review Summary");
    expect(within(eodSection).getByText("0.89")).toBeInTheDocument();
    expect(
      within(eodSection).getByText(/Zero daily loss or trailing drawdown/i)
    ).toBeInTheDocument();
  });

  it("switches active scorer to quant_bayesian_scorer, passes scorer_extension_id on simulation, and renders the declarative R-distribution SVG overlay", async () => {
    const user = userEvent.setup();
    const webhookUrls: string[] = [];
    const overlayBodies: unknown[] = [];

    const bayesianCard = TradeRecommendationCardSchema.parse({
      ...OFFLINE_SEED_DATA.recommendations[0],
      card_id: "card_bayes_es_101",
      symbol: "ES",
      confidence_score: 0.81,
      llm_route_used: "extension/quant_bayesian_scorer",
    });

    vi.stubGlobal(
      "fetch",
      createLiveFetchMock({
        onSimulateWebhook: (url) => {
          webhookUrls.push(url);
          return bayesianCard;
        },
        onVisualizationOverlay: (body) => {
          overlayBodies.push(body);
          return OFFLINE_SEED_DATA.visualizationOverlay;
        },
      })
    );

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId("connection-mode-badge")).toHaveAttribute("data-mode", "live");
    });

    const extensionSection = screen.getByRole("region", {
      name: "Extensions, ML Scorers and Visualization",
    });

    const scorerSelect = document.getElementById(
      "select-scorer-extension"
    ) as HTMLSelectElement;
    expect(scorerSelect).toBeInTheDocument();
    expect(scorerSelect.value).toBe("litellm_gateway");

    await user.selectOptions(scorerSelect, "quant_bayesian_scorer");
    expect(scorerSelect.value).toBe("quant_bayesian_scorer");

    const chartSvg = within(extensionSection).getByRole("img", {
      name: "Expected R-Distribution Chart",
    });
    expect(chartSvg).toBeInTheDocument();
    expect(chartSvg.querySelectorAll("rect")).toHaveLength(7);
    expect(within(extensionSection).getByText("Expected Value (R)")).toBeInTheDocument();
    expect(within(extensionSection).getByText(/Stop: 5940\.00/i)).toBeInTheDocument();
    expect(within(extensionSection).getByText(/Entry: 5942\.50/i)).toBeInTheDocument();
    expect(within(extensionSection).getByText(/Target 1: 5947\.50/i)).toBeInTheDocument();

    await user.click(document.getElementById("btn-simulate-webhook")!);
    await waitFor(() => {
      expect(webhookUrls).toHaveLength(1);
    });
    expect(webhookUrls[0]).toContain("scorer_extension_id=quant_bayesian_scorer");

    await user.click(document.getElementById("btn-refresh-overlay")!);
    await waitFor(() => {
      expect(overlayBodies.length).toBeGreaterThanOrEqual(2);
    });
  });

  it("registers a new external HTTP ML scorer via ExtensionHubPanel and rejects raw lowercase secrets in auth_env_var", async () => {
    const user = userEvent.setup();
    const registerBodies: unknown[] = [];

    vi.stubGlobal(
      "fetch",
      createLiveFetchMock({
        onRegisterExtension: (body) => {
          registerBodies.push(body);
          return ExtensionManifestSchema.parse(body);
        },
      })
    );

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId("connection-mode-badge")).toHaveAttribute("data-mode", "live");
    });

    const extIdInput = document.getElementById("input-ext-id") as HTMLInputElement;
    const extDisplayInput = document.getElementById(
      "input-ext-display-name"
    ) as HTMLInputElement;
    const extEndpointInput = document.getElementById("input-ext-endpoint") as HTMLInputElement;
    const extAuthEnvInput = document.getElementById("input-ext-auth-env") as HTMLInputElement;
    const registerButton = document.getElementById("btn-register-scorer") as HTMLButtonElement;
    const scorerSelect = document.getElementById(
      "select-scorer-extension"
    ) as HTMLSelectElement;

    // 1. Reject empty endpoint before any API request
    await user.type(extIdInput, "xgb_momentum_v1");
    await user.type(extDisplayInput, "XGBoost Momentum Scorer");
    await user.click(registerButton);

    expect(
      screen.getByText(/HTTP endpoint URL is required/i)
    ).toBeInTheDocument();
    expect(registerBodies).toHaveLength(0);

    // 2. Reject raw/lowercase secret string before any API request
    await user.type(extEndpointInput, "http://127.0.0.1:9100/score");
    await user.type(extAuthEnvInput, "lowercase_raw_secret");
    await user.click(registerButton);

    expect(
      screen.getByText(/auth_env_var must be an uppercase env var identifier/i)
    ).toBeInTheDocument();
    expect(registerBodies).toHaveLength(0);

    // 3. Replace with valid uppercase env var identifier and register
    await user.clear(extAuthEnvInput);
    await user.type(extAuthEnvInput, "XGB_SCORER_TOKEN");
    await user.click(registerButton);

    await waitFor(() => {
      expect(registerBodies).toHaveLength(1);
    });

    const registeredManifest = ExtensionManifestSchema.parse(registerBodies[0]);
    expect(registeredManifest.extension_id).toBe("xgb_momentum_v1");
    expect(registeredManifest.port).toBe("model_scorer");
    expect(registeredManifest.transport).toBe("http_webhook");
    expect(registeredManifest.endpoint_or_command).toBe("http://127.0.0.1:9100/score");
    expect(registeredManifest.auth_env_var).toBe("XGB_SCORER_TOKEN");

    await waitFor(() => {
      const optionValues = Array.from(scorerSelect.options).map((opt) => opt.value);
      expect(optionValues).toContain("xgb_momentum_v1");
    });
  });
});

