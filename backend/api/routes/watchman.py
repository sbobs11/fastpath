"""FastAPI routes for Verdict Watchman state, RuleProfile YAML import, evaluation, and proofs."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from backend.api.routes import AppContainer, get_container
from backend.core.account_evaluator import RuleProfileSanitizationError, parse_rule_profile_yaml
from backend.core.schemas import (
    AccountState,
    ClassicPatternId,
    FuturesRootSymbol,
    OHLCVBar,
    PortfolioRoutingPolicy,
    ProvenanceRecord,
    RuleProfile,
    SetupEvaluationEnvelope,
    SetupTimeframe,
)
from backend.db.models import (
    AccountStateRow,
    ProvenanceRow,
    RuleProfileRow,
    TailoredOrderPlanRow,
    TradeSetupRow,
)

router = APIRouter(prefix="/api", tags=["watchman"])
ContainerDep = Annotated[AppContainer, Depends(get_container)]

_FIXTURES_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
_ALLOWED_FIXTURE_IDS: frozenset[str] = frozenset(
    {
        "mnq_5m_orb_clean",
        "mnq_5m_wick_trap_chop",
        "nq_5m_wide_atr_downshift",
    }
)


class WatchmanStateResponse(BaseModel):
    """Hydration payload for the Verdict Watchman Live Watch and Configure views."""

    model_config = ConfigDict(extra="forbid")

    rule_profiles: list[RuleProfile]
    active_account: AccountState
    available_fixtures: list[str]


class RuleProfileImportRequest(BaseModel):
    """YAML text submission for validating and storing a declarative RuleProfile."""

    model_config = ConfigDict(extra="forbid")

    yaml_content: str = Field(min_length=1)


class EvaluateCloseRequest(BaseModel):
    """Bar-close evaluation request accepting explicit OHLCV bars or a golden fixture_id."""

    model_config = ConfigDict(extra="forbid")

    symbol: FuturesRootSymbol = "MNQ"
    timeframe: SetupTimeframe = "5m"
    pattern_id: ClassicPatternId = "orb_15m"
    min_rvol: float = Field(default=1.3, ge=0.0)
    fixture_id: str | None = None
    slice_len: int | None = Field(default=None, ge=1, le=500)
    bars: list[OHLCVBar] | None = None
    clock_utc: datetime | None = None
    account_state: AccountState | None = None


class EvaluateCloseResponse(BaseModel):
    """Lean Verdict Watchman response returning proof_id and optional SetupEvaluationEnvelope."""

    model_config = ConfigDict(extra="forbid")

    detected: bool
    proof_id: str
    heartbeat_message: str
    envelope: SetupEvaluationEnvelope | None = None
    input_bars: list[OHLCVBar]


def _load_active_account(container: AppContainer) -> AccountState:
    with container.session_factory() as session:
        row = session.get(AccountStateRow, container.active_account_id)
        if row is not None:
            return AccountState.model_validate_json(row.payload_json)
        first = session.scalars(
            select(AccountStateRow).order_by(AccountStateRow.priority_rank)
        ).first()
        if first is not None:
            container.active_account_id = first.account_id
            return AccountState.model_validate_json(first.payload_json)
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="No active AccountState is configured.",
    )


def _load_fixture_bars(
    fixture_id: str, slice_len: int | None
) -> tuple[list[OHLCVBar], FuturesRootSymbol]:
    if fixture_id not in _ALLOWED_FIXTURE_IDS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown fixture_id '{fixture_id}'.",
        )
    fixture_path = _FIXTURES_DIR / f"{fixture_id}.json"
    if not fixture_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Fixture file '{fixture_id}.json' is missing.",
        )
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    bars = [OHLCVBar.model_validate(item) for item in payload["bars"]]
    symbol: FuturesRootSymbol = payload["symbol"]
    if slice_len is not None:
        bars = bars[:slice_len]
    elif len(bars) > 8:
        bars = bars[:8]
    return bars, symbol


@router.get("/watchman/state", response_model=WatchmanStateResponse)
def get_watchman_state(container: ContainerDep) -> WatchmanStateResponse:
    """Return all available RuleProfiles, active AccountState, and replay fixtures."""
    profiles = sorted(container.rule_profiles.values(), key=lambda p: p.profile_id)
    active = _load_active_account(container)
    return WatchmanStateResponse(
        rule_profiles=profiles,
        active_account=active,
        available_fixtures=sorted(_ALLOWED_FIXTURE_IDS),
    )


@router.put("/watchman/account", response_model=AccountState)
def update_active_account(
    payload: AccountState,
    container: ContainerDep,
) -> AccountState:
    """Validate and persist the active V1 AccountState."""
    if payload.rule_profile_id not in container.rule_profiles:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown rule_profile_id '{payload.rule_profile_id}'.",
        )
    now = datetime.now(UTC)
    with container.session_factory() as session:
        session.merge(
            AccountStateRow(
                account_id=payload.account_id,
                rule_profile_id=payload.rule_profile_id,
                account_stage=payload.account_stage,
                enabled_for_scanning=payload.enabled_for_scanning,
                priority_rank=payload.priority_rank,
                updated_at_utc=now,
                payload_json=payload.model_dump_json(),
            )
        )
        session.commit()
    container.active_account_id = payload.account_id
    return payload


@router.post("/watchman/rule-profiles/import-yaml", response_model=RuleProfile)
def import_rule_profile_yaml(
    payload: RuleProfileImportRequest,
    container: ContainerDep,
) -> RuleProfile:
    """Sanitize, validate, and persist a declarative RuleProfile YAML rulebook."""
    try:
        profile = parse_rule_profile_yaml(payload.yaml_content)
    except RuleProfileSanitizationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"RuleProfile validation failed: {exc}",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid YAML syntax: {exc}",
        ) from exc

    with container.session_factory() as session:
        session.merge(
            RuleProfileRow(
                profile_id=profile.profile_id,
                firm_name=profile.firm_name,
                platform_target=profile.platform_target,
                payload_json=profile.model_dump_json(),
            )
        )
        session.commit()

    container.rule_profiles[profile.profile_id] = profile
    return profile


@router.post("/evaluate-close", response_model=EvaluateCloseResponse)
def evaluate_bar_close(
    payload: EvaluateCloseRequest,
    container: ContainerDep,
) -> EvaluateCloseResponse:
    """Evaluate a closed intraday bar once via SetupEngine and tailor for the active account."""
    if payload.bars is not None and len(payload.bars) > 0:
        bars = payload.bars
        symbol = payload.symbol
    elif payload.fixture_id is not None:
        bars, fixture_symbol = _load_fixture_bars(payload.fixture_id, payload.slice_len)
        symbol = fixture_symbol if payload.symbol == "MNQ" else payload.symbol
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Either 'bars' or 'fixture_id' must be provided.",
        )

    clock_utc = payload.clock_utc or bars[-1].timestamp_utc
    setup, provenance = container.setup_engine.evaluate_bar_close(
        bars=bars,
        clock_utc=clock_utc,
        symbol=symbol,
        timeframe=payload.timeframe,
        pattern_id=payload.pattern_id,
        min_rvol=payload.min_rvol,
    )

    account = payload.account_state or _load_active_account(container)
    profile = container.rule_profiles.get(account.rule_profile_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown rule_profile_id '{account.rule_profile_id}'.",
        )

    envelope: SetupEvaluationEnvelope | None = None
    if setup is not None:
        envelope, traces = container.account_evaluator.evaluate_portfolio(
            setup=setup,
            accounts=[(profile, account)],
            routing_policy=PortfolioRoutingPolicy(
                mode="single_active",
                max_correlated_accounts_per_setup=1,
                enable_rotation_queue=False,
            ),
            clock_utc=payload.clock_utc,
        )
        provenance = provenance.model_copy(update={"account_evaluation_traces": traces})

    with container.session_factory() as session:
        session.merge(
            ProvenanceRow(
                proof_id=provenance.proof_id,
                created_at_utc=provenance.created_at_utc,
                symbol=provenance.symbol,
                pattern_id=provenance.pattern_id,
                tokens_spent=provenance.tokens_spent,
                payload_json=provenance.model_dump_json(),
            )
        )
        if setup is not None and envelope is not None:
            session.merge(
                TradeSetupRow(
                    setup_id=setup.setup_id,
                    proof_id=setup.proof_id,
                    evaluated_at_utc=setup.evaluated_at_utc,
                    symbol=setup.symbol,
                    timeframe=setup.timeframe,
                    pattern_id=setup.pattern_id,
                    setup_grade=setup.setup_grade,
                    payload_json=setup.model_dump_json(),
                )
            )
            for plan in envelope.account_plans:
                session.merge(
                    TailoredOrderPlanRow(
                        plan_id=plan.plan_id,
                        setup_id=plan.setup_id,
                        account_id=plan.account_id,
                        routing_decision=plan.routing_decision,
                        recommended_contracts=plan.recommended_contracts,
                        payload_json=plan.model_dump_json(),
                    )
                )
        session.commit()

    heartbeat_message = setup.thesis_summary if setup is not None else provenance.stage0_trace
    return EvaluateCloseResponse(
        detected=setup is not None,
        proof_id=provenance.proof_id,
        heartbeat_message=heartbeat_message,
        envelope=envelope,
        input_bars=bars,
    )


@router.get("/proof/{proof_id}", response_model=ProvenanceRecord)
def get_proof_record(proof_id: str, container: ContainerDep) -> ProvenanceRecord:
    """Retrieve the immutable ProvenanceRecord audit trail for a given proof_id."""
    with container.session_factory() as session:
        row = session.get(ProvenanceRow, proof_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Proof record '{proof_id}' not found.",
            )
        return ProvenanceRecord.model_validate_json(row.payload_json)
