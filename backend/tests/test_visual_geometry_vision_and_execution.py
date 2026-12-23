"""TDD tests for Visual Items 1 & 2, target clamping, A+ routing, expiry TTL, and ATM hints."""

from __future__ import annotations

import json
import struct
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.ai.bear_critique import BearCritiqueEngine
from backend.ai.gateway import LiteLLMGateway
from backend.api.main import create_app
from backend.core.account_evaluator import AccountEvaluator, load_rule_profile_yaml
from backend.core.chart_renderer import render_annotated_setup_png
from backend.core.patterns import (
    compute_extension_efficiency,
    detect_consolidation_fair_price,
    detect_fair_price_reversion,
    find_prominent_swing_bos,
    resolve_session_anchor,
)
from backend.core.schemas import (
    AccountState,
    LLMRouteConfig,
    OHLCVBar,
    PortfolioRoutingPolicy,
)
from backend.core.setup_engine import SetupEngine

_ROOT = Path(__file__).resolve().parents[2]
_RULE_PROFILES_DIR = _ROOT / "strategies" / "rule_profiles"
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _bar(
    ts: datetime, o: float, h: float, low: float, c: float, v: float = 3500.0
) -> OHLCVBar:
    return OHLCVBar(timestamp_utc=ts, open=o, high=h, low=low, close=c, volume=v)


def _load_fixture_bars(fixture_id: str, slice_len: int = 8) -> list[OHLCVBar]:
    payload = json.loads((_FIXTURES_DIR / f"{fixture_id}.json").read_text(encoding="utf-8"))
    return [OHLCVBar.model_validate(item) for item in payload["bars"][:slice_len]]


def test_visual_item1_pre_open_anchor_consolidation_prominence_and_grind_filter() -> None:
    # 1. Pre-open 09:29 ET (14:29 UTC EST) candle body anchors Fair Price
    t_pre = datetime(2026, 12, 18, 14, 29, tzinfo=UTC)
    t_open = datetime(2026, 12, 18, 14, 30, tzinfo=UTC)
    pre_bars = [
        _bar(t_pre, 21420.0, 21428.0, 21418.0, 21426.0),  # body mid = 21423.0
        _bar(t_open, 21430.0, 21445.0, 21428.0, 21442.0),
    ]
    sess_idx, anchor = resolve_session_anchor(pre_bars, 0.25)
    assert sess_idx == 1
    assert anchor == 21423.0

    # 2. Tight horizontal consolidation box +28 pts above open relocates Fair Price
    box_bars = [
        _bar(t_open, 21400.0, 21410.0, 21398.0, 21408.0),
        _bar(t_open + timedelta(minutes=5), 21408.0, 21430.0, 21407.0, 21428.0),
        _bar(t_open + timedelta(minutes=10), 21428.0, 21431.0, 21425.0, 21427.0),
        _bar(t_open + timedelta(minutes=15), 21427.0, 21431.0, 21425.0, 21429.0),
        _bar(t_open + timedelta(minutes=20), 21429.0, 21430.0, 21425.0, 21426.0),
        _bar(t_open + timedelta(minutes=25), 21426.0, 21431.0, 21425.0, 21428.0),
        _bar(t_open + timedelta(minutes=30), 21428.0, 21429.0, 21421.0, 21422.0, 5000.0),
    ]
    new_anchor, relocated, box_hi, box_lo = detect_consolidation_fair_price(
        box_bars,
        session_open_idx=0,
        initial_anchor=21400.0,
        atr=10.0,
        tick_size=0.25,
        min_displacement_pts=15.0,
    )
    assert relocated is True
    assert box_hi == 21431.0
    assert box_lo == 21425.0
    assert new_anchor == 21428.0

    # Fade back to old open (21400) is blocked because Fair Price relocated to 21428
    fp_reloc = detect_fair_price_reversion(box_bars, symbol="MNQ", timeframe="5m")
    assert fp_reloc.detected is False
    assert fp_reloc.htf_context.fair_price_relocated is True
    assert fp_reloc.htf_context.consolidation_box_high == 21431.0

    # 3. Weak internal micro-BOS filtered out (< min_prom and not 5-bar wide)
    micro_bars = [
        _bar(t_open, 21400.0, 21410.0, 21398.0, 21409.0),
        _bar(t_open + timedelta(minutes=5), 21409.0, 21424.0, 21408.0, 21423.0),
        _bar(t_open + timedelta(minutes=10), 21423.0, 21430.0, 21420.0, 21428.0),
        _bar(t_open + timedelta(minutes=15), 21428.0, 21429.0, 21419.5, 21420.5),  # pivot 21419.5
        _bar(t_open + timedelta(minutes=20), 21420.5, 21421.0, 21419.8, 21420.0),  # bounce 1.5pt
        _bar(t_open + timedelta(minutes=25), 21420.0, 21420.5, 21416.0, 21417.0, 5000.0),
    ]
    prom_count, _piv, _max_p, weak_count = find_prominent_swing_bos(
        micro_bars, "short", atr=10.0, tick_size=0.25
    )
    assert prom_count == 0
    assert weak_count == 1

    # 4. Low-efficiency overlapping stair-step grind refuses single-BOS fade
    grind_bars = [
        _bar(t_open, 21400.0, 21414.0, 21396.0, 21404.0),
        _bar(t_open + timedelta(minutes=5), 21404.0, 21415.0, 21397.0, 21405.0),
        _bar(t_open + timedelta(minutes=10), 21405.0, 21416.0, 21398.0, 21406.0),
        _bar(t_open + timedelta(minutes=15), 21406.0, 21417.0, 21399.0, 21407.0),
        _bar(t_open + timedelta(minutes=20), 21407.0, 21418.0, 21400.0, 21408.0),
        _bar(t_open + timedelta(minutes=25), 21408.0, 21419.0, 21401.0, 21409.0),
        _bar(t_open + timedelta(minutes=30), 21409.0, 21420.0, 21402.0, 21416.0),
        _bar(t_open + timedelta(minutes=35), 21416.0, 21417.0, 21412.0, 21413.0, 5000.0),
    ]
    eff = compute_extension_efficiency(grind_bars, 0)
    assert eff < 0.26


