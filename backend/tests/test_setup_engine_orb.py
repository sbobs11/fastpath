"""TDD tests for Stage 0 account-agnostic SetupEngine and 15m ORB detector."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from backend.core.schemas import OHLCVBar
from backend.core.setup_engine import SetupEngine

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

_FORBIDDEN_SIZING_FIELDS = {
    "recommended_contracts",
    "quantity",
    "dollar_risk_usd",
    "projected_reward_usd",
    "account_id",
    "rule_profile_id",
    "firm_name",
    "payout_target_usd",
}


def _load_fixture(name: str) -> tuple[list[OHLCVBar], str, float, float]:
    payload = json.loads((_FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    bars = [OHLCVBar.model_validate(item) for item in payload["bars"]]
    return (
        bars,
        payload["symbol"],
        float(payload["expected_orb_high"]),
        float(payload["expected_orb_low"]),
    )


def test_clean_mnq_orb_emits_pure_tradesetup_and_zero_token_proof() -> None:
    bars, _symbol, exp_high, exp_low = _load_fixture("mnq_5m_orb_clean")
    subset = bars[:8]
    engine = SetupEngine()
    clock_utc = datetime(2026, 12, 18, 15, 5, tzinfo=UTC)

    setup, provenance = engine.evaluate_bar_close(
        bars=subset,
        clock_utc=clock_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="orb_15m",
    )

    assert setup is not None
    assert setup.symbol == "MNQ"
    assert setup.front_month_code == "MNQH27"
    assert setup.direction == "long"
    assert setup.setup_grade == "A"
    assert setup.regime_tag == "trend_expansion"
    assert 0.65 <= setup.calibrated_probability <= 0.85
    assert setup.htf_context is not None
    assert setup.htf_context.orb_15m_high == exp_high
    assert setup.htf_context.orb_15m_low == exp_low
    assert setup.htf_context.trend_15m == "long"
    assert setup.htf_context.trend_1h == "long"
    assert setup.stop_distance_points > 0.0
    assert setup.stop_ticks == round(setup.stop_distance_points / 0.25)

    # Decoupling invariant: TradeSetup carries zero account/sizing/firm fields.
    setup_keys = set(setup.model_dump().keys())
    assert setup_keys.isdisjoint(_FORBIDDEN_SIZING_FIELDS)

    # Zero-token deterministic Stage 0 provenance audit record.
    assert provenance.proof_id == setup.proof_id
    assert provenance.tokens_spent == 0
    assert provenance.stage0_passed is True
    assert len(provenance.input_bars) == len(subset)
    assert "orb_15m" in provenance.stage0_trace
    assert "vwap=" in provenance.stage0_trace
    assert "rvol=" in provenance.stage0_trace
    assert "atr=" in provenance.stage0_trace


def test_wick_trap_chop_returns_none_and_quiet_provenance() -> None:
    bars, _symbol, _exp_high, _exp_low = _load_fixture("mnq_5m_wick_trap_chop")
    subset = bars[:8]
    engine = SetupEngine()

    setup, provenance = engine.evaluate_bar_close(
        bars=subset,
        clock_utc=subset[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="orb_15m",
    )

    assert setup is None
    assert provenance.stage0_passed is False
    assert provenance.tokens_spent == 0
    assert len(provenance.input_bars) == len(subset)
    assert "standing pat" in provenance.stage0_trace.lower()


def test_nq_wide_atr_fixture_detects_wide_stop_for_downshift() -> None:
    bars, symbol, exp_high, exp_low = _load_fixture("nq_5m_wide_atr_downshift")
    subset = bars[:8]
    engine = SetupEngine()

    setup, provenance = engine.evaluate_bar_close(
        bars=subset,
        clock_utc=subset[-1].timestamp_utc,
        symbol="NQ",
        timeframe="5m",
        pattern_id="orb_15m",
    )

    assert symbol == "NQ"
    assert setup is not None
    assert setup.symbol == "NQ"
    assert setup.front_month_code == "NQH27"
    assert setup.direction == "long"
    assert setup.htf_context is not None
    assert setup.htf_context.orb_15m_high == exp_high
    assert setup.htf_context.orb_15m_low == exp_low
    assert setup.stop_distance_points >= 19.0
    assert setup.regime_tag == "high_volatility"
    assert provenance.stage0_passed is True
    assert provenance.tokens_spent == 0
