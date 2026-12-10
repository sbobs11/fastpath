"""Extension registry, JSON Schema catalog, visualization overlay, and MCP RPC routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.api.routes import AppContainer, get_container
from backend.core.schemas import (
    ExtensionManifest,
    ExtensionPort,
    TradeRecommendationCard,
    VisualizationOverlayPayload,
)
from backend.db.models import CustomExtensionRow, RecommendationCardRow
from backend.extensions.base import ExtensionError
from backend.mcp.server import get_schemas_catalog

router = APIRouter(prefix="/api", tags=["extensions"])
ContainerDep = Annotated[AppContainer, Depends(get_container)]


class OverlayRequest(BaseModel):
    """Request payload for generating a declarative visualization overlay."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(default="MNQ", min_length=1)
    timeframe: str = Field(default="5m", min_length=1)
    card_id: str | None = None
    extension_id: str = Field(default="fastpath_payoff_band", min_length=1)


@router.get("/extensions", response_model=list[ExtensionManifest])
def list_extensions(
    container: ContainerDep,
    port: ExtensionPort | None = None,
) -> list[ExtensionManifest]:
    """List registered data, model scorer, visualization, broker, and charting manifests."""
    return container.extension_registry.list_manifests(port=port)


@router.post("/extensions/register", response_model=ExtensionManifest)
def register_extension(
    manifest: ExtensionManifest,
    container: ContainerDep,
) -> ExtensionManifest:
    """Register an external model scorer extension and persist its manifest to SQLite."""
    try:
        plugin = container.extension_registry.register_external_scorer(manifest)
    except (ExtensionError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    registered_manifest = plugin.get_manifest()
    with container.session_factory() as session:
        session.merge(
            CustomExtensionRow(
                extension_id=registered_manifest.extension_id,
                port=registered_manifest.port,
                payload_json=registered_manifest.model_dump_json(),
            )
        )
        session.commit()

    return registered_manifest


@router.get("/schemas")
def get_schema_catalog() -> dict[str, dict[str, Any]]:
    """Return JSON Schema contracts for core FastPath domain models."""
    return get_schemas_catalog()


@router.post("/visualizations/overlay", response_model=VisualizationOverlayPayload)
def build_visualization_overlay(
    payload: OverlayRequest,
    container: ContainerDep,
) -> VisualizationOverlayPayload:
    """Generate a declarative chart overlay and probability curve payload."""
    card: TradeRecommendationCard | None = None
    if payload.card_id is not None:
        with container.session_factory() as session:
            row = session.get(RecommendationCardRow, payload.card_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Recommendation card '{payload.card_id}' not found.",
            )
        card = TradeRecommendationCard.model_validate_json(row.payload_json)

    try:
        data_provider = container.extension_registry.get_data_provider("synthetic_market_feed")
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Data provider 'synthetic_market_feed' is not registered.",
        ) from exc

    try:
        visualizer = container.extension_registry.get_visualizer(payload.extension_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown visualization extension '{payload.extension_id}'.",
        ) from exc

    try:
        market = data_provider.fetch_market_context(payload.symbol, payload.timeframe)
        return visualizer.build_overlay(market, card)
    except ExtensionError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.post("/mcp/rpc")
async def invoke_mcp_rpc(
    payload: dict[str, Any],
    container: ContainerDep,
) -> Response:
    """Handle an inbound JSON-RPC 2.0 MCP request over HTTP."""
    rpc_response = await container.mcp_server.handle_rpc(payload)
    if rpc_response is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return JSONResponse(content=rpc_response)
