"""Shared FastAPI dependency container and route package."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.adapters.mock_broker import MockBrokerAdapter
from backend.adapters.tradingview_webhook import TradingViewWebhookAdapter
from backend.ai.gateway import LiteLLMGateway
from backend.core.risk_engine import RiskEngine
from backend.core.schemas import AccountRiskProfile, StrategyDefinition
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
    charting: TradingViewWebhookAdapter
    risk_engine: RiskEngine
    mcp_manager: MCPClientManager
    extension_registry: ExtensionRegistry
    mcp_server: FastPathMCPServer
    strategies: dict[str, StrategyDefinition]
    risk_profiles: dict[str, AccountRiskProfile]


def get_container(request: Request) -> AppContainer:
    """Resolve the typed application container from FastAPI app state."""
    container = request.app.state.container
    if not isinstance(container, AppContainer):
        raise RuntimeError("Application container is not initialized.")
    return container
