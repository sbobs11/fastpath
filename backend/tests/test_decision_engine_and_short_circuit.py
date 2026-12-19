"""TDD tests for Stage 1 veto short-circuit, Stage 2 Bear Critique, and Slice 2 patterns."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.ai.bear_critique import BearCritiqueEngine
from backend.ai.decision_engine import DecisionEngine, should_veto_setup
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


def _load_fixture_bars(name: str) -> list[OHLCVBar]:
    payload = json.loads((_FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return [OHLCVBar.model_validate(item) for item in payload["bars"][:8]]


def test_stage1_wick_trap_veto_short_circuits_stage2_completely(
    monkeypatch: Any,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-placeholder-not-real")

    def fake_jev_veto(
        _url: str, _payload: dict[str, Any], _headers: dict[str, str]
    ) -> dict[str, Any]:
        return {
            "usage": {"prompt_tokens": 120},
            "answers": [
                {
                    "question_id": "q_wick_trap",
                    "kind": "noul",
                    "probability_true": 0.84,
                    "confidence": 0.84,
                },
                {
                    "question_id": "q_trend_aligned",
                    "kind": "noul",
                    "probability_true": 0.52,
                    "confidence": 0.52,
                },
                {
                    "question_id": "q_regime",
                    "kind": "choice",
                    "selected_option": "range_chop",
                    "option_probabilities": {
                        "trend_expansion": 0.15,
                        "range_chop": 0.72,
                        "high_volatility": 0.13,
                    },
                    "confidence": 0.72,
                },
            ],
        }

    decision_engine = DecisionEngine(driver="jev_openrouter", http_caller=fake_jev_veto)
    bear_engine = BearCritiqueEngine()
    setup_engine = SetupEngine(
        decision_engine=decision_engine,
        bear_critique_engine=bear_engine,
    )

    bars = _load_fixture_bars("mnq_5m_orb_clean")
    setup, provenance = setup_engine.evaluate_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="orb_15m",
    )

    assert setup is None
    assert bear_engine.call_count == 0
    assert provenance.stage0_passed is True
    assert provenance.stage1_decision is not None
    assert provenance.stage2_prompt_sha256 is None
    assert provenance.tokens_spent == 120
    vetoed, reason = should_veto_setup(provenance.stage1_decision)
    assert vetoed is True
    assert "q_wick_trap" in reason


def test_stage1_pass_invokes_stage2_once_and_records_prompt_sha256() -> None:
    bear_engine = BearCritiqueEngine()
    setup_engine = SetupEngine(bear_critique_engine=bear_engine)

    bars = _load_fixture_bars("mnq_5m_orb_clean")
    setup, provenance = setup_engine.evaluate_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="orb_15m",
    )

    assert setup is not None
    assert bear_engine.call_count == 1
    assert provenance.stage0_passed is True
    assert provenance.stage1_decision is not None
    assert provenance.stage2_prompt_sha256 is not None
    assert len(provenance.stage2_prompt_sha256) == 64
    assert len(setup.bear_risks) >= 2
    assert set(setup.model_dump().keys()).isdisjoint(_FORBIDDEN_SIZING_FIELDS)


def test_vwap_reclaim_and_bull_flag_emit_pure_trade_setups() -> None:
    setup_engine = SetupEngine()

    vwap_bars = _load_fixture_bars("mnq_5m_vwap_reclaim")
    vwap_setup, vwap_proof = setup_engine.evaluate_bar_close(
        bars=vwap_bars,
        clock_utc=vwap_bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="vwap_reclaim",
    )
    assert vwap_setup is not None
    assert vwap_setup.pattern_id == "vwap_reclaim"
    assert vwap_setup.direction == "long"
    assert vwap_setup.setup_grade in {"A", "A+"}
    assert set(vwap_setup.model_dump().keys()).isdisjoint(_FORBIDDEN_SIZING_FIELDS)
    assert vwap_proof.stage1_decision is not None
    assert vwap_proof.stage2_prompt_sha256 is not None

    flag_bars = _load_fixture_bars("mnq_5m_bull_flag")
    flag_setup, flag_proof = setup_engine.evaluate_bar_close(
        bars=flag_bars,
        clock_utc=flag_bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="bull_flag",
    )
    assert flag_setup is not None
    assert flag_setup.pattern_id == "bull_flag"
    assert flag_setup.direction == "long"
    assert flag_setup.setup_grade in {"A", "A+"}
    assert set(flag_setup.model_dump().keys()).isdisjoint(_FORBIDDEN_SIZING_FIELDS)
    assert flag_proof.stage1_decision is not None
    assert flag_proof.stage2_prompt_sha256 is not None
