"""Tests for ExtensionRegistry, ML/LLM scorers, data providers, and visualizers."""

from __future__ import annotations

import ast
import importlib.metadata
import json
import shlex
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from backend.adapters.base import HITLViolationError
from backend.adapters.mock_broker import MockBrokerAdapter
from backend.adapters.tradingview_webhook import TradingViewWebhookAdapter
from backend.ai.gateway import LiteLLMGateway
from backend.core.schemas import (
    ExtensionManifest,
    LLMSetupAssessment,
    MarketContextPayload,
    QualitativeLLMCriteria,
    QuantitativeFilters,
    RiskCheckResult,
    SignalDirection,
    StrategyDefinition,
    TradeRecommendationCard,
    VWAPRelation,
)
from backend.extensions.base import (
    DataProviderPlugin,
    ExtensionError,
    ModelScorerPlugin,
    VisualizationPlugin,
)
from backend.extensions.data_providers import SyntheticBarDataPlugin
from backend.extensions.registry import ExtensionRegistry
from backend.extensions.scorers import (
    EnsembleScorerPlugin,
    HttpWebhookScorerPlugin,
    LiteLLMScorerPlugin,
    QuantBayesianScorerPlugin,
    SubprocessCLIScorerPlugin,
)
from backend.extensions.visualizers import PayoffDistributionVisualizerPlugin
from backend.mcp.manager import FORBIDDEN_MCP_TOOLS, MCPClientManager

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_strategy(
    *,
    min_rvol: float = 1.3,
    vwap_relation: VWAPRelation = "above",
    orb_window_minutes: int | None = 15,
    min_atr: float | None = None,
) -> StrategyDefinition:
    return StrategyDefinition(
        strategy_id="test_orb",
        name="Test ORB Strategy",
        version="1.0.0",
        description="Test 15m ORB strategy",
        instruments=["MNQ", "ES"],
        timeframes=["5m"],
        quantitative_filters=QuantitativeFilters(
            min_rvol=min_rvol,
            vwap_relation=vwap_relation,
            orb_window_minutes=orb_window_minutes,
            min_atr=min_atr,
            allowed_sessions=["rth_open"],
        ),
        llm_criteria=QualitativeLLMCriteria(
            setup_rubric="Breakout above opening range with RVOL and VWAP confirmation.",
            invalidation_signals=["Close back inside opening range"],
            min_confidence_score=0.65,
            require_chart_vision=False,
        ),
        tags=["orb", "test"],
    )


def _make_market(
    *,
    symbol: str = "MNQ",
    last_price: float = 21150.0,
    vwap: float | None = 21125.0,
    atr_14: float | None = 12.0,
    rvol: float | None = 1.72,
    orb_high: float | None = 21142.0,
    orb_low: float | None = 21105.0,
    signal_hint: SignalDirection = "long",
) -> MarketContextPayload:
    return MarketContextPayload(
        event_id="evt-ext-001",
        timestamp_utc=datetime(2026, 12, 6, 14, 45, tzinfo=UTC),
        source_provider="test_suite",
        symbol=symbol,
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
    )


def _make_card(
    *,
    confidence_score: float = 0.82,
    reward_to_risk: float = 2.5,
    entry_price: float = 21150.0,
    stop_loss_price: float = 21135.0,
    tp1: float = 21187.5,
) -> TradeRecommendationCard:
    return TradeRecommendationCard(
        card_id="card-test-01",
        created_at_utc=datetime(2026, 12, 6, 14, 45, tzinfo=UTC),
        symbol="MNQ",
        strategy_id="test_orb",
        risk_profile_id="prop_firm_50k",
        direction="long",
        action_status="PENDING_HUMAN_REVIEW",
        hitl_locked=True,
        entry_price=entry_price,
        stop_loss_price=stop_loss_price,
        take_profit_targets=[tp1, 21202.5],
        reward_to_risk=reward_to_risk,
        recommended_quantity=2,
        dollar_risk_usd=60.0,
        confidence_score=confidence_score,
        thesis_summary="Aligned breakout",
        invalidation_reason="Close below stop",
        risk_check=RiskCheckResult(
            approved=True,
            circuit_breaker_triggered=False,
            recommended_quantity=2,
            dollar_risk_usd=60.0,
            reward_to_risk=reward_to_risk,
            remaining_daily_loss_buffer_usd=1000.0,
            remaining_trailing_dd_buffer_usd=2300.0,
        ),
        llm_route_used="mock/mock/rockson-triage-v1",
    )


