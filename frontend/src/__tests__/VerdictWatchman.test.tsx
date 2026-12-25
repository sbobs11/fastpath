import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { resetOfflineWatchmanState } from "../lib/apiClient";

describe("VerdictWatchman App (Slices 1–6)", () => {
  beforeEach(() => {
    resetOfflineWatchmanState();
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: vi.fn().mockResolvedValue(undefined),
      },
    });
  });

  it("renders prominent FastPath Trading logo, armed perimeter highlight, session badge, and collapsed details/sandbox panels", async () => {
    const user = userEvent.setup();
    render(<App />);

    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(within(headings[0]).getByAltText("FastPath Trading")).toHaveAttribute(
      "src",
      "/branding/fastpath-trading-logo-w-name-landscape-transparent.png"
    );
    expect(screen.getByAltText("Rockson Probabilities")).toHaveAttribute(
      "src",
      "/branding/rock-prob-logo-w-name-landscape-transparent.png"
    );
    expect(document.body.textContent).not.toMatch(/by Rockson Probabilities/i);
    expect(document.body.textContent).not.toMatch(/HITL non-executing co-pilot/i);
    expect(document.body.textContent).not.toMatch(/FastAPI Live/i);

    expect(document.getElementById("live-scope-title")).toHaveTextContent("MNQ · 5m");
    expect(document.getElementById("live-et-clock")?.textContent).toMatch(/^\d{2}:\d{2}:\d{2} ET$/);
    expect(document.getElementById("live-market-session-badge")).not.toBeNull();
    expect(document.getElementById("live-details-panel")).toBeNull();
    expect(document.getElementById("live-sandbox-panel")).toBeNull();

    const perimeter = document.getElementById("live-watch-perimeter");
    expect(perimeter).toHaveAttribute("data-watch-state", "armed");
    expect(document.getElementById("live-mode-tag")).toHaveTextContent("Armed");

    const pauseBtn = document.getElementById("btn-pause-resume") as HTMLButtonElement;
    expect(pauseBtn).toHaveTextContent("Disarm / Pause");
    await user.click(pauseBtn);

    expect(perimeter).toHaveAttribute("data-watch-state", "paused");
    expect(pauseBtn).toHaveTextContent("Arm Live Watch");
    expect(document.getElementById("live-mode-tag")).toHaveTextContent("Disarmed");
    expect(document.getElementById("live-countdown")).toHaveTextContent("Live monitoring paused");

    await user.click(pauseBtn);
    expect(perimeter).toHaveAttribute("data-watch-state", "armed");
    expect(pauseBtn).toHaveTextContent("Disarm / Pause");
    expect(document.getElementById("live-mode-tag")).toHaveTextContent("Armed");
  });

  it("evaluates clean MNQ ORB from sandbox drawer, shows verdict card, Why toggle, Copy, Proof modal, and logs Won", async () => {
    const user = userEvent.setup();
    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("watchman-mode-badge")).toHaveTextContent("Standalone Offline");
    });

    await user.click(document.getElementById("btn-toggle-sandbox") as HTMLButtonElement);
    await user.click(document.getElementById("btn-eval-clean-orb") as HTMLButtonElement);

    await waitFor(() => {
      expect(document.getElementById("card-state-verdict")).not.toBeNull();
    });

    expect(document.getElementById("verdict-headline")?.textContent).toMatch(/Buy \d+ MNQ at 21460\.00/);
    expect(document.getElementById("verdict-risk")?.textContent).toContain("CA$");
    expect(document.getElementById("verdict-target")?.textContent).toContain("CA$");

    // Toggle "Why this works"
    expect(document.getElementById("verdict-why-panel")).toBeNull();
    await user.click(document.getElementById("btn-toggle-why") as HTMLButtonElement);
    expect(document.getElementById("verdict-why-panel")).not.toBeNull();

    // Copy Bracket
    const writeTextSpy = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue(undefined);
    const copyBtn = document.getElementById("btn-copy-bracket") as HTMLButtonElement;
    await user.click(copyBtn);
    expect(writeTextSpy).toHaveBeenCalledTimes(1);
    expect(copyBtn).toHaveTextContent("Copied");

    // Open Proof modal and verify audited bars & trace
    await user.click(document.getElementById("btn-open-proof") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("modal-proof")).not.toBeNull();
      expect(screen.getByText(/Stage 0 Deterministic Evaluation Trace/i)).toBeInTheDocument();
    });
    const proofModal = document.getElementById("modal-proof") as HTMLElement;
    expect(within(proofModal).getByText(/0 tokens/i)).toBeInTheDocument();
    expect(within(proofModal).getByText(/Audited Closed Bars \(8\)/i)).toBeInTheDocument();
    await user.click(document.getElementById("btn-close-proof") as HTMLButtonElement);
    expect(document.getElementById("modal-proof")).toBeNull();

    // Log Won outcome and verify History (1) + updated buffer pill
    const pillBefore = document.getElementById("btn-header-prop-pill")?.textContent;
    await user.click(document.getElementById("btn-log-win") as HTMLButtonElement);

    await waitFor(() => {
      expect(document.getElementById("card-state-watching")).not.toBeNull();
    });
    expect(document.getElementById("btn-open-history")).toHaveTextContent("History (1)");
    expect(document.getElementById("btn-header-prop-pill")?.textContent).not.toEqual(pillBefore);
  });

  it("locks Configure settings by default until Unlock is clicked, while allowing AI provider connection tests", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-tab-config") as HTMLButtonElement);
    expect(document.getElementById("view-config")).not.toBeNull();
    expect(document.getElementById("cfg-edit-guard-banner")).toHaveAttribute(
      "data-config-locked",
      "true"
    );

    const stageSelect = document.getElementById("cfg-account-stage") as HTMLSelectElement;
    expect(stageSelect).toBeDisabled();

    // Redundant top pattern dropdown and Built-In mock test card are removed
    expect(document.getElementById("cfg-pattern")).toBeNull();
    expect(document.getElementById("ai-card-mock")).toBeNull();
    expect(document.getElementById("btn-test-ai-mock")).toBeNull();

    // Unified OpenRouter connection test stays usable even when configuration is locked
    await waitFor(() => {
      expect(document.getElementById("ai-card-openrouter")).not.toBeNull();
    });
    await user.click(document.getElementById("btn-test-ai-openrouter") as HTMLButtonElement);
    await waitFor(() => {
      expect(screen.getByTestId("ai-status-openrouter")).toHaveTextContent("Env Var Not Set");
    });

    // Explicit unlock enables editing; Lock Settings re-locks it
    await user.click(document.getElementById("btn-unlock-config") as HTMLButtonElement);
    expect(document.getElementById("cfg-edit-guard-banner")).toHaveAttribute(
      "data-config-locked",
      "false"
    );
    expect(stageSelect).not.toBeDisabled();

    await user.click(document.getElementById("btn-lock-config") as HTMLButtonElement);
    expect(stageSelect).toBeDisabled();
  });

  it("downsizes risk and R-target in Configure when unlocked and stage switches to EVAL_NEAR_TARGET", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-toggle-sandbox") as HTMLButtonElement);
    await user.click(document.getElementById("btn-eval-clean-orb") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("verdict-target-label")).toHaveTextContent("Target (+1.50R)");
    });
    const freshRiskText = document.getElementById("verdict-risk")?.textContent ?? "";

    await user.click(document.getElementById("btn-tab-config") as HTMLButtonElement);
    await user.click(document.getElementById("btn-unlock-config") as HTMLButtonElement);
    const stageSelect = document.getElementById("cfg-account-stage") as HTMLSelectElement;
    await user.selectOptions(stageSelect, "EVAL_NEAR_TARGET");

    await user.click(document.getElementById("btn-tab-live") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("verdict-target-label")).toHaveTextContent("Target (+1.33R)");
    });
    expect(document.getElementById("verdict-risk")?.textContent).not.toEqual(freshRiskText);
    expect(document.getElementById("verdict-rationale")?.textContent).toContain("EVAL_NEAR_TARGET");
  });

  it("rejects api_key YAML and accepts valid custom RuleProfile YAML in Configure after unlocking", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-tab-config") as HTMLButtonElement);
    await user.click(document.getElementById("btn-unlock-config") as HTMLButtonElement);
    await user.click(document.getElementById("btn-toggle-yaml") as HTMLButtonElement);

    const editor = document.getElementById("cfg-yaml-editor") as HTMLTextAreaElement;
    const applyBtn = document.getElementById("btn-apply-yaml") as HTMLButtonElement;

    const poisoned = `${editor.value}\napi_key: "sk-live-secret-123456"`;
    fireEvent.change(editor, { target: { value: poisoned } });
    await user.click(applyBtn);

    await waitFor(() => {
      expect(document.getElementById("cfg-yaml-status")?.textContent).toMatch(/forbidden|api_key/i);
    });

    const cleanCustom = [
      'profile_id: "custom_apex_50k"',
      'firm_name: "Apex"',
      'display_name: "Apex 50K Eval"',
      'profile_type: "prop_firm_guardrails"',
      'platform_target: "tradovate"',
      'account_currency: "USD"',
      "starting_equity_usd: 50000",
      'trailing_drawdown_mode: "intraday_unrealized"',
      "max_trailing_drawdown_usd: 2500",
      "max_daily_loss_usd: 1000",
      'daily_loss_mode: "soft_daily_pause"',
      "default_risk_per_trade_usd: 150",
      'mandatory_flatten_time_et: "16:45"',
    ].join("\n");

    fireEvent.change(editor, { target: { value: cleanCustom } });
    await user.click(applyBtn);

    await waitFor(() => {
      expect(document.getElementById("cfg-yaml-status")?.textContent).toContain(
        "Validated & loaded 'Apex 50K Eval'"
      );
    });
  });

  it("replays VWAP Reclaim, shows Stage 1 Proof details, logs outcome, and displays Analytics & CSV export", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-toggle-sandbox") as HTMLButtonElement);
    await user.click(document.getElementById("btn-eval-vwap-reclaim") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("card-state-verdict")).not.toBeNull();
    });
    expect(document.getElementById("live-scope-subtitle")?.textContent).toContain("VWAP Reclaim");

    await user.click(document.getElementById("btn-open-proof") as HTMLButtonElement);
    await waitFor(() => {
      expect(screen.getByTestId("proof-stage1-section")).toBeInTheDocument();
    });
    expect(screen.getByText(/stage2_prompt_sha256:/i)).toBeInTheDocument();
    await user.click(document.getElementById("btn-close-proof") as HTMLButtonElement);

    await user.click(document.getElementById("btn-log-win") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("btn-open-history")).toHaveTextContent("History (1)");
    });

    await user.click(document.getElementById("btn-open-history") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("analytics-kpi-strip")).not.toBeNull();
    });
    expect(document.getElementById("analytics-kpi-strip")?.textContent).toContain("100%");
    expect(document.getElementById("analytics-kpi-strip")?.textContent).toContain("Brier");
    expect(document.getElementById("btn-export-csv")).not.toBeNull();
    await user.click(document.getElementById("btn-export-csv") as HTMLButtonElement);
  });

  it("seeds 4-account demo portfolio and renders tailored MultiAccountMatrix on clean ORB replay", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-tab-config") as HTMLButtonElement);
    await user.click(document.getElementById("btn-unlock-config") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("btn-seed-portfolio")).not.toBeNull();
    });
    await user.click(document.getElementById("btn-seed-portfolio") as HTMLButtonElement);

    await waitFor(() => {
      expect(document.getElementById("btn-header-prop-pill")?.textContent).toContain(
        "Portfolio · 4 accounts"
      );
    });

    await user.click(document.getElementById("btn-tab-live") as HTMLButtonElement);
    await user.click(document.getElementById("btn-toggle-sandbox") as HTMLButtonElement);
    await user.click(document.getElementById("btn-eval-clean-orb") as HTMLButtonElement);

    await waitFor(() => {
      expect(document.getElementById("multi-account-matrix")).not.toBeNull();
    });

    expect(document.getElementById("portfolio-warnings-banner")).not.toBeNull();
    expect(screen.getByTestId("matrix-row-acc-topstep-fresh").textContent).toContain(
      "EXECUTE_MANUAL"
    );
    expect(screen.getByTestId("matrix-row-acc-topstep-near").textContent).toContain(
      "DOWNSIZED_FOR_STATE"
    );
    expect(screen.getByTestId("matrix-row-acc-bulenox-floor").textContent).toContain(
      "QUEUED_ROTATION_GUARD"
    );
    expect(screen.getByTestId("matrix-row-acc-mffu-payout").textContent).toContain(
      "SKIP_BUFFER_PRESERVATION"
    );
  });

  it("supports JJ Simon Fair Price Reversion, Opening Drive (50/76), Taken in-flight, and Shock News Drift veto", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-toggle-sandbox") as HTMLButtonElement);
    await user.click(document.getElementById("btn-toggle-details") as HTMLButtonElement);

    // 1. Shock News Drift toggle vetoes Fair Price Reversion at Stage 1
    await user.click(document.getElementById("btn-toggle-news-drift") as HTMLButtonElement);
    expect(document.getElementById("btn-toggle-news-drift")).toHaveTextContent(
      "Simulate Shock News Drift: ON"
    );
    await user.click(document.getElementById("btn-eval-fair-price-rev") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("live-last-heartbeat")?.textContent).toContain(
        "unexpected_news_repricing"
      );
    });
    expect(document.getElementById("card-state-verdict")).toBeNull();

    // 2. Turning Shock News Drift OFF allows Fair Price Reversion short card -> mark Taken in-flight
    await user.click(document.getElementById("btn-toggle-news-drift") as HTMLButtonElement);
    await user.click(document.getElementById("btn-eval-fair-price-rev") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("card-state-verdict")).not.toBeNull();
    });
    expect(document.getElementById("verdict-headline")?.textContent).toMatch(/Sell \d+ MNQ/);
    await user.click(document.getElementById("btn-take-position") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("btn-take-position")).toHaveTextContent("In-Flight (OPEN)");
    });
    await user.click(document.getElementById("btn-back-to-watch") as HTMLButtonElement);

    // 3. Replaying Opening Drive (50/76) while in-flight is blocked by concurrent position guard
    await user.click(document.getElementById("btn-eval-opening-drive") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("card-state-verdict")).not.toBeNull();
    });
    expect(document.getElementById("live-scope-subtitle")?.textContent).toContain(
      "Opening Drive BOS"
    );
    expect(document.getElementById("verdict-headline")?.textContent).toContain(
      "Stand Aside — Risk Guardrail"
    );
  });

  it("renders ATM preset hint, MICRO badge, bare-number copy chips, active-position close strip, and expiry lock", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-toggle-sandbox") as HTMLButtonElement);
    await user.click(document.getElementById("btn-eval-opening-drive") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("card-state-verdict")).not.toBeNull();
    });

    expect(document.getElementById("verdict-contract-tier-badge")).toHaveTextContent(
      "MICRO · MNQ"
    );
    expect(document.getElementById("verdict-atm-hint")).toHaveTextContent("ATM 50/76");
    expect(document.getElementById("verdict-max-fill")?.textContent).toMatch(/Max fill <= \d+\.\d{2}/);
    expect(document.getElementById("signal-validity-pill")?.textContent).toMatch(
      /Entry window · \d{2}:\d{2} left/
    );

    const writeTextSpy = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue(undefined);
    await user.click(document.getElementById("btn-copy-entry") as HTMLButtonElement);
    expect(writeTextSpy).toHaveBeenCalledTimes(1);
    const copiedVal = writeTextSpy.mock.calls[0]?.[0] ?? "";
    expect(copiedVal).toMatch(/^\d+\.\d{2}$/);

    await user.click(document.getElementById("btn-take-position") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("active-position-strip")).not.toBeNull();
    });
    await user.click(document.getElementById("btn-close-active-win") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("active-position-strip")).toBeNull();
      expect(document.getElementById("card-state-watching")).not.toBeNull();
    });
  });

  it("auto-locks copy/taken after signal validity timer expires until unlocked", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      render(<App />);

      await user.click(document.getElementById("btn-toggle-sandbox") as HTMLButtonElement);
      await user.click(document.getElementById("btn-eval-fair-price-rev") as HTMLButtonElement);
      await waitFor(() => {
        expect(document.getElementById("card-state-verdict")).not.toBeNull();
      });
      const copyBtn = document.getElementById("btn-copy-bracket") as HTMLButtonElement;
      expect(copyBtn).not.toBeDisabled();

      vi.advanceTimersByTime(181_000);
      await waitFor(() => {
        expect(document.getElementById("signal-validity-pill")).toHaveTextContent("Signal Expired");
        expect(copyBtn).toBeDisabled();
      });

      await user.click(document.getElementById("btn-unlock-expired") as HTMLButtonElement);
      await waitFor(() => {
        expect(copyBtn).not.toBeDisabled();
      });
    } finally {
      vi.useRealTimers();
    }
  });

  it("arms JJ Simon Full Session Playbook in Configure across Opening Drive (50/76) and Fair Price Reversion (25/38)", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-tab-config") as HTMLButtonElement);
    await user.click(document.getElementById("btn-unlock-config") as HTMLButtonElement);
    await user.click(document.getElementById("btn-preset-jjsimon") as HTMLButtonElement);
    await user.click(document.getElementById("btn-tab-live") as HTMLButtonElement);

    expect(document.getElementById("live-scope-subtitle")?.textContent).toContain(
      "Playbook: JJ Simon Full Session (2 armed)"
    );

    await user.click(document.getElementById("btn-toggle-sandbox") as HTMLButtonElement);
    await user.click(document.getElementById("btn-toggle-details") as HTMLButtonElement);

    // Early session Opening Drive (50/76)
    await user.click(document.getElementById("btn-eval-opening-drive") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("card-state-verdict")).not.toBeNull();
    });
    expect(document.getElementById("verdict-atm-hint")).toHaveTextContent("ATM 50/76");
    expect(document.getElementById("session-anchor-badge")).toHaveTextContent(
      "09:30 Open Anchored"
    );
    expect(document.getElementById("session-context-strip")?.textContent).toContain("21431.00");

    // Back to watch -> Fair Price Reversion (25/38) fires automatically without changing preset
    await user.click(document.getElementById("btn-back-to-watch") as HTMLButtonElement);
    await user.click(document.getElementById("btn-eval-fair-price-rev") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("card-state-verdict")).not.toBeNull();
    });
    expect(document.getElementById("verdict-headline")?.textContent).toMatch(/Sell \d+ MNQ/);
    expect(document.getElementById("verdict-atm-hint")).toHaveTextContent("ATM 25/38");
    expect(document.getElementById("session-context-strip")?.textContent).toContain("21430.00");
  });

  it("auto-opens details/override drawer on late-start 09:45 ET SESSION_ANCHOR_MISSING until override restores anchor", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-toggle-sandbox") as HTMLButtonElement);
    await user.click(document.getElementById("btn-sim-late-start") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("live-details-panel")).not.toBeNull();
      expect(document.getElementById("session-anchor-badge")).toHaveTextContent(
        "Anchor Missing (Late Start)"
      );
    });
    expect(document.getElementById("card-state-verdict")).toBeNull();
    expect(document.getElementById("live-last-heartbeat")?.textContent).toContain(
      "SESSION_ANCHOR_MISSING"
    );

    await user.click(document.getElementById("btn-prefill-morning-anchors") as HTMLButtonElement);
    await user.click(document.getElementById("btn-apply-anchor-override") as HTMLButtonElement);

    await waitFor(() => {
      expect(document.getElementById("session-anchor-badge")).toHaveTextContent(
        "Override Anchored"
      );
      expect(document.getElementById("card-state-verdict")).not.toBeNull();
    });
    expect(document.getElementById("verdict-headline")?.textContent).toMatch(/Sell \d+ MNQ/);
    expect(document.getElementById("verdict-atm-hint")).toHaveTextContent("ATM 25/38");
  });

  it("defaults to JJ Simon Full Session playbook & 50K Eval, simplifies AI to OpenRouter System 1/2, and runs 1-click 4-account matrix preview", async () => {
    const user = userEvent.setup();
    render(<App />);

    // 1. Default JJ Simon playbook & RuleProfile on boot
    expect(document.getElementById("live-scope-subtitle")?.textContent).toContain(
      "Playbook: JJ Simon Full Session (2 armed)"
    );
    expect(document.getElementById("btn-header-prop-pill")?.textContent).toContain(
      "JJ Simon 50K Eval"
    );

    // 2. Unified OpenRouter card with System 1 decision engines & System 2 LLMs inside
    await user.click(document.getElementById("btn-tab-config") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("ai-card-openrouter")).not.toBeNull();
      expect(document.getElementById("ai-system1-card")).not.toBeNull();
      expect(document.getElementById("ai-system2-card")).not.toBeNull();
    });
    const orCard = document.getElementById("ai-card-openrouter") as HTMLElement;
    expect(orCard.contains(document.getElementById("ai-system1-card"))).toBe(true);
    expect(orCard.contains(document.getElementById("ai-system2-card"))).toBe(true);
    expect(screen.getByTestId("ai-system1-status")).toHaveTextContent("OFF");
    expect(screen.getByTestId("ai-system2-status")).toHaveTextContent("OFF");
    expect(document.getElementById("ai-advanced-panel")).toBeNull();

    const s1Select = document.getElementById("cfg-system1-select") as HTMLSelectElement;
    const s1Values = Array.from(s1Select.options).map((o) => o.value);
    expect(s1Values).toContain("openrouter::typesafe/jev-1.16");
    expect(s1Values).toContain("openrouter::google/gemini-decision-2");
    expect(s1Values.some((v) => /gpt-4o|claude-sonnet|gemini-2\.0-flash-lite/i.test(v))).toBe(
      false
    );

    await user.click(document.getElementById("btn-unlock-config") as HTMLButtonElement);
    await user.selectOptions(s1Select, "openrouter::typesafe/jev-1.16");
    await waitFor(() => {
      expect(screen.getByTestId("ai-system1-status")).toHaveTextContent("ON");
    });

    await user.click(document.getElementById("btn-toggle-advanced-ai") as HTMLButtonElement);
    expect(document.getElementById("ai-advanced-panel")).not.toBeNull();

    // 3. 1-click 4-Account Matrix preview from Configure jumps to Live Watch, shows roster strip & matrix
    await user.click(document.getElementById("btn-preview-4acc-matrix") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("live-portfolio-strip")).not.toBeNull();
      expect(document.getElementById("multi-account-matrix")).not.toBeNull();
      expect(document.getElementById("sim-result-banner")).not.toBeNull();
    });
    expect(document.getElementById("sim-result-banner")?.textContent).toContain(
      "4-Account Fan-Out Complete"
    );
    expect(document.getElementById("live-portfolio-strip")?.textContent).toContain(
      "Multi-Account Fan-Out Armed (4 Accounts)"
    );

    // 4. Wick trap stress test explains veto inside #sim-result-banner
    await user.click(document.getElementById("btn-eval-wick-trap") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("sim-result-banner")).toHaveAttribute(
        "data-sim-detected",
        "false"
      );
    });
    expect(document.getElementById("sim-result-banner")?.textContent).toContain(
      "Guardrail / Veto Confirmed"
    );
  });
});
