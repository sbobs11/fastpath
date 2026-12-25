"""Provider capability discovery and LiteLLM task routing endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from backend.api.routes import AppContainer, get_container
from backend.core.schemas import (
    AIProviderStatusItem,
    AIProviderTestRequest,
    AIProviderTestResponse,
    CapabilitiesManifest,
    LLMRouteConfig,
    OpenRouterModelCatalog,
)
from backend.db.models import LLMRouteRow

router = APIRouter(prefix="/api", tags=["providers"])
ContainerDep = Annotated[AppContainer, Depends(get_container)]


def _persist_all_routes(container: AppContainer) -> None:
    with container.session_factory() as session:
        for route in container.gateway.list_routes():
            session.merge(
                LLMRouteRow(
                    task_type=route.task_type,
                    payload_json=route.model_dump_json(),
                )
            )
        session.commit()


@router.get("/providers/capabilities", response_model=list[CapabilitiesManifest])
def get_provider_capabilities(
    container: ContainerDep,
) -> list[CapabilitiesManifest]:
    """Return explicit capability manifests across broker, charting, and MCP adapters."""
    manifests: list[CapabilitiesManifest] = [
        container.broker.get_capabilities(),
        container.ibkr_paper.get_capabilities(),
        container.charting.get_capabilities(),
    ]
    manifests.extend(container.mcp_manager.discover_capabilities())
    return manifests


@router.get("/providers/openrouter-models", response_model=OpenRouterModelCatalog)
async def get_openrouter_models(
    container: ContainerDep,
) -> OpenRouterModelCatalog:
    """Return live or fallback OpenRouter models split into System-1 decisions and System-2 LLMs."""
    catalog = await container.gateway.get_openrouter_model_catalog()
    if catalog.source == "live_catalog":
        _persist_all_routes(container)
    return catalog


@router.get("/providers/ai-status", response_model=list[AIProviderStatusItem])
def get_ai_provider_statuses(
    container: ContainerDep,
) -> list[AIProviderStatusItem]:
    """Return env-var readiness and cached probe results across supported AI providers."""
    return container.gateway.list_provider_statuses()


@router.post("/providers/ai-test", response_model=AIProviderTestResponse)
async def test_ai_provider_connection(
    request: AIProviderTestRequest,
    container: ContainerDep,
) -> AIProviderTestResponse:
    """Run a lightweight live or local connectivity probe without exposing secret values."""
    result = await container.gateway.probe_provider(request)
    if request.provider_id == "openrouter":
        _persist_all_routes(container)
    return result


@router.get("/routing", response_model=list[LLMRouteConfig])
def get_llm_routing(
    container: ContainerDep,
) -> list[LLMRouteConfig]:
    """List current task-scoped LiteLLM route configurations."""
    return container.gateway.list_routes()


@router.put("/routing", response_model=LLMRouteConfig)
def update_llm_routing(
    config: LLMRouteConfig,
    container: ContainerDep,
) -> LLMRouteConfig:
    """Update a task-scoped LLM route configuration and persist it to SQLite."""
    updated = container.gateway.update_route(config)
    with container.session_factory() as session:
        session.merge(
            LLMRouteRow(
                task_type=updated.task_type,
                payload_json=updated.model_dump_json(),
            )
        )
        session.commit()
    return updated