def test_visual_item2_png_renderer_endpoint_and_multimodal_stage2_vision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bars = _load_fixture_bars("mnq_5m_fair_price_reversion", slice_len=8)
    det = detect_fair_price_reversion(bars, symbol="MNQ", timeframe="5m")
    assert det.detected is True

    png_bytes, sha = render_annotated_setup_png(
        bars,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="fair_price_reversion",
        direction="short",
        entry_price=det.reference_entry_price,
        stop_loss_price=det.structural_stop_price,
        take_profit_price=det.reference_entry_price - 38.0,
        htf_context=det.htf_context,
    )
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    w, h = struct.unpack(">II", png_bytes[16:24])
    assert (w, h) == (640, 320)
    assert len(sha) == 64

    # Verify API /api/proof/{proof_id}/chart.png returns 200 image/png
    client = TestClient(create_app(db_url=f"sqlite:///{tmp_path / 'vision.db'}"))
    eval_resp = client.post(
        "/api/evaluate-close",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "pattern_id": "fair_price_reversion",
            "fixture_id": "mnq_5m_fair_price_reversion",
            "slice_len": 8,
        },
    ).json()
    proof_id = eval_resp["proof_id"]
    chart_resp = client.get(f"/api/proof/{proof_id}/chart.png")
    assert chart_resp.status_code == 200
    assert chart_resp.headers["content-type"] == "image/png"
    assert chart_resp.content.startswith(b"\x89PNG\r\n\x1a\n")

    # Verify multimodal image_url payload & VETO_VISUAL_TRAP short-circuit
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-placeholder")
    gateway = LiteLLMGateway(
        routes={
            "chart_vision": LLMRouteConfig(
                task_type="chart_vision",
                provider="gemini",
                model_id="gemini-2.5-flash",
                api_key_env_var="GEMINI_API_KEY",
            )
        }
    )
    captured_messages: list[Any] = []

    def fake_vision(**kwargs: Any) -> dict[str, Any]:
        captured_messages.append(kwargs["messages"])
        return {
            "usage": {"total_tokens": 412},
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "visual_verdict": "VETO_VISUAL_TRAP",
                                "bear_risks": ["Visual supply shelf rejects entry."],
                                "visual_summary": "Vetoed weak pivot inside range.",
                            }
                        )
                    }
                }
            ],
        }

    engine = SetupEngine(
        bear_critique_engine=BearCritiqueEngine(
            gateway=gateway, vision_completion_fn=fake_vision
        )
    )
    vetoed_setup, vetoed_prov = engine.evaluate_bar_close(
        bars=bars,
        clock_utc=bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="fair_price_reversion",
    )
    assert vetoed_setup is None
    assert vetoed_prov.stage2_vision_verdict == "VETO_VISUAL_TRAP"
    assert vetoed_prov.stage2_chart_sha256 == sha
    assert vetoed_prov.tokens_spent == 412
    assert len(captured_messages) == 1
    user_parts = captured_messages[0][1]["content"]
    img_url = user_parts[1]["image_url"]["url"]
    assert img_url.startswith("data:image/png;base64,")


