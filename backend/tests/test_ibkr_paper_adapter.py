"""TDD tests for IBKRPaperAdapter HITL guards, cassette transport, API routes, and deploy config."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from backend.adapters.base import (
    AdapterError,
    CapabilityUnsupportedError,
    HITLViolationError,
)
from backend.adapters.ibkr_paper import (
    IBKRPaperAdapter,
    IBKRPaperFill,
    IBKRUntransmittedBracket,
    validate_paper_account_id,
    validate_paper_port,
)
from backend.api.main import create_app
from backend.core.schemas import (
    AccountSnapshot,
    FuturesRootSymbol,
    OHLCVBar,
    PositionSnapshot,
    SetupTimeframe,
    TailoredOrderPlan,
)

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


class _FakeIBKRTransport:
    """Offline cassette transport recording every untransmitted bracket leg."""

    def __init__(self, *, connected: bool = True, bars: list[OHLCVBar] | None = None) -> None:
        self._connected = connected
        self._bars = bars or []
        self.staged_brackets: list[IBKRUntransmittedBracket] = []

    def is_connected(self) -> bool:
        return self._connected

    def fetch_account_summary(self, account_id: str) -> AccountSnapshot:
        return AccountSnapshot(
            account_alias="DU***567",
            current_equity_usd=50400.0,
            high_water_mark_usd=50800.0,
            realized_daily_pnl_usd=-150.0,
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
        assert bracket.transmit is False
        self.staged_brackets.append(bracket)
        return f"ibkr-paper-draft-{len(self.staged_brackets)}"

    def fetch_recent_fills(self, account_id: str) -> list[IBKRPaperFill]:
        return [
            IBKRPaperFill(
                execution_id="exec-001",
                symbol="MNQ",
                side="BUY",
                quantity=2,
                fill_price=21460.25,
                commission_usd=1.24,
                executed_at_utc=datetime(2026, 12, 18, 15, 6, tzinfo=UTC),
            )
        ]


def _load_clean_bars() -> list[OHLCVBar]:
    payload = json.loads((_FIXTURES_DIR / "mnq_5m_orb_clean.json").read_text(encoding="utf-8"))
    return [OHLCVBar.model_validate(item) for item in payload["bars"][:8]]


def _sample_actionable_plan() -> TailoredOrderPlan:
    return TailoredOrderPlan(
        plan_id="pln-ibkr-1",
        setup_id="stp-ibkr-1",
        account_id="acc-v1-primary",
        account_label="Topstep 50K Combine",
        account_stage="EVAL_FRESH",
        routing_decision="EXECUTE_MANUAL",
        suitability_score=0.9,
        hitl_locked=True,
        execution_symbol="MNQ",
        recommended_contracts=4,
        entry_price=21460.0,
        stop_loss_price=21441.5,
        take_profit_price=21497.0,
        stop_ticks=74,
        target_ticks=148,
        applied_r_multiple=2.0,
        dollar_risk_usd=148.0,
        projected_reward_usd=296.0,
        pct_of_dd_floor_risked=9.25,
        post_stop_daily_buffer_usd=702.0,
        post_stop_dd_buffer_usd=1452.0,
        tailoring_rationale="Full 2.0R target capture.",
    )


@pytest.mark.parametrize("bad_account", ["U1234567", "F999999", "", "LIVE12345"])
def test_paper_account_prefix_guard_blocks_non_du_accounts(bad_account: str) -> None:
    with pytest.raises(HITLViolationError):
        validate_paper_account_id(bad_account)


@pytest.mark.parametrize("bad_port", [7496, 4001, 0, 70000])
def test_live_ports_permanently_blocked(bad_port: int) -> None:
    with pytest.raises(HITLViolationError):
        validate_paper_port(bad_port)


def test_allowed_paper_ports_and_live_account_init_rejection() -> None:
    assert validate_paper_port(7497) == 7497
    assert validate_paper_port(4002) == 4002
    with pytest.raises(HITLViolationError):
        IBKRPaperAdapter(account_id="U9876543", port=7497)
    with pytest.raises(HITLViolationError):
        IBKRPaperAdapter(account_id="DU1234567", port=7496)


def test_disconnected_adapter_degrades_gracefully() -> None:
    adapter = IBKRPaperAdapter()
    caps = adapter.get_capabilities()
    assert caps.provider_id == "ibkr_paper"
    assert caps.connection_state == "disconnected"
    assert caps.can_draft_orders is False
    assert caps.can_stream_quotes is False

    with pytest.raises(CapabilityUnsupportedError):
        adapter.get_account_snapshot()
    with pytest.raises(CapabilityUnsupportedError):
        adapter.fetch_closed_bars("MNQ")
    with pytest.raises(CapabilityUnsupportedError):
        adapter.stage_tailored_plan(_sample_actionable_plan(), direction="long")


def test_connected_cassette_polls_bars_stages_untransmitted_and_blocks_zero_qty() -> None:
    transport = _FakeIBKRTransport(connected=True, bars=_load_clean_bars())
    adapter = IBKRPaperAdapter(account_id="DU1234567", port=7497, transport=transport)

    caps = adapter.get_capabilities()
    assert caps.connection_state == "connected"
    assert caps.can_draft_orders is True
    assert caps.can_stream_quotes is True

    bars = adapter.fetch_closed_bars("MNQ", timeframe="5m", bar_count=8)
    assert len(bars) == 8

    fills = adapter.fetch_recent_fills()
    assert len(fills) == 1
    assert fills[0].symbol == "MNQ"

    draft = adapter.stage_tailored_plan(_sample_actionable_plan(), direction="long")
    assert draft.broker_provider_id == "ibkr_paper"
    assert draft.execution_mode == "NON_EXECUTING_DRAFT"
    assert draft.auto_execute is False
    assert len(transport.staged_brackets) == 1
    assert transport.staged_brackets[0].transmit is False
    assert transport.staged_brackets[0].account_id == "DU1234567"

    blocked_plan = _sample_actionable_plan().model_copy(
        update={
            "routing_decision": "BLOCKED_CIRCUIT_BREAKER",
            "recommended_contracts": 0,
            "dollar_risk_usd": 0.0,
            "projected_reward_usd": 0.0,
        }
    )
    with pytest.raises(AdapterError):
        adapter.stage_tailored_plan(blocked_plan, direction="long")


def test_fastapi_ibkr_routes_poll_topstep_and_stage_untransmitted(tmp_path: Path) -> None:
    app = create_app(db_url=f"sqlite:///{tmp_path / 'ibkr_routes.db'}")
    transport = _FakeIBKRTransport(connected=True, bars=_load_clean_bars())
    app.state.container.ibkr_paper = IBKRPaperAdapter(
        account_id="DU7654321", port=7497, transport=transport
    )
    client = TestClient(app)

    caps_resp = client.get("/api/providers/capabilities")
    assert caps_resp.status_code == 200
    assert "ibkr_paper" in {item["provider_id"] for item in caps_resp.json()}

    status_resp = client.get("/api/watchman/ibkr/status")
    assert status_resp.status_code == 200
    st = status_resp.json()
    assert st["connected"] is True
    assert st["can_stage_untransmitted"] is True
    assert st["account_id_masked"] == "DU***321"
    assert "7654321" not in json.dumps(st)

    poll_resp = client.post(
        "/api/watchman/ibkr/poll-close",
        json={"symbol": "MNQ", "timeframe": "5m", "pattern_id": "orb_15m", "bar_count": 8},
    )
    assert poll_resp.status_code == 200
    poll_body = poll_resp.json()
    assert poll_body["detected"] is True
    plan = poll_body["envelope"]["account_plans"][0]
    assert plan["account_label"] == "Topstep 50K Combine"
    assert plan["recommended_contracts"] >= 1

    stage_resp = client.post(
        "/api/watchman/ibkr/stage-plan",
        json={"plan": plan, "direction": poll_body["envelope"]["setup"]["direction"]},
    )
    assert stage_resp.status_code == 200
    draft = stage_resp.json()
    assert draft["broker_provider_id"] == "ibkr_paper"
    assert draft["execution_mode"] == "NON_EXECUTING_DRAFT"
    assert draft["auto_execute"] is False
    assert len(transport.staged_brackets) == 1
    assert transport.staged_brackets[0].transmit is False


def test_deployment_artifacts_and_workflows_valid() -> None:
    expected_files = [
        _ROOT / ".dockerignore",
        _ROOT / "backend" / "Dockerfile",
        _ROOT / "fly.toml",
        _ROOT / "docs" / "supabase_schema.sql",
        _ROOT / "docs" / "DEPLOY_SUPABASE.md",
        _ROOT / ".github" / "workflows" / "ci.yml",
        _ROOT / ".github" / "workflows" / "deploy.yml",
    ]
    for path in expected_files:
        assert path.exists(), f"Missing deployment artifact: {path}"

    for wf_name in ("ci.yml", "deploy.yml"):
        parsed: Any = yaml.safe_load(
            (_ROOT / ".github" / "workflows" / wf_name).read_text(encoding="utf-8")
        )
        assert isinstance(parsed, dict)
        assert "jobs" in parsed
