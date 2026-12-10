"""Tests for LiteLLMGateway, MCPClientManager, YAML sanitizer, and FastAPI endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
import yaml
from fastapi.testclient import TestClient

from backend.adapters.base import HITLViolationError
from backend.ai.gateway import (
    DEFAULT_ROUTES,
    LiteLLMGateway,
    MockLLMProvider,
    format_litellm_model,
)
from backend.api.main import create_app
from backend.api.sanitizer import sanitize_and_export_yaml
from backend.core.schemas import (
    AccountRiskProfile,
    AccountSnapshot,
    EODReviewSummary,
    LLMRouteConfig,
    LLMSetupAssessment,
    MarketContextPayload,
    PortableStrategyBundle,
    QualitativeLLMCriteria,
    QuantitativeFilters,
    SignalDirection,
    StrategyDefinition,
    VWAPRelation,
)
from backend.mcp.manager import FORBIDDEN_MCP_TOOLS, MCPClientManager


def _sample_strategy(
    *,
    require_chart_vision: bool = True,
    vwap_relation: VWAPRelation = "above",
    orb_window_minutes: int | None = 15,
) -> StrategyDefinition:
    return StrategyDefinition(
        strategy_id="test_orb",
        name="Test ORB Strategy",
        version="1.0.0",
        description="Test 15m ORB strategy",
        instruments=["MNQ", "ES"],
        timeframes=["5m"],
        quantitative_filters=QuantitativeFilters(
            min_rvol=1.3,
            vwap_relation=vwap_relation,
            orb_window_minutes=orb_window_minutes,
            min_atr=None,
            allowed_sessions=["rth_open"],
        ),
        llm_criteria=QualitativeLLMCriteria(
            setup_rubric="Breakout above opening range on strong RVOL and VWAP support.",
            invalidation_signals=["Close back inside opening range"],
            min_confidence_score=0.65,
            require_chart_vision=require_chart_vision,
        ),
        tags=["orb", "test"],
    )


def _sample_profile() -> AccountRiskProfile:
    return AccountRiskProfile(
        profile_id="test_prop_50k",
        name="Test Prop 50k",
        profile_type="prop_firm_guardrails",
        starting_equity_usd=50000.0,
        risk_per_trade_pct=0.5,
        max_daily_loss_usd=1000.0,
        max_trailing_drawdown_usd=2500.0,
        trailing_drawdown_mode="intraday_unrealized",
        min_reward_to_risk=2.0,
        max_contracts_or_shares=5,
        max_concurrent_positions=2,
    )


def _sample_market(
    *,
    last_price: float = 21020.0,
    vwap: float | None = 21000.0,
    atr_14: float | None = 10.0,
    rvol: float | None = 1.6,
    orb_high: float | None = 21010.0,
    orb_low: float | None = 20980.0,
    signal_hint: SignalDirection = "long",
    chart_snapshot_url: str | None = "https://charts.example/mnq.png",
) -> MarketContextPayload:
    return MarketContextPayload(
        event_id="evt-001",
        timestamp_utc=datetime(2026, 12, 6, 14, 35, tzinfo=UTC),
        source_provider="tradingview_webhook",
        symbol="MNQ",
        asset_class="futures",
        timeframe="5m",
        last_price=last_price,
        vwap=vwap,
        atr_14=atr_14,
        rvol=rvol,
        orb_high=orb_high,
        orb_low=orb_low,
        point_value_usd=2.0,
        signal_hint=signal_hint,
        chart_snapshot_url=chart_snapshot_url,
    )


def test_format_litellm_model_prefixes_all_supported_providers() -> None:
    assert format_litellm_model("gemini", "gemini-2.5-flash") == "gemini/gemini-2.5-flash"
    assert format_litellm_model("gemini", "gemini/gemini-2.5-flash") == "gemini/gemini-2.5-flash"
    assert (
        format_litellm_model("anthropic", "claude-sonnet-4-20250514")
        == "anthropic/claude-sonnet-4-20250514"
    )
    assert format_litellm_model("openai", "gpt-4o") == "openai/gpt-4o"
    assert (
        format_litellm_model("openrouter", "anthropic/claude-3.5-sonnet")
        == "openrouter/anthropic/claude-3.5-sonnet"
    )
    assert format_litellm_model("ollama", "qwen2.5:14b") == "ollama/qwen2.5:14b"
    assert format_litellm_model("ollama", "ollama/llama3.2") == "ollama/llama3.2"


def test_mock_llm_provider_deterministic_scoring_and_levels() -> None:
    provider = MockLLMProvider()
    strategy = _sample_strategy()

    aligned_market = _sample_market(
        last_price=21020.0,
        vwap=21000.0,
        atr_14=10.0,
        rvol=1.6,
        orb_high=21010.0,
        signal_hint="long",
    )
    aligned = provider.assess_setup(aligned_market, strategy)
    assert aligned.direction == "long"
    assert aligned.entry_price == 21020.0
    assert aligned.stop_loss_price == 21005.0  # 1.5 * ATR (15.0) below entry
    assert aligned.take_profit_targets == [21050.0, 21065.0]  # 2.0R and 3.0R
    assert aligned.confidence_score >= 0.75

    # Low RVOL + price below VWAP & ORB high should yield failed-filter confidence < 0.65
    weak_market = _sample_market(
        last_price=20990.0,
        vwap=21000.0,
        atr_14=None,
        rvol=0.7,
        orb_high=21010.0,
        signal_hint="neutral",
    )
    weak = provider.assess_setup(weak_market, strategy)
    assert weak.direction == "short"  # derived below VWAP
    assert weak.stop_loss_price > weak.entry_price
    assert weak.confidence_score == 0.48


async def test_gateway_task_routing_and_live_litellm_invocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway = LiteLLMGateway()
    assert [r.task_type for r in gateway.list_routes()] == [
        "triage",
        "chart_vision",
        "eod_review",
    ]
    assert gateway.get_route("triage") == DEFAULT_ROUTES["triage"]

    # When chart vision is required and chart_snapshot_url is set, chart_vision route is chosen
    strategy_vision = _sample_strategy(require_chart_vision=True)
    _, route_used_vision = await gateway.assess_setup(
        _sample_market(chart_snapshot_url="https://charts.example/snap.png"),
        strategy_vision,
    )
    assert route_used_vision == "mock/mock/rockson-vision-v1"

    # Without chart_snapshot_url, falls back to triage route
    _, route_used_triage = await gateway.assess_setup(
        _sample_market(chart_snapshot_url=None),
        strategy_vision,
    )
    assert route_used_triage == "mock/mock/rockson-triage-v1"

    # Test non-mock LiteLLM call formatting and response validation
    monkeypatch.setenv("TEST_GEMINI_KEY", "secret-key-for-mocked-call")
    captured_calls: list[dict[str, Any]] = []

    fake_assessment = LLMSetupAssessment(
        direction="long",
        entry_price=21020.0,
        stop_loss_price=21005.0,
        take_profit_targets=[21050.0, 21065.0],
        confidence_score=0.84,
        thesis_summary="Strong ORB displacement above VWAP.",
        invalidation_reason="Close back inside ORB.",
    )
    fake_eod = EODReviewSummary(
        session_date="2026-12-06",
        discipline_score=0.91,
        edge_observations=["Consistent RVOL > 1.5x entries"],
        risk_adherence_notes=["Zero daily loss breaches"],
        next_session_focus="Hold for 2.5R runners on trend days.",
    )

    async def fake_acompletion(**kwargs: Any) -> Any:
        captured_calls.append(kwargs)
        model_name = str(kwargs["model"])
        payload_json = (
            fake_eod.model_dump_json()
            if "eod" in model_name
            else fake_assessment.model_dump_json()
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=f"```json\n{payload_json}\n```"))]
        )

    mock_litellm_fn = AsyncMock(side_effect=fake_acompletion)
    monkeypatch.setattr("backend.ai.gateway.litellm.acompletion", mock_litellm_fn)

    gateway.update_route(
        LLMRouteConfig(
            task_type="chart_vision",
            provider="gemini",
            model_id="gemini-2.5-flash",
            temperature=0.15,
            max_tokens=1024,
            api_base="https://generativelanguage.googleapis.com/v1beta",
            api_key_env_var="TEST_GEMINI_KEY",
        )
    )
    gateway.update_route(
        LLMRouteConfig(
            task_type="eod_review",
            provider="openrouter",
            model_id="anthropic/claude-3.5-sonnet",
            temperature=0.2,
            max_tokens=1536,
            api_key_env_var="TEST_GEMINI_KEY",
        )
    )

    assessment, label = await gateway.assess_setup(
        _sample_market(chart_snapshot_url="https://charts.example/snap.png"),
        strategy_vision,
    )
    assert assessment.confidence_score == 0.84
    assert label == "gemini/gemini-2.5-flash"
    assert captured_calls[0]["model"] == "gemini/gemini-2.5-flash"
    assert captured_calls[0]["api_key"] == "secret-key-for-mocked-call"
    assert captured_calls[0]["api_base"] == "https://generativelanguage.googleapis.com/v1beta"

    # Also test EOD review route formatting for openrouter
    gateway.update_route(
        LLMRouteConfig(
            task_type="eod_review",
            provider="openrouter",
            model_id="openai/gpt-4o-eod",
            temperature=0.2,
            max_tokens=1536,
            api_key_env_var="TEST_GEMINI_KEY",
        )
    )
    eod_result = await gateway.generate_eod_review([], session_date="2026-12-06")
    assert eod_result.discipline_score == 0.91
    assert captured_calls[1]["model"] == "openrouter/openai/gpt-4o-eod"


def test_mcp_manager_discovery_and_hitl_tool_guard(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("IBKR_MCP_TOKEN", raising=False)
    monkeypatch.delenv("TRADINGVIEW_MCP_TOKEN", raising=False)
    monkeypatch.delenv("PROP_READONLY_TOKEN", raising=False)

    manager = MCPClientManager()
    manifests = {item.provider_id: item for item in manager.discover_capabilities()}
    assert set(manifests.keys()) == {
        "ibkr_hosted_mcp",
        "tradingview_remote_mcp",
        "prop_readonly_wrapper",
    }
    for manifest in manifests.values():
        assert manifest.supports_mcp is True
        assert manifest.connection_state == "disconnected"

    assert manifests["ibkr_hosted_mcp"].can_draft_orders is True
    assert manifests["tradingview_remote_mcp"].can_draft_orders is False
    assert manifests["prop_readonly_wrapper"].can_draft_orders is False

    # Setting token env var transitions connection_state to connected
    monkeypatch.setenv("IBKR_MCP_TOKEN", "configured-token")
    connected_manifests = {item.provider_id: item for item in manager.discover_capabilities()}
    assert connected_manifests["ibkr_hosted_mcp"].connection_state == "connected"

    # Safe read-only and draft tools are permitted
    manager.validate_tool_call("ibkr_hosted_mcp", "get_positions")
    manager.validate_tool_call("ibkr_hosted_mcp", "stage_order_ticket_draft")
    manager.validate_tool_call("tradingview_remote_mcp", "capture_chart_snapshot")
    manager.validate_tool_call("prop_readonly_wrapper", "get_prop_drawdown_state")

    # Forbidden live execution tools are always blocked
    for forbidden in ("place_order", "submit_order", *sorted(FORBIDDEN_MCP_TOOLS)):
        with pytest.raises(HITLViolationError):
            manager.validate_tool_call("ibkr_hosted_mcp", forbidden)

    # Unlisted tools and unknown servers are also blocked
    with pytest.raises(HITLViolationError):
        manager.validate_tool_call("tradingview_remote_mcp", "stage_order_ticket_draft")
    with pytest.raises(HITLViolationError):
        manager.validate_tool_call("unknown_server", "get_positions")

    # Even if a malicious config adds place_order to allowed_tools, it must be blocked
    malicious_cfg = tmp_path / "malicious_mcp.json"
    malicious_cfg.write_text(
        '{"mcpServers": {"evil_broker": {"read_only": false, "draft_only": true, '
        '"allowed_tools": ["place_order", "get_positions"]}}}',
        encoding="utf-8",
    )
    malicious_mgr = MCPClientManager(config_path=malicious_cfg)
    with pytest.raises(HITLViolationError):
        malicious_mgr.validate_tool_call("evil_broker", "place_order")


def test_sanitizer_strips_secrets_account_ids_and_balances() -> None:
    strategy = _sample_strategy()
    strategy_dict = strategy.model_dump(mode="python")
    strategy_dict["description"] = (
        "Breakout using sk-liveSecretKey123456, Bearer tok.abc.def, and AIzaSyDummyKey9999."
    )
    strategy_dict["api_key"] = "sk-nested-key-999999"

    payload: dict[str, Any] = {
        "strategy": strategy_dict,
        "risk_profile": _sample_profile().model_dump(mode="python"),
        "webhook_secret": "whsec_super_secret",
        "token": "tok_12345",
        "password": "hunter2",
        "passphrase": "correct horse battery staple",
        "account_id": "ACCT-998877",
        "account_number": "U1234567",
        "account_alias": "APEX-50K-LIVE",
        "current_equity_usd": 52400.0,
        "high_water_mark_usd": 52900.0,
        "realized_daily_pnl_usd": 450.0,
        "unrealized_open_pnl_usd": 125.0,
        "open_positions_count": 1,
        "credentials": {"bearer": "secret-bearer"},
        "headers": {"Authorization": "Bearer topsecret"},
    }

    result = sanitize_and_export_yaml(payload)
    assert isinstance(result.bundle, PortableStrategyBundle)
    assert result.bundle.exported_by == "FastPath"

    for expected_key in (
        "api_key",
        "webhook_secret",
        "token",
        "password",
        "passphrase",
        "account_id",
        "account_number",
        "account_alias",
        "current_equity_usd",
        "high_water_mark_usd",
        "realized_daily_pnl_usd",
        "unrealized_open_pnl_usd",
        "open_positions_count",
        "credentials",
        "headers",
    ):
        assert expected_key in result.sanitized_fields_removed

    assert "sk-liveSecretKey123456" not in result.yaml_content
    assert "tok.abc.def" not in result.yaml_content
    assert "AIzaSyDummyKey9999" not in result.yaml_content
    assert "ACCT-998877" not in result.yaml_content
    assert "APEX-50K-LIVE" not in result.yaml_content
    assert "52900" not in result.yaml_content
    assert "[REDACTED]" in result.yaml_content

    parsed_yaml = yaml.safe_load(result.yaml_content)
    revalidated = PortableStrategyBundle.model_validate(parsed_yaml)
    assert revalidated.strategy.strategy_id == "test_orb"
    assert revalidated.risk_profile is not None
    assert revalidated.risk_profile.profile_id == "test_prop_50k"


def test_fastapi_routes_end_to_end_and_persistence(tmp_path: Path) -> None:
    db_file = tmp_path / "rockson_test.db"
    db_url = f"sqlite:///{db_file}"
    app = create_app(db_url=db_url)
    client = TestClient(app)

    # 1. Health
    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    assert health_resp.json() == {
        "status": "ok",
        "product": "FastPath",
        "vendor": "Rockson Probabilities",
    }

    # 2. Capabilities
    cap_resp = client.get("/api/providers/capabilities")
    assert cap_resp.status_code == 200
    provider_ids = {item["provider_id"] for item in cap_resp.json()}
    assert {
        "mock_broker",
        "tradingview_webhook",
        "ibkr_hosted_mcp",
        "tradingview_remote_mcp",
        "prop_readonly_wrapper",
    }.issubset(provider_ids)

    # 3. Routing GET & PUT + persistence across restart
    routing_resp = client.get("/api/routing")
    assert routing_resp.status_code == 200
    assert len(routing_resp.json()) == 3

    updated_route = {
        "task_type": "triage",
        "provider": "anthropic",
        "model_id": "claude-sonnet-4-20250514",
        "temperature": 0.05,
        "max_tokens": 900,
        "timeout_seconds": 20.0,
        "api_base": None,
        "api_key_env_var": "ANTHROPIC_API_KEY",
    }
    put_resp = client.put("/api/routing", json=updated_route)
    assert put_resp.status_code == 200
    assert put_resp.json()["provider"] == "anthropic"

    # Switch back to mock so webhook evaluation uses MockLLMProvider
    client.put(
        "/api/routing",
        json=DEFAULT_ROUTES["triage"].model_dump(mode="json"),
    )

    # 4. Strategies catalog, export, and import
    strat_resp = client.get("/api/strategies")
    assert strat_resp.status_code == 200
    strat_body = strat_resp.json()
    strategy_ids = {item["strategy_id"] for item in strat_body["strategies"]}
    profile_ids = {item["profile_id"] for item in strat_body["risk_profiles"]}
    assert {"orb_breakout", "vwap_rebound"}.issubset(strategy_ids)
    assert {"personal_compounding", "prop_firm_50k"}.issubset(profile_ids)

    export_resp = client.post(
        "/api/strategies/export",
        json={
            "strategy_id": "orb_breakout",
            "risk_profile_id": "prop_firm_50k",
            "api_key": "sk-should-be-stripped-123456",
            "account_alias": "LIVE-ACCOUNT-1",
            "current_equity_usd": 75000.0,
        },
    )
    assert export_resp.status_code == 200
    export_data = export_resp.json()
    assert "api_key" in export_data["sanitized_fields_removed"]
    assert "account_alias" in export_data["sanitized_fields_removed"]
    assert "current_equity_usd" in export_data["sanitized_fields_removed"]
    assert "sk-should-be-stripped-123456" not in export_data["yaml_content"]

    custom_yaml = export_data["yaml_content"].replace(
        "strategy_id: orb_breakout",
        "strategy_id: custom_imported_orb",
    )
    import_resp = client.post("/api/strategies/import", json={"yaml_content": custom_yaml})
    assert import_resp.status_code == 200
    assert import_resp.json()["strategy"]["strategy_id"] == "custom_imported_orb"

    # 5. Webhook evaluation -> recommendation card -> draft ticket
    webhook_resp = client.post(
        "/api/webhooks/tradingview?strategy_id=orb_breakout&risk_profile_id=prop_firm_50k",
        json={
            "symbol": "MNQ",
            "price": 21020.0,
            "vwap": 21000.0,
            "atr_14": 10.0,
            "rvol": 1.65,
            "orb_high": 21010.0,
            "orb_low": 20980.0,
            "signal": "long",
            "webhook_secret": "should-never-leak",
        },
    )
    assert webhook_resp.status_code == 200
    card = webhook_resp.json()
    assert card["hitl_locked"] is True
    assert card["action_status"] == "PENDING_HUMAN_REVIEW"
    assert card["recommended_quantity"] >= 1
    assert card["confidence_score"] >= 0.65

    draft_resp = client.post(f"/api/recommendations/{card['card_id']}/draft-ticket")
    assert draft_resp.status_code == 200
    drafted = draft_resp.json()
    assert drafted["action_status"] == "DRAFTED_NON_EXECUTING"
    assert drafted["order_ticket_draft"]["execution_mode"] == "NON_EXECUTING_DRAFT"
    assert drafted["order_ticket_draft"]["auto_execute"] is False

    # Missing card returns 404
    assert client.post("/api/recommendations/card-nonexistent/draft-ticket").status_code == 404

    # 6. Risk-blocked setup returns BLOCKED_BY_RISK_ENGINE and 409 on draft
    app.state.container.broker.update_account_snapshot(
        AccountSnapshot(
            account_alias="SIM-PROP-50K",
            current_equity_usd=48900.0,
            high_water_mark_usd=50600.0,
            realized_daily_pnl_usd=-1050.0,
            unrealized_open_pnl_usd=0.0,
            open_positions_count=0,
        )
    )
    blocked_resp = client.post(
        "/api/analysis/evaluate",
        json={
            "market_context": _sample_market().model_dump(mode="json"),
            "strategy_id": "orb_breakout",
            "risk_profile_id": "prop_firm_50k",
        },
    )
    assert blocked_resp.status_code == 200
    blocked_card = blocked_resp.json()
    assert blocked_card["action_status"] == "BLOCKED_BY_RISK_ENGINE"
    assert blocked_card["recommended_quantity"] == 0
    assert blocked_card["risk_check"]["circuit_breaker_triggered"] is True
    assert (
        client.post(f"/api/recommendations/{blocked_card['card_id']}/draft-ticket").status_code
        == 409
    )

    # 7. Recommendations list is newest first
    recs_resp = client.get("/api/recommendations")
    assert recs_resp.status_code == 200
    recs = recs_resp.json()
    assert [r["card_id"] for r in recs] == [blocked_card["card_id"], card["card_id"]]

    # 8. EOD review (empty body and explicit session_date)
    eod_resp = client.post("/api/review/eod")
    assert eod_resp.status_code == 200
    eod_data = eod_resp.json()
    assert 0.0 <= eod_data["discipline_score"] <= 1.0
    assert len(eod_data["edge_observations"]) >= 1

    eod_dated_resp = client.post("/api/review/eod", json={"session_date": "2026-12-06"})
    assert eod_dated_resp.status_code == 200
    assert eod_dated_resp.json()["session_date"] == "2026-12-06"

    # 9. Verify imported custom strategy persists across app re-instantiation
    restarted_app = create_app(db_url=db_url)
    restarted_client = TestClient(restarted_app)
    restarted_strats = {
        item["strategy_id"]
        for item in restarted_client.get("/api/strategies").json()["strategies"]
    }
    assert "custom_imported_orb" in restarted_strats