async def test_quant_bayesian_scorer_aligned_vs_weak_and_flat() -> None:
    scorer = QuantBayesianScorerPlugin()
    manifest = scorer.get_manifest()
    assert manifest.extension_id == "quant_bayesian_scorer"
    assert manifest.port == "model_scorer"
    assert manifest.transport == "builtin"

    strategy = _make_strategy()
    aligned_market = _make_market()
    aligned = await scorer.score_setup(aligned_market, strategy)

    assert aligned.direction == "long"
    assert aligned.entry_price == 21150.0
    assert aligned.stop_loss_price == 21135.0  # 21150 - 1.25 * 12.0
    assert aligned.take_profit_targets == [21180.0, 21198.0]  # 2.0R and 3.2R
    actual_risk = abs(aligned.entry_price - aligned.stop_loss_price)
    assert abs(aligned.take_profit_targets[0] - aligned.entry_price) / actual_risk >= 2.0
    assert 0.70 <= aligned.confidence_score <= 0.95
    assert "logit=" in aligned.thesis_summary
    assert "rvol_excess=" in aligned.thesis_summary
    assert "Close back inside opening range" in aligned.invalidation_reason

    # Aligned short setup
    short_strategy = _make_strategy(vwap_relation="below")
    short_market = _make_market(
        symbol="ES",
        last_price=5935.0,
        vwap=5949.0,
        atr_14=7.2,
        rvol=1.82,
        orb_high=5954.25,
        orb_low=5941.5,
        signal_hint="short",
    )
    short_res = await scorer.score_setup(short_market, short_strategy)
    assert short_res.direction == "short"
    assert short_res.stop_loss_price == 5944.0  # 5935 + 1.25 * 7.2
    assert short_res.take_profit_targets == [5917.0, 5906.2]
    assert short_res.confidence_score >= 0.70

    # Weak setup (low RVOL, missing ATR fallback, misaligned VWAP & ORB)
    weak_market = _make_market(
        last_price=20990.0,
        vwap=21000.0,
        atr_14=None,
        rvol=0.65,
        orb_high=21010.0,
        orb_low=20980.0,
        signal_hint="neutral",
    )
    weak = await scorer.score_setup(weak_market, strategy)
    assert weak.direction == "short"
    expected_fallback_stop = round(20990.0 + round(20990.0 * 0.0025, 6), 6)
    assert weak.stop_loss_price == expected_fallback_stop
    assert 0.05 <= weak.confidence_score < 0.50
    assert weak.confidence_score < aligned.confidence_score

    # Flat / neutral context when neither hint, ORB breakout, nor VWAP bias exists
    flat_market = _make_market(
        last_price=21000.0,
        vwap=None,
        atr_14=10.0,
        rvol=0.5,
        orb_high=21010.0,
        orb_low=20990.0,
        signal_hint="neutral",
    )
    flat = await scorer.score_setup(flat_market, strategy)
    assert flat.direction == "flat_stand_aside"
    assert 0.05 <= flat.confidence_score < 0.50

    # Extreme strong values must clamp cleanly to [0.05, 0.95] without overflow
    extreme_market = _make_market(
        last_price=25000.0,
        vwap=20000.0,
        atr_14=5.0,
        rvol=12.0,
        orb_high=21000.0,
        signal_hint="long",
    )
    extreme = await scorer.score_setup(extreme_market, strategy)
    assert extreme.confidence_score == 0.95


