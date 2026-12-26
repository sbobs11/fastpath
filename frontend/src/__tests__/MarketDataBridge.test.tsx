import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ConfigureView } from "../components/ConfigureView";
import { LiveWatchView } from "../components/LiveWatchView";
import {
  AccountState,
  MarketDataStatusResponse,
  RuleProfile,
} from "../types/contracts";

const SAMPLE_PROFILE: RuleProfile = {
  profile_id: "prop_jjsimon_50k_eval",
  firm_name: "Topstep",
  display_name: "JJ Simon 50K Eval",
  profile_type: "prop_firm_guardrails",
  platform_target: "topstepx",
  account_currency: "USD",
  starting_equity_usd: 50000,
  trailing_drawdown_mode: "eod_realized",
  max_trailing_drawdown_usd: 2000,
  max_daily_loss_usd: 1000,
  daily_loss_mode: "soft_daily_pause",
  profit_target_usd: 3000,
  consistency_cap_pct: 50,
  default_risk_per_trade_usd: 150,
  eval_target_r_multiple: 1.5,
  min_reward_to_risk: 1.2,
  min_contracts: 1,
  max_micro_contracts: 10,
  max_mini_contracts: 2,
  max_concurrent_positions: 1,
  scaling_tiers: [],
  mandatory_flatten_time_et: "16:45",
  near_target_threshold_usd: 500,
  funded_near_floor_buffer_usd: 1000,
  min_winning_days_for_payout: 0,
  min_winning_day_profit_usd: 150,
  news_blackout_minutes: 0,
  execution_constraint: "hitl_manual_only",
};

const SAMPLE_ACCOUNT: AccountState = {
  account_id: "acc-v1-primary",
  label: "JJ Simon 50K Eval",
  rule_profile_id: "prop_jjsimon_50k_eval",
  account_stage: "EVAL_FRESH",
  enabled_for_scanning: true,
  priority_rank: 1,
  current_balance_usd: 50000,
  high_water_mark_usd: 50000,
  realized_daily_pnl_usd: 0,
  unrealized_open_pnl_usd: 0,
  distance_to_drawdown_floor_usd: 2000,
  remaining_daily_loss_usd: 1000,
  remaining_to_target_usd: 3000,
  display_currency: "USD_WITH_CAD",
  fx_rate_to_account: 1.0,
  fx_usd_to_cad_display: 1.38,
  open_positions_count: 0,
  trades_taken_today: 0,
  auto_lifecycle_stage: true,
  consecutive_losses_today: 0,
  qualifying_winning_days: 0,
};

const CONNECTED_BRIDGE_STATUS: MarketDataStatusResponse = {
  config: {
    source_mode: "ibkr_local_bridge",
    ibkr_host: "127.0.0.1",
    ibkr_port: 4002,
    ibkr_client_id: 41,
    poll_interval_sec: 15,
    bar_count: 24,
    auto_evaluate_on_close: true,
    bridge_token_configured: true,
  },
  bridge: {
    connected: true,
    connection_state: "connected",
    bridge_id: "pc-bridge-1",
    account_id_masked: "DU***567",
    host: "127.0.0.1",
    port: 4002,
    last_heartbeat_utc: "2026-12-26T00:05:00Z",
    last_bar_timestamp_utc: "2026-12-26T00:05:00Z",
    last_symbol: "MNQ",
    last_timeframe: "5m",
    bars_received_count: 48,
    last_evaluation_proof_id: "prf-live-123",
    last_error: null,
  },
  direct_ibkr_connected: false,
  direct_ibkr_account_masked: "unconfigured",
  direct_ibkr_notes: "Offline",
};

