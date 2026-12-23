"""TDD tests for state-aware AccountEvaluator (1 -> N) and RuleProfile YAML sanitizer."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backend.core.account_evaluator import (
    AccountEvaluator,
    RuleProfileSanitizationError,
    load_rule_profile_yaml,
    parse_rule_profile_yaml,
)
from backend.core.schemas import (
    AccountState,
    OHLCVBar,
    PortfolioRoutingPolicy,
    RuleProfile,
    ScheduledCatalystWindow,
    TradeSetup,
)
from backend.core.setup_engine import SetupEngine

_ROOT = Path(__file__).resolve().parents[2]
_RULE_PROFILES_DIR = _ROOT / "strategies" / "rule_profiles"
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _make_setup(fixture_name: str, symbol: str = "MNQ") -> TradeSetup:
    payload = json.loads((_FIXTURES_DIR / f"{fixture_name}.json").read_text(encoding="utf-8"))
    bars = [OHLCVBar.model_validate(item) for item in payload["bars"][:8]]
    setup, _ = SetupEngine().evaluate_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="NQ" if symbol == "NQ" else "MNQ",
        timeframe="5m",
        pattern_id="orb_15m",
    )
    assert setup is not None
    return setup


def _make_account(
    *,
    account_id: str = "acc-1",
    label: str = "Topstep 50K",
    rule_profile_id: str = "prop_topstep_50k",
    stage: str = "EVAL_FRESH",
    balance: float = 50400.0,
    hwm: float = 50800.0,
    daily_pnl: float = 0.0,
    dd_left: float = 1600.0,
    daily_left: float = 1000.0,
    priority_rank: int = 1,
) -> AccountState:
    return AccountState(
        account_id=account_id,
        label=label,
        rule_profile_id=rule_profile_id,
        account_stage=stage,
        enabled_for_scanning=True,
        priority_rank=priority_rank,
        current_balance_usd=balance,
        high_water_mark_usd=hwm,
        realized_daily_pnl_usd=daily_pnl,
        unrealized_open_pnl_usd=0.0,
        distance_to_drawdown_floor_usd=dd_left,
        remaining_daily_loss_usd=daily_left,
        remaining_to_target_usd=2600.0,
    )


def _load_profile(filename: str) -> RuleProfile:
    return load_rule_profile_yaml(_RULE_PROFILES_DIR / filename)


def test_eval_fresh_sizes_mnq_at_full_2r() -> None:
    setup = _make_setup("mnq_5m_orb_clean", "MNQ")
    profile = _load_profile("prop_topstep_50k.yaml")
    account = _make_account(daily_pnl=-150.0, daily_left=850.0)

    envelope, traces = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, account)],
    )

    assert len(envelope.account_plans) == 1
    assert len(traces) == 1
    plan = envelope.account_plans[0]
    assert plan.hitl_locked is True
    assert plan.routing_decision == "EXECUTE_MANUAL"
    assert plan.execution_symbol == "MNQ"
    assert plan.downshifted_from_symbol is None
    assert plan.recommended_contracts >= 1
    assert plan.applied_r_multiple == 2.0
    assert plan.dollar_risk_usd <= profile.default_risk_per_trade_usd
    assert plan.projected_reward_usd == pytest.approx(plan.dollar_risk_usd * 2.0, abs=0.02)
    assert plan.post_stop_daily_buffer_usd == pytest.approx(850.0 - plan.dollar_risk_usd, abs=0.02)


def test_nq_auto_downshifts_to_mnq_when_mini_stop_exceeds_budget() -> None:
    setup = _make_setup("nq_5m_wide_atr_downshift", "NQ")
    profile = _load_profile("prop_topstep_50k.yaml")
    account = _make_account()

    envelope, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, account)],
    )

    plan = envelope.account_plans[0]
    assert plan.routing_decision == "EXECUTE_MANUAL"
    assert plan.execution_symbol == "MNQ"
    assert plan.downshifted_from_symbol == "NQ"
    assert plan.recommended_contracts >= 1
    assert plan.dollar_risk_usd <= profile.default_risk_per_trade_usd
    assert "NQ -> MNQ" in plan.tailoring_rationale


def test_drawdown_lock_equity_caps_trailing_floor() -> None:
    setup = _make_setup("mnq_5m_orb_clean", "MNQ")
    # MFFU locks trailing floor at $50,100 once HWM exceeds $52,100.
    profile = _load_profile("prop_mffu_50k.yaml")
    account = _make_account(
        rule_profile_id="prop_mffu_50k",
        balance=52500.0,
        hwm=53500.0,
        dd_left=2400.0,
    )

    envelope, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, account)],
    )

    plan = envelope.account_plans[0]
    # Floor is min(53500 - 2000 = 51500, lock = 50100) = 50100 -> dd_left = 2400.
    assert plan.routing_decision == "EXECUTE_MANUAL"
    assert plan.post_stop_dd_buffer_usd == pytest.approx(2400.0 - plan.dollar_risk_usd, abs=0.02)


def test_daily_loss_circuit_breaker_blocks_with_zero_contracts() -> None:
    setup = _make_setup("mnq_5m_orb_clean", "MNQ")
    profile = _load_profile("prop_topstep_50k.yaml")
    account = _make_account(daily_pnl=-1000.0, daily_left=0.0)

    envelope, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, account)],
    )

    plan = envelope.account_plans[0]
    assert plan.routing_decision == "BLOCKED_CIRCUIT_BREAKER"
    assert plan.recommended_contracts == 0
    assert plan.dollar_risk_usd == 0.0
    assert plan.hitl_locked is True
    assert "daily loss" in plan.tailoring_rationale.lower()


def test_mandatory_flatten_cutoff_blocks_near_close() -> None:
    setup = _make_setup("mnq_5m_orb_clean", "MNQ")
    profile = _load_profile("prop_topstep_50k.yaml")
    account = _make_account()
    # Dec 18, 2026 is EST (UTC-5): 21:36 UTC == 16:36 ET (within 15m of 16:45 ET flatten).
    clock_utc = datetime(2026, 12, 18, 21, 36, tzinfo=UTC)

    envelope, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, account)],
        clock_utc=clock_utc,
    )

    plan = envelope.account_plans[0]
    assert plan.routing_decision == "BLOCKED_CIRCUIT_BREAKER"
    assert plan.recommended_contracts == 0
    assert "flatten" in plan.tailoring_rationale.lower()


def test_macro_news_blackout_blocks_within_window() -> None:
    setup = _make_setup("mnq_5m_orb_clean", "MNQ")
    profile = _load_profile("prop_topstep_50k.yaml")
    account = _make_account()
    clock_utc = datetime(2026, 12, 18, 15, 2, tzinfo=UTC)
    catalysts = [
        ScheduledCatalystWindow(
            event_id="cat-fomc",
            label="FOMC Rate Decision",
            release_at_utc=datetime(2026, 12, 18, 15, 5, tzinfo=UTC),
            impact="high",
        )
    ]

    envelope, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, account)],
        clock_utc=clock_utc,
        catalysts=catalysts,
    )

    plan = envelope.account_plans[0]
    assert plan.routing_decision == "BLOCKED_CIRCUIT_BREAKER"
    assert plan.recommended_contracts == 0
    assert "fomc" in plan.tailoring_rationale.lower()


def test_stage_tailoring_near_target_near_floor_and_payout_ready() -> None:
    setup = _make_setup("mnq_5m_orb_clean", "MNQ")
    profile = _load_profile("prop_topstep_50k.yaml")
    evaluator = AccountEvaluator()

    near_target_acc = _make_account(stage="EVAL_NEAR_TARGET")
    env_nt, _ = evaluator.evaluate_portfolio(setup=setup, accounts=[(profile, near_target_acc)])
    plan_nt = env_nt.account_plans[0]
    assert plan_nt.routing_decision == "DOWNSIZED_FOR_STATE"
    assert plan_nt.recommended_contracts >= 1
    assert plan_nt.applied_r_multiple < 2.0
    assert plan_nt.dollar_risk_usd < profile.default_risk_per_trade_usd

    near_floor_acc = _make_account(
        stage="FUNDED_NEAR_FLOOR", balance=48500.0, hwm=50000.0, dd_left=500.0
    )
    env_nf, _ = evaluator.evaluate_portfolio(setup=setup, accounts=[(profile, near_floor_acc)])
    plan_nf = env_nf.account_plans[0]
    assert plan_nf.routing_decision == "DOWNSIZED_FOR_STATE"
    assert plan_nf.recommended_contracts == 1

    payout_acc = _make_account(stage="FUNDED_PAYOUT_READY")
    env_pr, _ = evaluator.evaluate_portfolio(setup=setup, accounts=[(profile, payout_acc)])
    plan_pr = env_pr.account_plans[0]
    assert plan_pr.routing_decision == "SKIP_BUFFER_PRESERVATION"
    assert plan_pr.recommended_contracts == 0


def test_multi_account_rotation_guard_caps_correlated_accounts() -> None:
    setup = _make_setup("mnq_5m_orb_clean", "MNQ")
    profile = _load_profile("prop_topstep_50k.yaml")
    acc1 = _make_account(account_id="acc-1", label="Eval 1", priority_rank=1)
    acc2 = _make_account(account_id="acc-2", label="Eval 2", priority_rank=2)

    envelope, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(profile, acc2), (profile, acc1)],
        routing_policy=PortfolioRoutingPolicy(
            mode="multi_account_tailored",
            max_correlated_accounts_per_setup=1,
            enable_rotation_queue=True,
        ),
    )

    assert len(envelope.account_plans) == 2
    assert envelope.account_plans[0].account_id == "acc-1"
    assert envelope.account_plans[0].routing_decision == "EXECUTE_MANUAL"
    assert envelope.account_plans[1].account_id == "acc-2"
    assert envelope.account_plans[1].routing_decision == "QUEUED_ROTATION_GUARD"
    assert envelope.account_plans[1].recommended_contracts == 0
    assert len(envelope.portfolio_warnings) == 1


@pytest.mark.parametrize(
    "bad_line",
    [
        'api_key: "top-secret"',
        'account_number: "DU1234567"',
        'display_name: "Custom sk-1234567890abcdefghijklmnop"',
    ],
)
def test_rule_profile_yaml_sanitizer_rejects_secrets_and_account_ids(bad_line: str) -> None:
    base_yaml = (_RULE_PROFILES_DIR / "prop_topstep_50k.yaml").read_text(encoding="utf-8")
    if bad_line.startswith("display_name:"):
        poisoned = "\n".join(
            bad_line if line.startswith("display_name:") else line
            for line in base_yaml.splitlines()
        )
    else:
        poisoned = f"{base_yaml}\n{bad_line}\n"

    with pytest.raises(RuleProfileSanitizationError):
        parse_rule_profile_yaml(poisoned)
