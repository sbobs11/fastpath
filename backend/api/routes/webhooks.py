"""Charting webhook ingestion endpoints (TradingView alert normalization)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status

from backend.adapters.base import WebhookValidationError
from backend.api.routes import AppContainer, get_container
from backend.api.routes.analysis import evaluate_and_persist_setup
from backend.core.schemas import TradeRecommendationCard

router = APIRouter(prefix="/api", tags=["webhooks"])
ContainerDep = Annotated[AppContainer, Depends(get_container)]


@router.post("/webhooks/tradingview", response_model=TradeRecommendationCard)
async def ingest_tradingview_webhook(
    raw_payload: dict[str, Any],
    container: ContainerDep,
    strategy_id: str = "orb_breakout",
    risk_profile_id: str = "prop_firm_50k",
    scorer_extension_id: str | None = None,
) -> TradeRecommendationCard:
    """Normalize a TradingView alert webhook and run AI + Risk Engine evaluation."""
    try:
        market_context = container.charting.parse_webhook(raw_payload)
    except WebhookValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return await evaluate_and_persist_setup(
        container=container,
        market_context=market_context,
        strategy_id=strategy_id,
        risk_profile_id=risk_profile_id,
        scorer_extension_id=scorer_extension_id,
    )
