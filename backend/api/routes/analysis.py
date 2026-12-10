"""Setup analysis, recommendation cards, HITL ticket drafting, and EOD review routes."""

from __future__ import annotations

from datetime import UTC
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from backend.adapters.base import AdapterError, CapabilityUnsupportedError
from backend.api.routes import AppContainer, get_container
from backend.core.schemas import (
    BatchEvaluationRequest,
    BatchEvaluationResponse,
    EODReviewSummary,
    MarketContextPayload,
    TradeRecommendationCard,
)
from backend.db.models import RecommendationCardRow
from backend.extensions.base import ExtensionError
from backend.mcp.server import (
    SetupLookupError,
    evaluate_and_store_setup,
    summarize_batch_cards,
)

router = APIRouter(prefix="/api", tags=["analysis"])
ContainerDep = Annotated[AppContainer, Depends(get_container)]


class EvaluateAnalysisRequest(BaseModel):
    """Request payload for direct MarketContextPayload evaluation."""

    model_config = ConfigDict(extra="forbid")

    market_context: MarketContextPayload
    strategy_id: str = "orb_breakout"
    risk_profile_id: str = "prop_firm_50k"
    scorer_extension_id: str | None = None


class EODReviewRequest(BaseModel):
    """Optional session date filter for end-of-day discipline review."""

    model_config = ConfigDict(extra="forbid")

    session_date: str | None = None


async def evaluate_and_persist_setup(
    *,
    container: AppContainer,
    market_context: MarketContextPayload,
    strategy_id: str,
    risk_profile_id: str,
    scorer_extension_id: str | None = None,
) -> TradeRecommendationCard:
    """Run AI/extension confidence scoring + deterministic Risk Engine evaluation and persist."""
    try:
        return await evaluate_and_store_setup(
            extension_registry=container.extension_registry,
            gateway=container.gateway,
            broker=container.broker,
            risk_engine=container.risk_engine,
            session_factory=container.session_factory,
            strategies=container.strategies,
            risk_profiles=container.risk_profiles,
            market_context=market_context,
            strategy_id=strategy_id,
            risk_profile_id=risk_profile_id,
            scorer_extension_id=scorer_extension_id,
        )
    except SetupLookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ExtensionError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Scorer extension '{scorer_extension_id}' failed: {exc}",
        ) from exc


@router.get("/recommendations", response_model=list[TradeRecommendationCard])
def list_recommendations(
    container: ContainerDep,
) -> list[TradeRecommendationCard]:
    """Return persisted TradeRecommendationCard items ordered newest first."""
    with container.session_factory() as session:
        rows = session.scalars(
            select(RecommendationCardRow).order_by(
                RecommendationCardRow.created_at_utc.desc()
            )
        ).all()
    return [TradeRecommendationCard.model_validate_json(row.payload_json) for row in rows]


@router.post("/analysis/evaluate", response_model=TradeRecommendationCard)
async def evaluate_analysis(
    payload: EvaluateAnalysisRequest,
    container: ContainerDep,
) -> TradeRecommendationCard:
    """Evaluate a normalized MarketContextPayload and stage a HITL recommendation card."""
    return await evaluate_and_persist_setup(
        container=container,
        market_context=payload.market_context,
        strategy_id=payload.strategy_id,
        risk_profile_id=payload.risk_profile_id,
        scorer_extension_id=payload.scorer_extension_id,
    )


@router.post("/analysis/batch", response_model=BatchEvaluationResponse)
async def batch_evaluate_analysis(
    payload: BatchEvaluationRequest,
    container: ContainerDep,
) -> BatchEvaluationResponse:
    """Batch-evaluate market setups and compute calibration Brier score when labeled."""
    cards: list[TradeRecommendationCard] = []
    for item in payload.items:
        card = await evaluate_and_persist_setup(
            container=container,
            market_context=item.market_context,
            strategy_id=payload.strategy_id,
            risk_profile_id=payload.risk_profile_id,
            scorer_extension_id=payload.scorer_extension_id,
        )
        cards.append(card)
    return summarize_batch_cards(payload, cards)


@router.post(
    "/recommendations/{card_id}/draft-ticket",
    response_model=TradeRecommendationCard,
)
def draft_non_executing_ticket(
    card_id: str,
    container: ContainerDep,
) -> TradeRecommendationCard:
    """Stage a strictly non-executing order ticket draft for an approved recommendation."""
    with container.session_factory() as session:
        row = session.get(RecommendationCardRow, card_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Recommendation card '{card_id}' not found.",
            )

        card = TradeRecommendationCard.model_validate_json(row.payload_json)
        if (
            card.action_status == "BLOCKED_BY_RISK_ENGINE"
            or card.action_status == "DISMISSED"
            or card.recommended_quantity < 1
            or card.direction == "flat_stand_aside"
            or not card.risk_check.approved
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Cannot draft ticket for card '{card_id}': "
                    f"status={card.action_status}, "
                    f"recommended_quantity={card.recommended_quantity}."
                ),
            )

        try:
            draft = container.broker.draft_order_ticket(card)
        except CapabilityUnsupportedError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except AdapterError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

        updated_card = card.model_copy(
            update={
                "order_ticket_draft": draft,
                "action_status": "DRAFTED_NON_EXECUTING",
            }
        )
        # Re-validate through Pydantic so HITL literal invariants are strictly checked.
        validated_card = TradeRecommendationCard.model_validate(
            updated_card.model_dump(mode="python")
        )

        row.action_status = validated_card.action_status
        row.payload_json = validated_card.model_dump_json()
        session.commit()

    return validated_card


@router.post("/review/eod", response_model=EODReviewSummary)
async def generate_eod_review(
    container: ContainerDep,
    payload: Annotated[EODReviewRequest | None, Body()] = None,
) -> EODReviewSummary:
    """Generate an end-of-day discipline and edge review from persisted cards."""
    session_date = payload.session_date if payload is not None else None

    with container.session_factory() as session:
        rows = session.scalars(
            select(RecommendationCardRow).order_by(
                RecommendationCardRow.created_at_utc.desc()
            )
        ).all()

    cards = [TradeRecommendationCard.model_validate_json(row.payload_json) for row in rows]
    if session_date is not None:
        cards = [
            card
            for card in cards
            if card.created_at_utc.astimezone(UTC).date().isoformat() == session_date
        ]

    return await container.gateway.generate_eod_review(cards, session_date=session_date)
