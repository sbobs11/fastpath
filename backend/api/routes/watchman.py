"""FastAPI routes for Verdict Watchman state, RuleProfile YAML import, evaluation, and proofs."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from backend.adapters.base import (
    AdapterError,
    CapabilityUnsupportedError,
    HITLViolationError,
)
from backend.adapters.ibkr_paper import mask_account_id
from backend.api.routes import AppContainer, get_container
from backend.core.account_evaluator import RuleProfileSanitizationError, parse_rule_profile_yaml
from backend.core.analytics import compute_analytics_summary, outcomes_to_csv
from backend.core.schemas import (
    AccountState,
    AnalyticsSummary,
    ClassicPatternId,
    ConnectionState,
    FuturesRootSymbol,
    OHLCVBar,
    OrderTicketDraft,
    PortfolioRoutingPolicy,
    ProvenanceRecord,
    RuleProfile,
    SetupEvaluationEnvelope,
    SetupGrade,
    SetupTimeframe,
    TailoredOrderPlan,
    TradeDirection,
    TradeOutcome,
    TradeOutcomeStatus,
)
from backend.db.models import (
    AccountStateRow,
    ProvenanceRow,
    RuleProfileRow,
    TailoredOrderPlanRow,
    TradeOutcomeRow,
    TradeSetupRow,
)
from backend.extensions.notifications import NotificationPolicy

router = APIRouter(prefix="/api", tags=["watchman"])
ContainerDep = Annotated[AppContainer, Depends(get_container)]

_FIXTURES_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
_ALLOWED_FIXTURE_IDS: frozenset[str] = frozenset(
    {
        "mnq_5m_orb_clean",
        "mnq_5m_wick_trap_chop",
        "nq_5m_wide_atr_downshift",
        "mnq_5m_vwap_reclaim",
        "mnq_5m_bull_flag",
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
    min_rvol: float | None = Field(default=None, ge=0.0)
    min_grade: SetupGrade = "A"
    slack_enabled: bool = False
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
    alert_dispatched: bool = False
    alert_preview: str | None = None


class RecordOutcomeRequest(BaseModel):
    """Request DTO to persist a realized trade outcome and update active AccountState."""

    model_config = ConfigDict(extra="forbid")

    account_id: str = Field(min_length=1)
    setup_id: str = Field(min_length=1)
    plan_id: str = Field(min_length=1)
    proof_id: str = Field(min_length=1)
    symbol: FuturesRootSymbol
    execution_symbol: FuturesRootSymbol
    pattern_id: ClassicPatternId
    setup_grade: SetupGrade
    predicted_probability: float = Field(ge=0.0, le=1.0)
    status: TradeOutcomeStatus
    contracts: int = Field(ge=0)
    planned_entry_price: float = Field(gt=0.0)
    actual_fill_price: float | None = Field(default=None, gt=0.0)
    actual_exit_price: float | None = Field(default=None, gt=0.0)
    slippage_ticks: float = 0.0
    fees_usd: float = Field(default=0.0, ge=0.0)
    realized_pnl_usd: float = 0.0
    realized_r_multiple: float = 0.0
    adherence_tags: list[str] = Field(default_factory=list)
    notes: str | None = None
    broker_execution_id: str | None = None


class IBKRStatusResponse(BaseModel):
    """Non-sensitive connection and HITL capability status for local IBKR Paper TWS."""

    model_config = ConfigDict(extra="forbid")

    connected: bool
    connection_state: ConnectionState
    account_id_masked: str
    host: str
    port: int
    can_stage_untransmitted: bool
    notes: str | None = None


class StageIBKRPlanRequest(BaseModel):
    """Request to stage an untransmitted (transmit=False) bracket in IBKR Paper TWS."""

    model_config = ConfigDict(extra="forbid")

    plan: TailoredOrderPlan
    direction: TradeDirection
    front_month_code: str | None = None


class PollIBKRCloseRequest(BaseModel):
    """Poll closed CME futures bars from local IBKR Paper and run the 3-stage pipeline."""

    model_config = ConfigDict(extra="forbid")

    symbol: FuturesRootSymbol = "MNQ"
    timeframe: SetupTimeframe = "5m"
    pattern_id: ClassicPatternId = "orb_15m"
    min_grade: SetupGrade = "A"
    slack_enabled: bool = False
    bar_count: int = Field(default=12, ge=4, le=200)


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


def _evaluate_and_persist_bars(
    *,
    container: AppContainer,
    bars: list[OHLCVBar],
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe,
    pattern_id: ClassicPatternId,
    min_rvol: float | None,
    min_grade: SetupGrade,
    slack_enabled: bool,
    clock_utc: datetime | None,
    account_override: AccountState | None,
) -> EvaluateCloseResponse:
    resolved_clock = clock_utc or bars[-1].timestamp_utc
    setup, provenance = container.setup_engine.evaluate_bar_close(
        bars=bars,
        clock_utc=resolved_clock,
        symbol=symbol,
        timeframe=timeframe,
        pattern_id=pattern_id,
        min_rvol=min_rvol,
    )

    account = account_override or _load_active_account(container)
    profile = container.rule_profiles.get(account.rule_profile_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown rule_profile_id '{account.rule_profile_id}'.",
        )

    envelope: SetupEvaluationEnvelope | None = None
    alert_dispatched = False
    alert_preview: str | None = None
    if setup is not None:
        envelope, traces = container.account_evaluator.evaluate_portfolio(
            setup=setup,
            accounts=[(profile, account)],
            routing_policy=PortfolioRoutingPolicy(
                mode="single_active",
                max_correlated_accounts_per_setup=1,
                enable_rotation_queue=False,
            ),
            clock_utc=clock_utc,
        )
        provenance = provenance.model_copy(update={"account_evaluation_traces": traces})
        dispatch_result = container.notification_dispatcher.dispatch(
            envelope,
            NotificationPolicy(
                min_grade=min_grade,
                browser_push_enabled=True,
                slack_enabled=slack_enabled,
            ),
            deliver_live=False,
        )
        alert_dispatched = dispatch_result.qualified
        alert_preview = dispatch_result.preview_text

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
        alert_dispatched=alert_dispatched,
        alert_preview=alert_preview,
    )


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

    return _evaluate_and_persist_bars(
        container=container,
        bars=bars,
        symbol=symbol,
        timeframe=payload.timeframe,
        pattern_id=payload.pattern_id,
        min_rvol=payload.min_rvol,
        min_grade=payload.min_grade,
        slack_enabled=payload.slack_enabled,
        clock_utc=payload.clock_utc,
        account_override=payload.account_state,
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


@router.post("/watchman/outcomes", response_model=TradeOutcome)
def record_trade_outcome(
    payload: RecordOutcomeRequest,
    container: ContainerDep,
) -> TradeOutcome:
    """Persist a TradeOutcome and atomically update the matching AccountState buffers."""
    now = datetime.now(UTC)
    outcome = TradeOutcome(
        outcome_id=f"out-{uuid4().hex[:12]}",
        recorded_at_utc=now,
        account_id=payload.account_id,
        setup_id=payload.setup_id,
        plan_id=payload.plan_id,
        proof_id=payload.proof_id,
        symbol=payload.symbol,
        execution_symbol=payload.execution_symbol,
        pattern_id=payload.pattern_id,
        setup_grade=payload.setup_grade,
        predicted_probability=payload.predicted_probability,
        status=payload.status,
        contracts=payload.contracts,
        planned_entry_price=payload.planned_entry_price,
        actual_fill_price=payload.actual_fill_price,
        actual_exit_price=payload.actual_exit_price,
        slippage_ticks=payload.slippage_ticks,
        fees_usd=payload.fees_usd,
        realized_pnl_usd=payload.realized_pnl_usd,
        realized_r_multiple=payload.realized_r_multiple,
        adherence_tags=payload.adherence_tags,
        notes=payload.notes,
        broker_execution_id=payload.broker_execution_id,
    )

    is_taken = outcome.status in {"TAKEN_WIN", "TAKEN_LOSS", "TAKEN_BREAKEVEN"}
    with container.session_factory() as session:
        session.add(
            TradeOutcomeRow(
                outcome_id=outcome.outcome_id,
                recorded_at_utc=outcome.recorded_at_utc,
                account_id=outcome.account_id,
                setup_id=outcome.setup_id,
                plan_id=outcome.plan_id,
                proof_id=outcome.proof_id,
                pattern_id=outcome.pattern_id,
                status=outcome.status,
                payload_json=outcome.model_dump_json(),
            )
        )
        acc_row = session.get(AccountStateRow, outcome.account_id)
        if acc_row is not None and is_taken:
            acc = AccountState.model_validate_json(acc_row.payload_json)
            profile = container.rule_profiles.get(acc.rule_profile_id)
            next_daily = round(acc.realized_daily_pnl_usd + outcome.realized_pnl_usd, 2)
            next_balance = max(1.0, round(acc.current_balance_usd + outcome.realized_pnl_usd, 2))
            next_hwm = max(acc.high_water_mark_usd, next_balance)
            max_dd = profile.max_trailing_drawdown_usd if profile else 2000.0
            max_daily = profile.max_daily_loss_usd if profile else 1000.0
            raw_floor = next_hwm - (max_dd if max_dd is not None else 2000.0)
            updated_acc = acc.model_copy(
                update={
                    "current_balance_usd": next_balance,
                    "high_water_mark_usd": next_hwm,
                    "realized_daily_pnl_usd": next_daily,
                    "remaining_daily_loss_usd": round(max_daily + next_daily, 2),
                    "distance_to_drawdown_floor_usd": round(next_balance - raw_floor, 2),
                    "trades_taken_today": acc.trades_taken_today + 1,
                }
            )
            acc_row.updated_at_utc = now
            acc_row.payload_json = updated_acc.model_dump_json()
        session.commit()

    return outcome


@router.get("/watchman/outcomes", response_model=list[TradeOutcome])
def list_trade_outcomes(
    container: ContainerDep,
    account_id: str | None = None,
    pattern_id: ClassicPatternId | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[TradeOutcome]:
    """List persisted TradeOutcome records newest first."""
    stmt = select(TradeOutcomeRow).order_by(TradeOutcomeRow.recorded_at_utc.desc()).limit(limit)
    if account_id is not None:
        stmt = stmt.where(TradeOutcomeRow.account_id == account_id)
    if pattern_id is not None:
        stmt = stmt.where(TradeOutcomeRow.pattern_id == pattern_id)
    with container.session_factory() as session:
        rows = session.scalars(stmt).all()
    return [TradeOutcome.model_validate_json(r.payload_json) for r in rows]


@router.get("/watchman/analytics", response_model=AnalyticsSummary)
def get_watchman_analytics(container: ContainerDep) -> AnalyticsSummary:
    """Compute strategy performance, Stage 1 veto count, and Brier calibration summary."""
    with container.session_factory() as session:
        proof_rows = session.scalars(select(ProvenanceRow)).all()
        outcome_rows = session.scalars(select(TradeOutcomeRow)).all()
    proofs = [ProvenanceRecord.model_validate_json(r.payload_json) for r in proof_rows]
    outcomes = [TradeOutcome.model_validate_json(r.payload_json) for r in outcome_rows]
    return compute_analytics_summary(proofs, outcomes)


@router.get("/watchman/outcomes/export.csv", response_class=PlainTextResponse)
def export_trade_outcomes_csv(container: ContainerDep) -> PlainTextResponse:
    """Download all persisted TradeOutcome rows as RFC-4180 CSV."""
    with container.session_factory() as session:
        outcome_rows = session.scalars(
            select(TradeOutcomeRow).order_by(TradeOutcomeRow.recorded_at_utc.desc())
        ).all()
    outcomes = [TradeOutcome.model_validate_json(r.payload_json) for r in outcome_rows]
    return PlainTextResponse(
        content=outcomes_to_csv(outcomes),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="fastpath_outcomes.csv"'},
    )


@router.get("/watchman/ibkr/status", response_model=IBKRStatusResponse)
def get_ibkr_paper_status(container: ContainerDep) -> IBKRStatusResponse:
    """Return non-sensitive connection and HITL capability state for local IBKR Paper TWS."""
    caps = container.ibkr_paper.get_capabilities()
    return IBKRStatusResponse(
        connected=caps.connection_state == "connected",
        connection_state=caps.connection_state,
        account_id_masked=mask_account_id(container.ibkr_paper.account_id),
        host=container.ibkr_paper.host,
        port=container.ibkr_paper.port,
        can_stage_untransmitted=caps.can_draft_orders,
        notes=caps.notes,
    )


@router.post("/watchman/ibkr/stage-plan", response_model=OrderTicketDraft)
def stage_ibkr_paper_plan(
    payload: StageIBKRPlanRequest,
    container: ContainerDep,
) -> OrderTicketDraft:
    """Stage an untransmitted (transmit=False) bracket order in local IBKR Paper TWS."""
    try:
        return container.ibkr_paper.stage_tailored_plan(
            payload.plan,
            direction=payload.direction,
            front_month_code=payload.front_month_code,
        )
    except HITLViolationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except CapabilityUnsupportedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/watchman/ibkr/poll-close", response_model=EvaluateCloseResponse)
def poll_ibkr_paper_close(
    payload: PollIBKRCloseRequest,
    container: ContainerDep,
) -> EvaluateCloseResponse:
    """Poll closed CME futures bars from local IBKR Paper and run the 3-stage pipeline."""
    try:
        bars = container.ibkr_paper.fetch_closed_bars(
            payload.symbol,
            timeframe=payload.timeframe,
            bar_count=payload.bar_count,
        )
    except HITLViolationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except CapabilityUnsupportedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if not bars:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="IBKR Paper returned zero historical bars for the requested contract.",
        )

    return _evaluate_and_persist_bars(
        container=container,
        bars=bars,
        symbol=payload.symbol,
        timeframe=payload.timeframe,
        pattern_id=payload.pattern_id,
        min_rvol=None,
        min_grade=payload.min_grade,
        slack_enabled=payload.slack_enabled,
        clock_utc=bars[-1].timestamp_utc,
        account_override=None,
    )
