"""Tests for CLI commands, FastPathMCPServer, and Phase 4B FastAPI extension/MCP routes."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.adapters.base import FORBIDDEN_EXECUTION_METHODS
from backend.api.main import create_app
from backend.cli import main as cli_main
from backend.core.schemas import (
    AccountSnapshot,
    BatchEvaluationResponse,
    ExtensionManifest,
    RiskCheckResult,
    TradeRecommendationCard,
    VisualizationOverlayPayload,
)
from backend.mcp.manager import FORBIDDEN_MCP_TOOLS

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sample_market(
    *,
    event_id: str = "evt-cli-1",
    last_price: float = 21150.0,
    vwap: float | None = 21125.0,
    atr_14: float | None = 12.0,
    rvol: float | None = 1.75,
    orb_high: float | None = 21140.0,
    orb_low: float | None = 21105.0,
    signal_hint: str = "long",
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "timestamp_utc": datetime(2026, 12, 6, 14, 45, tzinfo=UTC).isoformat(),
        "source_provider": "test_harness",
        "symbol": "MNQ",
        "asset_class": "futures",
        "timeframe": "5m",
        "last_price": last_price,
        "vwap": vwap,
        "atr_14": atr_14,
        "rvol": rvol,
        "orb_high": orb_high,
        "orb_low": orb_low,
        "point_value_usd": 2.0,
        "signal_hint": signal_hint,
    }


def test_cli_extensions_schema_evaluate_batch_and_risk_check(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale_db = REPO_ROOT / "fastpath.db"
    existed_before = stale_db.exists()

    # 1. extensions list --json
    exit_code = cli_main(["extensions", "list", "--json"])
    assert exit_code == 0
    extensions = json.loads(capsys.readouterr().out)
    ext_ids = {item["extension_id"] for item in extensions}
    assert {
        "synthetic_market_feed",
        "litellm_gateway",
        "quant_bayesian_scorer",
        "hybrid_ensemble_scorer",
        "fastpath_payoff_band",
    }.issubset(ext_ids)

    # Filtered by port
    assert cli_main(["extensions", "list", "--port", "model_scorer", "--json"]) == 0
    scorer_exts = json.loads(capsys.readouterr().out)
    assert all(item["port"] == "model_scorer" for item in scorer_exts)

    # 2. schema dump --json & --model
    assert cli_main(["schema", "dump", "--json"]) == 0
    schemas = json.loads(capsys.readouterr().out)
    assert set(schemas.keys()) == {
        "MarketContextPayload",
        "LLMSetupAssessment",
        "TradeRecommendationCard",
        "ExtensionManifest",
        "VisualizationOverlayPayload",
        "BatchEvaluationRequest",
        "BatchEvaluationResponse",
        "PortableStrategyBundle",
        "TradeSetup",
        "RuleProfile",
        "AccountState",
        "TailoredOrderPlan",
        "SetupEvaluationEnvelope",
        "ProvenanceRecord",
        "TradeOutcome",
        "AnalyticsSummary",
    }

    assert cli_main(["schema", "dump", "--model", "TradeRecommendationCard", "--json"]) == 0
    single_schema = json.loads(capsys.readouterr().out)
    assert single_schema["title"] == "TradeRecommendationCard"

    assert cli_main(["schema", "dump", "--model", "NoSuchModel", "--json"]) == 1
    _ = capsys.readouterr()

    # 3. evaluate --json (synthetic + file input + --fail-on-risk-block)
    assert (
        cli_main(
            [
                "evaluate",
                "--symbol",
                "MNQ",
                "--timeframe",
                "5m",
                "--strategy",
                "orb_breakout",
                "--risk",
                "prop_firm_50k",
                "--scorer",
                "quant_bayesian_scorer",
                "--json",
            ]
        )
        == 0
    )
    eval_card = TradeRecommendationCard.model_validate_json(capsys.readouterr().out)
    assert eval_card.hitl_locked is True
    assert eval_card.llm_route_used == "extension/quant_bayesian_scorer"
    assert eval_card.action_status == "PENDING_HUMAN_REVIEW"
    assert eval_card.recommended_quantity >= 1

    # Blocked setup via stdin with --fail-on-risk-block returns exit code 2
    neutral_market = _sample_market(
        event_id="evt-neutral",
        vwap=None,
        orb_high=None,
        orb_low=None,
        signal_hint="neutral",
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(neutral_market)))
    blocked_exit = cli_main(
        [
            "evaluate",
            "--input",
            "-",
            "--fail-on-risk-block",
            "--json",
        ]
    )
    assert blocked_exit == 2
    blocked_card = TradeRecommendationCard.model_validate_json(capsys.readouterr().out)
    assert blocked_card.action_status == "BLOCKED_BY_RISK_ENGINE"
    assert blocked_card.recommended_quantity == 0

    # 4. batch-score --json with NDJSON + realized_outcome -> Brier score
    ndjson_file = tmp_path / "setups.ndjson"
    item_1 = {
        "market_context": _sample_market(event_id="evt-b1", rvol=1.9, signal_hint="long"),
        "realized_outcome": "win",
    }
    item_2 = {
        **_sample_market(
            event_id="evt-b2",
            last_price=21115.0,
            rvol=0.7,
            signal_hint="short",
        ),
        "realized_outcome": "loss",
    }
    ndjson_file.write_text(
        json.dumps(item_1) + "\n" + json.dumps(item_2) + "\n",
        encoding="utf-8",
    )

    assert (
        cli_main(
            [
                "batch-score",
                "--input",
                str(ndjson_file),
                "--strategy",
                "orb_breakout",
                "--risk",
                "prop_firm_50k",
                "--scorer",
                "quant_bayesian_scorer",
                "--json",
            ]
        )
        == 0
    )
    batch_resp = BatchEvaluationResponse.model_validate_json(capsys.readouterr().out)
    assert batch_resp.total_evaluated == 2
    assert batch_resp.scorer_used == "extension/quant_bayesian_scorer"
    assert batch_resp.brier_score is not None
    expected_brier = round(
        (
            (batch_resp.cards[0].confidence_score - 1.0) ** 2
            + (batch_resp.cards[1].confidence_score - 0.0) ** 2
        )
        / 2.0,
        6,
    )
    assert batch_resp.brier_score == expected_brier

    # 5. risk-check --json
    assert (
        cli_main(
            [
                "risk-check",
                "--entry",
                "21150",
                "--stop",
                "21135",
                "--target",
                "21180",
                "--direction",
                "long",
                "--point-value",
                "2.0",
                "--risk",
                "prop_firm_50k",
                "--json",
            ]
        )
        == 0
    )
    risk_res = RiskCheckResult.model_validate_json(capsys.readouterr().out)
    assert risk_res.approved is True
    assert risk_res.reward_to_risk == 2.0
    assert risk_res.recommended_quantity >= 1

    # Stateless CLI runs must not leave a stale DB in repo root
    if not existed_before:
        assert not stale_db.exists()


def test_fastpath_launcher_script_and_module_entrypoint() -> None:
    launcher = REPO_ROOT / "fastpath"
    assert launcher.exists()
    assert os.access(launcher, os.X_OK)

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)

    proc_launcher = subprocess.run(
        [str(launcher), "extensions", "list", "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    parsed_exts = json.loads(proc_launcher.stdout)
    assert any(item["extension_id"] == "quant_bayesian_scorer" for item in parsed_exts)

    proc_module = subprocess.run(
        [str(REPO_ROOT / "backend/.venv/bin/python"), "-m", "backend", "schema", "dump", "--json"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    parsed_schemas = json.loads(proc_module.stdout)
    assert "MarketContextPayload" in parsed_schemas


async def test_fastpath_mcp_server_rpc_resources_stdio_and_hitl_block(tmp_path: Path) -> None:
    app = create_app(db_url=f"sqlite:///{tmp_path / 'mcp_test.db'}")
    mcp_server = app.state.container.mcp_server

    # 1. initialize & notification
    init_resp = await mcp_server.handle_rpc(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    )
    assert init_resp is not None
    assert init_resp["result"]["protocolVersion"] == "2024-11-05"
    assert init_resp["result"]["serverInfo"] == {
        "name": "fastpath-mcp",
        "version": "0.2.0",
    }
    assert "tools" in init_resp["result"]["capabilities"]
    assert "resources" in init_resp["result"]["capabilities"]

    notif_resp = await mcp_server.handle_rpc(
        {"jsonrpc": "2.0", "method": "notifications/initialized"}
    )
    assert notif_resp is None

    # 2. tools/list
    tools_resp = await mcp_server.handle_rpc(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    )
    assert tools_resp is not None
    tool_names = {tool["name"] for tool in tools_resp["result"]["tools"]}
    assert tool_names == {
        "list_extensions",
        "list_strategies_and_risk_profiles",
        "evaluate_market_setup",
        "batch_evaluate_setups",
        "check_risk_guardrails",
        "generate_visualization_overlay",
        "stage_non_executing_ticket",
        "export_sanitized_strategy",
    }

    # 3. tools/call -> evaluate_market_setup
    eval_resp = await mcp_server.handle_rpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "evaluate_market_setup",
                "arguments": {
                    "market_context": _sample_market(),
                    "strategy_id": "orb_breakout",
                    "risk_profile_id": "prop_firm_50k",
                    "scorer_extension_id": "quant_bayesian_scorer",
                },
            },
        }
    )
    assert eval_resp is not None
    assert eval_resp["result"]["isError"] is False
    card_data = eval_resp["result"]["structuredContent"]
    assert card_data["hitl_locked"] is True
    assert card_data["action_status"] == "PENDING_HUMAN_REVIEW"
    card_id = card_data["card_id"]

    # 4. tools/call -> check_risk_guardrails
    risk_resp = await mcp_server.handle_rpc(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "check_risk_guardrails",
                "arguments": {
                    "entry_price": 21150.0,
                    "stop_loss_price": 21135.0,
                    "take_profit_targets": [21180.0],
                    "direction": "long",
                    "risk_profile_id": "prop_firm_50k",
                    "point_value_usd": 2.0,
                },
            },
        }
    )
    assert risk_resp is not None
    assert risk_resp["result"]["isError"] is False
    assert risk_resp["result"]["structuredContent"]["approved"] is True

    # 5. tools/call -> generate_visualization_overlay
    overlay_resp = await mcp_server.handle_rpc(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "generate_visualization_overlay",
                "arguments": {
                    "symbol": "MNQ",
                    "timeframe": "5m",
                    "card_id": card_id,
                    "extension_id": "fastpath_payoff_band",
                },
            },
        }
    )
    assert overlay_resp is not None
    assert overlay_resp["result"]["isError"] is False
    overlay = VisualizationOverlayPayload.model_validate(
        overlay_resp["result"]["structuredContent"]
    )
    assert overlay.overlay_id == f"overlay-{card_id}"
    assert len(overlay.series) >= 2

    # 6. tools/call -> stage_non_executing_ticket
    draft_resp = await mcp_server.handle_rpc(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "stage_non_executing_ticket",
                "arguments": {"card_id": card_id},
            },
        }
    )
    assert draft_resp is not None
    assert draft_resp["result"]["isError"] is False
    drafted = TradeRecommendationCard.model_validate(
        draft_resp["result"]["structuredContent"]
    )
    assert drafted.action_status == "DRAFTED_NON_EXECUTING"
    assert drafted.order_ticket_draft is not None
    assert drafted.order_ticket_draft.execution_mode == "NON_EXECUTING_DRAFT"
    assert drafted.order_ticket_draft.auto_execute is False

    # 7. resources/list & resources/read
    res_list = await mcp_server.handle_rpc(
        {"jsonrpc": "2.0", "id": 7, "method": "resources/list"}
    )
    assert res_list is not None
    uris = {item["uri"] for item in res_list["result"]["resources"]}
    assert uris == {
        "fastpath://schemas/catalog",
        "fastpath://extensions/catalog",
        "fastpath://strategies/catalog",
        "fastpath://recommendations/recent",
    }

    for uri in uris:
        read_resp = await mcp_server.handle_rpc(
            {
                "jsonrpc": "2.0",
                "id": f"read-{uri}",
                "method": "resources/read",
                "params": {"uri": uri},
            }
        )
        assert read_resp is not None
        contents = read_resp["result"]["contents"]
        assert len(contents) == 1
        assert contents[0]["uri"] == uri
        assert json.loads(contents[0]["text"]) is not None

    # 7b. tools/call -> export_sanitized_strategy
    export_resp = await mcp_server.handle_rpc(
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "export_sanitized_strategy",
                "arguments": {
                    "strategy_id": "orb_breakout",
                    "risk_profile_id": "prop_firm_50k",
                },
            },
        }
    )
    assert export_resp is not None
    assert export_resp["result"]["isError"] is False
    assert "strategy_id: orb_breakout" in export_resp["result"]["structuredContent"]["yaml_content"]

    # 8. HITL hard block on all forbidden live execution tools
    expected_hitl_msg = (
        "HITL_VIOLATION: Live execution tools are permanently prohibited in FastPath."
    )
    for forbidden in sorted(FORBIDDEN_MCP_TOOLS | FORBIDDEN_EXECUTION_METHODS):
        blocked_resp = await mcp_server.handle_rpc(
            {
                "jsonrpc": "2.0",
                "id": f"ban-{forbidden}",
                "method": "tools/call",
                "params": {"name": forbidden, "arguments": {"symbol": "MNQ"}},
            }
        )
        assert blocked_resp is not None
        assert blocked_resp["error"]["code"] == -32601
        assert blocked_resp["error"]["message"] == expected_hitl_msg

    # 9. serve_stdio with StringIO
    stdin_buf = io.StringIO(
        "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 10, "method": "initialize"}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 11, "method": "ping"}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 12,
                        "method": "tools/call",
                        "params": {"name": "place_order", "arguments": {}},
                    }
                ),
            ]
        )
        + "\n"
    )
    stdout_buf = io.StringIO()
    await mcp_server.serve_stdio(stdin=stdin_buf, stdout=stdout_buf)

    lines = [line for line in stdout_buf.getvalue().splitlines() if line.strip()]
    assert len(lines) == 3  # notification produced no line
    assert json.loads(lines[0])["id"] == 10
    assert json.loads(lines[1]) == {"jsonrpc": "2.0", "id": 11, "result": {}}
    assert json.loads(lines[2])["error"]["code"] == -32601


def test_fastapi_extension_schema_batch_overlay_and_mcp_routes(tmp_path: Path) -> None:
    db_file = tmp_path / "phase4b_api.db"
    db_url = f"sqlite:///{db_file}"
    app = create_app(db_url=db_url)
    client = TestClient(app)

    # 1. GET /api/extensions
    exts_resp = client.get("/api/extensions")
    assert exts_resp.status_code == 200
    ext_ids = {item["extension_id"] for item in exts_resp.json()}
    assert {
        "synthetic_market_feed",
        "litellm_gateway",
        "quant_bayesian_scorer",
        "hybrid_ensemble_scorer",
        "fastpath_payoff_band",
    }.issubset(ext_ids)

    # 2. POST /api/extensions/register (CLI subprocess scorer) + persistence across restart
    scorer_script = tmp_path / "custom_cli_scorer.py"
    scorer_script.write_text(
        "\n".join(
            [
                "import json, sys",
                "data = json.load(sys.stdin)",
                "price = float(data['market_context']['last_price'])",
                "print(json.dumps({",
                "  'direction': 'long',",
                "  'entry_price': price,",
                "  'stop_loss_price': price - 10.0,",
                "  'take_profit_targets': [price + 25.0],",
                "  'confidence_score': 0.88,",
                "  'thesis_summary': 'Custom CLI ML scorer signal.',",
                "  'invalidation_reason': 'Break below stop.',",
                "}))",
            ]
        ),
        encoding="utf-8",
    )
    custom_manifest = ExtensionManifest(
        extension_id="custom_cli_ml_test",
        display_name="Custom CLI ML Scorer",
        port="model_scorer",
        transport="cli_subprocess",
        description="Test subprocess ML scorer",
        endpoint_or_command=f"{sys.executable} {scorer_script}",
        input_schema_name="MarketContextPayload",
        output_schema_name="LLMSetupAssessment",
        capabilities=["custom_ml"],
    )
    reg_resp = client.post(
        "/api/extensions/register",
        json=custom_manifest.model_dump(mode="json"),
    )
    assert reg_resp.status_code == 200, reg_resp.text
    assert reg_resp.json()["extension_id"] == "custom_cli_ml_test"

    # Invalid registration rejected with 422
    bad_manifest = custom_manifest.model_copy(
        update={"extension_id": "bad_ext", "port": "data"}
    )
    assert (
        client.post(
            "/api/extensions/register",
            json=bad_manifest.model_dump(mode="json"),
        ).status_code
        == 422
    )

    # Evaluate using the registered CLI scorer
    eval_custom = client.post(
        "/api/analysis/evaluate",
        json={
            "market_context": _sample_market(),
            "strategy_id": "orb_breakout",
            "risk_profile_id": "prop_firm_50k",
            "scorer_extension_id": "custom_cli_ml_test",
        },
    )
    assert eval_custom.status_code == 200, eval_custom.text
    custom_card = TradeRecommendationCard.model_validate(eval_custom.json())
    assert custom_card.confidence_score == 0.88
    assert custom_card.llm_route_used == "extension/custom_cli_ml_test"

    # Webhook route forwarding scorer_extension_id
    webhook_scorer_resp = client.post(
        "/api/webhooks/tradingview",
        params={
            "strategy_id": "orb_breakout",
            "risk_profile_id": "prop_firm_50k",
            "scorer_extension_id": "quant_bayesian_scorer",
        },
        json={
            "ticker": "MNQ",
            "close": 21150.0,
            "vwap": 21125.0,
            "atr_14": 12.0,
            "rvol": 1.75,
            "orb_high": 21140.0,
            "orb_low": 21105.0,
            "signal": "long",
        },
    )
    assert webhook_scorer_resp.status_code == 200, webhook_scorer_resp.text
    assert webhook_scorer_resp.json()["llm_route_used"] == "extension/quant_bayesian_scorer"

    # Unknown scorer returns 404
    unknown_scorer_resp = client.post(
        "/api/analysis/evaluate",
        json={
            "market_context": _sample_market(),
            "strategy_id": "orb_breakout",
            "risk_profile_id": "prop_firm_50k",
            "scorer_extension_id": "nonexistent_scorer",
        },
    )
    assert unknown_scorer_resp.status_code == 404

    # 3. GET /api/schemas
    schemas_resp = client.get("/api/schemas")
    assert schemas_resp.status_code == 200
    schemas = schemas_resp.json()
    assert set(schemas.keys()) == {
        "MarketContextPayload",
        "LLMSetupAssessment",
        "TradeRecommendationCard",
        "ExtensionManifest",
        "VisualizationOverlayPayload",
        "BatchEvaluationRequest",
        "BatchEvaluationResponse",
        "PortableStrategyBundle",
        "TradeSetup",
        "RuleProfile",
        "AccountState",
        "TailoredOrderPlan",
        "SetupEvaluationEnvelope",
        "ProvenanceRecord",
        "TradeOutcome",
        "AnalyticsSummary",
    }

    # 4. POST /api/analysis/batch
    batch_resp = client.post(
        "/api/analysis/batch",
        json={
            "items": [
                {
                    "market_context": _sample_market(event_id="b-1", rvol=1.9),
                    "realized_outcome": "win",
                },
                {
                    "market_context": _sample_market(
                        event_id="b-2",
                        last_price=21115.0,
                        rvol=0.75,
                        signal_hint="short",
                    ),
                    "realized_outcome": "loss",
                },
            ],
            "strategy_id": "orb_breakout",
            "risk_profile_id": "prop_firm_50k",
            "scorer_extension_id": "quant_bayesian_scorer",
        },
    )
    assert batch_resp.status_code == 200, batch_resp.text
    batch_body = BatchEvaluationResponse.model_validate(batch_resp.json())
    assert batch_body.total_evaluated == 2
    assert batch_body.approved_count == 2
    assert batch_body.blocked_count == 0
    assert batch_body.brier_score is not None

    # 5. POST /api/visualizations/overlay (with and without card_id)
    overlay_plain = client.post(
        "/api/visualizations/overlay",
        json={"symbol": "MNQ", "timeframe": "5m"},
    )
    assert overlay_plain.status_code == 200
    assert VisualizationOverlayPayload.model_validate(overlay_plain.json()).symbol == "MNQ"

    overlay_card = client.post(
        "/api/visualizations/overlay",
        json={
            "symbol": "MNQ",
            "timeframe": "5m",
            "card_id": custom_card.card_id,
            "extension_id": "fastpath_payoff_band",
        },
    )
    assert overlay_card.status_code == 200
    parsed_overlay = VisualizationOverlayPayload.model_validate(overlay_card.json())
    assert parsed_overlay.overlay_id == f"overlay-{custom_card.card_id}"

    assert (
        client.post(
            "/api/visualizations/overlay",
            json={"symbol": "MNQ", "card_id": "card-does-not-exist"},
        ).status_code
        == 404
    )

    # 6. POST /api/mcp/rpc
    rpc_init = client.post(
        "/api/mcp/rpc",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
    )
    assert rpc_init.status_code == 200
    assert rpc_init.json()["result"]["protocolVersion"] == "2024-11-05"

    rpc_notif = client.post(
        "/api/mcp/rpc",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert rpc_notif.status_code == 204

    rpc_ban = client.post(
        "/api/mcp/rpc",
        json={
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": "place_order", "arguments": {}},
        },
    )
    assert rpc_ban.status_code == 200
    assert rpc_ban.json()["error"]["code"] == -32601
    assert "HITL_VIOLATION" in rpc_ban.json()["error"]["message"]

    # 7. Verify custom extension persists across app restart & risk block via batch
    restarted_app = create_app(db_url=db_url)
    restarted_client = TestClient(restarted_app)
    restarted_ext_ids = {
        item["extension_id"] for item in restarted_client.get("/api/extensions").json()
    }
    assert "custom_cli_ml_test" in restarted_ext_ids

    restarted_app.state.container.broker.update_account_snapshot(
        AccountSnapshot(
            account_alias="SIM-BREACH",
            current_equity_usd=48900.0,
            high_water_mark_usd=50600.0,
            realized_daily_pnl_usd=-1050.0,
        )
    )
    blocked_batch = restarted_client.post(
        "/api/analysis/batch",
        json={
            "items": [{"market_context": _sample_market(event_id="b-blocked")}],
            "strategy_id": "orb_breakout",
            "risk_profile_id": "prop_firm_50k",
        },
    )
    assert blocked_batch.status_code == 200
    blocked_summary = BatchEvaluationResponse.model_validate(blocked_batch.json())
    assert blocked_summary.blocked_count == 1
    assert blocked_summary.approved_count == 0
    assert blocked_summary.brier_score is None
