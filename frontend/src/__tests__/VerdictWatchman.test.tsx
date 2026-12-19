import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { resetOfflineWatchmanState } from "../lib/apiClient";

describe("VerdictWatchman App (Slice 1)", () => {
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

  it("renders minimalist Live Watch shell with single H1, ET clock, and pause/resume toggle", async () => {
    const user = userEvent.setup();
    render(<App />);

    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(headings[0]).toHaveTextContent("FastPath");

    expect(document.getElementById("live-scope-title")).toHaveTextContent("MNQ · 5m");
    expect(document.getElementById("live-et-clock")?.textContent).toMatch(/^\d{2}:\d{2}:\d{2} ET$/);
    expect(document.getElementById("live-mode-tag")).toHaveTextContent("Live");

    const pauseBtn = document.getElementById("btn-pause-resume") as HTMLButtonElement;
    expect(pauseBtn).toHaveTextContent("Pause");
    await user.click(pauseBtn);

    expect(pauseBtn).toHaveTextContent("Resume Live");
    expect(document.getElementById("live-mode-tag")).toHaveTextContent("Paused");
    expect(document.getElementById("live-countdown")).toHaveTextContent("Live monitoring paused");

    await user.click(pauseBtn);
    expect(pauseBtn).toHaveTextContent("Pause");
    expect(document.getElementById("live-mode-tag")).toHaveTextContent("Live");
  });

  it("evaluates clean MNQ ORB, shows USD + CAD verdict card, Why toggle, Copy, Proof modal, and logs Won", async () => {
    const user = userEvent.setup();
    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("watchman-mode-badge")).toHaveTextContent("Standalone Offline");
    });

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

    // Copy Bracket (spy after userEvent.setup() installs its clipboard stub)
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
    expect(screen.getByText(/0 tokens/i)).toBeInTheDocument();
    expect(screen.getByText(/Audited Closed Bars \(8\)/i)).toBeInTheDocument();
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

  it("downsizes risk and R-target in Configure when stage switches to EVAL_NEAR_TARGET", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-eval-clean-orb") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("verdict-target-label")).toHaveTextContent("Target (+2.00R)");
    });
    const freshRiskText = document.getElementById("verdict-risk")?.textContent ?? "";

    await user.click(document.getElementById("btn-tab-config") as HTMLButtonElement);
    expect(document.getElementById("view-config")).not.toBeNull();

    const stageSelect = document.getElementById("cfg-account-stage") as HTMLSelectElement;
    await user.selectOptions(stageSelect, "EVAL_NEAR_TARGET");

    await user.click(document.getElementById("btn-tab-live") as HTMLButtonElement);
    await waitFor(() => {
      expect(document.getElementById("verdict-target-label")).toHaveTextContent("Target (+1.33R)");
    });
    expect(document.getElementById("verdict-risk")?.textContent).not.toEqual(freshRiskText);
    expect(document.getElementById("verdict-rationale")?.textContent).toContain("EVAL_NEAR_TARGET");
  });

  it("rejects api_key YAML and accepts valid custom RuleProfile YAML in Configure", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(document.getElementById("btn-tab-config") as HTMLButtonElement);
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
});