def test_per_account_clamping_a_plus_priority_validity_ttl_and_platform_hints() -> None:
    topstep = load_rule_profile_yaml(_RULE_PROFILES_DIR / "prop_topstep_50k.yaml")
    ftmo = topstep.model_copy(
        update={"profile_id": "ftmo_test", "platform_target": "ftmo", "firm_name": "FTMO"}
    )
    bars_fp = _load_fixture_bars("mnq_5m_fair_price_reversion", slice_len=8)
    fp_setup, _ = SetupEngine().evaluate_bar_close(
        bars=bars_fp,
        clock_utc=bars_fp[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="fair_price_reversion",
    )
    assert fp_setup is not None
    assert fp_setup.setup_grade == "A+"
    assert fp_setup.validity_window_seconds == 180
    assert fp_setup.valid_until_utc == bars_fp[-1].timestamp_utc + timedelta(seconds=180)

    # 1. Opening-drive validity capped at remaining time inside 15m open window
    od_bars = _load_fixture_bars("mnq_5m_opening_drive_high_vol", slice_len=3)
    od_setup, _ = SetupEngine().evaluate_bar_close(
        bars=od_bars,
        clock_utc=od_bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="opening_drive_bos",
    )
    assert od_setup is not None
    assert od_setup.validity_window_seconds == 180

    # 2. EVAL_NEAR_TARGET clamps contracts & R so reward fits $85 remaining goal
    near_acc = AccountState(
        account_id="acc-nt-clamp",
        label="Topstep Near Clamp",
        rule_profile_id=topstep.profile_id,
        account_stage="EVAL_NEAR_TARGET",
        current_balance_usd=52915.0,
        high_water_mark_usd=52915.0,
        realized_daily_pnl_usd=100.0,
        distance_to_drawdown_floor_usd=2000.0,
        remaining_daily_loss_usd=1100.0,
        remaining_to_target_usd=85.0,
    )
    env_nt, _ = AccountEvaluator().evaluate_portfolio(
        setup=fp_setup, accounts=[(topstep, near_acc)]
    )
    plan_nt = env_nt.account_plans[0]
    assert plan_nt.routing_decision == "DOWNSIZED_FOR_STATE"
    assert plan_nt.recommended_contracts == 1
    assert plan_nt.projected_reward_usd <= 85.5

    # 3. Fair Price 20% overshoot rule blocks when anchor is too close (< min_reward_to_risk)
    tight_fp = fp_setup.model_copy(
        update={
            "reference_entry_price": 21445.0,
            "htf_context": fp_setup.htf_context.model_copy(update={"fair_price_anchor": 21430.0})
            if fp_setup.htf_context is not None
            else None,
        }
    )
    fresh_acc = AccountState(
        account_id="acc-fresh",
        label="Topstep Fresh",
        rule_profile_id=topstep.profile_id,
        account_stage="EVAL_FRESH",
        current_balance_usd=50000.0,
        high_water_mark_usd=50000.0,
        distance_to_drawdown_floor_usd=2000.0,
        remaining_daily_loss_usd=1000.0,
        priority_rank=1,
    )
    env_overshoot, _ = AccountEvaluator().evaluate_portfolio(
        setup=tight_fp, accounts=[(topstep, fresh_acc)]
    )
    assert env_overshoot.account_plans[0].routing_decision == "BLOCKED_CIRCUIT_BREAKER"
    assert "overshoot" in env_overshoot.account_plans[0].tailoring_rationale.lower()

    # 4. Grade A+ prioritizes FUNDED_BUILDING_BUFFER over EVAL_FRESH & stretches to 2.0R
    funded_buf = AccountState(
        account_id="acc-funded-buf",
        label="Funded Buffer",
        rule_profile_id=topstep.profile_id,
        account_stage="FUNDED_BUILDING_BUFFER",
        current_balance_usd=51500.0,
        high_water_mark_usd=51500.0,
        distance_to_drawdown_floor_usd=2000.0,
        remaining_daily_loss_usd=1000.0,
        priority_rank=5,
    )
    # Give wide room to fair price so 2.0R is not clamped (25*2 = 50 <= 1.25 * 45 = 56.25)
    wide_a_plus = fp_setup.model_copy(
        update={
            "reference_entry_price": 21475.0,
            "structural_stop_price": 21500.0,
            "htf_context": fp_setup.htf_context.model_copy(update={"fair_price_anchor": 21430.0})
            if fp_setup.htf_context is not None
            else None,
        }
    )
    env_aplus, _ = AccountEvaluator().evaluate_portfolio(
        setup=wide_a_plus,
        accounts=[(topstep, fresh_acc), (topstep, funded_buf)],
        routing_policy=PortfolioRoutingPolicy(
            mode="multi_account_tailored",
            max_correlated_accounts_per_setup=1,
            prefer_funded_on_a_plus=True,
        ),
    )
    by_id = {p.account_id: p for p in env_aplus.account_plans}
    assert by_id["acc-funded-buf"].routing_decision == "EXECUTE_MANUAL"
    assert by_id["acc-funded-buf"].applied_r_multiple == 2.0
    assert by_id["acc-fresh"].routing_decision == "QUEUED_ROTATION_GUARD"

    # 5. Platform metadata, ATM preset hint, MICRO badge, and max-chase price bound
    orb_bars = _load_fixture_bars("mnq_5m_opening_drive_high_vol", slice_len=3)
    od_res, _ = SetupEngine().evaluate_bar_close(
        bars=orb_bars,
        clock_utc=orb_bars[-1].timestamp_utc,
        symbol="MNQ",
        timeframe="5m",
        pattern_id="opening_drive_bos",
    )
    assert od_res is not None
    env_plat, _ = AccountEvaluator().evaluate_portfolio(
        setup=od_res,
        accounts=[(topstep, fresh_acc), (ftmo, fresh_acc.model_copy(update={"account_id": "a2"}))],
    )
    top_plan = env_plat.account_plans[0]
    ftmo_plan = env_plat.account_plans[1]
    assert top_plan.platform_target == "topstepx"
    assert top_plan.contract_tier == "MICRO"
    assert top_plan.atm_template_hint == "ATM 50/76 · 200t SL / 304t TP"
    assert top_plan.worst_acceptable_entry_price is not None
    assert top_plan.worst_acceptable_entry_price > top_plan.entry_price
    assert ftmo_plan.atm_template_hint is not None
    assert ftmo_plan.atm_template_hint.startswith("Price Ticket")
