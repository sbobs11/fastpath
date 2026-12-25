"""Slice 7 tests: JJ Simon defaults, OpenRouter auto-enable, and persisted routing policy."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.core.schemas import AccountState
from backend.db.models import AccountStateRow
from backend.db.session import create_session_factory


def test_default_account_boots_into_jjsimon_50k_eval(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'slice7_default.db'}"
    client = TestClient(create_app(db_url=db_url))

    state = client.get("/api/watchman/state").json()
    acc = state["active_account"]
    assert acc["account_id"] == "acc-v1-primary"
    assert acc["rule_profile_id"] == "prop_jjsimon_50k_eval"
    assert acc["current_balance_usd"] == 50000.0
    assert acc["high_water_mark_usd"] == 50000.0
    assert acc["distance_to_drawdown_floor_usd"] == 2000.0
    assert acc["remaining_daily_loss_usd"] == 1000.0
    assert acc["remaining_to_target_usd"] == 3000.0

    jj_profile = next(
        p for p in state["rule_profiles"] if p["profile_id"] == "prop_jjsimon_50k_eval"
    )
    assert jj_profile["eval_target_r_multiple"] == 1.5
    assert state["routing_policy"]["mode"] == "single_active"


def test_untouched_legacy_topstep_account_migrates_to_jjsimon_while_touched_persists(
    tmp_path: Path,
) -> None:
    untouched_db = f"sqlite:///{tmp_path / 'legacy_untouched.db'}"
    _eng, sf = create_session_factory(untouched_db)
    legacy = AccountState(
        account_id="acc-v1-primary",
        label="Topstep 50K Combine",
        rule_profile_id="prop_topstep_50k",
        account_stage="EVAL_FRESH",
        enabled_for_scanning=True,
        priority_rank=1,
        current_balance_usd=50400.0,
        high_water_mark_usd=50800.0,
        realized_daily_pnl_usd=-150.0,
        distance_to_drawdown_floor_usd=1600.0,
        remaining_daily_loss_usd=850.0,
        remaining_to_target_usd=2600.0,
        trades_taken_today=0,
    )
    from datetime import UTC, datetime

    with sf() as session:
        session.add(
            AccountStateRow(
                account_id=legacy.account_id,
                rule_profile_id=legacy.rule_profile_id,
                account_stage=legacy.account_stage,
                enabled_for_scanning=True,
                priority_rank=1,
                updated_at_utc=datetime.now(UTC),
                payload_json=legacy.model_dump_json(),
            )
        )
        session.commit()

    migrated_client = TestClient(create_app(db_url=untouched_db))
    migrated_acc = migrated_client.get("/api/watchman/state").json()["active_account"]
    assert migrated_acc["rule_profile_id"] == "prop_jjsimon_50k_eval"
    assert migrated_acc["current_balance_usd"] == 50000.0

    # Touched account (trades_taken_today > 0) must NOT be overwritten
    touched_db = f"sqlite:///{tmp_path / 'legacy_touched.db'}"
    _eng2, sf2 = create_session_factory(touched_db)
    touched = legacy.model_copy(update={"trades_taken_today": 2})
    with sf2() as session:
        session.add(
            AccountStateRow(
                account_id=touched.account_id,
                rule_profile_id=touched.rule_profile_id,
                account_stage=touched.account_stage,
                enabled_for_scanning=True,
                priority_rank=1,
                updated_at_utc=datetime.now(UTC),
                payload_json=touched.model_dump_json(),
            )
        )
        session.commit()

    preserved_client = TestClient(create_app(db_url=touched_db))
    preserved_acc = preserved_client.get("/api/watchman/state").json()["active_account"]
    assert preserved_acc["rule_profile_id"] == "prop_topstep_50k"
    assert preserved_acc["trades_taken_today"] == 2


def test_openrouter_key_auto_enables_system1_and_system2_routes_without_db_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test-placeholder-not-real")
    db_url = f"sqlite:///{tmp_path / 'openrouter_auto.db'}"
    client = TestClient(create_app(db_url=db_url))

    routes = {r["task_type"]: r for r in client.get("/api/routing").json()}
    assert routes["triage"]["provider"] == "openrouter"
    assert routes["triage"]["api_key_env_var"] == "OPENROUTER_API_KEY"
    assert routes["chart_vision"]["provider"] == "openrouter"
    assert routes["chart_vision"]["api_key_env_var"] == "OPENROUTER_API_KEY"
    assert routes["eod_review"]["provider"] == "openrouter"


def test_routing_policy_persists_across_app_restart_and_resets_to_single(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'portfolio_persist.db'}"
    client1 = TestClient(create_app(db_url=db_url))

    seed = client1.post("/api/watchman/accounts/seed-demo-portfolio").json()
    assert len(seed["accounts"]) == 4
    assert seed["routing_policy"]["mode"] == "multi_account_tailored"

    # Simulate container restart (fresh FastAPI app pointing at same DB)
    client2 = TestClient(create_app(db_url=db_url))
    reloaded = client2.get("/api/watchman/state").json()
    assert len(reloaded["accounts"]) == 4
    assert reloaded["routing_policy"]["mode"] == "multi_account_tailored"
    assert reloaded["routing_policy"]["max_correlated_accounts_per_setup"] == 2
    assert reloaded["routing_policy"]["max_portfolio_dollar_risk_usd"] == 350.0

    # Reset back to single JJ Simon 50K account persists too
    reset = client2.post("/api/watchman/accounts/reset-single-default").json()
    assert len(reset["accounts"]) == 1
    assert reset["active_account"]["rule_profile_id"] == "prop_jjsimon_50k_eval"
    assert reset["routing_policy"]["mode"] == "single_active"

    client3 = TestClient(create_app(db_url=db_url))
    after_reset = client3.get("/api/watchman/state").json()
    assert len(after_reset["accounts"]) == 1
    assert after_reset["routing_policy"]["mode"] == "single_active"