async def test_ensemble_scorer_blending_and_fallback() -> None:
    gateway = LiteLLMGateway()
    quant = QuantBayesianScorerPlugin()
    llm = LiteLLMScorerPlugin(gateway)
    ensemble = EnsembleScorerPlugin(quant_scorer=quant, llm_scorer=llm, quant_weight=0.4)

    manifest = ensemble.get_manifest()
    assert manifest.extension_id == "hybrid_ensemble_scorer"
    assert manifest.port == "model_scorer"
    assert manifest.transport == "builtin"

    strategy = _make_strategy()
    market = _make_market()
    q_res = await quant.score_setup(market, strategy)
    l_res = await llm.score_setup(market, strategy)
    e_res = await ensemble.score_setup(market, strategy)

    expected_score = round(0.4 * q_res.confidence_score + 0.6 * l_res.confidence_score, 4)
    assert e_res.confidence_score == expected_score
    assert e_res.stop_loss_price == l_res.stop_loss_price  # LLM levels preferred
    assert e_res.take_profit_targets == l_res.take_profit_targets
    assert "Prior:" in e_res.thesis_summary
    assert l_res.thesis_summary in e_res.thesis_summary

    # When LLM returns flat_stand_aside, ensemble should fall back to quant levels
    class _FlatLLM(LiteLLMScorerPlugin):
        async def score_setup(
            self,
            market: MarketContextPayload,
            strategy: StrategyDefinition,
        ) -> LLMSetupAssessment:
            return LLMSetupAssessment(
                direction="flat_stand_aside",
                entry_price=market.last_price,
                stop_loss_price=market.last_price - 5.0,
                take_profit_targets=[market.last_price + 10.0],
                confidence_score=0.25,
                thesis_summary="LLM stands aside",
                invalidation_reason="No clear edge",
            )

    fallback_ensemble = EnsembleScorerPlugin(
        quant_scorer=quant,
        llm_scorer=_FlatLLM(gateway),
        quant_weight=0.5,
    )
    fb_res = await fallback_ensemble.score_setup(market, strategy)
    assert fb_res.direction == q_res.direction
    assert fb_res.stop_loss_price == q_res.stop_loss_price
    assert fb_res.confidence_score == round(0.5 * q_res.confidence_score + 0.5 * 0.25, 4)

    with pytest.raises(ValueError):
        EnsembleScorerPlugin(quant_scorer=quant, llm_scorer=llm, quant_weight=1.5)


async def test_http_webhook_scorer_plugin(monkeypatch: pytest.MonkeyPatch) -> None:
    market = _make_market()
    strategy = _make_strategy()

    # Invalid manifests must fail validation
    with pytest.raises(ExtensionError):
        HttpWebhookScorerPlugin(
            ExtensionManifest(
                extension_id="bad_port",
                display_name="Bad Port",
                port="data",
                transport="http_webhook",
                description="Invalid port",
                endpoint_or_command="https://ml.example.local/score",
                input_schema_name="MarketContextPayload",
                output_schema_name="LLMSetupAssessment",
            )
        )
    with pytest.raises(ExtensionError):
        HttpWebhookScorerPlugin(
            ExtensionManifest(
                extension_id="bad_scheme",
                display_name="Bad Scheme",
                port="model_scorer",
                transport="http_webhook",
                description="Invalid endpoint scheme",
                endpoint_or_command="ftp://ml.example.local/score",
                input_schema_name="MarketContextPayload",
                output_schema_name="LLMSetupAssessment",
            )
        )

    expected_assessment = LLMSetupAssessment(
        direction="long",
        entry_price=21150.0,
        stop_loss_price=21134.0,
        take_profit_targets=[21182.0, 21200.0],
        confidence_score=0.81,
        thesis_summary="Remote ML model confidence 0.81",
        invalidation_reason="Loss of ORB high",
    )

    seen_requests: list[tuple[str, dict[str, Any]]] = []

    def handler_ok(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_requests.append((request.headers.get("authorization", ""), body))
        return httpx.Response(200, json=expected_assessment.model_dump(mode="json"))

    manifest = ExtensionManifest(
        extension_id="remote_xgb_scorer",
        display_name="Remote XGBoost Scorer",
        port="model_scorer",
        transport="http_webhook",
        description="Remote ML scorer service",
        endpoint_or_command="https://ml.example.local/v1/score",
        auth_env_var="TEST_ML_SCORER_TOKEN",
        input_schema_name="MarketContextPayload",
        output_schema_name="LLMSetupAssessment",
    )

    monkeypatch.setenv("TEST_ML_SCORER_TOKEN", "bearer-secret-token")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_ok)) as client:
        plugin = HttpWebhookScorerPlugin(manifest, http_client=client)
        result = await plugin.score_setup(market, strategy)

    assert result == expected_assessment
    assert len(seen_requests) == 1
    auth_header, sent_body = seen_requests[0]
    assert auth_header == "Bearer bearer-secret-token"
    assert sent_body["market_context"]["symbol"] == "MNQ"
    assert sent_body["strategy"]["strategy_id"] == "test_orb"

    # Without env var set, Authorization header should not be sent
    monkeypatch.delenv("TEST_ML_SCORER_TOKEN", raising=False)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_ok)) as client:
        plugin = HttpWebhookScorerPlugin(manifest, http_client=client)
        await plugin.score_setup(market, strategy)
    assert seen_requests[1][0] == ""

    # HTTP 500 error raises ExtensionError
    def handler_500(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "upstream down"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_500)) as client:
        plugin = HttpWebhookScorerPlugin(manifest, http_client=client)
        with pytest.raises(ExtensionError):
            await plugin.score_setup(market, strategy)

    # Invalid schema response raises ExtensionError
    def handler_bad_schema(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"confidence_score": 1.5})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_bad_schema)) as client:
        plugin = HttpWebhookScorerPlugin(manifest, http_client=client)
        with pytest.raises(ExtensionError):
            await plugin.score_setup(market, strategy)

    # Timeout raises ExtensionError
    def handler_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_timeout)) as client:
        plugin = HttpWebhookScorerPlugin(manifest, http_client=client)
        with pytest.raises(ExtensionError):
            await plugin.score_setup(market, strategy)


