"""FastAPI application factory and health endpoint for FastPath."""

from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import yaml
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from backend.adapters.ibkr_paper import IBKRPaperAdapter
from backend.adapters.mock_broker import MockBrokerAdapter
from backend.adapters.tradingview_webhook import TradingViewWebhookAdapter
from backend.ai.bear_critique import BearCritiqueEngine
from backend.ai.decision_engine import DecisionEngine
from backend.ai.gateway import LiteLLMGateway
from backend.api.routes import AppContainer
from backend.api.routes.analysis import router as analysis_router
from backend.api.routes.extensions import router as extensions_router
from backend.api.routes.providers import router as providers_router
from backend.api.routes.strategies import router as strategies_router
from backend.api.routes.watchman import router as watchman_router
from backend.api.routes.webhooks import router as webhooks_router
from backend.core.account_evaluator import AccountEvaluator, load_rule_profile_yaml
from backend.core.risk_engine import (
    RiskEngine,
    load_risk_profile_yaml,
    load_strategy_yaml,
)
from backend.core.schemas import (
    AccountRiskProfile,
    AccountState,
    BridgeHeartbeatState,
    ExtensionManifest,
    LLMRouteConfig,
    MarketDataFeedConfig,
    PortfolioRoutingPolicy,
    RuleProfile,
    StrategyDefinition,
)
from backend.core.setup_engine import SetupEngine
from backend.db.models import (
    AccountStateRow,
    CustomExtensionRow,
    CustomStrategyRow,
    LLMRouteRow,
    RuleProfileRow,
)
from backend.db.session import create_session_factory
from backend.extensions.notifications import NotificationDispatcher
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


def _load_rule_profiles(rule_profiles_dir: Path) -> dict[str, RuleProfile]:
    profiles: dict[str, RuleProfile] = {}
    if not rule_profiles_dir.exists() or not rule_profiles_dir.is_dir():
        return profiles
    for path in sorted(
        list(rule_profiles_dir.glob("*.yaml")) + list(rule_profiles_dir.glob("*.yml"))
    ):
        profile = load_rule_profile_yaml(path)
        profiles[profile.profile_id] = profile
    return profiles


