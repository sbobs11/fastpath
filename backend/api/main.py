"""FastAPI application factory and health endpoint for FastPath."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

import yaml
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from backend.adapters.mock_broker import MockBrokerAdapter
from backend.adapters.tradingview_webhook import TradingViewWebhookAdapter
from backend.ai.gateway import LiteLLMGateway
from backend.api.routes import AppContainer
from backend.api.routes.analysis import router as analysis_router
from backend.api.routes.extensions import router as extensions_router
from backend.api.routes.providers import router as providers_router
from backend.api.routes.strategies import router as strategies_router
from backend.api.routes.webhooks import router as webhooks_router
from backend.core.risk_engine import (
    RiskEngine,
    load_risk_profile_yaml,
    load_strategy_yaml,
)
from backend.core.schemas import (
    AccountRiskProfile,
    ExtensionManifest,
    LLMRouteConfig,
    StrategyDefinition,
)
from backend.db.models import CustomExtensionRow, CustomStrategyRow, LLMRouteRow
from backend.db.session import create_session_factory
from backend.extensions.registry import ExtensionRegistry
from backend.mcp.manager import MCPClientManager
from backend.mcp.server import FastPathMCPServer


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _load_presets(
    presets_dir: Path,
) -> tuple[dict[str, StrategyDefinition], dict[str, AccountRiskProfile]]:
    strategies: dict[str, StrategyDefinition] = {}
    risk_profiles: dict[str, AccountRiskProfile] = {}

    if not presets_dir.exists() or not presets_dir.is_dir():
        return strategies, risk_profiles

    yaml_files = sorted(
        list(presets_dir.glob("*.yaml")) + list(presets_dir.glob("*.yml"))
    )
    for path in yaml_files:
        parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(parsed, Mapping):
            continue
        if "strategy_id" in parsed:
            strategy = load_strategy_yaml(path)
            strategies[strategy.strategy_id] = strategy
        elif "profile_id" in parsed:
            profile = load_risk_profile_yaml(path)
            risk_profiles[profile.profile_id] = profile

    return strategies, risk_profiles


def create_app(
    db_url: str | None = None,
    presets_dir: Path | None = None,
    mcp_config_path: Path | None = None,
) -> FastAPI:
    """Create and configure the FastPath FastAPI application."""
    root = _repo_root()
    resolved_db_url = (
        db_url
        or os.environ.get("FASTPATH_DB_URL")
        or os.environ.get("ROCKSON_DB_URL")
        or f"sqlite:///{root / 'fastpath.db'}"
    )
    resolved_presets_dir = (
        presets_dir if presets_dir is not None else (root / "strategies" / "presets")
    )

    engine, session_factory = create_session_factory(resolved_db_url)
    gateway = LiteLLMGateway()
    broker = MockBrokerAdapter()
    charting = TradingViewWebhookAdapter()
    risk_engine = RiskEngine()
    mcp_manager = MCPClientManager(config_path=mcp_config_path)
    strategies, risk_profiles = _load_presets(resolved_presets_dir)
    extension_registry = ExtensionRegistry(
        gateway=gateway,
        broker=broker,
        charting=charting,
        mcp_manager=mcp_manager,
    )

    with session_factory() as session:
        saved_routes = session.scalars(select(LLMRouteRow)).all()
        for route_row in saved_routes:
            route = LLMRouteConfig.model_validate_json(route_row.payload_json)
            gateway.update_route(route)

        custom_rows = session.scalars(select(CustomStrategyRow)).all()
        for custom_row in custom_rows:
            if custom_row.kind == "strategy":
                strategy = StrategyDefinition.model_validate_json(custom_row.payload_json)
                strategies[strategy.strategy_id] = strategy
            elif custom_row.kind == "risk_profile":
                profile = AccountRiskProfile.model_validate_json(custom_row.payload_json)
                risk_profiles[profile.profile_id] = profile

        custom_extensions = session.scalars(select(CustomExtensionRow)).all()
        for ext_row in custom_extensions:
            manifest = ExtensionManifest.model_validate_json(ext_row.payload_json)
            extension_registry.register_external_scorer(manifest)

    mcp_server = FastPathMCPServer(
        extension_registry=extension_registry,
        gateway=gateway,
        broker=broker,
        risk_engine=risk_engine,
        session_factory=session_factory,
        strategies=strategies,
        risk_profiles=risk_profiles,
    )

    container = AppContainer(
        engine=engine,
        session_factory=session_factory,
        gateway=gateway,
        broker=broker,
        charting=charting,
        risk_engine=risk_engine,
        mcp_manager=mcp_manager,
        extension_registry=extension_registry,
        mcp_server=mcp_server,
        strategies=strategies,
        risk_profiles=risk_profiles,
    )

    application = FastAPI(
        title="FastPath API",
        description=(
            "Local-first HITL intraday chart analysis, confidence scoring, and "
            "risk-guarded non-executing ticket staging by Rockson Probabilities."
        ),
        version="0.1.0",
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.state.container = container

    @application.get("/api/health", tags=["health"])
    def health_check() -> dict[str, str]:
        return {
            "status": "ok",
            "product": "FastPath",
            "vendor": "Rockson Probabilities",
        }

    application.include_router(providers_router)
    application.include_router(strategies_router)
    application.include_router(analysis_router)
    application.include_router(webhooks_router)
    application.include_router(extensions_router)

    return application


app = create_app()
