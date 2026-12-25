"""API and CLI tests for Verdict Watchman state, YAML import, evaluation, and proof lookup."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.cli import main as cli_main

_RULE_PROFILES_DIR = Path(__file__).resolve().parents[2] / "strategies" / "rule_profiles"


def _make_client(tmp_path: Path) -> tuple[TestClient, str]:
    db_url = f"sqlite:///{tmp_path / 'watchman_test.db'}"
    app = create_app(db_url=db_url)
    return TestClient(app), db_url


def test_watchman_state_loads_four_rule_profiles_and_default_account(tmp_path: Path) -> None:
    client, _db_url = _make_client(tmp_path)

    resp = client.get("/api/watchman/state")
    assert resp.status_code == 200
    body = resp.json()

    profile_ids = {p["profile_id"] for p in body["rule_profiles"]}
    assert {
        "ibkr_paper_learning",
        "prop_topstep_50k",
        "prop_mffu_50k",
        "prop_bulenox_50k",
    }.issubset(profile_ids)

    account = body["active_account"]
    assert account["account_id"] == "acc-v1-primary"
    assert account["rule_profile_id"] == "prop_jjsimon_50k_eval"
    assert account["account_stage"] == "EVAL_FRESH"
    assert "mnq_5m_orb_clean" in body["available_fixtures"]


def test_evaluate_close_clean_orb_persists_proof_and_cli_retrieves_it(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    client, db_url = _make_client(tmp_path)

    resp = client.post(
        "/api/evaluate-close",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "pattern_id": "orb_15m",
            "fixture_id": "mnq_5m_orb_clean",
            "slice_len": 8,
        },
    )
    assert resp.status_code == 200
    body = resp.json()

    assert body["detected"] is True
    assert body["proof_id"].startswith("prf-")
    assert len(body["input_bars"]) == 8

    envelope = body["envelope"]
    assert envelope is not None
    assert len(envelope["account_plans"]) == 1
    plan = envelope["account_plans"][0]
    assert plan["hitl_locked"] is True
    assert plan["routing_decision"] == "EXECUTE_MANUAL"
    assert plan["execution_symbol"] == "MNQ"
    assert plan["recommended_contracts"] >= 1

    proof_id = body["proof_id"]
    proof_resp = client.get(f"/api/proof/{proof_id}")
    assert proof_resp.status_code == 200
    proof = proof_resp.json()
    assert proof["proof_id"] == proof_id
    assert proof["tokens_spent"] == 0
    assert proof["stage0_passed"] is True
    assert len(proof["input_bars"]) == 8
    assert len(proof["account_evaluation_traces"]) == 1

    exit_code = cli_main(["proof", proof_id, "--json", "--db-url", db_url])
    assert exit_code == 0
    cli_proof = json.loads(capsys.readouterr().out)
    assert cli_proof["proof_id"] == proof_id
    assert cli_proof["tokens_spent"] == 0


def test_evaluate_close_wick_trap_persists_quiet_proof(tmp_path: Path) -> None:
    client, _db_url = _make_client(tmp_path)

    resp = client.post(
        "/api/evaluate-close",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "pattern_id": "orb_15m",
            "fixture_id": "mnq_5m_wick_trap_chop",
            "slice_len": 8,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["detected"] is False
    assert body["envelope"] is None

    proof_resp = client.get(f"/api/proof/{body['proof_id']}")
    assert proof_resp.status_code == 200
    proof = proof_resp.json()
    assert proof["stage0_passed"] is False
    assert proof["tokens_spent"] == 0
    assert proof["account_evaluation_traces"] == []


def test_update_active_account_persists_stage_change(tmp_path: Path) -> None:
    client, _db_url = _make_client(tmp_path)
    state = client.get("/api/watchman/state").json()
    account = dict(state["active_account"])
    account["account_stage"] = "EVAL_NEAR_TARGET"
    account["realized_daily_pnl_usd"] = 250.0
    account["remaining_daily_loss_usd"] = 1250.0

    put_resp = client.put("/api/watchman/account", json=account)
    assert put_resp.status_code == 200
    assert put_resp.json()["account_stage"] == "EVAL_NEAR_TARGET"

    refreshed = client.get("/api/watchman/state").json()
    assert refreshed["active_account"]["account_stage"] == "EVAL_NEAR_TARGET"
    assert refreshed["active_account"]["realized_daily_pnl_usd"] == 250.0


def test_import_rule_profile_yaml_accepts_clean_and_rejects_secrets(tmp_path: Path) -> None:
    client, _db_url = _make_client(tmp_path)
    base_yaml = (_RULE_PROFILES_DIR / "prop_topstep_50k.yaml").read_text(encoding="utf-8")

    clean_yaml = base_yaml.replace("prop_topstep_50k", "custom_apex_50k").replace(
        "Topstep 50K Combine", "Custom Apex 50K"
    )
    ok_resp = client.post(
        "/api/watchman/rule-profiles/import-yaml",
        json={"yaml_content": clean_yaml},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["profile_id"] == "custom_apex_50k"

    poisoned_yaml = f'{clean_yaml}\napi_key: "secret-live-key"\n'
    bad_resp = client.post(
        "/api/watchman/rule-profiles/import-yaml",
        json={"yaml_content": poisoned_yaml},
    )
    assert bad_resp.status_code == 422
    assert "api_key" in bad_resp.json()["detail"].lower()


def test_get_unknown_proof_returns_404(tmp_path: Path) -> None:
    client, _db_url = _make_client(tmp_path)
    resp = client.get("/api/proof/prf-does-not-exist")
    assert resp.status_code == 404
