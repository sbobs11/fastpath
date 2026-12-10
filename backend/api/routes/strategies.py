"""Strategy catalog, sanitized YAML export, and portable bundle import endpoints."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.api.routes import AppContainer, get_container
from backend.api.sanitizer import ExportResult, sanitize_and_export_yaml
from backend.core.schemas import (
    AccountRiskProfile,
    PortableStrategyBundle,
    StrategyDefinition,
)
from backend.db.models import CustomStrategyRow

router = APIRouter(prefix="/api", tags=["strategies"])
ContainerDep = Annotated[AppContainer, Depends(get_container)]


class StrategiesCatalogResponse(BaseModel):
    """Catalog of decoupled strategies and account risk guardrail profiles."""

    model_config = ConfigDict(extra="forbid")

    strategies: list[StrategyDefinition]
    risk_profiles: list[AccountRiskProfile]


class StrategyImportRequest(BaseModel):
    """Request payload for importing a sanitized YAML strategy bundle."""

    model_config = ConfigDict(extra="forbid")

    yaml_content: str = Field(min_length=1)


@router.get("/strategies", response_model=StrategiesCatalogResponse)
def list_strategies_catalog(
    container: ContainerDep,
) -> StrategiesCatalogResponse:
    """Return all available strategies and account risk profiles."""
    strategies = sorted(container.strategies.values(), key=lambda item: item.strategy_id)
    risk_profiles = sorted(container.risk_profiles.values(), key=lambda item: item.profile_id)
    return StrategiesCatalogResponse(strategies=strategies, risk_profiles=risk_profiles)


@router.post("/strategies/export", response_model=ExportResult)
def export_sanitized_strategy(
    raw_payload: dict[str, Any],
    container: ContainerDep,
) -> ExportResult:
    """Scrub secrets/account fields and export an allowlisted PortableStrategyBundle YAML."""

    def _lookup_strategy(strategy_id: str) -> StrategyDefinition:
        found = container.strategies.get(strategy_id)
        if found is None:
            raise KeyError(f"Strategy '{strategy_id}' not found.")
        return found

    def _lookup_profile(profile_id: str) -> AccountRiskProfile:
        found = container.risk_profiles.get(profile_id)
        if found is None:
            raise KeyError(f"Risk profile '{profile_id}' not found.")
        return found

    try:
        return sanitize_and_export_yaml(
            raw_payload,
            strategy_lookup=_lookup_strategy,
            profile_lookup=_lookup_profile,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@router.post("/strategies/import", response_model=PortableStrategyBundle)
def import_portable_strategy(
    payload: StrategyImportRequest,
    container: ContainerDep,
) -> PortableStrategyBundle:
    """Parse and validate a portable YAML strategy bundle and persist to SQLite."""
    try:
        parsed = yaml.safe_load(payload.yaml_content)
    except yaml.YAMLError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid YAML syntax: {exc}",
        ) from exc

    if not isinstance(parsed, Mapping):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Imported YAML must parse to a mapping object.",
        )

    try:
        bundle = PortableStrategyBundle.model_validate(parsed)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Strategy bundle validation failed: {exc}",
        ) from exc

    with container.session_factory() as session:
        session.merge(
            CustomStrategyRow(
                item_id=bundle.strategy.strategy_id,
                kind="strategy",
                payload_json=bundle.strategy.model_dump_json(),
            )
        )
        if bundle.risk_profile is not None:
            session.merge(
                CustomStrategyRow(
                    item_id=bundle.risk_profile.profile_id,
                    kind="risk_profile",
                    payload_json=bundle.risk_profile.model_dump_json(),
                )
            )
        session.commit()

    container.strategies[bundle.strategy.strategy_id] = bundle.strategy
    if bundle.risk_profile is not None:
        container.risk_profiles[bundle.risk_profile.profile_id] = bundle.risk_profile

    return bundle
