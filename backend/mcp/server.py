"""Inbound JSON-RPC 2.0 MCP server exposing read-only analysis and HITL draft staging."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Final, Protocol, TextIO
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.adapters.base import (
    FORBIDDEN_EXECUTION_METHODS,
    AdapterError,
    BrokerAdapter,
)
from backend.ai.gateway import LiteLLMGateway
from backend.api.sanitizer import sanitize_and_export_yaml
from backend.core.risk_engine import RiskEngine
from backend.core.schemas import (
    AccountRiskProfile,
    AccountState,
    AnalyticsSummary,
    BatchEvaluationRequest,
    BatchEvaluationResponse,
    ExtensionManifest,
    ExtensionPort,
    LLMSetupAssessment,
    MarketContextPayload,
    PortableStrategyBundle,
    ProvenanceRecord,
    RecommendationStatus,
    RuleProfile,
    SetupEvaluationEnvelope,
    StrategyDefinition,
    TailoredOrderPlan,
    TradeDirection,
    TradeOutcome,
    TradeRecommendationCard,
    TradeSetup,
    VisualizationOverlayPayload,
)
from backend.db.models import RecommendationCardRow
from backend.extensions.base import ExtensionError
from backend.extensions.registry import ExtensionRegistry
from backend.mcp.manager import FORBIDDEN_MCP_TOOLS

MCP_PROTOCOL_VERSION: Final[str] = "2024-11-05"
MCP_SERVER_INFO: Final[dict[str, str]] = {
    "name": "fastpath-mcp",
    "version": "0.2.0",
}

_BANNED_LIVE_EXECUTION_TOOLS: Final[frozenset[str]] = frozenset(
    name.lower() for name in (FORBIDDEN_MCP_TOOLS | FORBIDDEN_EXECUTION_METHODS)
)

_ALLOWED_EXTENSION_PORTS: Final[frozenset[str]] = frozenset(
    {"data", "model_scorer", "visualization", "broker", "charting"}
)

_HITL_VIOLATION_MSG: Final[str] = (
    "HITL_VIOLATION: Live execution tools are permanently prohibited in FastPath."
)

_MCP_RESOURCES: Final[tuple[dict[str, str], ...]] = (
    {
        "uri": "fastpath://schemas/catalog",
        "name": "FastPath Domain Schemas",
        "description": (
            "JSON Schema catalog for core evaluation, batch, extension, and overlay models."
        ),
        "mimeType": "application/json",
    },
    {
        "uri": "fastpath://extensions/catalog",
        "name": "Registered Extension Manifests",
        "description": (
            "List of registered data providers, model scorers, visualizers, and adapters."
        ),
        "mimeType": "application/json",
    },
    {
        "uri": "fastpath://strategies/catalog",
        "name": "Strategies and Risk Profiles",
        "description": "Decoupled portable StrategyDefinition and AccountRiskProfile presets.",
        "mimeType": "application/json",
    },
    {
        "uri": "fastpath://recommendations/recent",
        "name": "Recent Recommendation Cards",
        "description": (
            "Most recent persisted TradeRecommendationCard records ordered newest first."
        ),
        "mimeType": "application/json",
    },
)


class SetupLookupError(LookupError):
    """Raised when a requested strategy, risk profile, scorer, or card is not found."""


class MCPServerContext(Protocol):
    """Structural protocol satisfied by AppContainer without circular imports."""

    @property
    def extension_registry(self) -> ExtensionRegistry: ...

    @property
    def gateway(self) -> LiteLLMGateway: ...

    @property
    def broker(self) -> BrokerAdapter: ...

    @property
    def risk_engine(self) -> RiskEngine: ...

    @property
    def session_factory(self) -> sessionmaker[Session]: ...

    @property
    def strategies(self) -> dict[str, StrategyDefinition]: ...

    @property
    def risk_profiles(self) -> dict[str, AccountRiskProfile]: ...


class _EvaluateToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    market_context: MarketContextPayload
    strategy_id: str = Field(default="orb_breakout", min_length=1)
    risk_profile_id: str = Field(default="prop_firm_50k", min_length=1)
    scorer_extension_id: str | None = None


class _RiskCheckToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_price: float = Field(gt=0.0)
    stop_loss_price: float = Field(gt=0.0)
    take_profit_targets: list[float] = Field(min_length=1)
    direction: TradeDirection
    risk_profile_id: str = Field(default="prop_firm_50k", min_length=1)
    point_value_usd: float = Field(default=1.0, gt=0.0)


class _OverlayToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1)
    timeframe: str = Field(default="5m", min_length=1)
    card_id: str | None = None
    extension_id: str = Field(default="fastpath_payoff_band", min_length=1)


class _TicketDraftToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card_id: str = Field(min_length=1)


class _ExportStrategyToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy_id: str = Field(min_length=1)
    risk_profile_id: str | None = None


def get_schemas_catalog() -> dict[str, dict[str, Any]]:
    """Return canonical JSON Schema definitions for core FastPath contracts."""
    return {
        "MarketContextPayload": MarketContextPayload.model_json_schema(),
        "LLMSetupAssessment": LLMSetupAssessment.model_json_schema(),
        "TradeRecommendationCard": TradeRecommendationCard.model_json_schema(),
        "ExtensionManifest": ExtensionManifest.model_json_schema(),
        "VisualizationOverlayPayload": VisualizationOverlayPayload.model_json_schema(),
        "BatchEvaluationRequest": BatchEvaluationRequest.model_json_schema(),
        "BatchEvaluationResponse": BatchEvaluationResponse.model_json_schema(),
        "PortableStrategyBundle": PortableStrategyBundle.model_json_schema(),
        "TradeSetup": TradeSetup.model_json_schema(),
        "RuleProfile": RuleProfile.model_json_schema(),
        "AccountState": AccountState.model_json_schema(),
        "TailoredOrderPlan": TailoredOrderPlan.model_json_schema(),
        "SetupEvaluationEnvelope": SetupEvaluationEnvelope.model_json_schema(),
        "ProvenanceRecord": ProvenanceRecord.model_json_schema(),
        "TradeOutcome": TradeOutcome.model_json_schema(),
        "AnalyticsSummary": AnalyticsSummary.model_json_schema(),
    }


async def evaluate_and_store_setup(
    *,
    extension_registry: ExtensionRegistry,
    gateway: LiteLLMGateway,
    broker: BrokerAdapter,
    risk_engine: RiskEngine,
    session_factory: sessionmaker[Session],
    strategies: Mapping[str, StrategyDefinition],
    risk_profiles: Mapping[str, AccountRiskProfile],
    market_context: MarketContextPayload,
    strategy_id: str,
    risk_profile_id: str,
    scorer_extension_id: str | None = None,
) -> TradeRecommendationCard:
    """Evaluate a market setup with LiteLLM or an extension scorer and persist the HITL card."""
    strategy = strategies.get(strategy_id)
    if strategy is None:
        raise SetupLookupError(f"Unknown strategy_id '{strategy_id}'.")

    risk_profile = risk_profiles.get(risk_profile_id)
    if risk_profile is None:
        raise SetupLookupError(f"Unknown risk_profile_id '{risk_profile_id}'.")

    if scorer_extension_id is not None and scorer_extension_id != "litellm_gateway":
        try:
            scorer = extension_registry.get_model_scorer(scorer_extension_id)
        except KeyError as exc:
            raise SetupLookupError(
                f"Unknown scorer_extension_id '{scorer_extension_id}'."
            ) from exc
        assessment = await scorer.score_setup(market_context, strategy)
        llm_route_used = f"extension/{scorer.get_manifest().extension_id}"
    else:
        assessment, llm_route_used = await gateway.assess_setup(market_context, strategy)

    account = broker.get_account_snapshot()
    risk_check = risk_engine.evaluate_trade(
        profile=risk_profile,
        account=account,
        entry_price=assessment.entry_price,
        stop_loss_price=assessment.stop_loss_price,
        take_profit_targets=assessment.take_profit_targets,
        direction=assessment.direction,
        point_value_usd=market_context.point_value_usd,
    )

    if not risk_check.approved:
        action_status: RecommendationStatus = "BLOCKED_BY_RISK_ENGINE"
        recommended_quantity = 0
        dollar_risk_usd = 0.0
    else:
        action_status = "PENDING_HUMAN_REVIEW"
        recommended_quantity = risk_check.recommended_quantity
        dollar_risk_usd = risk_check.dollar_risk_usd

    card = TradeRecommendationCard(
        card_id=f"card-{uuid4().hex[:12]}",
        created_at_utc=datetime.now(UTC),
        symbol=market_context.symbol,
        strategy_id=strategy.strategy_id,
        risk_profile_id=risk_profile.profile_id,
        direction=assessment.direction,
        action_status=action_status,
        hitl_locked=True,
        entry_price=assessment.entry_price,
        stop_loss_price=assessment.stop_loss_price,
        take_profit_targets=assessment.take_profit_targets,
        reward_to_risk=risk_check.reward_to_risk,
        recommended_quantity=recommended_quantity,
        dollar_risk_usd=dollar_risk_usd,
        confidence_score=assessment.confidence_score,
        thesis_summary=assessment.thesis_summary,
        invalidation_reason=assessment.invalidation_reason,
        risk_check=risk_check,
        order_ticket_draft=None,
        llm_route_used=llm_route_used,
    )

    with session_factory() as session:
        session.add(
            RecommendationCardRow(
                card_id=card.card_id,
                created_at_utc=card.created_at_utc,
                symbol=card.symbol,
                strategy_id=card.strategy_id,
                risk_profile_id=card.risk_profile_id,
                action_status=card.action_status,
                payload_json=card.model_dump_json(),
            )
        )
        session.commit()

    return card


def summarize_batch_cards(
    request: BatchEvaluationRequest,
    cards: list[TradeRecommendationCard],
) -> BatchEvaluationResponse:
    """Compute aggregate counts, mean confidence score, and Brier calibration score."""
    total_evaluated = len(cards)
    approved_count = sum(1 for card in cards if card.risk_check.approved)
    blocked_count = sum(1 for card in cards if card.action_status == "BLOCKED_BY_RISK_ENGINE")
    mean_confidence_score = (
        round(sum(card.confidence_score for card in cards) / total_evaluated, 6)
        if total_evaluated > 0
        else 0.0
    )

    calibration_pairs = [
        (card.confidence_score, 1.0 if item.realized_outcome == "win" else 0.0)
        for item, card in zip(request.items, cards, strict=True)
        if item.realized_outcome is not None
    ]
    brier_score = (
        round(
            sum((prob - outcome) ** 2 for prob, outcome in calibration_pairs)
            / len(calibration_pairs),
            6,
        )
        if calibration_pairs
        else None
    )

    unique_routes = {card.llm_route_used for card in cards}
    if len(unique_routes) == 1:
        scorer_used = cards[0].llm_route_used
    elif request.scorer_extension_id:
        scorer_used = request.scorer_extension_id
    else:
        scorer_used = "litellm_gateway"

    return BatchEvaluationResponse(
        total_evaluated=total_evaluated,
        approved_count=approved_count,
        blocked_count=blocked_count,
        mean_confidence_score=mean_confidence_score,
        brier_score=brier_score,
        scorer_used=scorer_used,
        cards=cards,
    )


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, *, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def _mcp_tool_output(payload: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload)}],
        "structuredContent": payload,
        "isError": is_error,
    }


def _build_tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "name": "list_extensions",
            "description": (
                "List registered FastPath data, model_scorer, visualization, "
                "broker, and charting extension manifests."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "port": {
                        "type": "string",
                        "enum": ["data", "model_scorer", "visualization", "broker", "charting"],
                        "description": "Optional extension port filter.",
                    },
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "list_strategies_and_risk_profiles",
            "description": (
                "List available portable StrategyDefinition presets and decoupled "
                "AccountRiskProfile guardrails."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
        {
            "name": "evaluate_market_setup",
            "description": (
                "Evaluate a MarketContextPayload against a strategy and risk profile, "
                "staging a strictly HITL-locked TradeRecommendationCard."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "market_context": MarketContextPayload.model_json_schema(),
                    "strategy_id": {
                        "type": "string",
                        "minLength": 1,
                        "default": "orb_breakout",
                    },
                    "risk_profile_id": {
                        "type": "string",
                        "minLength": 1,
                        "default": "prop_firm_50k",
                    },
                    "scorer_extension_id": {
                        "type": ["string", "null"],
                        "description": "Optional ModelScorerPlugin extension_id.",
                    },
                },
                "required": ["market_context", "strategy_id", "risk_profile_id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "batch_evaluate_setups",
            "description": (
                "Evaluate a batch of setups for ML calibration and replay, computing "
                "mean confidence score and optional Brier score."
            ),
            "inputSchema": BatchEvaluationRequest.model_json_schema(),
        },
        {
            "name": "check_risk_guardrails",
            "description": (
                "Run deterministic position sizing and personal/prop-firm circuit breaker "
                "checks against the current read-only account snapshot."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "entry_price": {"type": "number", "exclusiveMinimum": 0},
                    "stop_loss_price": {"type": "number", "exclusiveMinimum": 0},
                    "take_profit_targets": {
                        "type": "array",
                        "items": {"type": "number", "exclusiveMinimum": 0},
                        "minItems": 1,
                    },
                    "direction": {
                        "type": "string",
                        "enum": ["long", "short", "flat_stand_aside"],
                    },
                    "risk_profile_id": {
                        "type": "string",
                        "minLength": 1,
                        "default": "prop_firm_50k",
                    },
                    "point_value_usd": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "default": 1.0,
                    },
                },
                "required": [
                    "entry_price",
                    "stop_loss_price",
                    "take_profit_targets",
                    "direction",
                    "risk_profile_id",
                    "point_value_usd",
                ],
                "additionalProperties": False,
            },
        },
        {
            "name": "generate_visualization_overlay",
            "description": (
                "Build declarative chart overlay series and probability bands using a "
                "registered VisualizationPlugin."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "minLength": 1},
                    "timeframe": {"type": "string", "minLength": 1, "default": "5m"},
                    "card_id": {"type": ["string", "null"]},
                    "extension_id": {
                        "type": "string",
                        "minLength": 1,
                        "default": "fastpath_payoff_band",
                    },
                },
                "required": ["symbol", "timeframe"],
                "additionalProperties": False,
            },
        },
        {
            "name": "stage_non_executing_ticket",
            "description": (
                "Stage a strictly NON_EXECUTING_DRAFT order ticket (auto_execute=False) "
                "for manual human confirmation."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string", "minLength": 1},
                },
                "required": ["card_id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "export_sanitized_strategy",
            "description": (
                "Export a credential-free PortableStrategyBundle YAML scrubbed of "
                "secrets, account IDs, and equity balances."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "strategy_id": {"type": "string", "minLength": 1},
                    "risk_profile_id": {"type": ["string", "null"]},
                },
                "required": ["strategy_id"],
                "additionalProperties": False,
            },
        },
    ]


class FastPathMCPServer:
    """Inbound JSON-RPC 2.0 MCP server strictly enforcing HITL non-execution safety."""

    def __init__(
        self,
        *,
        container: MCPServerContext | None = None,
        extension_registry: ExtensionRegistry | None = None,
        gateway: LiteLLMGateway | None = None,
        broker: BrokerAdapter | None = None,
        risk_engine: RiskEngine | None = None,
        session_factory: sessionmaker[Session] | None = None,
        strategies: dict[str, StrategyDefinition] | None = None,
        risk_profiles: dict[str, AccountRiskProfile] | None = None,
    ) -> None:
        resolved_registry = (
            extension_registry
            if extension_registry is not None
            else (container.extension_registry if container is not None else None)
        )
        resolved_gateway = (
            gateway
            if gateway is not None
            else (container.gateway if container is not None else None)
        )
        resolved_broker = (
            broker
            if broker is not None
            else (container.broker if container is not None else None)
        )
        resolved_risk_engine = (
            risk_engine
            if risk_engine is not None
            else (container.risk_engine if container is not None else None)
        )
        resolved_session_factory = (
            session_factory
            if session_factory is not None
            else (container.session_factory if container is not None else None)
        )
        resolved_strategies = (
            strategies
            if strategies is not None
            else (container.strategies if container is not None else None)
        )
        resolved_risk_profiles = (
            risk_profiles
            if risk_profiles is not None
            else (container.risk_profiles if container is not None else None)
        )

        if (
            resolved_registry is None
            or resolved_gateway is None
            or resolved_broker is None
            or resolved_risk_engine is None
            or resolved_session_factory is None
            or resolved_strategies is None
            or resolved_risk_profiles is None
        ):
            raise ValueError(
                "FastPathMCPServer requires either 'container' or all explicit runtime "
                "dependencies."
            )

        self._extension_registry: ExtensionRegistry = resolved_registry
        self._gateway: LiteLLMGateway = resolved_gateway
        self._broker: BrokerAdapter = resolved_broker
        self._risk_engine: RiskEngine = resolved_risk_engine
        self._session_factory: sessionmaker[Session] = resolved_session_factory
        self._strategies: dict[str, StrategyDefinition] = resolved_strategies
        self._risk_profiles: dict[str, AccountRiskProfile] = resolved_risk_profiles
        self._tools: list[dict[str, Any]] = _build_tool_definitions()

    async def handle_rpc(self, request_payload: Mapping[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 MCP request; return None for notifications."""
        method = request_payload.get("method")
        if method == "notifications/initialized" or "id" not in request_payload:
            return None

        req_id = request_payload.get("id")
        jsonrpc_version = request_payload.get("jsonrpc", "2.0")
        if jsonrpc_version != "2.0" or not isinstance(method, str) or not method.strip():
            return _jsonrpc_error(
                req_id,
                code=-32600,
                message="Invalid Request: expected JSON-RPC 2.0 object with string 'method'.",
            )

        raw_params = request_payload.get("params")
        if raw_params is None:
            params: Mapping[str, Any] = {}
        elif isinstance(raw_params, Mapping):
            params = raw_params
        else:
            return _jsonrpc_error(
                req_id,
                code=-32602,
                message="Invalid params: 'params' must be a JSON object.",
            )

        if method == "initialize":
            return _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": dict(MCP_SERVER_INFO),
                },
            )

        if method == "ping":
            return _jsonrpc_result(req_id, {})

        if method == "tools/list":
            return _jsonrpc_result(req_id, {"tools": self._tools})

        if method == "tools/call":
            return await self._handle_tool_call(req_id, params)

        if method == "resources/list":
            return _jsonrpc_result(req_id, {"resources": list(_MCP_RESOURCES)})

        if method == "resources/read":
            return self._handle_resource_read(req_id, params)

        return _jsonrpc_error(
            req_id,
            code=-32601,
            message=f"Method not found: '{method}'.",
        )

    async def serve_stdio(
        self,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
    ) -> None:
        """Serve line-delimited JSON-RPC 2.0 MCP messages over stdio."""
        in_stream = stdin if stdin is not None else sys.stdin
        out_stream = stdout if stdout is not None else sys.stdout

        while True:
            raw_line = in_stream.readline()
            if raw_line == "":
                break
            line = raw_line.strip()
            if not line:
                continue

            try:
                parsed = json.loads(line)
            except json.JSONDecodeError as exc:
                err_resp = _jsonrpc_error(None, code=-32700, message=f"Parse error: {exc}")
                out_stream.write(json.dumps(err_resp, separators=(",", ":")) + "\n")
                out_stream.flush()
                continue

            if not isinstance(parsed, Mapping):
                err_resp = _jsonrpc_error(
                    None,
                    code=-32600,
                    message="Invalid Request: line payload must be a JSON object.",
                )
                out_stream.write(json.dumps(err_resp, separators=(",", ":")) + "\n")
                out_stream.flush()
                continue

            response = await self.handle_rpc(parsed)
            if response is not None:
                out_stream.write(json.dumps(response, separators=(",", ":")) + "\n")
                out_stream.flush()

    async def _handle_tool_call(
        self,
        req_id: Any,
        params: Mapping[str, Any],
    ) -> dict[str, Any]:
        raw_name = params.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            return _jsonrpc_error(
                req_id,
                code=-32602,
                message="Invalid params: 'name' must be a non-empty string.",
            )

        tool_name = raw_name.strip()
        if tool_name.lower() in _BANNED_LIVE_EXECUTION_TOOLS:
            return _jsonrpc_error(
                req_id,
                code=-32601,
                message=_HITL_VIOLATION_MSG,
            )

        raw_arguments = params.get("arguments")
        if raw_arguments is None:
            arguments: Mapping[str, Any] = {}
        elif isinstance(raw_arguments, Mapping):
            arguments = raw_arguments
        else:
            return _jsonrpc_error(
                req_id,
                code=-32602,
                message="Invalid params: 'arguments' must be a JSON object.",
            )

        known_tools = {
            "list_extensions",
            "list_strategies_and_risk_profiles",
            "evaluate_market_setup",
            "batch_evaluate_setups",
            "check_risk_guardrails",
            "generate_visualization_overlay",
            "stage_non_executing_ticket",
            "export_sanitized_strategy",
        }
        if tool_name not in known_tools:
            return _jsonrpc_error(
                req_id,
                code=-32601,
                message=f"Unknown MCP tool '{tool_name}'.",
            )

        try:
            structured = await self._execute_tool(tool_name, arguments)
        except (
            ValidationError,
            SetupLookupError,
            ExtensionError,
            AdapterError,
            ValueError,
            KeyError,
        ) as exc:
            return _jsonrpc_result(
                req_id,
                _mcp_tool_output({"error": str(exc)}, is_error=True),
            )

        return _jsonrpc_result(req_id, _mcp_tool_output(structured, is_error=False))

    async def _execute_tool(
        self,
        tool_name: str,
        arguments: Mapping[str, Any],
    ) -> dict[str, Any]:
        if tool_name == "list_extensions":
            port_raw = arguments.get("port")
            port: ExtensionPort | None = None
            if port_raw is not None:
                if not isinstance(port_raw, str) or port_raw not in _ALLOWED_EXTENSION_PORTS:
                    raise ValueError(f"Unsupported extension port: {port_raw!r}")
                port = port_raw  # type: ignore[assignment]
            manifests = self._extension_registry.list_manifests(port=port)
            return {
                "extensions": [manifest.model_dump(mode="json") for manifest in manifests],
            }

        if tool_name == "list_strategies_and_risk_profiles":
            strategies = sorted(self._strategies.values(), key=lambda item: item.strategy_id)
            risk_profiles = sorted(
                self._risk_profiles.values(), key=lambda item: item.profile_id
            )
            return {
                "strategies": [item.model_dump(mode="json") for item in strategies],
                "risk_profiles": [item.model_dump(mode="json") for item in risk_profiles],
            }

        if tool_name == "evaluate_market_setup":
            parsed_eval = _EvaluateToolArgs.model_validate(arguments)
            card = await evaluate_and_store_setup(
                extension_registry=self._extension_registry,
                gateway=self._gateway,
                broker=self._broker,
                risk_engine=self._risk_engine,
                session_factory=self._session_factory,
                strategies=self._strategies,
                risk_profiles=self._risk_profiles,
                market_context=parsed_eval.market_context,
                strategy_id=parsed_eval.strategy_id,
                risk_profile_id=parsed_eval.risk_profile_id,
                scorer_extension_id=parsed_eval.scorer_extension_id,
            )
            return card.model_dump(mode="json")

        if tool_name == "batch_evaluate_setups":
            batch_req = BatchEvaluationRequest.model_validate(arguments)
            cards: list[TradeRecommendationCard] = []
            for item in batch_req.items:
                card = await evaluate_and_store_setup(
                    extension_registry=self._extension_registry,
                    gateway=self._gateway,
                    broker=self._broker,
                    risk_engine=self._risk_engine,
                    session_factory=self._session_factory,
                    strategies=self._strategies,
                    risk_profiles=self._risk_profiles,
                    market_context=item.market_context,
                    strategy_id=batch_req.strategy_id,
                    risk_profile_id=batch_req.risk_profile_id,
                    scorer_extension_id=batch_req.scorer_extension_id,
                )
                cards.append(card)
            batch_resp = summarize_batch_cards(batch_req, cards)
            return batch_resp.model_dump(mode="json")

        if tool_name == "check_risk_guardrails":
            parsed_risk = _RiskCheckToolArgs.model_validate(arguments)
            profile = self._risk_profiles.get(parsed_risk.risk_profile_id)
            if profile is None:
                raise SetupLookupError(
                    f"Unknown risk_profile_id '{parsed_risk.risk_profile_id}'."
                )
            account = self._broker.get_account_snapshot()
            risk_result = self._risk_engine.evaluate_trade(
                profile=profile,
                account=account,
                entry_price=parsed_risk.entry_price,
                stop_loss_price=parsed_risk.stop_loss_price,
                take_profit_targets=parsed_risk.take_profit_targets,
                direction=parsed_risk.direction,
                point_value_usd=parsed_risk.point_value_usd,
            )
            return risk_result.model_dump(mode="json")

        if tool_name == "generate_visualization_overlay":
            parsed_overlay = _OverlayToolArgs.model_validate(arguments)
            overlay_card: TradeRecommendationCard | None = None
            if parsed_overlay.card_id is not None:
                with self._session_factory() as session:
                    row = session.get(RecommendationCardRow, parsed_overlay.card_id)
                if row is None:
                    raise SetupLookupError(
                        f"Recommendation card '{parsed_overlay.card_id}' not found."
                    )
                overlay_card = TradeRecommendationCard.model_validate_json(row.payload_json)

            data_provider = self._extension_registry.get_data_provider("synthetic_market_feed")
            market = data_provider.fetch_market_context(
                parsed_overlay.symbol,
                parsed_overlay.timeframe,
            )
            visualizer = self._extension_registry.get_visualizer(parsed_overlay.extension_id)
            overlay = visualizer.build_overlay(market, overlay_card)
            return overlay.model_dump(mode="json")

        if tool_name == "stage_non_executing_ticket":
            parsed_ticket = _TicketDraftToolArgs.model_validate(arguments)
            with self._session_factory() as session:
                row = session.get(RecommendationCardRow, parsed_ticket.card_id)
                if row is None:
                    raise SetupLookupError(
                        f"Recommendation card '{parsed_ticket.card_id}' not found."
                    )
                existing_card = TradeRecommendationCard.model_validate_json(row.payload_json)
                if (
                    existing_card.action_status == "BLOCKED_BY_RISK_ENGINE"
                    or existing_card.action_status == "DISMISSED"
                    or existing_card.recommended_quantity < 1
                    or existing_card.direction == "flat_stand_aside"
                    or not existing_card.risk_check.approved
                    or existing_card.risk_check.circuit_breaker_triggered
                ):
                    raise AdapterError(
                        f"Cannot draft ticket for card '{existing_card.card_id}': "
                        f"status={existing_card.action_status}, "
                        f"recommended_quantity={existing_card.recommended_quantity}."
                    )

                draft = self._broker.draft_order_ticket(existing_card)
                updated_card = existing_card.model_copy(
                    update={
                        "order_ticket_draft": draft,
                        "action_status": "DRAFTED_NON_EXECUTING",
                    }
                )
                validated_card = TradeRecommendationCard.model_validate(
                    updated_card.model_dump(mode="python")
                )
                row.action_status = validated_card.action_status
                row.payload_json = validated_card.model_dump_json()
                session.commit()
            return validated_card.model_dump(mode="json")

        if tool_name == "export_sanitized_strategy":
            parsed_export = _ExportStrategyToolArgs.model_validate(arguments)

            def _lookup_strategy(strategy_id: str) -> StrategyDefinition:
                found = self._strategies.get(strategy_id)
                if found is None:
                    raise SetupLookupError(f"Strategy '{strategy_id}' not found.")
                return found

            def _lookup_profile(profile_id: str) -> AccountRiskProfile:
                found = self._risk_profiles.get(profile_id)
                if found is None:
                    raise SetupLookupError(f"Risk profile '{profile_id}' not found.")
                return found

            export_payload: dict[str, Any] = {"strategy_id": parsed_export.strategy_id}
            if parsed_export.risk_profile_id is not None:
                export_payload["risk_profile_id"] = parsed_export.risk_profile_id

            export_result = sanitize_and_export_yaml(
                export_payload,
                strategy_lookup=_lookup_strategy,
                profile_lookup=_lookup_profile,
            )
            return export_result.model_dump(mode="json")

        raise ValueError(f"Unsupported tool '{tool_name}'.")

    def _handle_resource_read(
        self,
        req_id: Any,
        params: Mapping[str, Any],
    ) -> dict[str, Any]:
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri.strip():
            return _jsonrpc_error(
                req_id,
                code=-32602,
                message="Invalid params: 'uri' must be a non-empty string.",
            )

        normalized_uri = uri.strip()
        payload: Any
        if normalized_uri == "fastpath://schemas/catalog":
            payload = get_schemas_catalog()
        elif normalized_uri == "fastpath://extensions/catalog":
            payload = [
                manifest.model_dump(mode="json")
                for manifest in self._extension_registry.list_manifests()
            ]
        elif normalized_uri == "fastpath://strategies/catalog":
            payload = {
                "strategies": [
                    item.model_dump(mode="json")
                    for item in sorted(
                        self._strategies.values(), key=lambda s: s.strategy_id
                    )
                ],
                "risk_profiles": [
                    item.model_dump(mode="json")
                    for item in sorted(
                        self._risk_profiles.values(), key=lambda p: p.profile_id
                    )
                ],
            }
        elif normalized_uri == "fastpath://recommendations/recent":
            with self._session_factory() as session:
                rows = session.scalars(
                    select(RecommendationCardRow)
                    .order_by(RecommendationCardRow.created_at_utc.desc())
                    .limit(50)
                ).all()
            payload = [
                TradeRecommendationCard.model_validate_json(row.payload_json).model_dump(
                    mode="json"
                )
                for row in rows
            ]
        else:
            return _jsonrpc_error(
                req_id,
                code=-32002,
                message=f"Resource not found: '{normalized_uri}'.",
            )

        return _jsonrpc_result(
            req_id,
            {
                "contents": [
                    {
                        "uri": normalized_uri,
                        "mimeType": "application/json",
                        "text": json.dumps(payload),
                    }
                ]
            },
        )
