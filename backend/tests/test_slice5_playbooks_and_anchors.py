"""TDD tests for Slice 5: multi-strategy playbooks, session anchors, and bar buffering."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.adapters.tradingview_webhook import (
    TradingViewWebhookAdapter,
    extract_anchor_override_from_context,
)
from backend.ai.bear_critique import BearCritiqueEngine
from backend.api.main import create_app
from backend.core.patterns import (
    ORBDetectionResult,
    compute_session_context_telemetry,
    detect_fair_price_reversion,
)
from backend.core.schemas import (
    MultiTimeframeContext,
    OHLCVBar,
    SessionAnchorOverride,
    TradeDirection,
)
from backend.core.setup_engine import PLAYBOOK_PRESET_PATTERNS, SetupEngine

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_bars(fixture_id: str, start_idx: int = 0, end_idx: int | None = None) -> list[OHLCVBar]:
    data = json.loads((_FIXTURES_DIR / f"{fixture_id}.json").read_text(encoding="utf-8"))
    raw = [OHLCVBar.model_validate(item) for item in data["bars"]]
    return raw[start_idx:end_idx]


def test_jjsimon_full_session_playbook_hands_off_from_open_drive_to_reversion() -> None:
    engine = SetupEngine()
    playbook = PLAYBOOK_PRESET_PATTERNS["jjsimon_full_session"]
    assert playbook == ("opening_drive_bos", "fair_price_reversion")

    # 1. Early session (09:40 ET): opening_drive_bos wins with expanded 50/76 bracket
    od_bars = _load_bars("mnq_5m_opening_drive_high_vol", 0, 3)
    od_setup, od_prov = engine.evaluate_playbook_bar_close(
        bars=od_bars,
        clock_utc=od_bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_ids=playbook,
    )
    assert od_setup is not None
    assert od_setup.pattern_id == "opening_drive_bos"
    assert od_setup.direction == "long"
    assert od_setup.stop_distance_points == 50.0
    assert od_setup.arbitration_outcome == "SINGLE_DETECTED"
    assert od_prov.evaluated_patterns == ["opening_drive_bos", "fair_price_reversion"]

    # 2. Later session (10:05 ET): opening_drive_bos expires (> 15m), fair_price_reversion fires
    fp_bars = _load_bars("mnq_5m_fair_price_reversion", 0, 8)
    fp_setup, fp_prov = engine.evaluate_playbook_bar_close(
        bars=fp_bars,
        clock_utc=fp_bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_ids=playbook,
    )
    assert fp_setup is not None
    assert fp_setup.pattern_id == "fair_price_reversion"
    assert fp_setup.direction == "short"
    assert fp_setup.stop_distance_points == 25.0
    assert fp_setup.htf_context is not None
    assert fp_setup.htf_context.anchor_status == "ANCHORED_FROM_BARS"
    assert fp_prov.evaluated_patterns == ["opening_drive_bos", "fair_price_reversion"]


def test_confluence_boost_runs_stage2_once_and_populates_confluence_patterns() -> None:
    critique = BearCritiqueEngine()
    engine = SetupEngine(bear_critique_engine=critique)
    # bull_flag fixture bars[0..7] break both ORB high (21456) and flag high (21461) above VWAP
    bars = _load_bars("mnq_5m_bull_flag", 0, 8)
    setup, prov = engine.evaluate_playbook_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_ids=["orb_15m", "bull_flag"],
    )
    assert setup is not None
    assert setup.direction == "long"
    assert setup.arbitration_outcome == "CONFLUENCE_BOOSTED"
    assert len(setup.confluence_patterns) == 1
    assert set([setup.pattern_id, *setup.confluence_patterns]) == {"orb_15m", "bull_flag"}
    assert "[Confluence:" in setup.thesis_summary
    assert prov.arbitration_outcome == "CONFLUENCE_BOOSTED"
    assert critique.call_count == 1


def test_opposing_signals_arbitrate_via_stand_aside_or_priority_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bars = _load_bars("mnq_5m_orb_clean", 0, 8)

    def _fake_detect(
        _bars: object,
        *,
        symbol: str,
        timeframe: str = "5m",
        pattern_id: str = "orb_15m",
        min_rvol: float = 1.3,
        anchor_override: object = None,
        require_session_anchor: bool = False,
    ) -> ORBDetectionResult:
        del symbol, timeframe, min_rvol, anchor_override, require_session_anchor
        is_short = pattern_id == "fair_price_reversion"
        direction: TradeDirection = "short" if is_short else "long"
        close = bars[-1].close
        stop = close + 20.0 if is_short else close - 20.0
        return ORBDetectionResult(
            detected=True,
            direction=direction,
            orb_high=21452.0,
            orb_low=21431.0,
            vwap=21448.0,
            rvol=1.6,
            atr=10.0,
            reference_entry_price=close,
            entry_zone_low=close - 1.0,
            entry_zone_high=close + 1.0,
            structural_stop_price=stop,
            stop_distance_points=20.0,
            stop_ticks=80,
            regime_tag="trend_expansion",
            setup_grade="A",
            calibrated_probability=0.72,
            reason=f"fake {direction} {pattern_id}",
            htf_context=MultiTimeframeContext(orb_15m_high=21452.0, orb_15m_low=21431.0),
            bear_risks=["risk note"],
        )

    monkeypatch.setattr("backend.core.setup_engine.detect_pattern", _fake_detect)
    critique = BearCritiqueEngine()
    engine = SetupEngine(bear_critique_engine=critique)

    # Stand aside on opposing directions (0 Stage 2 calls)
    blocked_setup, blocked_prov = engine.evaluate_playbook_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="MNQ",
        pattern_ids=["orb_15m", "fair_price_reversion"],
        conflict_policy="stand_aside",
    )
    assert blocked_setup is None
    assert blocked_prov.arbitration_outcome == "CONFLICT_STAND_ASIDE"
    assert blocked_prov.tokens_spent == 0
    assert critique.call_count == 0

    # Priority order resolves to the first armed detector
    prio_setup, prio_prov = engine.evaluate_playbook_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="MNQ",
        pattern_ids=["fair_price_reversion", "orb_15m"],
        conflict_policy="priority_order",
    )
    assert prio_setup is not None
    assert prio_setup.pattern_id == "fair_price_reversion"
    assert prio_setup.direction == "short"
    assert prio_setup.arbitration_outcome == "PRIORITY_RESOLVED"
    assert prio_prov.arbitration_outcome == "PRIORITY_RESOLVED"
    assert critique.call_count == 1


def test_late_start_missing_anchor_guard_manual_override_and_session_bar_buffer(
    tmp_path: Path,
) -> None:
    full_bars = _load_bars("mnq_5m_fair_price_reversion", 0, 8)
    early_bars = full_bars[:3]  # 09:30–09:40 ET
    late_bars = full_bars[3:]   # 09:45–10:05 ET (missing 09:30 ET open)

    # 1. Strict guard blocks guessing from 09:45 ET bar when no override is supplied
    missing_res = detect_fair_price_reversion(
        late_bars,
        symbol="MNQ",
        timeframe="5m",
        require_session_anchor=True,
    )
    assert missing_res.detected is False
    assert missing_res.htf_context.anchor_status == "SESSION_ANCHOR_MISSING"
    assert missing_res.reason.startswith("SESSION_ANCHOR_MISSING")

    telemetry_missing = compute_session_context_telemetry(
        late_bars, symbol="MNQ", timeframe="5m"
    )
    assert telemetry_missing.anchor_status == "SESSION_ANCHOR_MISSING"
    assert telemetry_missing.fair_price_anchor is None

    # 2. Manual SessionAnchorOverride restores exact 09:30 anchor & 25/38 bracket
    override = SessionAnchorOverride(
        fair_price_anchor=21430.0,
        opening_candle_range_pts=18.0,
        orb_15m_high=21466.0,
        orb_15m_low=21426.0,
    )
    override_res = detect_fair_price_reversion(
        late_bars,
        symbol="MNQ",
        timeframe="5m",
        anchor_override=override,
        require_session_anchor=True,
    )
    assert override_res.detected is True
    assert override_res.direction == "short"
    assert override_res.stop_distance_points == 25.0
    assert override_res.htf_context.anchor_status == "ANCHORED_FROM_OVERRIDE"
    assert override_res.htf_context.fair_price_anchor == 21430.0

    # 3. API persistent session_bars buffer reconstructs 09:30 -> 10:05 ET automatically
    client = TestClient(create_app(db_url=f"sqlite:///{tmp_path / 'session_buf.db'}"))

    buf_resp = client.post(
        "/api/watchman/session-bars",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "bars": [b.model_dump(mode="json") for b in early_bars],
        },
    )
    assert buf_resp.status_code == 200, buf_resp.text
    assert len(buf_resp.json()["bars"]) == 3
    assert buf_resp.json()["session_context"]["anchor_status"] == "ANCHORED_FROM_BARS"

    get_resp = client.get("/api/watchman/session-bars", params={"symbol": "MNQ", "timeframe": "5m"})
    assert get_resp.status_code == 200
    assert len(get_resp.json()["bars"]) == 3

    # Late evaluate-close with use_session_buffer=True merges buffered 09:30 bars
    eval_resp = client.post(
        "/api/evaluate-close",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "pattern_ids": ["opening_drive_bos", "fair_price_reversion"],
            "bars": [b.model_dump(mode="json") for b in late_bars],
            "require_session_anchor": True,
            "use_session_buffer": True,
        },
    )
    assert eval_resp.status_code == 200, eval_resp.text
    body = eval_resp.json()
    assert body["detected"] is True
    assert body["envelope"]["setup"]["pattern_id"] == "fair_price_reversion"
    assert body["envelope"]["setup"]["direction"] == "short"
    assert body["session_context"]["anchor_status"] == "ANCHORED_FROM_BARS"
    assert body["session_context"]["bar_count"] == 8
    assert body["session_context"]["fair_price_anchor"] == 21430.0

    # Delete clears buffer cleanly
    del_resp = client.delete(
        "/api/watchman/session-bars", params={"symbol": "MNQ", "timeframe": "5m"}
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] == 3


def test_tradingview_webhook_extracts_session_anchor_override() -> None:
    adapter = TradingViewWebhookAdapter()
    ctx = adapter.parse_webhook(
        {
            "ticker": "MNQ",
            "close": 21456.0,
            "interval": "5m",
            "orb_high": 21466.0,
            "orb_low": 21426.0,
            "session_open_price": 21430.0,
            "opening_candle_range_pts": 18.0,
            "timestamp_utc": (
                datetime(2026, 12, 18, 14, 30, tzinfo=UTC) + timedelta(minutes=35)
            ).isoformat(),
        }
    )
    ov = extract_anchor_override_from_context(ctx)
    assert ov is not None
    assert ov.fair_price_anchor == 21430.0
    assert ov.opening_candle_range_pts == 18.0
    assert ov.orb_15m_high == 21466.0
    assert ov.orb_15m_low == 21426.0