describe("MarketDataBridge UI", () => {
  beforeEach(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: vi.fn().mockResolvedValue(undefined),
      },
    });
  });

  it("renders Market Data & Broker Feed panel, unlocks mode select, updates copyable bridge command, and shows telemetry", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn().mockResolvedValue(undefined);

    render(
      <ConfigureView
        symbol="MES"
        timeframe="5m"
        patternId="orb_15m"
        minGrade="A"
        htfEnabled={true}
        pushEnabled={true}
        slackEnabled={false}
        ruleProfiles={[SAMPLE_PROFILE]}
        activeAccount={SAMPLE_ACCOUNT}
        activeProfile={SAMPLE_PROFILE}
        yamlStatus={null}
        marketDataStatus={CONNECTED_BRIDGE_STATUS}
        onChangeSymbol={vi.fn()}
        onChangeTimeframe={vi.fn()}
        onChangeMinGrade={vi.fn()}
        onToggleHtf={vi.fn()}
        onTogglePush={vi.fn()}
        onToggleSlack={vi.fn()}
        onToggleCad={vi.fn()}
        onSelectRuleProfile={vi.fn()}
        onChangeAccountStage={vi.fn()}
        onUpdateAccountNumbers={vi.fn()}
        onImportYaml={vi.fn().mockResolvedValue(undefined)}
        onUpdateMarketDataConfig={onSave}
      />
    );

    expect(document.getElementById("cfg-market-data-section")).not.toBeNull();
    expect(document.getElementById("cfg-ibkr-status")).toHaveTextContent(
      "Bridge Connected (DU***567 · port 4002)"
    );
    expect(document.getElementById("cfg-bridge-command-box")?.textContent).toContain(
      "--symbol MES --timeframe 5m --host 127.0.0.1 --port 4002"
    );
    expect(document.getElementById("cfg-bridge-command-box")?.textContent).toContain("48");
    expect(document.getElementById("cfg-bridge-command-box")?.textContent).toContain(
      "FASTPATH_BRIDGE_TOKEN set"
    );

    // Unlock to change port & save.
    await user.click(document.getElementById("btn-unlock-config") as HTMLButtonElement);
    await user.click(document.getElementById("btn-port-tws-paper") as HTMLButtonElement);
    await user.click(document.getElementById("btn-save-market-data") as HTMLButtonElement);

    await waitFor(() => {
      expect(onSave).toHaveBeenCalledWith(
        expect.objectContaining({
          source_mode: "ibkr_local_bridge",
          ibkr_port: 7497,
        })
      );
    });
  });

  it("displays active market data source badge in LiveWatchView", () => {
    const { rerender } = render(
      <LiveWatchView
        symbol="MNQ"
        timeframe="5m"
        patternId="orb_15m"
        minGrade="A"
        htfEnabled={true}
        pushEnabled={true}
        slackEnabled={false}
        isLive={true}
        isEvaluating={false}
        activeAccount={SAMPLE_ACCOUNT}
        activeProfile={SAMPLE_PROFILE}
        envelope={null}
        inputBars={[]}
        heartbeatMessage="Watching..."
        alertTimeEt="10:15 ET"
        whyOpen={false}
        marketDataStatus={null}
        onTogglePause={vi.fn()}
        onToggleWhy={vi.fn()}
        onBackToWatch={vi.fn()}
        onOpenProof={vi.fn()}
        onOpenConfig={vi.fn()}
        onEvaluateFixture={vi.fn()}
        onLogOutcome={vi.fn()}
      />
    );

    expect(screen.getByRole("button", { name: /Feed: Replay Sandbox/i })).toBeInTheDocument();

    rerender(
      <LiveWatchView
        symbol="MNQ"
        timeframe="5m"
        patternId="orb_15m"
        minGrade="A"
        htfEnabled={true}
        pushEnabled={true}
        slackEnabled={false}
        isLive={true}
        isEvaluating={false}
        activeAccount={SAMPLE_ACCOUNT}
        activeProfile={SAMPLE_PROFILE}
        envelope={null}
        inputBars={[]}
        heartbeatMessage="Watching..."
        alertTimeEt="10:15 ET"
        whyOpen={false}
        marketDataStatus={CONNECTED_BRIDGE_STATUS}
        onTogglePause={vi.fn()}
        onToggleWhy={vi.fn()}
        onBackToWatch={vi.fn()}
        onOpenProof={vi.fn()}
        onOpenConfig={vi.fn()}
        onEvaluateFixture={vi.fn()}
        onLogOutcome={vi.fn()}
      />
    );

    expect(
      document.getElementById("live-feed-source-badge")
    ).toHaveTextContent("Feed: IBKR Bridge · Live (DU***567)");
  });
});
