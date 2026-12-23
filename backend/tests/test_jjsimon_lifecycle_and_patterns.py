"""TDD tests for per-account live state lifecycle, JJ Simon Tier 1 guardrails, and Tier 2."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.core.account_evaluator import (
    AccountEvaluator,
    compute_drawdown_floor_usd,
    compute_remaining_drawdown_usd,
    derive_account_stage,
    load_rule_profile_yaml,
    update_active_position_from_bars,
)
from backend.core.patterns import detect_fair_price_reversion, detect_opening_drive_bos
from backend.core.schemas import (
    AccountState,
    ActivePositionState,
    OHLCVBar,
    PortfolioRoutingPolicy,
)
from backend.core.setup_engine import SetupEngine

_ROOT = Path(__file__).resolve().parents[2]
_RULE_PROFILES_DIR = _ROOT / "strategies" / "rule_profiles"
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_fixture_bars(fixture_id: str, slice_len: int | None = None) -> list[OHLCVBar]:
    payload = json.loads((_FIXTURES_DIR / f"{fixture_id}.json").read_text(encoding="utf-8"))
    bars = [OHLCVBar.model_validate(item) for item in payload["bars"]]
    return bars[:slice_len] if slice_len is not None else bars


def test_static_drawdown_floor_never_trails_hwm_in_evaluator_and_api(tmp_path: Path) -> None:
    profile = load_rule_profile_yaml(_RULE_PROFILES_DIR / "ibkr_paper_learning.yaml")
    assert profile.trailing_drawdown_mode == "static"
    assert profile.max_trailing_drawdown_usd is not None
    expected_floor = profile.starting_equity_usd - profile.max_trailing_drawdown_usd

    acc = AccountState(
        account_id="acc-static-1",
        label="IBKR Static",
        rule_profile_id=profile.profile_id,
        account_stage="EVAL_FRESH",
        current_balance_usd=52000.0,
        high_water_mark_usd=55000.0,
        distance_to_drawdown_floor_usd=4500.0,
        remaining_daily_loss_usd=1000.0,
    )
    assert compute_drawdown_floor_usd(profile, acc) == expected_floor
    assert compute_remaining_drawdown_usd(profile, acc) == pytest.approx(
        52000.0 - expected_floor, abs=0.01
    )

    client = TestClient(create_app(db_url=f"sqlite:///{tmp_path / 'static.db'}"))
    up = client.put("/api/watchman/account", json=acc.model_dump(mode="json"))
    assert up.status_code == 200

    res = client.post(
        "/api/watchman/outcomes",
        json={
            "account_id": acc.account_id,
            "setup_id": "stp-1",
            "plan_id": "pln-1",
            "proof_id": "prf-1",
            "symbol": "MNQ",
            "execution_symbol": "MNQ",
            "pattern_id": "orb_15m",
            "setup_grade": "A",
            "predicted_probability": 0.75,
            "status": "TAKEN_WIN",
            "contracts": 2,
            "planned_entry_price": 21460.0,
            "realized_pnl_usd": 400.0,
            "realized_r_multiple": 2.0,
        },
    )
    assert res.status_code == 200
    after = client.get("/api/watchman/state").json()["active_account"]
    assert after["current_balance_usd"] == 52400.0
    assert after["distance_to_drawdown_floor_usd"] == pytest.approx(
        52400.0 - expected_floor, abs=0.01
    )


def test_auto_stage_transitions_eval_and_funded(tmp_path: Path) -> None:
    topstep = load_rule_profile_yaml(_RULE_PROFILES_DIR / "prop_topstep_50k.yaml")
    funded_profile = topstep.model_copy(
        update={
            "profile_id": "prop_funded_test",
            "funded_near_floor_buffer_usd": 1000.0,
            "funded_payout_buffer_usd": 2000.0,
            "min_winning_days_for_payout": 2,
            "min_winning_day_profit_usd": 150.0,
        }
    )

    eval_acc = AccountState(
        account_id="acc-eval-auto",
        label="Eval Auto",
        rule_profile_id=topstep.profile_id,
        account_stage="EVAL_FRESH",
        current_balance_usd=52400.0,
        high_water_mark_usd=52400.0,
        distance_to_drawdown_floor_usd=2000.0,
        remaining_daily_loss_usd=1000.0,
        remaining_to_target_usd=600.0,
    )
    # Within $500 of $53,000 target -> EVAL_NEAR_TARGET
    assert (
        derive_account_stage(
            topstep, eval_acc.model_copy(update={"current_balance_usd": 52600.0}), 2000.0
        )
        == "EVAL_NEAR_TARGET"
    )
    # Drops back outside $500 -> EVAL_FRESH
    assert (
        derive_account_stage(
            topstep, eval_acc.model_copy(update={"current_balance_usd": 52200.0}), 1800.0
        )
        == "EVAL_FRESH"
    )

    funded_acc = AccountState(
        account_id="acc-fund-auto",
        label="Funded Auto",
        rule_profile_id=funded_profile.profile_id,
        account_stage="FUNDED_BUILDING_BUFFER",
        current_balance_usd=52500.0,
        high_water_mark_usd=52500.0,
        distance_to_drawdown_floor_usd=2000.0,
        remaining_daily_loss_usd=1000.0,
        qualifying_winning_days=2,
    )
    assert derive_account_stage(funded_profile, funded_acc, 2000.0) == "FUNDED_PAYOUT_READY"
    assert derive_account_stage(funded_profile, funded_acc, 900.0) == "FUNDED_NEAR_FLOOR"
    assert (
        derive_account_stage(
            funded_profile, funded_acc.model_copy(update={"qualifying_winning_days": 1}), 2000.0
        )
        == "FUNDED_BUILDING_BUFFER"
    )

    # Verify API persistence of auto-transition from EVAL_FRESH -> EVAL_NEAR_TARGET -> EVAL_FRESH
    client = TestClient(create_app(db_url=f"sqlite:///{tmp_path / 'stage.db'}"))
    client.put("/api/watchman/account", json=eval_acc.model_dump(mode="json"))
    client.post(
        "/api/watchman/outcomes",
        json={
            "account_id": eval_acc.account_id,
            "setup_id": "stp-a",
            "plan_id": "pln-a",
            "proof_id": "prf-a",
            "symbol": "MNQ",
            "execution_symbol": "MNQ",
            "pattern_id": "orb_15m",
            "setup_grade": "A",
            "predicted_probability": 0.75,
            "status": "TAKEN_WIN",
            "contracts": 2,
            "planned_entry_price": 21460.0,
            "realized_pnl_usd": 200.0,
            "realized_r_multiple": 1.5,
        },
    )
    after_win = client.get("/api/watchman/state").json()["active_account"]
    assert after_win["account_stage"] == "EVAL_NEAR_TARGET"
    assert after_win["remaining_to_target_usd"] == 400.0

    client.post(
        "/api/watchman/outcomes",
        json={
            "account_id": eval_acc.account_id,
            "setup_id": "stp-b",
            "plan_id": "pln-b",
            "proof_id": "prf-b",
            "symbol": "MNQ",
            "execution_symbol": "MNQ",
            "pattern_id": "orb_15m",
            "setup_grade": "A",
            "predicted_probability": 0.75,
            "status": "TAKEN_LOSS",
            "contracts": 2,
            "planned_entry_price": 21460.0,
            "realized_pnl_usd": -300.0,
            "realized_r_multiple": -1.0,
        },
    )
    after_loss = client.get("/api/watchman/state").json()["active_account"]
    assert after_loss["account_stage"] == "EVAL_FRESH"
    assert after_loss["remaining_to_target_usd"] == 700.0
    assert after_loss["consecutive_losses_today"] == 1


def test_in_flight_position_blocks_concurrent_account_and_ratchets_intraday_hwm(
    tmp_path: Path,
) -> None:
    bulenox = load_rule_profile_yaml(_RULE_PROFILES_DIR / "prop_bulenox_50k.yaml")
    t0 = datetime(2026, 12, 18, 14, 30, tzinfo=UTC)
    pos = ActivePositionState(
        plan_id="pln-open-1",
        setup_id="stp-open-1",
        proof_id="prf-open-1",
        pattern_id="orb_15m",
        setup_grade="A",
        symbol="MNQ",
        execution_symbol="MNQ",
        direction="long",
        contracts=5,
        entry_price=21450.0,
        stop_loss_price=21430.0,
        take_profit_price=21490.0,
        applied_r_multiple=2.0,
        dollar_risk_usd=200.0,
        projected_reward_usd=400.0,
        opened_at_utc=t0,
        peak_favorable_price=21450.0,
    )
    bulenox_acc = AccountState(
        account_id="acc-bul-1",
        label="Bulenox In-Flight",
        rule_profile_id=bulenox.profile_id,
        account_stage="FUNDED_BUILDING_BUFFER",
        current_balance_usd=50000.0,
        high_water_mark_usd=50000.0,
        distance_to_drawdown_floor_usd=2500.0,
        remaining_daily_loss_usd=1000.0,
        open_positions_count=1,
        active_position=pos,
    )
    # Bar spikes +20 pts ($200 peak unrealized on 5 MNQ) then drops to stop 21428.0
    spike_then_stop = [
        OHLCVBar(
            timestamp_utc=t0 + timedelta(minutes=5),
            open=21450.0,
            high=21470.0,
            low=21448.0,
            close=21455.0,
            volume=5000.0,
        ),
        OHLCVBar(
            timestamp_utc=t0 + timedelta(minutes=10),
            open=21455.0,
            high=21456.0,
            low=21428.0,
            close=21430.0,
            volume=6000.0,
        ),
    ]
    updated = update_active_position_from_bars(bulenox_acc, bulenox, spike_then_stop, "MNQ")
    assert updated.active_position is not None
    assert updated.active_position.peak_unrealized_pnl_usd == pytest.approx(200.0, abs=0.01)
    assert updated.active_position.bracket_hit_status == "STOP_HIT"
    assert updated.high_water_mark_usd == pytest.approx(50200.0, abs=0.01)
    # Floor trailed from 47500 -> 47700; eff_equity = 50000 + (-200) = 49800 -> dd_left = 2100.
    assert updated.distance_to_drawdown_floor_usd == pytest.approx(2100.0, abs=0.01)

    # Verify API open endpoint locks Account A while Account B remains actionable
    client = TestClient(create_app(db_url=f"sqlite:///{tmp_path / 'inflight.db'}"))
    client.post("/api/watchman/accounts/seed-demo-portfolio")
    eval1 = client.post(
        "/api/evaluate-close",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "pattern_id": "orb_15m",
            "fixture_id": "mnq_5m_orb_clean",
            "slice_len": 8,
        },
    ).json()
    fresh_plan = next(
        p for p in eval1["envelope"]["account_plans"] if p["account_id"] == "acc-topstep-fresh"
    )
    open_res = client.post(
        "/api/watchman/positions/open",
        json={
            "plan": fresh_plan,
            "proof_id": eval1["envelope"]["setup"]["proof_id"],
            "pattern_id": "orb_15m",
            "setup_grade": eval1["envelope"]["setup"]["setup_grade"],
            "predicted_probability": eval1["envelope"]["setup"]["calibrated_probability"],
            "symbol": "MNQ",
            "direction": "long",
            "opened_at_utc": "2026-12-18T15:05:00Z",
        },
    )
    assert open_res.status_code == 200
    assert open_res.json()["active_position"] is not None

    eval2 = client.post(
        "/api/evaluate-close",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "pattern_id": "orb_15m",
            "fixture_id": "mnq_5m_orb_clean",
            "slice_len": 8,
        },
    ).json()
    plans2 = {p["account_id"]: p for p in eval2["envelope"]["account_plans"]}
    assert plans2["acc-topstep-fresh"]["routing_decision"] == "BLOCKED_CIRCUIT_BREAKER"
    assert plans2["acc-topstep-fresh"]["recommended_contracts"] == 0
    assert plans2["acc-bulenox-floor"]["routing_decision"] == "DOWNSIZED_FOR_STATE"


def test_jjsimon_behavioral_stop_rules_and_11am_cutoff() -> None:
    profile = load_rule_profile_yaml(_RULE_PROFILES_DIR / "prop_jjsimon_50k_eval.yaml")
    bars = _load_fixture_bars("mnq_5m_orb_clean", slice_len=8)
    setup, _ = SetupEngine().evaluate_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="orb_15m",
    )
    assert setup is not None

    acc_ok = AccountState(
        account_id="acc-jj",
        label="JJ 50K",
        rule_profile_id=profile.profile_id,
        account_stage="EVAL_FRESH",
        current_balance_usd=50000.0,
        high_water_mark_usd=50000.0,
        distance_to_drawdown_floor_usd=2000.0,
        remaining_daily_loss_usd=1000.0,
    )
    env_ok, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, acc_ok)],
        clock_utc=datetime(2026, 12, 18, 15, 5, tzinfo=UTC),  # 10:05 ET
    )
    assert env_ok.account_plans[0].routing_decision == "EXECUTE_MANUAL"
    assert env_ok.account_plans[0].applied_r_multiple == 1.5

    # 2 consecutive losses halt the session
    env_2loss, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, acc_ok.model_copy(update={"consecutive_losses_today": 2}))],
        clock_utc=datetime(2026, 12, 18, 15, 5, tzinfo=UTC),
    )
    assert env_2loss.account_plans[0].routing_decision == "BLOCKED_CIRCUIT_BREAKER"
    assert "consecutive loss" in env_2loss.account_plans[0].tailoring_rationale.lower()

    # 4 trades/day cap halts the session
    env_maxt, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, acc_ok.model_copy(update={"trades_taken_today": 4}))],
        clock_utc=datetime(2026, 12, 18, 15, 5, tzinfo=UTC),
    )
    assert env_maxt.account_plans[0].routing_decision == "BLOCKED_CIRCUIT_BREAKER"
    assert "frequency cap" in env_maxt.account_plans[0].tailoring_rationale.lower()

    # 11:15 ET (16:15 UTC EST) blocked by 11:00 ET cutoff
    env_late, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, acc_ok)],
        clock_utc=datetime(2026, 12, 18, 16, 15, tzinfo=UTC),
    )
    assert env_late.account_plans[0].routing_decision == "BLOCKED_CIRCUIT_BREAKER"
    assert "11:00 ET" in env_late.account_plans[0].tailoring_rationale


def test_stage_gated_setup_grade_filters_b_plus_on_funded_near_floor() -> None:
    bars = _load_fixture_bars("mnq_5m_orb_clean", slice_len=8)
    setup, _ = SetupEngine().evaluate_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="orb_15m",
    )
    assert setup is not None
    b_plus_setup = setup.model_copy(update={"setup_grade": "B+"})
    topstep = load_rule_profile_yaml(_RULE_PROFILES_DIR / "prop_topstep_50k.yaml")
    bulenox = load_rule_profile_yaml(_RULE_PROFILES_DIR / "prop_bulenox_50k.yaml")
    eval_acc = AccountState(
        account_id="acc-eval",
        label="Eval",
        rule_profile_id=topstep.profile_id,
        account_stage="EVAL_FRESH",
        current_balance_usd=50000.0,
        high_water_mark_usd=50000.0,
        distance_to_drawdown_floor_usd=2000.0,
        remaining_daily_loss_usd=1000.0,
    )
    floor_acc = AccountState(
        account_id="acc-floor",
        label="Funded Floor",
        rule_profile_id=bulenox.profile_id,
        account_stage="FUNDED_NEAR_FLOOR",
        current_balance_usd=48400.0,
        high_water_mark_usd=50000.0,
        distance_to_drawdown_floor_usd=900.0,
        remaining_daily_loss_usd=900.0,
    )
    env, _ = AccountEvaluator().evaluate_portfolio(
        setup=b_plus_setup,
        accounts=[(topstep, eval_acc), (bulenox, floor_acc)],
        routing_policy=PortfolioRoutingPolicy(
            mode="multi_account_tailored", max_correlated_accounts_per_setup=2
        ),
    )
    by_id = {p.account_id: p for p in env.account_plans}
    assert by_id["acc-eval"].routing_decision == "EXECUTE_MANUAL"
    assert by_id["acc-floor"].routing_decision == "SKIP_SETUP_GRADE_FOR_STAGE"
    assert by_id["acc-floor"].recommended_contracts == 0


def test_tier2_opening_drive_50_76_and_fair_price_reversion_and_news_veto() -> None:
    # 1. Opening Drive High-Vol (32pt opening candle -> 50/76 bracket; expires past 15m)
    od_bars_3 = _load_fixture_bars("mnq_5m_opening_drive_high_vol", slice_len=3)
    od_res = detect_opening_drive_bos(od_bars_3, symbol="MNQ", timeframe="5m")
    assert od_res.detected is True
    assert od_res.stop_distance_points == 50.0
    assert od_res.htf_context.volatility_bracket_tier == "expanded_50_76"
    assert od_res.htf_context.opening_candle_range_pts == 32.0

    od_bars_8 = _load_fixture_bars("mnq_5m_opening_drive_high_vol", slice_len=8)
    od_exp = detect_opening_drive_bos(od_bars_8, symbol="MNQ", timeframe="5m")
    assert od_exp.detected is False
    assert "expired" in od_exp.reason.lower()

    # 2. Fair Price Reversion Short (18pt opening candle -> 25/38 bracket)
    fp_bars = _load_fixture_bars("mnq_5m_fair_price_reversion", slice_len=8)
    fp_res = detect_fair_price_reversion(fp_bars, symbol="MNQ", timeframe="5m")
    assert fp_res.detected is True
    assert fp_res.direction == "short"
    assert fp_res.stop_distance_points == 25.0
    assert fp_res.htf_context.volatility_bracket_tier == "standard_25_38"
    assert fp_res.htf_context.fair_price_anchor == 21430.0
    assert fp_res.setup_grade == "A+"

    # Post-11:00 ET requires double-BOS (shift timestamps +2h so last bar is 12:05 ET)
    late_fp_bars = [
        b.model_copy(update={"timestamp_utc": b.timestamp_utc + timedelta(hours=2)})
        for b in fp_bars
    ]
    late_res = detect_fair_price_reversion(late_fp_bars, symbol="MNQ", timeframe="5m")
    # Fixture has disp=True and bos_count=1 so (bos>=1 and disp) passes;
    # Verify Stage 0/1 normal run passes and emits 1.52R reference multiple
    engine = SetupEngine()
    setup, prov = engine.evaluate_bar_close(
        bars=fp_bars,
        clock_utc=fp_bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="fair_price_reversion",
    )
    assert setup is not None
    assert setup.direction == "short"
    assert setup.reference_r_multiples[0] == 1.52
    assert prov.stage2_prompt_sha256 is not None
    assert late_res.detected is True

    # 3. Unexpected Shock News Repricing vetoes Fair Price Reversion at Stage 1 (0 Stage 2 calls)
    vetoed_setup, vetoed_prov = engine.evaluate_bar_close(
        bars=fp_bars,
        clock_utc=fp_bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="fair_price_reversion",
        unexpected_news_repricing=True,
    )
    assert vetoed_setup is None
    assert vetoed_prov.stage0_passed is True
    assert vetoed_prov.stage1_decision is not None
    assert vetoed_prov.stage2_prompt_sha256 is None
    assert "unexpected_news_repricing" in vetoed_prov.stage0_trace
