"""Slice 0 unit tests: 1:1 contract parity, golden fixtures, HITL bounds, and 1-to-N DB tables."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError
from scripts.check_contract_parity import main as parity_main
from scripts.gen_futures_fixtures import FIXTURES_DIR
from scripts.gen_futures_fixtures import main as fixtures_main
from sqlalchemy import select

from backend.core.schemas import (
    DEFAULT_FUTURES_CONTRACTS,
    AccountState,
    DecisionAnswer,
    DecisionBatchResult,
    OHLCVBar,
    PortfolioRoutingPolicy,
    ProvenanceRecord,
    RuleProfile,
    SetupEvaluationEnvelope,
    TailoredOrderPlan,
    TradeSetup,
)
from backend.db.models import (
    AccountStateRow,
    ProvenanceRow,
    RuleProfileRow,
    TailoredOrderPlanRow,
    TradeSetupRow,
)
from backend.db.session import create_session_factory, normalize_database_url


def _sample_trade_setup() -> TradeSetup:
    return TradeSetup(
        setup_id="stp-mnq-orb-001",
        proof_id="prf-mnq-orb-001",
        evaluated_at_utc=datetime(2026, 12, 18, 15, 5, tzinfo=UTC),
        symbol="MNQ",
        front_month_code="MNQH27",
        timeframe="5m",
        pattern_id="orb_15m",
        direction="long",
        entry_zone_low=21459.0,
        entry_zone_high=21461.0,
        reference_entry_price=21460.0,
        structural_stop_price=21445.0,
        stop_distance_points=15.0,
        stop_ticks=60,
        setup_grade="A",
        calibrated_probability=0.74,
        regime_tag="trend_expansion",
        thesis_summary="Decisive 5m ORB close above range high on elevated volume above VWAP.",
        bear_risks=["Slightly extended above VWAP; favor limit fill."],
    )


def test_parity_and_fixture_scripts_exit_zero() -> None:
    """Automated contract parity and golden fixture checks exit cleanly."""
    assert parity_main(["--quiet"]) == 0
    assert fixtures_main(["--check", "--quiet"]) == 0


def test_default_futures_specs_and_golden_fixtures_validate() -> None:
    """Validate MNQ/NQ/MES/ES tick economics and all committed golden OHLCV fixtures."""
    assert DEFAULT_FUTURES_CONTRACTS["MNQ"].point_value_usd == 2.0
    assert DEFAULT_FUTURES_CONTRACTS["MNQ"].tick_value_usd == 0.50
    assert DEFAULT_FUTURES_CONTRACTS["NQ"].point_value_usd == 20.0
    assert DEFAULT_FUTURES_CONTRACTS["NQ"].tick_value_usd == 5.00
    assert DEFAULT_FUTURES_CONTRACTS["NQ"].micro_pair_symbol == "MNQ"
    assert DEFAULT_FUTURES_CONTRACTS["MES"].point_value_usd == 5.0
    assert DEFAULT_FUTURES_CONTRACTS["MES"].tick_value_usd == 1.25
    assert DEFAULT_FUTURES_CONTRACTS["ES"].point_value_usd == 50.0
    assert DEFAULT_FUTURES_CONTRACTS["ES"].tick_value_usd == 12.50
    assert DEFAULT_FUTURES_CONTRACTS["ES"].micro_pair_symbol == "MES"

    fixture_names = (
        "mnq_5m_orb_clean.json",
        "mnq_5m_wick_trap_chop.json",
        "nq_5m_wide_atr_downshift.json",
    )
    for name in fixture_names:
        payload = json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))
        bars = [OHLCVBar.model_validate(raw) for raw in payload["bars"]]
        assert len(bars) == 12
        orb_high = max(bar.high for bar in bars[:3])
        orb_low = min(bar.low for bar in bars[:3])
        assert orb_high == payload["expected_orb_high"]
        assert orb_low == payload["expected_orb_low"]

    with pytest.raises(ValidationError):
        OHLCVBar(
            timestamp_utc=datetime(2026, 12, 18, 14, 30, tzinfo=UTC),
            open=21430.0,
            high=21429.0,
            low=21425.0,
            close=21428.0,
            volume=100.0,
        )


def test_trade_setup_rejects_account_sizing_fields_and_bad_zone() -> None:
    """TradeSetup remains 100% account-agnostic and validates entry_zone ordering."""
    setup_dict = _sample_trade_setup().model_dump(mode="python")

    with pytest.raises(ValidationError):
        TradeSetup.model_validate({**setup_dict, "recommended_contracts": 5})

    with pytest.raises(ValidationError):
        TradeSetup.model_validate({**setup_dict, "dollar_risk_usd": 150.0})

    with pytest.raises(ValidationError):
        TradeSetup.model_validate(
            {**setup_dict, "entry_zone_low": 21465.0, "entry_zone_high": 21460.0}
        )


def test_tailored_order_plan_enforces_hitl_and_non_actionable_zero_size() -> None:
    """TailoredOrderPlan forces hitl_locked=True and zero risk/qty on skip/queue/block plans."""
    skip_plan = TailoredOrderPlan(
        plan_id="pln-skip-1",
        setup_id="stp-mnq-orb-001",
        account_id="acc-bulenox-1",
        account_label="Bulenox #1",
        account_stage="FUNDED_PAYOUT_READY",
        routing_decision="SKIP_BUFFER_PRESERVATION",
        suitability_score=0.15,
        execution_symbol="MNQ",
        recommended_contracts=0,
        entry_price=21460.0,
        stop_loss_price=21445.0,
        take_profit_price=21490.0,
        stop_ticks=60,
        target_ticks=120,
        applied_r_multiple=2.0,
        dollar_risk_usd=0.0,
        projected_reward_usd=0.0,
        pct_of_dd_floor_risked=0.0,
        post_stop_daily_buffer_usd=1000.0,
        post_stop_dd_buffer_usd=2500.0,
        tailoring_rationale="Variance shield protecting payout-ready balance.",
    )
    assert skip_plan.hitl_locked is True

    with pytest.raises(ValidationError):
        TailoredOrderPlan.model_validate({**skip_plan.model_dump(), "recommended_contracts": 1})

    with pytest.raises(ValidationError):
        TailoredOrderPlan.model_validate({**skip_plan.model_dump(), "dollar_risk_usd": 30.0})

    with pytest.raises(ValidationError):
        TailoredOrderPlan.model_validate({**skip_plan.model_dump(), "hitl_locked": False})

    with pytest.raises(ValidationError):
        TailoredOrderPlan.model_validate(
            {
                **skip_plan.model_dump(),
                "routing_decision": "EXECUTE_MANUAL",
                "recommended_contracts": 0,
            }
        )


def test_normalize_database_url_for_supabase_and_sqlite() -> None:
    """Supabase postgres:// and driverless postgresql:// URLs normalize to psycopg v3."""
    assert (
        normalize_database_url("postgres://user:pass@db.supabase.co:5432/postgres")
        == "postgresql+psycopg://user:pass@db.supabase.co:5432/postgres"
    )
    assert (
        normalize_database_url("postgresql://user:pass@db.supabase.co:5432/postgres")
        == "postgresql+psycopg://user:pass@db.supabase.co:5432/postgres"
    )
    assert (
        normalize_database_url("postgresql+psycopg://u:p@host:5432/db")
        == "postgresql+psycopg://u:p@host:5432/db"
    )
    assert normalize_database_url("sqlite:///:memory:") == "sqlite:///:memory:"


