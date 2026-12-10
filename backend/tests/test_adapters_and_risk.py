"""Unit tests for Broker/Charting adapters, RiskEngine math, and YAML presets."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from backend.adapters.base import (
    FORBIDDEN_EXECUTION_METHODS,
    AdapterError,
    CapabilityUnsupportedError,
    WebhookValidationError,
)
from backend.adapters.mock_broker import MockBrokerAdapter
from backend.adapters.tradingview_webhook import TradingViewWebhookAdapter
from backend.core.risk_engine import RiskEngine, load_risk_profile_yaml, load_strategy_yaml
from backend.core.schemas import (
    AccountRiskProfile,
    AccountSnapshot,
    PositionSnapshot,
    RecommendationStatus,
    RiskCheckResult,
    TradeDirection,
    TradeRecommendationCard,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PRESETS_DIR = REPO_ROOT / "strategies" / "presets"


def _make_card(
    *,
    direction: TradeDirection = "long",
    action_status: RecommendationStatus = "PENDING_HUMAN_REVIEW",
    recommended_quantity: int = 2,
    approved: bool = True,
    circuit_breaker_triggered: bool = False,
    entry_price: float = 21000.0,
    stop_loss_price: float = 20950.0,
    take_profit_targets: list[float] | None = None,
) -> TradeRecommendationCard:
    risk_check = RiskCheckResult(
        approved=approved,
        circuit_breaker_triggered=circuit_breaker_triggered,
        recommended_quantity=recommended_quantity if approved else 0,
        dollar_risk_usd=200.0 if approved else 0.0,
        reward_to_risk=2.0,
        remaining_daily_loss_buffer_usd=1150.0,
        remaining_trailing_dd_buffer_usd=2300.0,
        rejection_reasons=[] if approved else ["Rejected"],
    )
    return TradeRecommendationCard(
        card_id="card-test01",
        created_at_utc=datetime.now(UTC),
        symbol="MNQ",
        strategy_id="orb_breakout",
        risk_profile_id="prop_firm_50k",
        direction=direction,
        action_status=action_status,
        hitl_locked=True,
        entry_price=entry_price,
        stop_loss_price=stop_loss_price,
        take_profit_targets=take_profit_targets or [21100.0],
        reward_to_risk=2.0,
        recommended_quantity=recommended_quantity,
        dollar_risk_usd=200.0 if approved else 0.0,
        confidence_score=0.82,
        thesis_summary="Clean ORB displacement above VWAP with strong RVOL.",
        invalidation_reason="Close back inside 15m opening range.",
        risk_check=risk_check,
        order_ticket_draft=None,
        llm_route_used="mock:triage",
    )


def test_personal_compounding_scales_with_equity() -> None:
    profile = load_risk_profile_yaml(PRESETS_DIR / "personal_compounding.yaml")
    engine = RiskEngine()

    acct_25k = AccountSnapshot(
        account_alias="PERS-25K",
        current_equity_usd=25000.0,
        high_water_mark_usd=25000.0,
        realized_daily_pnl_usd=0.0,
        unrealized_open_pnl_usd=0.0,
        open_positions_count=0,
    )
    res_25k = engine.evaluate_trade(
        profile=profile,
        account=acct_25k,
        entry_price=100.0,
        stop_loss_price=95.0,
        take_profit_targets=[110.0],
        direction="long",
        point_value_usd=1.0,
    )
    assert res_25k.approved is True
    assert res_25k.circuit_breaker_triggered is False
    # 1% of $25,000 = $250 budget / $5 risk per share = 50 shares
    assert res_25k.recommended_quantity == 50
    assert res_25k.dollar_risk_usd == 250.0
    assert res_25k.reward_to_risk == 2.0
    assert res_25k.remaining_daily_loss_buffer_usd == 750.0
    assert res_25k.remaining_trailing_dd_buffer_usd is None

    acct_50k = AccountSnapshot(
        account_alias="PERS-50K",
        current_equity_usd=50000.0,
        high_water_mark_usd=50000.0,
        realized_daily_pnl_usd=0.0,
        unrealized_open_pnl_usd=0.0,
        open_positions_count=0,
    )
    res_50k = engine.evaluate_trade(
        profile=profile,
        account=acct_50k,
        entry_price=100.0,
        stop_loss_price=95.0,
        take_profit_targets=[110.0],
        direction="long",
        point_value_usd=1.0,
    )
    assert res_50k.approved is True
    # 1% of $50,000 = $500 budget / $5 risk per share = 100 shares
    assert res_50k.recommended_quantity == 100
    assert res_50k.dollar_risk_usd == 500.0


def test_prop_firm_sizing_caps_by_budget_and_max_contracts() -> None:
    profile = load_risk_profile_yaml(PRESETS_DIR / "prop_firm_50k.yaml")
    engine = RiskEngine()
    account = MockBrokerAdapter().get_account_snapshot()

    # Budget = 50400 * 0.5% = 252.0; 50 pt MNQ stop ($2/pt) = $100/contract -> 2 contracts
    res_budget = engine.evaluate_trade(
        profile=profile,
        account=account,
        entry_price=21000.0,
        stop_loss_price=20950.0,
        take_profit_targets=[21100.0],
        direction="long",
        point_value_usd=2.0,
    )
    assert res_budget.approved is True
    assert res_budget.recommended_quantity == 2
    assert res_budget.dollar_risk_usd == 200.0
    assert res_budget.remaining_daily_loss_buffer_usd == 1150.0
    assert res_budget.remaining_trailing_dd_buffer_usd == 2300.0

    # Tight 10 pt stop ($20/contract) -> raw_qty = floor(252 / 20) = 12 -> capped at max 5
    res_capped = engine.evaluate_trade(
        profile=profile,
        account=account,
        entry_price=21000.0,
        stop_loss_price=20990.0,
        take_profit_targets=[21025.0],
        direction="long",
        point_value_usd=2.0,
    )
    assert res_capped.approved is True
    assert res_capped.recommended_quantity == 5
    assert res_capped.dollar_risk_usd == 100.0
    assert res_capped.reward_to_risk == 2.5


def test_daily_loss_circuit_breaker_and_max_positions() -> None:
    profile = load_risk_profile_yaml(PRESETS_DIR / "prop_firm_50k.yaml")
    engine = RiskEngine()

    breached_daily = AccountSnapshot(
        account_alias="SIM-PROP-50K",
        current_equity_usd=48950.0,
        high_water_mark_usd=50000.0,
        realized_daily_pnl_usd=-1050.0,
        unrealized_open_pnl_usd=0.0,
        open_positions_count=0,
    )
    res_daily = engine.evaluate_trade(
        profile=profile,
        account=breached_daily,
        entry_price=21000.0,
        stop_loss_price=20975.0,
        take_profit_targets=[21060.0],
        direction="long",
        point_value_usd=2.0,
    )
    assert res_daily.approved is False
    assert res_daily.circuit_breaker_triggered is True
    assert res_daily.recommended_quantity == 0
    assert res_daily.dollar_risk_usd == 0.0
    assert res_daily.remaining_daily_loss_buffer_usd == -50.0

    max_pos_account = AccountSnapshot(
        account_alias="SIM-PROP-50K",
        current_equity_usd=50400.0,
        high_water_mark_usd=50600.0,
        realized_daily_pnl_usd=100.0,
        unrealized_open_pnl_usd=0.0,
        open_positions_count=2,
    )
    res_max_pos = engine.evaluate_trade(
        profile=profile,
        account=max_pos_account,
        entry_price=21000.0,
        stop_loss_price=20975.0,
        take_profit_targets=[21060.0],
        direction="long",
        point_value_usd=2.0,
    )
    assert res_max_pos.approved is False
    assert res_max_pos.circuit_breaker_triggered is True
    assert res_max_pos.recommended_quantity == 0


def test_prop_firm_trailing_drawdown_intraday_vs_eod() -> None:
    intraday_profile = load_risk_profile_yaml(PRESETS_DIR / "prop_firm_50k.yaml")
    eod_profile = AccountRiskProfile.model_validate(
        {
            **intraday_profile.model_dump(),
            "trailing_drawdown_mode": "eod_realized",
        }
    )
    engine = RiskEngine()

    # HWM=52000 -> floor=49500. Current equity=49700, unrealized=-250 -> intraday eff=49450 (-50)
    account = AccountSnapshot(
        account_alias="SIM-PROP-50K",
        current_equity_usd=49700.0,
        high_water_mark_usd=52000.0,
        realized_daily_pnl_usd=-300.0,
        unrealized_open_pnl_usd=-250.0,
        open_positions_count=0,
    )

    res_intraday = engine.evaluate_trade(
        profile=intraday_profile,
        account=account,
        entry_price=21000.0,
        stop_loss_price=20975.0,
        take_profit_targets=[21060.0],
        direction="long",
        point_value_usd=2.0,
    )
    assert res_intraday.approved is False
    assert res_intraday.circuit_breaker_triggered is True
    assert res_intraday.recommended_quantity == 0
    assert res_intraday.remaining_trailing_dd_buffer_usd == -50.0

    res_eod = engine.evaluate_trade(
        profile=eod_profile,
        account=account,
        entry_price=21000.0,
        stop_loss_price=20975.0,
        take_profit_targets=[21060.0],
        direction="long",
        point_value_usd=2.0,
    )
    assert res_eod.approved is True
    assert res_eod.circuit_breaker_triggered is False
    assert res_eod.remaining_trailing_dd_buffer_usd == 200.0
    # Effective risk budget = min(49700 * 0.005 = 248.5, 700, 200) = 200; $50/contract -> 4
    assert res_eod.recommended_quantity == 4
    assert res_eod.dollar_risk_usd == 200.0


def test_min_reward_to_risk_invalid_geometry_and_flat_stand_aside() -> None:
    profile = load_risk_profile_yaml(PRESETS_DIR / "prop_firm_50k.yaml")
    account = MockBrokerAdapter().get_account_snapshot()
    engine = RiskEngine()

    # Low reward-to-risk (1.5 < 2.0) -> rejected, NOT a circuit breaker
    low_rr = engine.evaluate_trade(
        profile=profile,
        account=account,
        entry_price=21000.0,
        stop_loss_price=20960.0,
        take_profit_targets=[21060.0],
        direction="long",
        point_value_usd=2.0,
    )
    assert low_rr.approved is False
    assert low_rr.circuit_breaker_triggered is False
    assert low_rr.recommended_quantity == 0
    assert low_rr.dollar_risk_usd == 0.0
    assert low_rr.reward_to_risk == 1.5

    # Invalid stop geometry for long (stop above entry)
    bad_long = engine.evaluate_trade(
        profile=profile,
        account=account,
        entry_price=21000.0,
        stop_loss_price=21020.0,
        take_profit_targets=[21060.0],
        direction="long",
        point_value_usd=2.0,
    )
    assert bad_long.approved is False
    assert bad_long.recommended_quantity == 0
    assert bad_long.dollar_risk_usd == 0.0

    # Invalid stop geometry for short (target above entry)
    bad_short = engine.evaluate_trade(
        profile=profile,
        account=account,
        entry_price=21000.0,
        stop_loss_price=21025.0,
        take_profit_targets=[21050.0],
        direction="short",
        point_value_usd=2.0,
    )
    assert bad_short.approved is False
    assert bad_short.recommended_quantity == 0

    # Valid short geometry
    good_short = engine.evaluate_trade(
        profile=profile,
        account=account,
        entry_price=21000.0,
        stop_loss_price=21050.0,
        take_profit_targets=[20900.0],
        direction="short",
        point_value_usd=2.0,
    )
    assert good_short.approved is True
    assert good_short.recommended_quantity == 2
    assert good_short.reward_to_risk == 2.0

    # Flat stand aside
    flat = engine.evaluate_trade(
        profile=profile,
        account=account,
        entry_price=21000.0,
        stop_loss_price=20950.0,
        take_profit_targets=[21100.0],
        direction="flat_stand_aside",
        point_value_usd=2.0,
    )
    assert flat.approved is False
    assert flat.circuit_breaker_triggered is False
    assert flat.recommended_quantity == 0
    assert flat.dollar_risk_usd == 0.0
    assert flat.rejection_reasons == ["Direction is flat_stand_aside"]


def test_insufficient_budget_for_single_contract() -> None:
    profile = load_risk_profile_yaml(PRESETS_DIR / "prop_firm_50k.yaml")
    account = MockBrokerAdapter().get_account_snapshot()
    engine = RiskEngine()

    # Budget = 252.0; 100 pt NQ stop ($20/pt) = $2000/contract -> qty 0
    res = engine.evaluate_trade(
        profile=profile,
        account=account,
        entry_price=21000.0,
        stop_loss_price=20900.0,
        take_profit_targets=[21250.0],
        direction="long",
        point_value_usd=20.0,
    )
    assert res.approved is False
    assert res.circuit_breaker_triggered is False
    assert res.recommended_quantity == 0
    assert res.dollar_risk_usd == 0.0
    assert any("minimum 1 contract" in r.lower() for r in res.rejection_reasons)


def test_mock_broker_adapter_read_only_draft_and_capabilities() -> None:
    adapter = MockBrokerAdapter()
    caps = adapter.get_capabilities()
    assert caps.provider_id == "mock_broker"
    assert caps.adapter_type == "broker"
    assert caps.can_read_positions is True
    assert caps.can_draft_orders is True
    assert caps.can_stream_quotes is False
    assert caps.connection_state == "mock"

    for forbidden_name in FORBIDDEN_EXECUTION_METHODS:
        assert not hasattr(adapter, forbidden_name)

    snapshot = adapter.get_account_snapshot()
    assert snapshot.account_alias == "SIM-PROP-50K"
    assert snapshot.current_equity_usd == 50400.0
    assert snapshot.high_water_mark_usd == 50600.0
    assert snapshot.realized_daily_pnl_usd == 150.0
    assert snapshot.unrealized_open_pnl_usd == 0.0
    assert snapshot.open_positions_count == 0
    assert adapter.get_positions() == []

    updated = AccountSnapshot(
        account_alias="SIM-PROP-50K",
        current_equity_usd=51000.0,
        high_water_mark_usd=51000.0,
        realized_daily_pnl_usd=600.0,
        unrealized_open_pnl_usd=75.0,
        open_positions_count=1,
    )
    adapter.update_account_snapshot(updated)
    adapter.set_positions(
        [
            PositionSnapshot(
                symbol="MNQ",
                quantity=2,
                average_entry_price=21000.0,
                unrealized_pnl_usd=75.0,
            )
        ]
    )
    assert adapter.get_account_snapshot().current_equity_usd == 51000.0
    assert len(adapter.get_positions()) == 1

    long_card = _make_card(direction="long", recommended_quantity=2)
    draft_long = adapter.draft_order_ticket(long_card)
    assert draft_long.broker_provider_id == "mock_broker"
    assert draft_long.side == "BUY"
    assert draft_long.quantity == 2
    assert draft_long.execution_mode == "NON_EXECUTING_DRAFT"
    assert draft_long.auto_execute is False

    short_card = _make_card(
        direction="short",
        recommended_quantity=3,
        entry_price=21000.0,
        stop_loss_price=21040.0,
        take_profit_targets=[20900.0],
    )
    draft_short = adapter.draft_order_ticket(short_card)
    assert draft_short.side == "SELL"
    assert draft_short.quantity == 3
    assert draft_short.auto_execute is False

    blocked_card = _make_card(
        action_status="BLOCKED_BY_RISK_ENGINE",
        recommended_quantity=0,
        approved=False,
        circuit_breaker_triggered=True,
    )
    with pytest.raises(AdapterError):
        adapter.draft_order_ticket(blocked_card)

    flat_card = _make_card(direction="flat_stand_aside", recommended_quantity=0, approved=False)
    with pytest.raises(AdapterError):
        adapter.draft_order_ticket(flat_card)

    disabled_adapter = MockBrokerAdapter(can_draft_orders=False)
    assert disabled_adapter.get_capabilities().can_draft_orders is False
    with pytest.raises(CapabilityUnsupportedError):
        disabled_adapter.draft_order_ticket(long_card)


def test_tradingview_webhook_adapter_normalization_and_sanitization() -> None:
    adapter = TradingViewWebhookAdapter()
    caps = adapter.get_capabilities()
    assert caps.provider_id == "tradingview_webhook"
    assert caps.adapter_type == "charting"
    assert caps.can_receive_webhooks is True
    assert caps.can_draft_orders is False

    payload = adapter.parse_webhook(
        {
            "ticker": "mnq",
            "close": 21125.5,
            "interval": "5m",
            "timestamp_utc": "2026-12-06T14:35:00Z",
            "vwap": 21100.25,
            "atr": 18.5,
            "rvol": 1.65,
            "orb_high": 21115.0,
            "orb_low": 21060.0,
            "signal": "BUY",
            "chart_url": "https://charts.example/mnq.png",
            "secret": "top-secret-value",
            "webhook_secret": "wh-secret",
            "passphrase": "pass",
            "token": "tok-123",
            "api_key": "key-456",
            "account": "acct-99",
            "account_id": "id-99",
            "account_number": "123456",
            "auth": "bearer-xyz",
            "exchange": "CME",
            "bar_volume": 4200,
            "metadata": {
                "token": "nested-secret",
                "account_id": "nested-acct",
                "alert_tag": "orb_breakout",
                "nested_obj": {"ignored": True},
            },
        }
    )

    assert payload.source_provider == "tradingview_webhook"
    assert payload.symbol == "MNQ"
    assert payload.asset_class == "futures"
    assert payload.point_value_usd == 2.0
    assert payload.last_price == 21125.5
    assert payload.timeframe == "5m"
    assert payload.vwap == 21100.25
    assert payload.atr_14 == 18.5
    assert payload.rvol == 1.65
    assert payload.signal_hint == "long"
    assert payload.chart_snapshot_url == "https://charts.example/mnq.png"
    assert payload.timestamp_utc.tzinfo == UTC
    assert payload.metadata == {
        "alert_tag": "orb_breakout",
        "exchange": "CME",
        "bar_volume": 4200,
    }

    # Check point values and asset class inference across symbols
    assert adapter.parse_webhook({"symbol": "NQ", "price": 21000}).point_value_usd == 20.0
    assert adapter.parse_webhook({"symbol": "MES", "price": 6000}).point_value_usd == 5.0
    assert adapter.parse_webhook({"symbol": "ES", "price": 6000}).point_value_usd == 50.0
    cl_ctx = adapter.parse_webhook({"symbol": "CL", "price": 72.5})
    assert cl_ctx.asset_class == "futures"
    assert cl_ctx.point_value_usd == 1.0

    spy_ctx = adapter.parse_webhook({"symbol": "SPY", "price": 595.0, "side": "sell"})
    assert spy_ctx.asset_class == "etf"
    assert spy_ctx.point_value_usd == 1.0
    assert spy_ctx.signal_hint == "short"

    nvda_ctx = adapter.parse_webhook({"symbol": "NVDA", "last_price": 142.0})
    assert nvda_ctx.asset_class == "equity"
    assert nvda_ctx.point_value_usd == 1.0
    assert nvda_ctx.signal_hint == "neutral"

    with pytest.raises(WebhookValidationError):
        adapter.parse_webhook({"close": 100.0})

    with pytest.raises(WebhookValidationError):
        adapter.parse_webhook({"symbol": "   ", "close": 100.0})

    with pytest.raises(WebhookValidationError):
        adapter.parse_webhook({"symbol": "MNQ"})

    with pytest.raises(WebhookValidationError):
        adapter.parse_webhook({"symbol": "MNQ", "close": -10.0})

    with pytest.raises(WebhookValidationError):
        adapter.parse_webhook({"symbol": "MNQ", "price": "not-a-number"})


def test_load_all_preset_yamls() -> None:
    orb = load_strategy_yaml(PRESETS_DIR / "orb_breakout.yaml")
    assert orb.strategy_id == "orb_breakout"
    assert orb.name == "Opening Range Breakout (ORB)"
    assert orb.instruments == ["MNQ", "NQ", "SPY", "NVDA"]
    assert orb.timeframes == ["1m", "5m"]
    assert orb.quantitative_filters.min_rvol == 1.3
    assert orb.quantitative_filters.vwap_relation == "above"
    assert orb.quantitative_filters.orb_window_minutes == 15
    assert orb.llm_criteria.min_confidence_score == 0.65
    assert orb.llm_criteria.require_chart_vision is True

    vwap = load_strategy_yaml(PRESETS_DIR / "vwap_rebound.yaml")
    assert vwap.strategy_id == "vwap_rebound"
    assert vwap.name == "Institutional VWAP Rebound"
    assert vwap.instruments == ["MNQ", "MES", "QQQ", "AAPL"]
    assert vwap.timeframes == ["5m", "15m"]
    assert vwap.quantitative_filters.min_rvol == 1.1
    assert vwap.quantitative_filters.vwap_relation == "near"
    assert vwap.llm_criteria.min_confidence_score == 0.70
    assert vwap.llm_criteria.require_chart_vision is False

    personal = load_risk_profile_yaml(PRESETS_DIR / "personal_compounding.yaml")
    assert personal.profile_id == "personal_compounding"
    assert personal.profile_type == "personal_compounding"
    assert personal.starting_equity_usd == 25000.0
    assert personal.risk_per_trade_pct == 1.0
    assert personal.max_daily_loss_usd == 750.0
    assert personal.trailing_drawdown_mode == "none"
    assert personal.max_contracts_or_shares == 100
    assert personal.max_concurrent_positions == 3

    prop = load_risk_profile_yaml(PRESETS_DIR / "prop_firm_50k.yaml")
    assert prop.profile_id == "prop_firm_50k"
    assert prop.profile_type == "prop_firm_guardrails"
    assert prop.starting_equity_usd == 50000.0
    assert prop.risk_per_trade_pct == 0.5
    assert prop.max_daily_loss_usd == 1000.0
    assert prop.max_trailing_drawdown_usd == 2500.0
    assert prop.trailing_drawdown_mode == "intraday_unrealized"
    assert prop.max_contracts_or_shares == 5
    assert prop.max_concurrent_positions == 2
