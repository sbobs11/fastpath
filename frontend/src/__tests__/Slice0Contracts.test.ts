import { describe, expect, it } from "vitest";
import mnqCleanFixture from "../../../backend/tests/fixtures/mnq_5m_orb_clean.json";
import mnqTrapFixture from "../../../backend/tests/fixtures/mnq_5m_wick_trap_chop.json";
import nqWideFixture from "../../../backend/tests/fixtures/nq_5m_wide_atr_downshift.json";
import {
  AccountStateSchema,
  DecisionBatchResultSchema,
  FuturesContractSpecSchema,
  OHLCVBarSchema,
  ProvenanceRecordSchema,
  RuleProfileSchema,
  SetupEvaluationEnvelopeSchema,
  TailoredOrderPlanSchema,
  TradeSetupSchema,
} from "../types/contracts";

function makeSampleTradeSetup() {
  return {
    setup_id: "stp-mnq-orb-001",
    proof_id: "prf-mnq-orb-001",
    evaluated_at_utc: "2026-12-18T15:05:00Z",
    symbol: "MNQ" as const,
    front_month_code: "MNQH27",
    timeframe: "5m" as const,
    pattern_id: "orb_15m" as const,
    direction: "long" as const,
    entry_zone_low: 21459.0,
    entry_zone_high: 21461.0,
    reference_entry_price: 21460.0,
    structural_stop_price: 21445.0,
    stop_distance_points: 15.0,
    stop_ticks: 60,
    reference_r_multiples: [1.5, 2.0, 3.0],
    setup_grade: "A" as const,
    calibrated_probability: 0.74,
    regime_tag: "trend_expansion" as const,
    thesis_summary:
      "Decisive 5m ORB close above range high on elevated volume above VWAP.",
    bear_risks: ["Slightly extended above VWAP; favor limit fill."],
  };
}