async def test_subprocess_cli_scorer_plugin(monkeypatch: pytest.MonkeyPatch) -> None:
    market = _make_market()
    strategy = _make_strategy()

    # Invalid command raises ExtensionError
    with pytest.raises(ExtensionError):
        SubprocessCLIScorerPlugin(
            ExtensionManifest(
                extension_id="empty_cli",
                display_name="Empty CLI",
                port="model_scorer",
                transport="cli_subprocess",
                description="Missing command",
                endpoint_or_command="   ",
                input_schema_name="MarketContextPayload",
                output_schema_name="LLMSetupAssessment",
            )
        )

    script_ok = (
        "import json, os, sys; "
        "data = json.load(sys.stdin); "
        "assert 'UNRELATED_SECRET_TOKEN' not in os.environ; "
        "assert os.environ.get('CLI_SCORER_KEY') == 'cli-ok'; "
        "sym = data['market_context']['symbol']; "
        "print(json.dumps({"
        "'direction': 'long', "
        "'entry_price': data['market_context']['last_price'], "
        "'stop_loss_price': data['market_context']['last_price'] - 10.0, "
        "'take_profit_targets': [data['market_context']['last_price'] + 25.0], "
        "'confidence_score': 0.77, "
        "'thesis_summary': f'CLI scored {sym}', "
        "'invalidation_reason': 'Stop breached'"
        "}))"
    )
    cmd_ok = f"{shlex.quote(sys.executable)} -c {shlex.quote(script_ok)}"

    manifest_ok = ExtensionManifest(
        extension_id="cli_python_scorer",
        display_name="CLI Python Scorer",
        port="model_scorer",
        transport="cli_subprocess",
        description="Local Python CLI scorer",
        endpoint_or_command=cmd_ok,
        auth_env_var="CLI_SCORER_KEY",
        input_schema_name="MarketContextPayload",
        output_schema_name="LLMSetupAssessment",
    )

    monkeypatch.setenv("UNRELATED_SECRET_TOKEN", "must-not-leak")
    monkeypatch.setenv("CLI_SCORER_KEY", "cli-ok")

    plugin_ok = SubprocessCLIScorerPlugin(manifest_ok, timeout_seconds=5.0)
    res = await plugin_ok.score_setup(market, strategy)
    assert res.confidence_score == 0.77
    assert res.thesis_summary == "CLI scored MNQ"

    # Non-zero exit code raises ExtensionError
    cmd_fail = f"{shlex.quote(sys.executable)} -c {shlex.quote('import sys; sys.exit(2)')}"
    plugin_fail = SubprocessCLIScorerPlugin(
        manifest_ok.model_copy(update={"endpoint_or_command": cmd_fail})
    )
    with pytest.raises(ExtensionError):
        await plugin_fail.score_setup(market, strategy)

    # Invalid JSON stdout raises ExtensionError
    cmd_bad_json = f"{shlex.quote(sys.executable)} -c {shlex.quote('print(\"not json\")')}"
    plugin_bad_json = SubprocessCLIScorerPlugin(
        manifest_ok.model_copy(update={"endpoint_or_command": cmd_bad_json})
    )
    with pytest.raises(ExtensionError):
        await plugin_bad_json.score_setup(market, strategy)

    # Timeout raises ExtensionError
    cmd_sleep = f"{shlex.quote(sys.executable)} -c {shlex.quote('import time; time.sleep(1.5)')}"
    plugin_timeout = SubprocessCLIScorerPlugin(
        manifest_ok.model_copy(update={"endpoint_or_command": cmd_sleep}),
        timeout_seconds=0.1,
    )
    with pytest.raises(ExtensionError):
        await plugin_timeout.score_setup(market, strategy)


