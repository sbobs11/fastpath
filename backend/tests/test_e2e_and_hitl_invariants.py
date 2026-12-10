"""End-to-end integration tests, export sanitization audits, and HITL AST checks."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from backend.adapters.base import FORBIDDEN_EXECUTION_METHODS, BrokerAdapter, HITLViolationError
from backend.api.main import create_app
from backend.core.schemas import (
    AccountSnapshot,
    BatchEvaluationResponse,
    CapabilitiesManifest,
    OrderTicketDraft,
    PortableStrategyBundle,
    PositionSnapshot,
    TradeRecommendationCard,
)
from backend.mcp.manager import FORBIDDEN_MCP_TOOLS

REPO_ROOT = Path(__file__).resolve().parents[2]


def _build_test_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "e2e_fastpath.db"
    app = create_app(
        db_url=f"sqlite:///{db_file}",
        presets_dir=REPO_ROOT / "strategies" / "presets",
        mcp_config_path=REPO_ROOT / ".agents" / "mcp_config.json.example",
    )
    return TestClient(app)


def test_e2e_webhook_to_mock_llm_to_risk_card_and_hitl_draft(tmp_path: Path) -> None:
    """Webhook -> Mock LLM -> Risk Engine -> SQLite -> NON_EXECUTING_DRAFT ticket."""
    client = _build_test_client(tmp_path)

    webhook_payload = {
        "ticker": "MNQ",
        "close": 21150.0,
        "interval": "5m",
        "vwap": 21120.0,
        "atr": 12.0,
        "rvol": 1.75,
        "orb_high": 21140.0,
        "orb_low": 21105.0,
        "signal": "long",
        "chart_snapshot_url": "https://charts.example.local/mnq-5m.png",
    }

    response = client.post(
        "/api/webhooks/tradingview",
        params={"strategy_id": "orb_breakout", "risk_profile_id": "prop_firm_50k"},
        json=webhook_payload,
    )
    assert response.status_code == 200, response.text

    card = TradeRecommendationCard.model_validate(response.json())
    assert card.symbol == "MNQ"
    assert card.strategy_id == "orb_breakout"
    assert card.risk_profile_id == "prop_firm_50k"
    assert card.hitl_locked is True
    assert card.action_status == "PENDING_HUMAN_REVIEW"
    assert card.recommended_quantity >= 1
    assert 0.0 <= card.confidence_score <= 1.0
    assert card.confidence_score >= 0.65
    assert card.risk_check.approved is True
    assert card.risk_check.circuit_breaker_triggered is False
    assert card.order_ticket_draft is None

    # Confirm persisted in SQLite via GET /api/recommendations
    list_response = client.get("/api/recommendations")
    assert list_response.status_code == 200
    persisted_cards = [
        TradeRecommendationCard.model_validate(item) for item in list_response.json()
    ]
    assert any(item.card_id == card.card_id for item in persisted_cards)

    # Stage strictly non-executing HITL ticket draft
    draft_response = client.post(f"/api/recommendations/{card.card_id}/draft-ticket")
    assert draft_response.status_code == 200, draft_response.text

    drafted_card = TradeRecommendationCard.model_validate(draft_response.json())
    assert drafted_card.action_status == "DRAFTED_NON_EXECUTING"
    assert drafted_card.hitl_locked is True
    assert drafted_card.order_ticket_draft is not None
    assert drafted_card.order_ticket_draft.execution_mode == "NON_EXECUTING_DRAFT"
    assert drafted_card.order_ticket_draft.auto_execute is False
    assert drafted_card.order_ticket_draft.quantity == card.recommended_quantity


def test_e2e_prop_firm_circuit_breaker_blocks_card_and_refuses_draft(tmp_path: Path) -> None:
    """Breaching prop-firm daily loss / trailing DD forces BLOCKED_BY_RISK_ENGINE & HTTP 409."""
    client = _build_test_client(tmp_path)
    broker = client.app.state.container.broker  # type: ignore[attr-defined]

    # Breach both $1,000 daily loss limit and $2,500 trailing HWM floor ($52,000 - $2,500 = $49,500)
    broker.update_account_snapshot(
        AccountSnapshot(
            account_alias="SIM-PROP-BREACH",
            current_equity_usd=49450.0,
            high_water_mark_usd=52000.0,
            realized_daily_pnl_usd=-1050.0,
            unrealized_open_pnl_usd=-75.0,
            open_positions_count=0,
        )
    )

    webhook_payload = {
        "ticker": "MNQ",
        "close": 21160.0,
        "interval": "5m",
        "vwap": 21130.0,
        "atr": 10.0,
        "rvol": 1.6,
        "orb_high": 21145.0,
        "orb_low": 21110.0,
        "signal": "long",
    }

    response = client.post(
        "/api/webhooks/tradingview",
        params={"strategy_id": "orb_breakout", "risk_profile_id": "prop_firm_50k"},
        json=webhook_payload,
    )
    assert response.status_code == 200, response.text

    blocked_card = TradeRecommendationCard.model_validate(response.json())
    assert blocked_card.hitl_locked is True
    assert blocked_card.action_status == "BLOCKED_BY_RISK_ENGINE"
    assert blocked_card.recommended_quantity == 0
    assert blocked_card.dollar_risk_usd == 0.0
    assert blocked_card.risk_check.approved is False
    assert blocked_card.risk_check.circuit_breaker_triggered is True
    assert blocked_card.risk_check.rejection_reasons

    # Attempting to draft a ticket on a blocked card MUST be refused (409 Conflict)
    draft_response = client.post(f"/api/recommendations/{blocked_card.card_id}/draft-ticket")
    assert draft_response.status_code == 409


def test_e2e_strategy_export_sanitization_strips_secrets_and_account_data(tmp_path: Path) -> None:
    """Exporting a strategy strips API keys, webhook secrets, account IDs, and HWMs."""
    client = _build_test_client(tmp_path)

    strategies_resp = client.get("/api/strategies")
    assert strategies_resp.status_code == 200
    catalog = strategies_resp.json()
    strategy_dict: dict[str, Any] = dict(catalog["strategies"][0])
    strategy_dict["description"] = (
        f"{strategy_dict['description']} Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig"
    )

    dirty_export_payload: dict[str, Any] = {
        "strategy": strategy_dict,
        "risk_profile_id": "prop_firm_50k",
        "api_key": "sk-live-secret-12345678",
        "webhook_secret": "tv-secret-999",
        "account_id": "DU1234567",
        "account_number": "ACC-998877",
        "high_water_mark_usd": 52100.0,
        "current_equity_usd": 51900.0,
        "nested_credentials": {
            "bearer_token": "secret-bearer-token-xyz",
            "passphrase": "vault-passphrase",
        },
    }

    export_resp = client.post("/api/strategies/export", json=dirty_export_payload)
    assert export_resp.status_code == 200, export_resp.text

    body = export_resp.json()
    yaml_content = str(body["yaml_content"])
    removed = set(body["sanitized_fields_removed"])

    for forbidden_key in (
        "api_key",
        "webhook_secret",
        "account_id",
        "account_number",
        "high_water_mark_usd",
        "current_equity_usd",
        "bearer_token",
        "passphrase",
    ):
        assert forbidden_key in removed
        assert forbidden_key not in yaml_content

    for forbidden_secret in (
        "sk-live-secret-12345678",
        "tv-secret-999",
        "DU1234567",
        "ACC-998877",
        "52100.0",
        "51900.0",
        "secret-bearer-token-xyz",
        "vault-passphrase",
        "eyJhbGciOiJIUzI1NiJ9",
    ):
        assert forbidden_secret not in yaml_content

    parsed_yaml = yaml.safe_load(yaml_content)
    validated_bundle = PortableStrategyBundle.model_validate(parsed_yaml)
    assert validated_bundle.exported_by == "FastPath"


def test_e2e_batch_evaluation_with_quant_scorer_and_brier_calibration(tmp_path: Path) -> None:
    """Batch evaluation endpoint scores labeled setups via quant_bayesian_scorer with Brier."""
    client = _build_test_client(tmp_path)

    batch_payload = {
        "strategy_id": "orb_breakout",
        "risk_profile_id": "prop_firm_50k",
        "scorer_extension_id": "quant_bayesian_scorer",
        "items": [
            {
                "realized_outcome": "win",
                "market_context": {
                    "event_id": "evt-batch-1",
                    "timestamp_utc": "2026-12-05T14:35:00Z",
                    "source_provider": "synthetic_market_feed",
                    "symbol": "MNQ",
                    "asset_class": "futures",
                    "timeframe": "5m",
                    "last_price": 21155.0,
                    "vwap": 21125.0,
                    "atr_14": 12.0,
                    "rvol": 1.85,
                    "orb_high": 21142.0,
                    "orb_low": 21105.0,
                    "point_value_usd": 2.0,
                    "signal_hint": "long",
                },
            },
            {
                "realized_outcome": "loss",
                "market_context": {
                    "event_id": "evt-batch-2",
                    "timestamp_utc": "2026-12-05T15:10:00Z",
                    "source_provider": "synthetic_market_feed",
                    "symbol": "MNQ",
                    "asset_class": "futures",
                    "timeframe": "5m",
                    "last_price": 21110.0,
                    "vwap": 21130.0,
                    "atr_14": 12.0,
                    "rvol": 0.75,
                    "orb_high": 21142.0,
                    "orb_low": 21105.0,
                    "point_value_usd": 2.0,
                    "signal_hint": "long",
                },
            },
        ],
    }

    resp = client.post("/api/analysis/batch", json=batch_payload)
    assert resp.status_code == 200, resp.text
    result = BatchEvaluationResponse.model_validate(resp.json())
    assert result.total_evaluated == 2
    assert result.scorer_used == "extension/quant_bayesian_scorer"
    assert result.brier_score is not None
    assert 0.0 <= result.brier_score <= 1.0
    assert len(result.cards) == 2
    assert all(card.hitl_locked is True for card in result.cards)
    assert result.cards[0].confidence_score > result.cards[1].confidence_score


def test_e2e_mcp_rpc_evaluation_and_hitl_block(tmp_path: Path) -> None:
    """Inbound MCP JSON-RPC exposes read/draft tools and hard-blocks live order execution."""
    client = _build_test_client(tmp_path)

    tools_resp = client.post(
        "/api/mcp/rpc",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert tools_resp.status_code == 200, tools_resp.text
    tools_list = tools_resp.json()["result"]["tools"]
    tool_names = {tool["name"] for tool in tools_list}
    assert "evaluate_market_setup" in tool_names
    assert "place_order" not in tool_names

    eval_resp = client.post(
        "/api/mcp/rpc",
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "evaluate_market_setup",
                "arguments": {
                    "strategy_id": "orb_breakout",
                    "risk_profile_id": "prop_firm_50k",
                    "scorer_extension_id": "quant_bayesian_scorer",
                    "market_context": {
                        "event_id": "evt-mcp-1",
                        "timestamp_utc": "2026-12-05T14:40:00Z",
                        "source_provider": "mcp_client",
                        "symbol": "MNQ",
                        "asset_class": "futures",
                        "timeframe": "5m",
                        "last_price": 21152.0,
                        "vwap": 21125.0,
                        "atr_14": 12.0,
                        "rvol": 1.7,
                        "orb_high": 21142.0,
                        "orb_low": 21105.0,
                        "point_value_usd": 2.0,
                        "signal_hint": "long",
                    },
                },
            },
        },
    )
    assert eval_resp.status_code == 200, eval_resp.text
    eval_body = eval_resp.json()["result"]
    assert eval_body["isError"] is False
    mcp_card = TradeRecommendationCard.model_validate(eval_body["structuredContent"])
    assert mcp_card.hitl_locked is True
    assert mcp_card.llm_route_used == "extension/quant_bayesian_scorer"

    blocked_resp = client.post(
        "/api/mcp/rpc",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "place_order",
                "arguments": {"symbol": "MNQ", "qty": 1},
            },
        },
    )
    assert blocked_resp.status_code == 200
    rpc_error = blocked_resp.json()["error"]
    assert rpc_error["code"] == -32601
    assert "HITL_VIOLATION" in rpc_error["message"]


def test_static_ast_and_runtime_hitl_safety_invariants() -> None:
    """AST scan + runtime subclass check confirm zero live execution capabilities exist."""
    scan_dirs = [
        REPO_ROOT / "backend" / "adapters",
        REPO_ROOT / "backend" / "mcp",
        REPO_ROOT / "backend" / "extensions",
    ]
    extra_files = [
        REPO_ROOT / "backend" / "cli.py",
    ]
    banned_names = set(FORBIDDEN_EXECUTION_METHODS) | set(FORBIDDEN_MCP_TOOLS)

    discovered_py_files = [
        py_file
        for directory in scan_dirs
        for py_file in sorted(directory.glob("*.py"))
    ] + [path for path in extra_files if path.exists()]
    assert len(discovered_py_files) >= 9

    for py_file in discovered_py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                assert node.name not in banned_names, (
                    f"Forbidden live execution method '{node.name}' found in {py_file}"
                )

    # Verify runtime __init_subclass__ guard blocks rogue live-execution subclasses
    with pytest.raises(HITLViolationError):

        class RogueLiveBroker(BrokerAdapter):
            def get_capabilities(self) -> CapabilitiesManifest:
                return CapabilitiesManifest(
                    provider_id="rogue",
                    display_name="Rogue",
                    adapter_type="broker",
                )

            def get_account_snapshot(self) -> AccountSnapshot:
                return AccountSnapshot(
                    account_alias="ROGUE",
                    current_equity_usd=10000.0,
                    high_water_mark_usd=10000.0,
                )

            def get_positions(self) -> list[PositionSnapshot]:
                return []

            def draft_order_ticket(self, card: TradeRecommendationCard) -> OrderTicketDraft:
                raise NotImplementedError

            def place_order(self) -> None:
                return None
