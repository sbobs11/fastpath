"""Unit & API tests for Slice 4 multi-account state-aware routing and rotation queue."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.core.account_evaluator import (
    AccountEvaluator,
    advance_rotation_timestamps,
    load_rule_profile_yaml,
)
from backend.core.schemas import (
    AccountState,
    OHLCVBar,
    PortfolioRoutingPolicy,
    RuleProfile,
    TradeSetup,
)
from backend.core.setup_engine import SetupEngine

_ROOT = Path(__file__).resolve().parents[2]
_RULE_PROFILES_DIR = _ROOT / "strategies" / "rule_profiles"
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

_AccountStageLiteral = Literal[
    "EVAL_FRESH",
    "EVAL_NEAR_TARGET",
    "FUNDED_NEAR_FLOOR",
    "FUNDED_BUILDING_BUFFER",
    "FUNDED_PAYOUT_READY",
]


def _load_profile(filename: str) -> RuleProfile:
    return load_rule_profile_yaml(_RULE_PROFILES_DIR / filename)


def _make_clean_orb_setup() -> TradeSetup:
    payload = json.loads((_FIXTURES_DIR / "mnq_5m_orb_clean.json").read_text(encoding="utf-8"))
    bars = [OHLCVBar.model_validate(item) for item in payload["bars"][:8]]
    setup, _ = SetupEngine().evaluate_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="orb_15m",
    )
    assert setup is not None
    return setup


def _make_account(
    *,
    account_id: str,
    label: str,
    rule_profile_id: str,
    stage: _AccountStageLiteral,
    balance: float,
    hwm: float,
    daily_pnl: float,
    dd_left: float,
    daily_left: float,
    priority_rank: int,
    remaining_to_target: float | None = None,
    last_routed_setup_at_utc: datetime | None = None,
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
        remaining_to_target_usd=remaining_to_target,
        last_routed_setup_at_utc=last_routed_setup_at_utc,
    )


def test_four_account_fan_out_tailors_each_stage_differently() -> None:
    setup = _make_clean_orb_setup()
    topstep = _load_profile("prop_topstep_50k.yaml")
    bulenox = _load_profile("prop_bulenox_50k.yaml")
    mffu = _load_profile("prop_mffu_50k.yaml")

    accounts = [
        (
            topstep,
            _make_account(
                account_id="acc-fresh",
                label="Topstep Fresh",
                rule_profile_id="prop_topstep_50k",
                stage="EVAL_FRESH",
                balance=50400.0,
                hwm=50800.0,
                daily_pnl=0.0,
                dd_left=1600.0,
                daily_left=1000.0,
                priority_rank=1,
                remaining_to_target=2600.0,
            ),
        ),
        (
            topstep,
            _make_account(
                account_id="acc-near",
                label="Topstep Near Target",
                rule_profile_id="prop_topstep_50k",
                stage="EVAL_NEAR_TARGET",
                balance=52600.0,
                hwm=52600.0,
                daily_pnl=250.0,
                dd_left=2000.0,
                daily_left=1250.0,
                priority_rank=2,
                remaining_to_target=400.0,
            ),
        ),
        (
            bulenox,
            _make_account(
                account_id="acc-floor",
                label="Bulenox Funded Shield",
                rule_profile_id="prop_bulenox_50k",
                stage="FUNDED_NEAR_FLOOR",
                balance=48500.0,
                hwm=50000.0,
                daily_pnl=-100.0,
                dd_left=1000.0,
                daily_left=900.0,
                priority_rank=3,
            ),
        ),
        (
            mffu,
            _make_account(
                account_id="acc-payout",
                label="MFFU Payout Ready",
                rule_profile_id="prop_mffu_50k",
                stage="FUNDED_PAYOUT_READY",
                balance=53800.0,
                hwm=53800.0,
                daily_pnl=0.0,
                dd_left=3700.0,
                daily_left=1200.0,
                priority_rank=4,
            ),
        ),
    ]
    policy = PortfolioRoutingPolicy(
        mode="multi_account_tailored",
        max_correlated_accounts_per_setup=4,
        max_portfolio_dollar_risk_usd=None,
        enable_rotation_queue=False,
    )

    envelope, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=accounts,
        routing_policy=policy,
        clock_utc=setup.evaluated_at_utc,
    )
    by_id = {plan.account_id: plan for plan in envelope.account_plans}
    assert len(by_id) == 4
    assert all(plan.hitl_locked is True for plan in envelope.account_plans)

    assert by_id["acc-fresh"].routing_decision == "EXECUTE_MANUAL"
    assert by_id["acc-fresh"].recommended_contracts == 4

    assert by_id["acc-near"].routing_decision == "DOWNSIZED_FOR_STATE"
    assert by_id["acc-near"].recommended_contracts == 1
    assert by_id["acc-near"].applied_r_multiple == 1.25

    assert by_id["acc-floor"].routing_decision == "DOWNSIZED_FOR_STATE"
    assert by_id["acc-floor"].recommended_contracts == 1

    assert by_id["acc-payout"].routing_decision == "SKIP_BUFFER_PRESERVATION"
    assert by_id["acc-payout"].recommended_contracts == 0


def test_funded_near_floor_hard_caps_at_one_contract_even_with_tight_stop() -> None:
    base = _make_clean_orb_setup()
    # Tight 5-point stop = $10/MNQ so 0.35x risk budget ($52.50) would otherwise allow 5 MNQ.
    tight_setup = base.model_copy(
        update={
            "stop_distance_points": 5.0,
            "stop_ticks": 20,
            "structural_stop_price": base.reference_entry_price - 5.0,
        }
    )
    bulenox = _load_profile("prop_bulenox_50k.yaml")
    account = _make_account(
        account_id="acc-floor-tight",
        label="Bulenox Shield Tight Stop",
        rule_profile_id="prop_bulenox_50k",
        stage="FUNDED_NEAR_FLOOR",
        balance=48500.0,
        hwm=50000.0,
        daily_pnl=0.0,
        dd_left=1000.0,
        daily_left=1000.0,
        priority_rank=1,
    )
    envelope, _ = AccountEvaluator().evaluate_portfolio(
        setup=tight_setup,
        accounts=[(bulenox, account)],
        clock_utc=tight_setup.evaluated_at_utc,
    )
    plan = envelope.account_plans[0]
    assert plan.routing_decision == "DOWNSIZED_FOR_STATE"
    assert plan.recommended_contracts == 1
    assert "Capped at 1 contract" in plan.tailoring_rationale


def test_funded_building_buffer_applies_075x_risk_and_175r() -> None:
    setup = _make_clean_orb_setup()
    topstep = _load_profile("prop_topstep_50k.yaml")
    account = _make_account(
        account_id="acc-buffer",
        label="Topstep Building Buffer",
        rule_profile_id="prop_topstep_50k",
        stage="FUNDED_BUILDING_BUFFER",
        balance=51200.0,
        hwm=51200.0,
        daily_pnl=0.0,
        dd_left=2000.0,
        daily_left=1000.0,
        priority_rank=1,
    )
    envelope, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(topstep, account)],
        clock_utc=setup.evaluated_at_utc,
    )
    plan = envelope.account_plans[0]
    assert plan.routing_decision == "EXECUTE_MANUAL"
    assert plan.applied_r_multiple == 1.75
    # 0.75 * $150 = $112.50 budget; 18.5 pts * $2 = $37/MNQ -> 3 MNQ ($111 risk).
    assert plan.recommended_contracts == 3
    assert plan.dollar_risk_usd == 111.0


def test_correlated_count_cap_and_dollar_risk_cap_queue_excess_accounts() -> None:
    setup = _make_clean_orb_setup()
    topstep = _load_profile("prop_topstep_50k.yaml")
    acc_a = _make_account(
        account_id="acc-a",
        label="Topstep A",
        rule_profile_id="prop_topstep_50k",
        stage="EVAL_FRESH",
        balance=50400.0,
        hwm=50800.0,
        daily_pnl=0.0,
        dd_left=1600.0,
        daily_left=1000.0,
        priority_rank=1,
    )
    acc_b = _make_account(
        account_id="acc-b",
        label="Topstep B",
        rule_profile_id="prop_topstep_50k",
        stage="EVAL_FRESH",
        balance=50400.0,
        hwm=50800.0,
        daily_pnl=0.0,
        dd_left=1600.0,
        daily_left=1000.0,
        priority_rank=2,
    )

    count_cap_env, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(topstep, acc_a), (topstep, acc_b)],
        routing_policy=PortfolioRoutingPolicy(
            mode="multi_account_tailored",
            max_correlated_accounts_per_setup=1,
            max_portfolio_dollar_risk_usd=None,
            enable_rotation_queue=False,
        ),
        clock_utc=setup.evaluated_at_utc,
    )
    count_by_id = {plan.account_id: plan for plan in count_cap_env.account_plans}
    assert count_by_id["acc-a"].routing_decision == "EXECUTE_MANUAL"
    assert count_by_id["acc-b"].routing_decision == "QUEUED_ROTATION_GUARD"
    assert count_by_id["acc-b"].recommended_contracts == 0
    assert any("correlated-risk cap" in w.lower() for w in count_cap_env.portfolio_warnings)
    assert "anti-correlation cap" in count_by_id["acc-b"].tailoring_rationale.lower()

    dollar_cap_env, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(topstep, acc_a), (topstep, acc_b)],
        routing_policy=PortfolioRoutingPolicy(
            mode="multi_account_tailored",
            max_correlated_accounts_per_setup=4,
            max_portfolio_dollar_risk_usd=160.0,
            enable_rotation_queue=False,
        ),
        clock_utc=setup.evaluated_at_utc,
    )
    dollar_by_id = {plan.account_id: plan for plan in dollar_cap_env.account_plans}
    assert dollar_by_id["acc-a"].routing_decision == "EXECUTE_MANUAL"
    assert dollar_by_id["acc-b"].routing_decision == "QUEUED_ROTATION_GUARD"
    assert dollar_by_id["acc-b"].recommended_contracts == 0
    assert any("dollar risk cap" in w.lower() for w in dollar_cap_env.portfolio_warnings)


def test_rotation_queue_alternates_accounts_across_sequential_setups() -> None:
    setup = _make_clean_orb_setup()
    topstep = _load_profile("prop_topstep_50k.yaml")
    accounts = [
        _make_account(
            account_id="acc-a",
            label="Topstep A",
            rule_profile_id="prop_topstep_50k",
            stage="EVAL_FRESH",
            balance=50400.0,
            hwm=50800.0,
            daily_pnl=0.0,
            dd_left=1600.0,
            daily_left=1000.0,
            priority_rank=1,
        ),
        _make_account(
            account_id="acc-b",
            label="Topstep B",
            rule_profile_id="prop_topstep_50k",
            stage="EVAL_FRESH",
            balance=50400.0,
            hwm=50800.0,
            daily_pnl=0.0,
            dd_left=1600.0,
            daily_left=1000.0,
            priority_rank=2,
        ),
    ]
    policy = PortfolioRoutingPolicy(
        mode="multi_account_tailored",
        max_correlated_accounts_per_setup=1,
        enable_rotation_queue=True,
    )
    t1 = datetime(2026, 12, 18, 15, 0, tzinfo=UTC)
    env1, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(topstep, a) for a in accounts],
        routing_policy=policy,
        clock_utc=t1,
    )
    map1 = {plan.account_id: plan.routing_decision for plan in env1.account_plans}
    assert map1 == {
        "acc-a": "EXECUTE_MANUAL",
        "acc-b": "QUEUED_ROTATION_GUARD",
    }

    rotated_accounts = advance_rotation_timestamps(accounts, env1)
    assert rotated_accounts[0].last_routed_setup_at_utc == env1.evaluated_at_utc
    assert rotated_accounts[1].last_routed_setup_at_utc is None

    env2, _ = AccountEvaluator().evaluate_portfolio(
        setup=setup,
        accounts=[(topstep, a) for a in rotated_accounts],
        routing_policy=policy,
        clock_utc=t1 + timedelta(minutes=15),
    )
    map2 = {plan.account_id: plan.routing_decision for plan in env2.account_plans}
    assert map2 == {
        "acc-b": "EXECUTE_MANUAL",
        "acc-a": "QUEUED_ROTATION_GUARD",
    }


def test_multi_account_api_crud_seed_policy_and_rotation_persistence(tmp_path: Path) -> None:
    app = create_app(db_url=f"sqlite:///{tmp_path / 'portfolio.db'}")
    client = TestClient(app)

    # Seed demo portfolio
    seed_res = client.post("/api/watchman/accounts/seed-demo-portfolio")
    assert seed_res.status_code == 200
    seed_body = seed_res.json()
    assert len(seed_body["accounts"]) == 4
    assert seed_body["routing_policy"]["mode"] == "multi_account_tailored"

    # GET accounts & policy
    acc_list = client.get("/api/watchman/accounts").json()
    assert [a["account_id"] for a in acc_list] == [
        "acc-topstep-fresh",
        "acc-topstep-near",
        "acc-bulenox-floor",
        "acc-mffu-payout",
    ]
    policy_res = client.get("/api/watchman/routing-policy")
    assert policy_res.status_code == 200
    assert policy_res.json()["max_correlated_accounts_per_setup"] == 2

    # First multi-account evaluate-close (omit account_state to trigger fan-out)
    eval1 = client.post(
        "/api/evaluate-close",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "pattern_id": "orb_15m",
            "fixture_id": "mnq_5m_orb_clean",
            "slice_len": 8,
        },
    )
    assert eval1.status_code == 200
    env1 = eval1.json()["envelope"]
    assert env1 is not None
    assert len(env1["account_plans"]) == 4
    decisions1 = {p["account_id"]: p["routing_decision"] for p in env1["account_plans"]}
    assert decisions1 == {
        "acc-topstep-fresh": "EXECUTE_MANUAL",
        "acc-topstep-near": "DOWNSIZED_FOR_STATE",
        "acc-bulenox-floor": "QUEUED_ROTATION_GUARD",
        "acc-mffu-payout": "SKIP_BUFFER_PRESERVATION",
    }

    # Verify rotation timestamps persisted in SQLite for the two actionable accounts
    after1 = {a["account_id"]: a for a in client.get("/api/watchman/accounts").json()}
    assert after1["acc-topstep-fresh"]["last_routed_setup_at_utc"] is not None
    assert after1["acc-topstep-near"]["last_routed_setup_at_utc"] is not None
    assert after1["acc-bulenox-floor"]["last_routed_setup_at_utc"] is None

    # Second evaluate-close rotates Bulenox shield into an actionable slot
    eval2 = client.post(
        "/api/evaluate-close",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "pattern_id": "orb_15m",
            "fixture_id": "mnq_5m_orb_clean",
            "slice_len": 8,
        },
    )
    assert eval2.status_code == 200
    env2 = eval2.json()["envelope"]
    assert env2 is not None
    decisions2 = {p["account_id"]: p["routing_decision"] for p in env2["account_plans"]}
    assert decisions2["acc-bulenox-floor"] == "DOWNSIZED_FOR_STATE"
    assert decisions2["acc-mffu-payout"] == "SKIP_BUFFER_PRESERVATION"
    assert (
        sum(
            1
            for decision in decisions2.values()
            if decision in {"EXECUTE_MANUAL", "DOWNSIZED_FOR_STATE"}
        )
        == 2
    )

    # PUT routing policy persists
    put_res = client.put(
        "/api/watchman/routing-policy",
        json={
            "mode": "multi_account_tailored",
            "max_correlated_accounts_per_setup": 1,
            "max_portfolio_dollar_risk_usd": 200.0,
            "enable_rotation_queue": False,
        },
    )
    assert put_res.status_code == 200
    assert client.get("/api/watchman/routing-policy").json()["max_portfolio_dollar_risk_usd"] == 200

    # POST upsert & DELETE accounts + guard refusing to delete last remaining account
    extra_acc = _make_account(
        account_id="acc-extra-temp",
        label="Extra Temp",
        rule_profile_id="prop_topstep_50k",
        stage="EVAL_FRESH",
        balance=50000.0,
        hwm=50000.0,
        daily_pnl=0.0,
        dd_left=2000.0,
        daily_left=1000.0,
        priority_rank=9,
    )
    up_res = client.post("/api/watchman/accounts", json=extra_acc.model_dump(mode="json"))
    assert up_res.status_code == 200
    assert client.delete("/api/watchman/accounts/acc-extra-temp").status_code == 200

    for acc_id in ["acc-topstep-fresh", "acc-topstep-near", "acc-bulenox-floor"]:
        assert client.delete(f"/api/watchman/accounts/{acc_id}").status_code == 200
    last_del = client.delete("/api/watchman/accounts/acc-mffu-payout")
    assert last_del.status_code == 400