def test_synthetic_bar_data_plugin() -> None:
    provider = SyntheticBarDataPlugin()
    manifest = provider.get_manifest()
    assert manifest.extension_id == "synthetic_market_feed"
    assert manifest.port == "data"
    assert manifest.transport == "builtin"

    mnq_1 = provider.fetch_market_context("MNQ", "5m")
    mnq_2 = provider.fetch_market_context("mnq", "5m")
    assert mnq_1 == mnq_2
    assert mnq_1.last_price == 21150.0
    assert mnq_1.point_value_usd == 2.0
    assert mnq_1.vwap == 21125.0
    assert mnq_1.atr_14 == 12.0
    assert mnq_1.rvol == 1.72
    assert mnq_1.orb_high == 21142.0
    assert mnq_1.orb_low == 21105.0
    assert mnq_1.asset_class == "futures"

    nq = provider.fetch_market_context("NQ", "15m")
    assert nq.last_price == 21150.0
    assert nq.point_value_usd == 20.0

    es = provider.fetch_market_context("ES", "5m")
    assert es.last_price == 5956.5
    assert es.point_value_usd == 50.0
    assert es.vwap == 5949.0
    assert es.atr_14 == 7.2
    assert es.rvol == 1.82
    assert es.orb_high == 5954.25
    assert es.orb_low == 5941.5

    mes = provider.fetch_market_context("MES", "5m")
    assert mes.last_price == 5956.5
    assert mes.point_value_usd == 5.0

    spy = provider.fetch_market_context("SPY", "5m")
    assert spy.last_price == 245.0
    assert spy.point_value_usd == 1.0
    assert spy.asset_class == "etf"

    aapl = provider.fetch_market_context("AAPL", "5m")
    assert aapl.last_price == 245.0
    assert aapl.point_value_usd == 1.0
    assert aapl.asset_class == "equity"

    with pytest.raises(ExtensionError):
        provider.fetch_market_context("   ")


