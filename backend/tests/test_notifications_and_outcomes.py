"""TDD tests for notifications, TradeOutcome API, analytics rollup, CSV export, and CLI."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.api.main import create_app
from backend.cli import main as cli_main
from backend.core.account_evaluator import AccountEvaluator, load_rule_profile_yaml
from backend.core.schemas import AccountState, OHLCVBar
from backend.core.setup_engine import SetupEngine
from backend.extensions.notifications import (
    NotificationDispatcher,
    NotificationPolicy,
    format_discord_webhook_payload,
    format_slack_webhook_payload,
)

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
_RULE_PROFILES_DIR = _ROOT / "strategies" / "rule_profiles"


def _make_envelope() -> Any:
    payload = json.loads((_FIXTURES_DIR / "mnq_5m_orb_clean.json").read_text(encoding="utf-8"))
    bars = [OHLCVBar.model_validate(b) for b in payload["bars"][:8]]
    setup, _ = SetupEngine().evaluate_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="orb_15m",
    )
    assert setup is not None
    profile = load_rule_profile_yaml(_RULE_PROFILES_DIR / "prop_topstep_50k.yaml")
    account = AccountState(
        account_id="acc-1",
        label="Topstep 50K",
        rule_profile_id="prop_topstep_50k",
        account_stage="EVAL_FRESH",
        current_balance_usd=50400.0,
        high_water_mark_usd=50800.0,
        realized_daily_pnl_usd=0.0,
        distance_to_drawdown_floor_usd=1600.0,
        remaining_daily_loss_usd=1000.0,
    )
    envelope, _ = AccountEvaluator().evaluate_portfolio(setup=setup, accounts=[(profile, account)])
    return envelope


def test_notification_grade_gating_payloads_and_env_var_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    envelope = _make_envelope()
    posted: list[tuple[str, dict[str, Any]]] = []

    def fake_post(url: str, body: dict[str, Any]) -> int:
        posted.append((url, body))
        return 200

    dispatcher = NotificationDispatcher(http_post=fake_post)

    # A+ gate suppresses grade A setup.
    if envelope.setup.setup_grade == "A":
        blocked = dispatcher.dispatch(
            envelope,
            NotificationPolicy(min_grade="A+", slack_enabled=True),
            deliver_live=True,
        )
        assert blocked.qualified is False
        assert posted == []

    monkeypatch.setenv("FASTPATH_SLACK_WEBHOOK_URL", "https://hooks.slack.test/mock")
    result = dispatcher.dispatch(
        envelope,
        NotificationPolicy(
            min_grade="A",
            browser_push_enabled=True,
            slack_enabled=True,
            discord_enabled=True,
        ),
        deliver_live=True,
    )
    assert result.qualified is True
    assert "browser_push" in result.channels_notified
    assert "slack_webhook" in result.channels_notified
    assert "discord_webhook" in result.channels_notified
    assert len(posted) == 1
    assert posted[0][0] == "https://hooks.slack.test/mock"

    slack = format_slack_webhook_payload(envelope)
    discord = format_discord_webhook_payload(envelope)
    assert "HITL Non-Executing Advisory" in json.dumps(slack)
    assert "HITL Non-Executing Advisory" in json.dumps(discord)
    assert "sk-" not in json.dumps(slack)

    with pytest.raises(ValidationError):
        NotificationPolicy(slack_webhook_env_var="https://hooks.slack.com/services/RAW_URL")


def test_outcomes_persistence_analytics_brier_csv_and_cli(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_url = f"sqlite:///{tmp_path / 'slice2_test.db'}"
    client = TestClient(create_app(db_url=db_url))

    # 1. Evaluate clean ORB -> record WIN
    ev1 = client.post(
        "/api/evaluate-close",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "pattern_id": "orb_15m",
            "fixture_id": "mnq_5m_orb_clean",
        },
    ).json()
    assert ev1["detected"] is True
    assert ev1["alert_dispatched"] is True
    plan1 = ev1["envelope"]["account_plans"][0]
    setup1 = ev1["envelope"]["setup"]

    win_resp = client.post(
        "/api/watchman/outcomes",
        json={
            "account_id": plan1["account_id"],
            "setup_id": setup1["setup_id"],
            "plan_id": plan1["plan_id"],
            "proof_id": setup1["proof_id"],
            "symbol": setup1["symbol"],
            "execution_symbol": plan1["execution_symbol"],
            "pattern_id": setup1["pattern_id"],
            "setup_grade": setup1["setup_grade"],
            "predicted_probability": 0.80,
            "status": "TAKEN_WIN",
            "contracts": plan1["recommended_contracts"],
            "planned_entry_price": plan1["entry_price"],
            "actual_fill_price": plan1["entry_price"] + 0.25,
            "actual_exit_price": plan1["take_profit_price"],
            "slippage_ticks": 1.0,
            "fees_usd": 4.2,
            "realized_pnl_usd": 296.0,
            "realized_r_multiple": 2.0,
            "adherence_tags": ["followed_plan"],
        },
    )
    assert win_resp.status_code == 200

    # 2. Evaluate VWAP reclaim -> record LOSS
    ev2 = client.post(
        "/api/evaluate-close",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "pattern_id": "vwap_reclaim",
            "fixture_id": "mnq_5m_vwap_reclaim",
        },
    ).json()
    assert ev2["detected"] is True
    plan2 = ev2["envelope"]["account_plans"][0]
    setup2 = ev2["envelope"]["setup"]
    loss_resp = client.post(
        "/api/watchman/outcomes",
        json={
            "account_id": plan2["account_id"],
            "setup_id": setup2["setup_id"],
            "plan_id": plan2["plan_id"],
            "proof_id": setup2["proof_id"],
            "symbol": setup2["symbol"],
            "execution_symbol": plan2["execution_symbol"],
            "pattern_id": setup2["pattern_id"],
            "setup_grade": setup2["setup_grade"],
            "predicted_probability": 0.70,
            "status": "TAKEN_LOSS",
            "contracts": plan2["recommended_contracts"],
            "planned_entry_price": plan2["entry_price"],
            "slippage_ticks": 0.5,
            "realized_pnl_usd": -148.0,
            "realized_r_multiple": -1.0,
        },
    )
    assert loss_resp.status_code == 200

    # 3. Verify GET /outcomes & account balance update
    listed = client.get("/api/watchman/outcomes").json()
    assert len(listed) == 2
    state = client.get("/api/watchman/state").json()
    assert state["active_account"]["trades_taken_today"] == 2
    # Starting realized_daily_pnl_usd=0.0 + 296 - 148 = 148.0
    assert state["active_account"]["realized_daily_pnl_usd"] == pytest.approx(148.0, abs=0.01)

    # 4. Verify analytics summary & Brier score: ((0.8-1)^2 + (0.7-0)^2)/2 = (0.04 + 0.49)/2 = 0.265
    ana = client.get("/api/watchman/analytics").json()
    assert ana["total_evaluations"] == 2
    assert ana["taken_trades"] == 2
    assert ana["win_rate"] == pytest.approx(0.5, abs=0.001)
    assert ana["profit_factor"] == pytest.approx(2.0, abs=0.001)
    assert ana["avg_realized_r"] == pytest.approx(0.5, abs=0.001)
    assert ana["avg_slippage_ticks"] == pytest.approx(0.75, abs=0.001)
    assert ana["brier_score"] == pytest.approx(0.265, abs=0.001)
    assert {b["key"] for b in ana["by_pattern"]} == {"orb_15m", "vwap_reclaim"}

    # 5. Verify CSV export
    csv_resp = client.get("/api/watchman/outcomes/export.csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    rows = list(csv.DictReader(io.StringIO(csv_resp.text)))
    assert len(rows) == 2
    assert {r["pattern_id"] for r in rows} == {"orb_15m", "vwap_reclaim"}

    # 6. Verify CLI analytics & scaffold-pattern
    assert cli_main(["analytics", "--json", "--db-url", db_url]) == 0
    cli_ana = json.loads(capsys.readouterr().out)
    assert cli_ana["taken_trades"] == 2
    assert cli_ana["brier_score"] == pytest.approx(0.265, abs=0.001)

    assert cli_main(["dev", "scaffold-pattern", "vwap_fade"]) == 0
    scaffold_out = capsys.readouterr().out
    assert "def detect_vwap_fade(" in scaffold_out
