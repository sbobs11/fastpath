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
)
from backend.db.models import LLMRouteRow

router = APIRouter(prefix="/api", tags=["providers"])
ContainerDep = Annotated[AppContainer, Depends(get_container)]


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
    return await container.gateway.probe_provider(request)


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