def test_payoff_distribution_visualizer_plugin() -> None:
    viz = PayoffDistributionVisualizerPlugin()
    manifest = viz.get_manifest()
    assert manifest.extension_id == "fastpath_payoff_band"
    assert manifest.port == "visualization"
    assert manifest.transport == "builtin"

    market = _make_market()

    # Without card: uses default confidence=0.72 and reward_to_risk=2.0
    default_overlay = viz.build_overlay(market)
    assert default_overlay.source_extension_id == "fastpath_payoff_band"
    assert default_overlay.symbol == "MNQ"
    assert len(default_overlay.series) == 2

    levels = default_overlay.series[0]
    assert levels.series_id == "structural_levels"
    assert levels.kind == "level"
    assert [p.x for p in levels.points] == ["Stop", "Entry", "Target 1"]
    assert levels.points[1].y == 21150.0
    assert levels.points[0].y == 21135.0
    assert levels.points[2].y == 21180.0

    density = default_overlay.series[1]
    assert density.series_id == "r_probability_density"
    assert density.kind == "probability_density"
    assert [p.x for p in density.points] == [
        "-1.5R",
        "-1.0R",
        "-0.5R",
        "0.0R",
        "+1.0R",
        "+2.0R",
        "+3.0R",
    ]
    assert abs(sum(p.y for p in density.points) - 1.0) <= 0.01

    assert default_overlay.summary_metrics == {
        "confidence_score": 0.72,
        "reward_to_risk": 2.0,
        "expected_value_r": round(0.72 * 2.0 - 0.28, 3),
        "direction": "long",
    }

    # Higher confidence cards shift probability density mass toward positive R multiples.
    low_card = _make_card(confidence_score=0.25, reward_to_risk=2.5)
    high_card = _make_card(confidence_score=0.88, reward_to_risk=2.5)

    low_overlay = viz.build_overlay(market, low_card)
    high_overlay = viz.build_overlay(market, high_card)

    assert high_overlay.series[0].points[2].y == 21187.5
    assert high_overlay.summary_metrics["confidence_score"] == 0.88
    assert high_overlay.summary_metrics["expected_value_r"] == round(0.88 * 2.5 - 0.12, 3)

    positive_labels = {"+1.0R", "+2.0R", "+3.0R"}
    low_pos_mass = sum(
        p.y for p in low_overlay.series[1].points if p.x in positive_labels
    )
    high_pos_mass = sum(
        p.y for p in high_overlay.series[1].points if p.x in positive_labels
    )
    assert high_pos_mass > low_pos_mass