def _default_v1_account(rule_profiles: dict[str, RuleProfile]) -> AccountState:
    default_profile_id = (
        "prop_jjsimon_50k_eval"
        if "prop_jjsimon_50k_eval" in rule_profiles
        else "prop_topstep_50k"
        if "prop_topstep_50k" in rule_profiles
        else next(iter(rule_profiles.keys()), "prop_jjsimon_50k_eval")
    )
    label = (
        rule_profiles[default_profile_id].display_name
        if default_profile_id in rule_profiles
        else "JJ Simon 50K Eval (1.5R Pass-Speed)"
    )
    return AccountState(
        account_id="acc-v1-primary",
        label=label,
        rule_profile_id=default_profile_id,
        account_stage="EVAL_FRESH",
        enabled_for_scanning=True,
        priority_rank=1,
        current_balance_usd=50000.0,
        high_water_mark_usd=50000.0,
        realized_daily_pnl_usd=0.0,
        unrealized_open_pnl_usd=0.0,
        distance_to_drawdown_floor_usd=2000.0,
        remaining_daily_loss_usd=1000.0,
        remaining_to_target_usd=3000.0,
        display_currency="USD_WITH_CAD",
        fx_usd_to_cad_display=1.38,
    )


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
    resolved_rule_profiles_dir = root / "strategies" / "rule_profiles"

    engine, session_factory = create_session_factory(resolved_db_url)
    gateway = LiteLLMGateway()
    broker = MockBrokerAdapter()
    ibkr_paper = IBKRPaperAdapter.from_env()
    charting = TradingViewWebhookAdapter()
    risk_engine = RiskEngine()
    setup_engine = SetupEngine(
        decision_engine=DecisionEngine(gateway=gateway),
        bear_critique_engine=BearCritiqueEngine(gateway=gateway),
    )
    account_evaluator = AccountEvaluator()
    notification_dispatcher = NotificationDispatcher()
    mcp_manager = MCPClientManager(config_path=mcp_config_path)
    strategies, risk_profiles = _load_presets(resolved_presets_dir)
    rule_profiles = _load_rule_profiles(resolved_rule_profiles_dir)
    extension_registry = ExtensionRegistry(
        gateway=gateway,
        broker=broker,
        charting=charting,
        mcp_manager=mcp_manager,
    )

    legacy_s1_slugs = {
        "google/gemini-2.0-flash-lite-001",
        "openai/gpt-4o-mini",
        "anthropic/claude-3.5-haiku",
    }
    legacy_s2_slugs = {
        "anthropic/claude-3.5-sonnet",
        "google/gemini-2.0-flash-001",
        "openai/gpt-4o",
    }

    active_account_id = "acc-v1-primary"
    saved_routing_policy: PortfolioRoutingPolicy | None = None
    saved_market_data_config: MarketDataFeedConfig | None = None
    initial_routing_policy = PortfolioRoutingPolicy(
        mode="single_active",
        max_correlated_accounts_per_setup=1,
        enable_rotation_queue=False,
    )
    with session_factory() as session:
        saved_routes = session.scalars(select(LLMRouteRow)).all()
        if saved_routes:
            migrated_routes = False
            for route_row in saved_routes:
                route = LLMRouteConfig.model_validate_json(route_row.payload_json)
                if (
                    route.provider == "openrouter"
                    and route.task_type == "triage"
                    and route.model_id in legacy_s1_slugs
                ):
                    route = route.model_copy(update={"model_id": "typesafe/jev-1.16"})
                    route_row.payload_json = route.model_dump_json()
                    migrated_routes = True
                elif (
                    route.provider == "openrouter"
                    and route.task_type in {"chart_vision", "eod_review"}
                    and route.model_id in legacy_s2_slugs
                ):
                    route = route.model_copy(update={"model_id": "anthropic/claude-sonnet-4.6"})
                    route_row.payload_json = route.model_dump_json()
                    migrated_routes = True
                gateway.update_route(route)
            if migrated_routes:
                session.commit()
        elif os.environ.get("OPENROUTER_API_KEY", "").strip():
            # Auto-route System 1 (decision engine) and System 2 (critique/vision LLM)
            # through OpenRouter when the server key is present and no overrides exist.
            gateway.update_route(
                LLMRouteConfig(
                    task_type="triage",
                    provider="openrouter",
                    model_id="typesafe/jev-1.16",
                    temperature=0.0,
                    max_tokens=64,
                    api_key_env_var="OPENROUTER_API_KEY",
                )
            )
            gateway.update_route(
                LLMRouteConfig(
                    task_type="chart_vision",
                    provider="openrouter",
                    model_id="anthropic/claude-sonnet-4.6",
                    temperature=0.1,
                    max_tokens=1024,
                    api_key_env_var="OPENROUTER_API_KEY",
                )
            )
            gateway.update_route(
                LLMRouteConfig(
                    task_type="eod_review",
                    provider="openrouter",
                    model_id="anthropic/claude-sonnet-4.6",
                    temperature=0.2,
                    max_tokens=1536,
                    api_key_env_var="OPENROUTER_API_KEY",
                )
            )

        custom_rows = session.scalars(select(CustomStrategyRow)).all()
        for custom_row in custom_rows:
            if custom_row.kind == "strategy":
                strategy = StrategyDefinition.model_validate_json(custom_row.payload_json)
                strategies[strategy.strategy_id] = strategy
            elif custom_row.kind == "risk_profile":
                profile = AccountRiskProfile.model_validate_json(custom_row.payload_json)
                risk_profiles[profile.profile_id] = profile
            elif custom_row.kind == "routing_policy":
                saved_routing_policy = PortfolioRoutingPolicy.model_validate_json(
                    custom_row.payload_json
                )
            elif custom_row.kind == "market_data_config":
                saved_market_data_config = MarketDataFeedConfig.model_validate_json(
                    custom_row.payload_json
                )

        custom_extensions = session.scalars(select(CustomExtensionRow)).all()
        for ext_row in custom_extensions:
            manifest = ExtensionManifest.model_validate_json(ext_row.payload_json)
            extension_registry.register_external_scorer(manifest)

        saved_rule_profiles = session.scalars(select(RuleProfileRow)).all()
        for rp_row in saved_rule_profiles:
            rp = RuleProfile.model_validate_json(rp_row.payload_json)
            rule_profiles[rp.profile_id] = rp

        existing_accounts = session.scalars(
            select(AccountStateRow).order_by(AccountStateRow.priority_rank)
        ).all()
        if existing_accounts:
            if (
                len(existing_accounts) == 1
                and existing_accounts[0].account_id == "acc-v1-primary"
                and existing_accounts[0].rule_profile_id == "prop_topstep_50k"
                and "prop_jjsimon_50k_eval" in rule_profiles
            ):
                parsed_acc = AccountState.model_validate_json(existing_accounts[0].payload_json)
                if (
                    parsed_acc.trades_taken_today == 0
                    and parsed_acc.active_position is None
                    and parsed_acc.open_positions_count == 0
                ):
                    migrated = _default_v1_account(rule_profiles)
                    existing_accounts[0].rule_profile_id = migrated.rule_profile_id
                    existing_accounts[0].account_stage = migrated.account_stage
                    existing_accounts[0].enabled_for_scanning = migrated.enabled_for_scanning
                    existing_accounts[0].priority_rank = migrated.priority_rank
                    existing_accounts[0].updated_at_utc = datetime.now(UTC)
                    existing_accounts[0].payload_json = migrated.model_dump_json()
                    session.commit()
            active_account_id = existing_accounts[0].account_id
            enabled_existing = [r for r in existing_accounts if r.enabled_for_scanning]
            if saved_routing_policy is not None:
                initial_routing_policy = saved_routing_policy
            elif len(enabled_existing) >= 2:
                initial_routing_policy = PortfolioRoutingPolicy(
                    mode="multi_account_tailored",
                    max_correlated_accounts_per_setup=2,
                    max_portfolio_dollar_risk_usd=350.0,
                    enable_rotation_queue=True,
                )
        else:
            default_acc = _default_v1_account(rule_profiles)
            active_account_id = default_acc.account_id
            session.add(
                AccountStateRow(
                    account_id=default_acc.account_id,
                    rule_profile_id=default_acc.rule_profile_id,
                    account_stage=default_acc.account_stage,
                    enabled_for_scanning=default_acc.enabled_for_scanning,
                    priority_rank=default_acc.priority_rank,
                    updated_at_utc=datetime.now(UTC),
                    payload_json=default_acc.model_dump_json(),
                )
            )
            session.commit()
            if saved_routing_policy is not None:
                initial_routing_policy = saved_routing_policy

    mcp_server = FastPathMCPServer(
        extension_registry=extension_registry,
        gateway=gateway,
        broker=broker,
        risk_engine=risk_engine,
        session_factory=session_factory,
        strategies=strategies,
        risk_profiles=risk_profiles,
    )

    initial_market_data_config = saved_market_data_config or MarketDataFeedConfig()
    initial_bridge_state = BridgeHeartbeatState(
        host=initial_market_data_config.ibkr_host,
        port=initial_market_data_config.ibkr_port,
    )

    container = AppContainer(
        engine=engine,
        session_factory=session_factory,
        gateway=gateway,
        broker=broker,
        ibkr_paper=ibkr_paper,
        charting=charting,
        risk_engine=risk_engine,
        mcp_manager=mcp_manager,
        extension_registry=extension_registry,
        mcp_server=mcp_server,
        strategies=strategies,
        risk_profiles=risk_profiles,
        setup_engine=setup_engine,
        account_evaluator=account_evaluator,
        rule_profiles=rule_profiles,
        active_account_id=active_account_id,
        notification_dispatcher=notification_dispatcher,
        routing_policy=initial_routing_policy,
        market_data_config=initial_market_data_config,
        bridge_state=initial_bridge_state,
    )

    extra_cors = [
        origin.strip()
        for origin in os.environ.get("FASTPATH_CORS_ORIGINS", "").split(",")
        if origin.strip()
    ]
    allow_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        *extra_cors,
    ]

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
        allow_origins=allow_origins,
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
    application.include_router(watchman_router)

    return application


app = create_app()

