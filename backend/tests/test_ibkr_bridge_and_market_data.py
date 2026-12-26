"""Tests for market data feed config, direct IBKR connect guards, and minimal local bridge."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.adapters.ibkr_paper import (
    IBKRPaperFill,
    IBKRUntransmittedBracket,
)
from backend.api.main import create_app
from backend.bridge.ibkr_bridge import BridgeConfig, IBKRBridgeRunner
from backend.cli import main as cli_main
from backend.core.schemas import (
    AccountSnapshot,
    FuturesRootSymbol,
    OHLCVBar,
    PositionSnapshot,
    SetupTimeframe,
)

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_clean_bars(count: int = 8) -> list[OHLCVBar]:
    payload = json.loads((_FIXTURES_DIR / "mnq_5m_orb_clean.json").read_text(encoding="utf-8"))
    return [OHLCVBar.model_validate(item) for item in payload["bars"][:count]]


class _FakeBridgeTransport:
    def __init__(self, bars: list[OHLCVBar]) -> None:
        self._bars = bars

    def is_connected(self) -> bool:
        return True

    def fetch_account_summary(self, account_id: str) -> AccountSnapshot:
        return AccountSnapshot(
            account_alias="DU***567",
            current_equity_usd=50000.0,
            high_water_mark_usd=50000.0,
            realized_daily_pnl_usd=0.0,
            unrealized_open_pnl_usd=0.0,
            open_positions_count=0,
        )

    def fetch_positions(self, account_id: str) -> list[PositionSnapshot]:
        return []

    def fetch_historical_bars(
        self,
        *,
        symbol: FuturesRootSymbol,
        front_month_code: str,
        timeframe: SetupTimeframe,
        bar_count: int,
    ) -> list[OHLCVBar]:
        return self._bars[:bar_count]

    def stage_untransmitted_bracket(self, bracket: IBKRUntransmittedBracket) -> str:
        return "ibkr-paper-draft-1"

    def fetch_recent_fills(self, account_id: str) -> list[IBKRPaperFill]:
        return []


def test_market_data_config_persists_and_blocks_live_ports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FASTPATH_BRIDGE_TOKEN", raising=False)
    db_url = f"sqlite:///{tmp_path / 'md_cfg.db'}"
    app = create_app(db_url=db_url)
    client = TestClient(app)

    initial = client.get("/api/watchman/market-data")
    assert initial.status_code == 200
    assert initial.json()["config"]["source_mode"] == "replay_fixtures"
    assert initial.json()["config"]["bridge_token_configured"] is False

    # Reject live IBKR ports permanently (Pydantic validator -> 422).
    for live_port in (7496, 4001):
        bad = client.put(
            "/api/watchman/market-data",
            json={
                "source_mode": "ibkr_local_bridge",
                "ibkr_host": "127.0.0.1",
                "ibkr_port": live_port,
                "ibkr_client_id": 41,
                "poll_interval_sec": 15,
                "bar_count": 24,
                "auto_evaluate_on_close": True,
                "bridge_token_configured": False,
            },
        )
        assert bad.status_code == 422

    saved = client.put(
        "/api/watchman/market-data",
        json={
            "source_mode": "ibkr_local_bridge",
            "ibkr_host": "127.0.0.1",
            "ibkr_port": 4002,
            "ibkr_client_id": 55,
            "poll_interval_sec": 10,
            "bar_count": 30,
            "auto_evaluate_on_close": True,
            "bridge_token_configured": True,
        },
    )
    assert saved.status_code == 200
    # Never trust client-supplied bridge_token_configured flag.
    assert saved.json()["config"]["bridge_token_configured"] is False
    assert saved.json()["config"]["ibkr_port"] == 4002

    # Survives app restart via CustomStrategyRow persistence.
    app2 = create_app(db_url=db_url)
    client2 = TestClient(app2)
    reloaded = client2.get("/api/watchman/market-data")
    assert reloaded.status_code == 200
    cfg = reloaded.json()["config"]
    assert cfg["source_mode"] == "ibkr_local_bridge"
    assert cfg["ibkr_port"] == 4002
    assert cfg["ibkr_client_id"] == 55
    assert cfg["poll_interval_sec"] == 10
    assert cfg["bar_count"] == 30


def test_bridge_token_auth_masking_ingest_and_latest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FASTPATH_BRIDGE_TOKEN", "secret-bridge-token-123")
    app = create_app(db_url=f"sqlite:///{tmp_path / 'bridge_auth.db'}")
    client = TestClient(app)

    status_resp = client.get("/api/watchman/market-data")
    assert status_resp.status_code == 200
    assert status_resp.json()["config"]["bridge_token_configured"] is True

    # Missing or invalid token -> 401.
    hb_payload = {
        "bridge_id": "test-bridge",
        "account_id": "DU9991234",
        "host": "127.0.0.1",
        "port": 7497,
        "symbol": "MNQ",
        "timeframe": "5m",
        "connected": True,
    }
    assert client.post("/api/watchman/bridge/heartbeat", json=hb_payload).status_code == 401
    assert (
        client.post(
            "/api/watchman/bridge/heartbeat",
            json=hb_payload,
            headers={"X-FastPath-Bridge-Token": "wrong"},
        ).status_code
        == 401
    )

    headers = {"X-FastPath-Bridge-Token": "secret-bridge-token-123"}

    # Non-DU live account rejected with 403.
    live_hb = {**hb_payload, "account_id": "U9991234"}
    assert (
        client.post("/api/watchman/bridge/heartbeat", json=live_hb, headers=headers).status_code
        == 403
    )

    # Live port rejected with 403.
    live_port_hb = {**hb_payload, "port": 7496}
    assert (
        client.post(
            "/api/watchman/bridge/heartbeat", json=live_port_hb, headers=headers
        ).status_code
        == 403
    )

    # Valid heartbeat masks account ID and marks bridge connected.
    ok_hb = client.post("/api/watchman/bridge/heartbeat", json=hb_payload, headers=headers)
    assert ok_hb.status_code == 200
    assert ok_hb.json()["connected"] is True
    assert ok_hb.json()["account_id_masked"] == "DU***234"
    assert "9991234" not in json.dumps(ok_hb.json())

    # Bearer header also works for bar-close ingest.
    bars = _load_clean_bars(8)
    ingest_resp = client.post(
        "/api/watchman/bridge/ingest",
        json={
            "bridge_id": "test-bridge",
            "account_id": "DU9991234",
            "host": "127.0.0.1",
            "port": 7497,
            "symbol": "MNQ",
            "timeframe": "5m",
            "bars": [bar.model_dump(mode="json") for bar in bars],
            "pattern_id": "orb_15m",
        },
        headers={"Authorization": "Bearer secret-bridge-token-123"},
    )
    assert ingest_resp.status_code == 200
    ingest_body = ingest_resp.json()
    assert ingest_body["detected"] is True
    proof_id = ingest_body["proof_id"]

    # Session buffer persisted.
    sess_resp = client.get(
        "/api/watchman/session-bars",
        params={"symbol": "MNQ", "timeframe": "5m"},
    )
    assert sess_resp.status_code == 200
    assert len(sess_resp.json()["bars"]) == 8

    # Latest endpoint surfaces evaluation and masked telemetry.
    latest_resp = client.get("/api/watchman/bridge/latest")
    assert latest_resp.status_code == 200
    latest = latest_resp.json()
    assert latest["has_evaluation"] is True
    assert latest["evaluation"]["proof_id"] == proof_id
    assert latest["bridge"]["connected"] is True
    assert latest["bridge"]["bars_received_count"] == 8
    assert latest["bridge"]["last_evaluation_proof_id"] == proof_id
    assert "9991234" not in json.dumps(latest)

    # Stale heartbeat automatically reports disconnected.
    app.state.container.bridge_state = app.state.container.bridge_state.model_copy(
        update={"last_heartbeat_utc": datetime.now(UTC) - timedelta(minutes=10)}
    )
    stale_resp = client.get("/api/watchman/bridge/latest")
    assert stale_resp.status_code == 200
    assert stale_resp.json()["bridge"]["connected"] is False


def test_direct_ibkr_connect_and_disconnect_guards(tmp_path: Path) -> None:
    app = create_app(db_url=f"sqlite:///{tmp_path / 'direct_ibkr.db'}")
    client = TestClient(app)

    bad_acct = client.post(
        "/api/watchman/ibkr/connect",
        json={"account_id": "U1234567", "host": "127.0.0.1", "port": 7497, "client_id": 41},
    )
    assert bad_acct.status_code == 403

    bad_port = client.post(
        "/api/watchman/ibkr/connect",
        json={"account_id": "DU1234567", "host": "127.0.0.1", "port": 4001, "client_id": 41},
    )
    assert bad_port.status_code == 403

    # Without ib_async / running TWS, degrades gracefully with 503.
    offline_conn = client.post(
        "/api/watchman/ibkr/connect",
        json={"account_id": "DU1234567", "host": "127.0.0.1", "port": 7497, "client_id": 41},
    )
    assert offline_conn.status_code == 503

    disc = client.post("/api/watchman/ibkr/disconnect")
    assert disc.status_code == 200
    assert disc.json()["connected"] is False


def test_bridge_runner_deduplicates_bar_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FASTPATH_BRIDGE_TOKEN", raising=False)
    app = create_app(db_url=f"sqlite:///{tmp_path / 'runner.db'}")
    client = TestClient(app)
    bars = _load_clean_bars(8)
    transport = _FakeBridgeTransport(bars[:7])
    posted_urls: list[str] = []

    def _poster(url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        posted_urls.append(url)
        path = url.removeprefix("https://fastpath.example")
        resp = client.post(path, json=payload, headers=headers)
        assert resp.status_code == 200, resp.text
        parsed = resp.json()
        assert isinstance(parsed, dict)
        return parsed

    runner = IBKRBridgeRunner(
        BridgeConfig(
            target_url="https://fastpath.example",
            account_id="DU1112223",
            host="127.0.0.1",
            port=7497,
            symbol="MNQ",
            timeframe="5m",
            bar_count=8,
        ),
        transport=transport,
        http_poster=_poster,
    )
    assert runner.account_id_masked == "DU***223"

    # First cycle pushes initial closed bars.
    first = runner.run_cycle()
    assert first.pushed_bars == 7
    assert first.heartbeat_sent is False
    assert posted_urls[-1].endswith("/api/watchman/bridge/ingest")

    # Second cycle with identical latest bar sends heartbeat only.
    second = runner.run_cycle()
    assert second.pushed_bars == 0
    assert second.heartbeat_sent is True
    assert posted_urls[-1].endswith("/api/watchman/bridge/heartbeat")

    # Third cycle with a new closed bar pushes ingest again.
    transport._bars = bars
    third = runner.run_cycle()
    assert third.pushed_bars == 8
    assert third.detected is True
    assert posted_urls[-1].endswith("/api/watchman/bridge/ingest")


def test_cli_ibkr_bridge_validation(capsys: pytest.CaptureFixture[str]) -> None:
    rc_missing = cli_main(["ibkr-bridge", "--target", "http://127.0.0.1:8000", "--account", ""])
    assert rc_missing == 1
    assert "DU..." in capsys.readouterr().err

    rc_live_port = cli_main(
        [
            "ibkr-bridge",
            "--target",
            "http://127.0.0.1:8000",
            "--account",
            "DU1234567",
            "--port",
            "7496",
            "--once",
        ]
    )
    assert rc_live_port == 1
    assert "LIVE port" in capsys.readouterr().err
