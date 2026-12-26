"""Shared FastAPI dependency container and route package."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.adapters.ibkr_paper import IBKRPaperAdapter
from backend.adapters.mock_broker import MockBrokerAdapter
from backend.adapters.tradingview_webhook import TradingViewWebhookAdapter
from backend.ai.gateway import LiteLLMGateway
from backend.core.account_evaluator import AccountEvaluator
from backend.core.risk_engine import RiskEngine
from backend.core.schemas import (
    AccountRiskProfile,
    BridgeHeartbeatState,
    MarketDataFeedConfig,
    PortfolioRoutingPolicy,
    RuleProfile,
    StrategyDefinition,
)
from backend.core.setup_engine import SetupEngine
from backend.extensions.notifications import NotificationDispatcher
from backend.extensions.registry import ExtensionRegistry
from backend.mcp.manager import MCPClientManager
from backend.mcp.server import FastPathMCPServer


@dataclass(slots=True)
class AppContainer:
    """Shared dependency container stored on ``app.state.container``."""

    engine: Engine
    session_factory: sessionmaker[Session]
    gateway: LiteLLMGateway
    broker: MockBrokerAdapter
    ibkr_paper: IBKRPaperAdapter
    charting: TradingViewWebhookAdapter
    risk_engine: RiskEngine
    mcp_manager: MCPClientManager
    extension_registry: ExtensionRegistry
    mcp_server: FastPathMCPServer
    strategies: dict[str, StrategyDefinition]
    risk_profiles: dict[str, AccountRiskProfile]
    setup_engine: SetupEngine
    account_evaluator: AccountEvaluator
    rule_profiles: dict[str, RuleProfile]
    active_account_id: str
    notification_dispatcher: NotificationDispatcher
    routing_policy: PortfolioRoutingPolicy
    market_data_config: MarketDataFeedConfig = field(default_factory=MarketDataFeedConfig)
    bridge_state: BridgeHeartbeatState = field(default_factory=BridgeHeartbeatState)
    latest_live_evaluation: Any | None = None


def get_container(request: Request) -> AppContainer:
    """Resolve the typed application container from FastAPI app state."""
    container = request.app.state.container
    if not isinstance(container, AppContainer):
        raise RuntimeError("Application container is not initialized.")
    return container