def test_extension_registry_discovery_external_registration_and_entrypoints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway = LiteLLMGateway()
    broker = MockBrokerAdapter()
    charting = TradingViewWebhookAdapter()
    mcp_manager = MCPClientManager(
        config_path=REPO_ROOT / ".agents" / "mcp_config.json.example"
    )

    registry = ExtensionRegistry(
        gateway=gateway,
        broker=broker,
        charting=charting,
        mcp_manager=mcp_manager,
    )

    # All 5 ports should be present in list_manifests()
    all_manifests = registry.list_manifests()
    ports = {m.port for m in all_manifests}
    assert ports == {"data", "model_scorer", "visualization", "broker", "charting"}

    ids_by_port = {
        port: {m.extension_id for m in registry.list_manifests(port=port)}
        for port in ("data", "model_scorer", "visualization", "broker", "charting")
    }
    assert "synthetic_market_feed" in ids_by_port["data"]
    assert {
        "litellm_gateway",
        "quant_bayesian_scorer",
        "hybrid_ensemble_scorer",
    }.issubset(ids_by_port["model_scorer"])
    assert "fastpath_payoff_band" in ids_by_port["visualization"]
    assert {"mock_broker", "ibkr_hosted_mcp", "prop_readonly_wrapper"}.issubset(
        ids_by_port["broker"]
    )
    assert {"tradingview_webhook", "tradingview_remote_mcp"}.issubset(
        ids_by_port["charting"]
    )

    # Default lookups & KeyError on unknown IDs
    assert registry.get_model_scorer().get_manifest().extension_id == "litellm_gateway"
    assert (
        registry.get_model_scorer("quant_bayesian_scorer").get_manifest().extension_id
        == "quant_bayesian_scorer"
    )
    assert registry.get_data_provider().get_manifest().extension_id == "synthetic_market_feed"
    assert registry.get_visualizer().get_manifest().extension_id == "fastpath_payoff_band"

    with pytest.raises(KeyError):
        registry.get_model_scorer("missing_scorer")
    with pytest.raises(KeyError):
        registry.get_data_provider("missing_data")
    with pytest.raises(KeyError):
        registry.get_visualizer("missing_viz")

    # External scorer registration
    ext_http_manifest = ExtensionManifest(
        extension_id="custom_http_scorer",
        display_name="Custom HTTP Scorer",
        port="model_scorer",
        transport="http_webhook",
        description="External HTTP scorer",
        endpoint_or_command="https://ml.example.local/score",
        input_schema_name="MarketContextPayload",
        output_schema_name="LLMSetupAssessment",
    )
    registered_http = registry.register_external_scorer(ext_http_manifest)
    assert isinstance(registered_http, HttpWebhookScorerPlugin)
    assert registry.get_model_scorer("custom_http_scorer") is registered_http

    ext_cli_manifest = ExtensionManifest(
        extension_id="custom_cli_scorer",
        display_name="Custom CLI Scorer",
        port="model_scorer",
        transport="cli_subprocess",
        description="External CLI scorer",
        endpoint_or_command=f"{shlex.quote(sys.executable)} -m some_scorer",
        input_schema_name="MarketContextPayload",
        output_schema_name="LLMSetupAssessment",
    )
    registered_cli = registry.register_external_scorer(ext_cli_manifest)
    assert isinstance(registered_cli, SubprocessCLIScorerPlugin)
    assert registry.get_model_scorer("custom_cli_scorer") is registered_cli

    with pytest.raises(ExtensionError):
        registry.register_external_scorer(
            ext_http_manifest.model_copy(update={"port": "data"})
        )
    with pytest.raises(ExtensionError):
        registry.register_external_scorer(
            ext_http_manifest.model_copy(update={"transport": "builtin"})
        )

    # Entrypoint discovery hook
    class _DummyDataPlugin(DataProviderPlugin):
        def get_manifest(self) -> ExtensionManifest:
            return ExtensionManifest(
                extension_id="entrypoint_dummy_data",
                display_name="Entrypoint Dummy Data",
                port="data",
                transport="python_entrypoint",
                description="Discovered via entry_points",
                input_schema_name="SymbolTimeframeQuery",
                output_schema_name="MarketContextPayload",
            )

        def fetch_market_context(
            self, symbol: str, timeframe: str = "5m"
        ) -> MarketContextPayload:
            return _make_market(symbol=symbol)

    class _DummyVizPlugin(VisualizationPlugin):
        def get_manifest(self) -> ExtensionManifest:
            return ExtensionManifest(
                extension_id="entrypoint_dummy_viz",
                display_name="Entrypoint Dummy Viz",
                port="visualization",
                transport="python_entrypoint",
                description="Discovered viz via entry_points",
                input_schema_name="MarketContextPayload",
                output_schema_name="VisualizationOverlayPayload",
            )

        def build_overlay(
            self,
            market: MarketContextPayload,
            card: TradeRecommendationCard | None = None,
        ) -> Any:
            return PayoffDistributionVisualizerPlugin().build_overlay(market, card)

    def _broken_loader() -> Any:
        raise ImportError("optional dependency missing")

    fake_eps = [
        SimpleNamespace(name="dummy_data", load=lambda: _DummyDataPlugin),
        SimpleNamespace(name="dummy_viz", load=lambda: _DummyVizPlugin()),
        SimpleNamespace(name="broken_ep", load=_broken_loader),
    ]
    monkeypatch.setattr(importlib.metadata, "entry_points", lambda *, group: fake_eps)

    discovered = registry.discover_python_entrypoints("rockson.extensions")
    assert discovered == ["entrypoint_dummy_data", "entrypoint_dummy_viz"]
    assert registry.get_data_provider("entrypoint_dummy_data") is not None
    assert registry.get_visualizer("entrypoint_dummy_viz") is not None


def test_extensions_enforce_hitl_non_execution_invariants() -> None:
    ext_dir = REPO_ROOT / "backend" / "extensions"
    banned_names = set(FORBIDDEN_MCP_TOOLS) | {
        "place_order",
        "submit_order",
        "execute_order",
        "send_live_order",
        "auto_trade",
        "market_order_live",
    }

    py_files = sorted(ext_dir.glob("*.py"))
    assert len(py_files) >= 5
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                assert node.name not in banned_names, (
                    f"Forbidden live execution method '{node.name}' found in {py_file}"
                )

    with pytest.raises(HITLViolationError):

        class _RogueScorer(ModelScorerPlugin):
            def get_manifest(self) -> ExtensionManifest:
                raise NotImplementedError

            async def score_setup(
                self,
                market: MarketContextPayload,
                strategy: StrategyDefinition,
            ) -> LLMSetupAssessment:
                raise NotImplementedError

            def place_order(self) -> None:
                return None