describe("Slice 0 Contracts & Golden Futures Fixtures", () => {
  it("validates all 3 committed golden 5m CME futures OHLCV fixtures", () => {
    const fixtures = [mnqCleanFixture, mnqTrapFixture, nqWideFixture];
    for (const fixture of fixtures) {
      expect(fixture.bars).toHaveLength(12);
      const bars = fixture.bars.map((raw) => OHLCVBarSchema.parse(raw));
      const orbHigh = Math.max(...bars.slice(0, 3).map((b) => b.high));
      const orbLow = Math.min(...bars.slice(0, 3).map((b) => b.low));
      expect(orbHigh).toBe(fixture.expected_orb_high);
      expect(orbLow).toBe(fixture.expected_orb_low);
    }

    const badBar = OHLCVBarSchema.safeParse({
      timestamp_utc: "2026-12-18T14:30:00Z",
      open: 21430.0,
      high: 21428.0,
      low: 21425.0,
      close: 21427.0,
      volume: 100.0,
    });
    expect(badBar.success).toBe(false);
  });

  it("validates FuturesContractSpecSchema and rejects unknown fields", () => {
    const parsed = FuturesContractSpecSchema.parse({
      symbol: "MNQ",
      display_name: "Micro E-mini Nasdaq-100",
      front_month_code: "MNQH27",
      micro_pair_symbol: null,
      tick_size: 0.25,
      tick_value_usd: 0.5,
      point_value_usd: 2.0,
      quote_currency: "USD",
      roll_schedule: "cme_quarterly_equity_index",
    });
    expect(parsed.point_value_usd).toBe(2.0);

    const extra = FuturesContractSpecSchema.safeParse({
      ...parsed,
      options_strike: 21500,
    });
    expect(extra.success).toBe(false);
  });

  it("keeps TradeSetupSchema strictly account-agnostic", () => {
    const base = makeSampleTradeSetup();
    expect(TradeSetupSchema.parse(base).symbol).toBe("MNQ");

    expect(
      TradeSetupSchema.safeParse({ ...base, recommended_contracts: 5 }).success
    ).toBe(false);
    expect(
      TradeSetupSchema.safeParse({ ...base, dollar_risk_usd: 150.0 }).success
    ).toBe(false);
    expect(
      TradeSetupSchema.safeParse({
        ...base,
        entry_zone_low: 21465.0,
        entry_zone_high: 21460.0,
      }).success
    ).toBe(false);
  });

  it("validates RuleProfileSchema (including static mode) and AccountStateSchema", () => {
    const validStaticProp = RuleProfileSchema.parse({
      profile_id: "ibkr_paper_learning",
      firm_name: "IBKR",
      display_name: "IBKR Paper Learning",
      profile_type: "prop_firm_guardrails",
      platform_target: "ibkr_paper",
      starting_equity_usd: 50000.0,
      trailing_drawdown_mode: "static",
      max_trailing_drawdown_usd: 2500.0,
      max_daily_loss_usd: 1000.0,
      execution_constraint: "ibkr_paper_untransmitted",
    });
    expect(validStaticProp.trailing_drawdown_mode).toBe("static");

    const invalidPropMissingDd = RuleProfileSchema.safeParse({
      ...validStaticProp,
      max_trailing_drawdown_usd: null,
    });
    expect(invalidPropMissingDd.success).toBe(false);

    const invalidPropNoneMode = RuleProfileSchema.safeParse({
      ...validStaticProp,
      trailing_drawdown_mode: "none",
    });
    expect(invalidPropNoneMode.success).toBe(false);

    const accountState = AccountStateSchema.parse({
      account_id: "acc-topstep-1",
      label: "Topstep #1",
      rule_profile_id: "prop_topstep_50k",
      account_stage: "EVAL_NEAR_TARGET",
      current_balance_usd: 52860.0,
      high_water_mark_usd: 52900.0,
      distance_to_drawdown_floor_usd: 1960.0,
      remaining_daily_loss_usd: 850.0,
      remaining_to_target_usd: 140.0,
      display_currency: "USD_WITH_CAD",
      fx_usd_to_cad_display: 1.38,
    });
    expect(accountState.account_stage).toBe("EVAL_NEAR_TARGET");
  });

  it("enforces HITL safety and 1-to-4 SetupEvaluationEnvelope parity", () => {
    const setup = makeSampleTradeSetup();

    const makePlan = (
      overrides: Partial<Record<string, unknown>>
    ) => ({
      plan_id: "pln-1",
      setup_id: setup.setup_id,
      account_id: "acc-1",
      account_label: "MFFU #1",
      account_stage: "EVAL_FRESH",
      routing_decision: "EXECUTE_MANUAL",
      suitability_score: 0.91,
      hitl_locked: true,
      execution_symbol: "MNQ",
      recommended_contracts: 5,
      entry_price: 21460.0,
      stop_loss_price: 21445.0,
      take_profit_price: 21490.0,
      stop_ticks: 60,
      target_ticks: 120,
      applied_r_multiple: 2.0,
      dollar_risk_usd: 150.0,
      projected_reward_usd: 300.0,
      pct_of_dd_floor_risked: 7.89,
      post_stop_daily_buffer_usd: 700.0,
      post_stop_dd_buffer_usd: 1750.0,
      tailoring_rationale: "Full 2.0R capture on fresh eval.",
      ...overrides,
    });

    expect(
      TailoredOrderPlanSchema.safeParse(makePlan({ hitl_locked: false })).success
    ).toBe(false);

    expect(
      TailoredOrderPlanSchema.safeParse(
        makePlan({
          routing_decision: "SKIP_BUFFER_PRESERVATION",
          recommended_contracts: 1,
          dollar_risk_usd: 0.0,
        })
      ).success
    ).toBe(false);

    expect(
      TailoredOrderPlanSchema.safeParse(
        makePlan({
          routing_decision: "EXECUTE_MANUAL",
          recommended_contracts: 0,
        })
      ).success
    ).toBe(false);

    const envelope = SetupEvaluationEnvelopeSchema.parse({
      envelope_id: "env-001",
      evaluated_at_utc: "2026-12-18T15:05:00Z",
      setup,
      routing_policy: {
        mode: "multi_account_tailored",
        max_correlated_accounts_per_setup: 2,
        enable_rotation_queue: true,
      },
      account_plans: [
        makePlan({ plan_id: "pln-1", account_id: "acc-1", account_label: "MFFU #1" }),
        makePlan({
          plan_id: "pln-2",
          account_id: "acc-2",
          account_label: "Topstep #1",
          account_stage: "EVAL_NEAR_TARGET",
          routing_decision: "DOWNSIZED_FOR_STATE",
          recommended_contracts: 2,
          dollar_risk_usd: 60.0,
          projected_reward_usd: 80.0,
          take_profit_price: 21480.0,
          target_ticks: 80,
          applied_r_multiple: 1.33,
        }),
        makePlan({
          plan_id: "pln-3",
          account_id: "acc-3",
          account_label: "Bulenox #1",
          account_stage: "FUNDED_PAYOUT_READY",
          routing_decision: "SKIP_BUFFER_PRESERVATION",
          recommended_contracts: 0,
          dollar_risk_usd: 0.0,
          projected_reward_usd: 0.0,
          pct_of_dd_floor_risked: 0.0,
        }),
        makePlan({
          plan_id: "pln-4",
          account_id: "acc-4",
          account_label: "Topstep #2",
          routing_decision: "QUEUED_ROTATION_GUARD",
          recommended_contracts: 0,
          dollar_risk_usd: 0.0,
          projected_reward_usd: 0.0,
          pct_of_dd_floor_risked: 0.0,
        }),
      ],
    });
    expect(envelope.account_plans).toHaveLength(4);

    const decisionBatch = DecisionBatchResultSchema.parse({
      provider_used: "offline_stub",
      latency_ms: 1.2,
      input_tokens: 0,
      answers: [
        {
          question_id: "is_wick_trap",
          kind: "noul",
          probability_true: 0.14,
          confidence: 0.86,
        },
      ],
    });

    const provenance = ProvenanceRecordSchema.parse({
      proof_id: setup.proof_id,
      created_at_utc: "2026-12-18T15:05:00Z",
      symbol: "MNQ",
      timeframe: "5m",
      pattern_id: "orb_15m",
      input_bars: mnqCleanFixture.bars,
      stage0_passed: true,
      stage0_trace: "ORB breakout confirmed above 21452.00.",
      stage1_decision: decisionBatch,
      tokens_spent: 0,
      account_evaluation_traces: ["MFFU #1: EXECUTE_MANUAL"],
    });
    expect(provenance.input_bars).toHaveLength(12);
  });
});