def test_persist_one_setup_to_four_tailored_plans_in_sqlite(tmp_path: Path) -> None:
    """1 TradeSetup fans out to 4 persisted TailoredOrderPlan rows without schema drift."""
    _, session_factory = create_session_factory(f"sqlite:///{tmp_path / 'slice0.db'}")
    setup = _sample_trade_setup()
    raw_fixture = json.loads((FIXTURES_DIR / "mnq_5m_orb_clean.json").read_text(encoding="utf-8"))
    bars = [OHLCVBar.model_validate(raw) for raw in raw_fixture["bars"]]
    now = datetime(2026, 12, 18, 15, 5, tzinfo=UTC)

    profile = RuleProfile(
        profile_id="prop_topstep_50k",
        firm_name="Topstep",
        display_name="Topstep 50K Combine",
        profile_type="prop_firm_guardrails",
        platform_target="topstepx",
        starting_equity_usd=50000.0,
        trailing_drawdown_mode="eod_realized",
        max_trailing_drawdown_usd=2000.0,
        max_daily_loss_usd=1000.0,
        profit_target_usd=3000.0,
        consistency_cap_pct=50.0,
    )

    accounts = [
        AccountState(
            account_id=f"acc-{idx}",
            label=label,
            rule_profile_id=profile.profile_id,
            account_stage=stage,
            priority_rank=idx,
            current_balance_usd=50400.0,
            high_water_mark_usd=50500.0,
            distance_to_drawdown_floor_usd=1900.0,
            remaining_daily_loss_usd=850.0,
        )
        for idx, (label, stage) in enumerate(
            [
                ("MFFU #1", "EVAL_FRESH"),
                ("Topstep #1", "EVAL_NEAR_TARGET"),
                ("Bulenox #1", "FUNDED_PAYOUT_READY"),
                ("Topstep #2", "EVAL_FRESH"),
            ],
            start=1,
        )
    ]

    plans = [
        TailoredOrderPlan(
            plan_id="pln-1",
            setup_id=setup.setup_id,
            account_id="acc-1",
            account_label="MFFU #1",
            account_stage="EVAL_FRESH",
            routing_decision="EXECUTE_MANUAL",
            suitability_score=0.91,
            execution_symbol="MNQ",
            recommended_contracts=5,
            entry_price=21460.0,
            stop_loss_price=21445.0,
            take_profit_price=21490.0,
            stop_ticks=60,
            target_ticks=120,
            applied_r_multiple=2.0,
            dollar_risk_usd=150.0,
            projected_reward_usd=300.0,
            pct_of_dd_floor_risked=7.89,
            post_stop_daily_buffer_usd=700.0,
            post_stop_dd_buffer_usd=1750.0,
            tailoring_rationale="Full 2.0R capture on fresh eval.",
        ),
        TailoredOrderPlan(
            plan_id="pln-2",
            setup_id=setup.setup_id,
            account_id="acc-2",
            account_label="Topstep #1",
            account_stage="EVAL_NEAR_TARGET",
            routing_decision="DOWNSIZED_FOR_STATE",
            suitability_score=0.84,
            execution_symbol="MNQ",
            recommended_contracts=2,
            entry_price=21460.0,
            stop_loss_price=21445.0,
            take_profit_price=21480.0,
            stop_ticks=60,
            target_ticks=80,
            applied_r_multiple=1.33,
            dollar_risk_usd=60.0,
            projected_reward_usd=80.0,
            pct_of_dd_floor_risked=3.16,
            post_stop_daily_buffer_usd=790.0,
            post_stop_dd_buffer_usd=1840.0,
            tailoring_rationale="Downsized target and risk to respect consistency cap.",
        ),
        TailoredOrderPlan(
            plan_id="pln-3",
            setup_id=setup.setup_id,
            account_id="acc-3",
            account_label="Bulenox #1",
            account_stage="FUNDED_PAYOUT_READY",
            routing_decision="SKIP_BUFFER_PRESERVATION",
            suitability_score=0.12,
            execution_symbol="MNQ",
            recommended_contracts=0,
            entry_price=21460.0,
            stop_loss_price=21445.0,
            take_profit_price=21490.0,
            stop_ticks=60,
            target_ticks=120,
            applied_r_multiple=2.0,
            dollar_risk_usd=0.0,
            projected_reward_usd=0.0,
            pct_of_dd_floor_risked=0.0,
            post_stop_daily_buffer_usd=850.0,
            post_stop_dd_buffer_usd=1900.0,
            tailoring_rationale="Variance shield protecting payout-ready balance.",
        ),
        TailoredOrderPlan(
            plan_id="pln-4",
            setup_id=setup.setup_id,
            account_id="acc-4",
            account_label="Topstep #2",
            account_stage="EVAL_FRESH",
            routing_decision="QUEUED_ROTATION_GUARD",
            suitability_score=0.65,
            execution_symbol="MNQ",
            recommended_contracts=0,
            entry_price=21460.0,
            stop_loss_price=21445.0,
            take_profit_price=21490.0,
            stop_ticks=60,
            target_ticks=120,
            applied_r_multiple=2.0,
            dollar_risk_usd=0.0,
            projected_reward_usd=0.0,
            pct_of_dd_floor_risked=0.0,
            post_stop_daily_buffer_usd=850.0,
            post_stop_dd_buffer_usd=1900.0,
            tailoring_rationale="Queued next under 2-account correlated-risk cap.",
        ),
    ]

    envelope = SetupEvaluationEnvelope(
        envelope_id="env-001",
        evaluated_at_utc=now,
        setup=setup,
        routing_policy=PortfolioRoutingPolicy(
            mode="multi_account_tailored",
            max_correlated_accounts_per_setup=2,
            enable_rotation_queue=True,
        ),
        account_plans=plans,
    )
    assert len(envelope.account_plans) == 4

    provenance = ProvenanceRecord(
        proof_id=setup.proof_id,
        created_at_utc=now,
        symbol=setup.symbol,
        timeframe=setup.timeframe,
        pattern_id=setup.pattern_id,
        input_bars=bars,
        stage0_passed=True,
        stage0_trace="ORB breakout confirmed above 21452.00.",
        stage1_decision=DecisionBatchResult(
            provider_used="offline_stub",
            latency_ms=1.2,
            input_tokens=0,
            answers=[
                DecisionAnswer(
                    question_id="is_wick_trap",
                    kind="noul",
                    probability_true=0.14,
                    confidence=0.86,
                )
            ],
        ),
        tokens_spent=0,
        account_evaluation_traces=[plan.tailoring_rationale for plan in plans],
    )

    with session_factory() as session:
        session.add(
            RuleProfileRow(
                profile_id=profile.profile_id,
                firm_name=profile.firm_name,
                platform_target=profile.platform_target,
                payload_json=profile.model_dump_json(),
            )
        )
        for account in accounts:
            session.add(
                AccountStateRow(
                    account_id=account.account_id,
                    rule_profile_id=account.rule_profile_id,
                    account_stage=account.account_stage,
                    enabled_for_scanning=account.enabled_for_scanning,
                    priority_rank=account.priority_rank,
                    updated_at_utc=now,
                    payload_json=account.model_dump_json(),
                )
            )
        session.add(
            TradeSetupRow(
                setup_id=setup.setup_id,
                proof_id=setup.proof_id,
                evaluated_at_utc=setup.evaluated_at_utc,
                symbol=setup.symbol,
                timeframe=setup.timeframe,
                pattern_id=setup.pattern_id,
                setup_grade=setup.setup_grade,
                payload_json=setup.model_dump_json(),
            )
        )
        for plan in plans:
            session.add(
                TailoredOrderPlanRow(
                    plan_id=plan.plan_id,
                    setup_id=plan.setup_id,
                    account_id=plan.account_id,
                    routing_decision=plan.routing_decision,
                    recommended_contracts=plan.recommended_contracts,
                    payload_json=plan.model_dump_json(),
                )
            )
        session.add(
            ProvenanceRow(
                proof_id=provenance.proof_id,
                created_at_utc=provenance.created_at_utc,
                symbol=provenance.symbol,
                pattern_id=provenance.pattern_id,
                tokens_spent=provenance.tokens_spent,
                payload_json=provenance.model_dump_json(),
            )
        )
        session.commit()

    with session_factory() as session:
        loaded_plans = session.scalars(
            select(TailoredOrderPlanRow).where(TailoredOrderPlanRow.setup_id == setup.setup_id)
        ).all()
        assert len(loaded_plans) == 4
        assert session.get(RuleProfileRow, profile.profile_id) is not None
        assert len(session.scalars(select(AccountStateRow)).all()) == 4
        assert session.get(TradeSetupRow, setup.setup_id) is not None
        assert session.get(ProvenanceRow, provenance.proof_id) is not None
