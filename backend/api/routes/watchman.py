"""FastAPI routes for Verdict Watchman state, RuleProfile YAML import, evaluation, and proofs."""

from __future__ import annotations

import hmac
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, select

from backend.adapters.base import (
    AdapterError,
    CapabilityUnsupportedError,
    HITLViolationError,
)
from backend.adapters.ibkr_paper import (
    mask_account_id,
    validate_paper_account_id,
    validate_paper_port,
)
from backend.api.routes import AppContainer, get_container
from backend.core.account_evaluator import (
    RuleProfileSanitizationError,
    advance_rotation_timestamps,
    compute_remaining_drawdown_usd,
    derive_account_stage,
    parse_rule_profile_yaml,
    update_active_position_from_bars,
)
from backend.core.analytics import compute_analytics_summary, outcomes_to_csv
from backend.core.chart_renderer import render_annotated_setup_png
from backend.core.patterns import compute_session_context_telemetry, detect_pattern
from backend.core.schemas import (
    AccountState,
    ActivePositionState,
    AnalyticsSummary,
    BridgeHeartbeatState,
    ClassicPatternId,
    ConflictResolutionPolicy,
    ConnectionState,
    FuturesRootSymbol,
    MarketDataFeedConfig,
    MarketDataStatusResponse,
    OHLCVBar,
    OrderTicketDraft,
    PortfolioRoutingPolicy,
    ProvenanceRecord,
    RuleProfile,
    SessionAnchorOverride,
    SessionContextTelemetry,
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
    CustomStrategyRow,
    ProvenanceRow,
    RuleProfileRow,
    SessionBarRow,
    TailoredOrderPlanRow,
    TradeOutcomeRow,
    TradeSetupRow,
)
from backend.extensions.notifications import NotificationPolicy

_ET_ZONE = ZoneInfo("America/New_York")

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
        "mnq_5m_opening_drive_high_vol",
        "mnq_5m_fair_price_reversion",
    }
)


class WatchmanStateResponse(BaseModel):
    """Hydration payload for the Verdict Watchman Live Watch and Configure views."""

    model_config = ConfigDict(extra="forbid")

    rule_profiles: list[RuleProfile]
    active_account: AccountState
    available_fixtures: list[str]
    accounts: list[AccountState] = Field(default_factory=list)
    routing_policy: PortfolioRoutingPolicy = Field(default_factory=PortfolioRoutingPolicy)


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
    pattern_ids: list[ClassicPatternId] | None = None
    conflict_policy: ConflictResolutionPolicy = "stand_aside"
    anchor_override: SessionAnchorOverride | None = None
    require_session_anchor: bool = False
    use_session_buffer: bool = False
    persist_to_session_buffer: bool = False
    min_rvol: float | None = Field(default=None, ge=0.0)
    min_grade: SetupGrade = "A"
    slack_enabled: bool = False
    unexpected_news_repricing: bool = False
    fixture_id: str | None = None
    start_idx: int = Field(default=0, ge=0, le=499)
    slice_len: int | None = Field(default=None, ge=1, le=500)
    bars: list[OHLCVBar] | None = None
    clock_utc: datetime | None = None
    account_state: AccountState | None = None
    routing_policy: PortfolioRoutingPolicy | None = None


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
    session_context: SessionContextTelemetry | None = None


class SessionBarUpsertRequest(BaseModel):
    """Payload to append/upsert closed intraday bars into the persistent session buffer."""

    model_config = ConfigDict(extra="forbid")

    symbol: FuturesRootSymbol = "MNQ"
    timeframe: SetupTimeframe = "5m"
    bars: list[OHLCVBar] = Field(min_length=1)


class SessionBarsResponse(BaseModel):
    """Buffered session bars plus live computed session context telemetry."""

    model_config = ConfigDict(extra="forbid")

    symbol: FuturesRootSymbol
    timeframe: SetupTimeframe
    session_date_et: str | None = None
    bars: list[OHLCVBar] = Field(default_factory=list)
    session_context: SessionContextTelemetry | None = None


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


class OpenPositionRequest(BaseModel):
    """Request DTO to record a manually taken in-flight position on an account."""

    model_config = ConfigDict(extra="forbid")

    plan: TailoredOrderPlan
    proof_id: str = Field(min_length=1)
    pattern_id: ClassicPatternId
    setup_grade: SetupGrade
    predicted_probability: float = Field(default=0.70, ge=0.0, le=1.0)
    symbol: FuturesRootSymbol
    direction: Literal["long", "short"]
    opened_at_utc: datetime | None = None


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


class IBKRConnectRequest(BaseModel):
    """Request to connect a local FastPath server directly to IBKR Paper TWS/Gateway."""

    model_config = ConfigDict(extra="forbid")

    account_id: str = Field(min_length=6, max_length=32)
    host: str = Field(default="127.0.0.1", min_length=1, max_length=128)
    port: int = Field(default=7497, ge=1, le=65535)
    client_id: int = Field(default=41, ge=1, le=9999)


class BridgeHeartbeatRequest(BaseModel):
    """Non-sensitive heartbeat posted by the local IBKR Paper bar-close bridge."""

    model_config = ConfigDict(extra="forbid")

    bridge_id: str = Field(min_length=1, max_length=128)
    account_id: str | None = None
    account_id_masked: str | None = None
    host: str = Field(default="127.0.0.1", min_length=1, max_length=128)
    port: int = Field(default=7497, ge=1, le=65535)
    symbol: FuturesRootSymbol | None = None
    timeframe: SetupTimeframe | None = None
    connected: bool = True
    last_error: str | None = None


class BridgeBarIngestRequest(BaseModel):
    """Closed CME futures bars pushed by the local IBKR Paper bar-close bridge."""

    model_config = ConfigDict(extra="forbid")

    bridge_id: str = Field(min_length=1, max_length=128)
    account_id: str | None = None
    account_id_masked: str | None = None
    host: str = Field(default="127.0.0.1", min_length=1, max_length=128)
    port: int = Field(default=7497, ge=1, le=65535)
    symbol: FuturesRootSymbol = "MNQ"
    timeframe: SetupTimeframe = "5m"
    bars: list[OHLCVBar] = Field(min_length=1)
    pattern_id: ClassicPatternId = "orb_15m"
    pattern_ids: list[ClassicPatternId] | None = None
    min_grade: SetupGrade = "A"
    slack_enabled: bool = False


class BridgeLatestResponse(BaseModel):
    """Latest evaluation pushed by the local IBKR bridge plus live heartbeat state."""

    model_config = ConfigDict(extra="forbid")

    has_evaluation: bool
    evaluation: EvaluateCloseResponse | None = None
    bridge: BridgeHeartbeatState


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


def session_key_et(ts_utc: datetime) -> str:
    """Return CME trading session date YYYY-MM-DD in ET (18:00+ ET rolls to next day)."""
    et_dt = ts_utc.astimezone(_ET_ZONE)
    sess_date = et_dt.date() + timedelta(days=1) if et_dt.hour >= 18 else et_dt.date()
    return sess_date.isoformat()


def _merge_bars_deduped(
    existing: list[OHLCVBar],
    incoming: list[OHLCVBar],
) -> list[OHLCVBar]:
    by_ts: dict[datetime, OHLCVBar] = {}
    for bar in existing:
        by_ts[bar.timestamp_utc.astimezone(UTC)] = bar
    for bar in incoming:
        by_ts[bar.timestamp_utc.astimezone(UTC)] = bar
    return [by_ts[k] for k in sorted(by_ts.keys())]


def _upsert_session_bars(
    container: AppContainer,
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe,
    bars: list[OHLCVBar],
) -> str:
    last_session = session_key_et(bars[-1].timestamp_utc)
    with container.session_factory() as session:
        for bar in bars:
            ts_utc = bar.timestamp_utc.astimezone(UTC)
            sess_date = session_key_et(ts_utc)
            bar_key = f"{symbol}:{timeframe}:{ts_utc.isoformat()}"
            session.merge(
                SessionBarRow(
                    bar_key=bar_key,
                    symbol=symbol,
                    timeframe=timeframe,
                    session_date_et=sess_date,
                    timestamp_utc=ts_utc,
                    payload_json=bar.model_dump_json(),
                )
            )
        session.commit()
    return last_session


def _load_session_bars(
    container: AppContainer,
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe,
    session_date_et: str | None = None,
) -> tuple[str | None, list[OHLCVBar]]:
    with container.session_factory() as session:
        stmt = select(SessionBarRow).where(
            SessionBarRow.symbol == symbol,
            SessionBarRow.timeframe == timeframe,
        )
        if session_date_et is not None:
            stmt = stmt.where(SessionBarRow.session_date_et == session_date_et)
        rows = session.scalars(stmt.order_by(SessionBarRow.timestamp_utc)).all()
    if not rows:
        return session_date_et, []
    resolved_date = session_date_et or rows[-1].session_date_et
    filtered = [r for r in rows if r.session_date_et == resolved_date]
    bars = [OHLCVBar.model_validate_json(r.payload_json) for r in filtered]
    return resolved_date, bars


def _load_fixture_bars(
    fixture_id: str,
    slice_len: int | None,
    start_idx: int = 0,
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
        bars = bars[start_idx:slice_len]
    elif fixture_id == "mnq_5m_opening_drive_high_vol":
        bars = bars[start_idx:3]
    elif len(bars) > 8:
        bars = bars[start_idx:8]
    elif start_idx > 0:
        bars = bars[start_idx:]
    if not bars:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Fixture slice [{start_idx}:{slice_len}] returned no bars.",
        )
    return bars, symbol


def _load_all_accounts(container: AppContainer) -> list[AccountState]:
    with container.session_factory() as session:
        rows = session.scalars(
            select(AccountStateRow).order_by(
                AccountStateRow.priority_rank, AccountStateRow.account_id
            )
        ).all()
    return [AccountState.model_validate_json(row.payload_json) for row in rows]


@router.get("/watchman/state", response_model=WatchmanStateResponse)
def get_watchman_state(container: ContainerDep) -> WatchmanStateResponse:
    """Return all available RuleProfiles, accounts, routing policy, and replay fixtures."""
    profiles = sorted(container.rule_profiles.values(), key=lambda p: p.profile_id)
    active = _load_active_account(container)
    accounts = _load_all_accounts(container)
    return WatchmanStateResponse(
        rule_profiles=profiles,
        active_account=active,
        available_fixtures=sorted(_ALLOWED_FIXTURE_IDS),
        accounts=accounts,
        routing_policy=container.routing_policy,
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
    routing_policy_override: PortfolioRoutingPolicy | None = None,
    unexpected_news_repricing: bool = False,
    pattern_ids: list[ClassicPatternId] | None = None,
    conflict_policy: ConflictResolutionPolicy = "stand_aside",
    anchor_override: SessionAnchorOverride | None = None,
    require_session_anchor: bool = False,
    use_session_buffer: bool = False,
    persist_to_session_buffer: bool = False,
) -> EvaluateCloseResponse:
    if persist_to_session_buffer:
        _upsert_session_bars(container, symbol, timeframe, bars)
    if use_session_buffer:
        sess_date = session_key_et(bars[-1].timestamp_utc)
        _resolved_date, buffered = _load_session_bars(container, symbol, timeframe, sess_date)
        if buffered:
            bars = _merge_bars_deduped(buffered, bars)

    resolved_clock = clock_utc or bars[-1].timestamp_utc
    session_context = compute_session_context_telemetry(
        bars,
        symbol=symbol,
        timeframe=timeframe,
        clock_utc=resolved_clock,
        anchor_override=anchor_override,
    )
    resolved_pattern_ids = (
        pattern_ids if pattern_ids is not None and len(pattern_ids) > 0 else [pattern_id]
    )
    setup, provenance = container.setup_engine.evaluate_playbook_bar_close(
        bars=bars,
        clock_utc=resolved_clock,
        symbol=symbol,
        timeframe=timeframe,
        pattern_ids=resolved_pattern_ids,
        min_rvol=min_rvol,
        unexpected_news_repricing=unexpected_news_repricing,
        anchor_override=anchor_override,
        require_session_anchor=require_session_anchor,
        conflict_policy=conflict_policy,
    )

    active_policy = routing_policy_override or container.routing_policy
    active_account = account_override or _load_active_account(container)
    active_profile = container.rule_profiles.get(active_account.rule_profile_id)
    if active_profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown rule_profile_id '{active_account.rule_profile_id}'.",
        )

    eval_pairs: list[tuple[RuleProfile, AccountState]]
    if account_override is None and active_policy.mode == "multi_account_tailored":
        enabled_accounts = [
            acc for acc in _load_all_accounts(container) if acc.enabled_for_scanning
        ]
        eval_pairs = [
            (container.rule_profiles[acc.rule_profile_id], acc)
            for acc in enabled_accounts
            if acc.rule_profile_id in container.rule_profiles
        ]
        if not eval_pairs:
            eval_pairs = [(active_profile, active_account)]
    else:
        eval_pairs = [(active_profile, active_account)]

    # Sync any in-flight positions against incoming closed bars before routing new setups.
    synced_accounts: list[AccountState] = []
    updated_pairs: list[tuple[RuleProfile, AccountState]] = []
    for prof, acc in eval_pairs:
        synced = update_active_position_from_bars(acc, prof, bars, symbol)
        if synced != acc:
            synced_accounts.append(synced)
        updated_pairs.append((prof, synced))
    eval_pairs = updated_pairs

    effective_policy = (
        active_policy
        if len(eval_pairs) > 1 or active_policy.mode == "multi_account_tailored"
        else PortfolioRoutingPolicy(
            mode="single_active",
            max_correlated_accounts_per_setup=1,
            enable_rotation_queue=False,
        )
    )

    envelope: SetupEvaluationEnvelope | None = None
    alert_dispatched = False
    alert_preview: str | None = None
    rotated_accounts: list[AccountState] = []
    if setup is not None:
        envelope, traces = container.account_evaluator.evaluate_portfolio(
            setup=setup,
            accounts=eval_pairs,
            routing_policy=effective_policy,
            clock_utc=clock_utc,
        )
        provenance = provenance.model_copy(update={"account_evaluation_traces": traces})
        if (
            effective_policy.mode == "multi_account_tailored"
            and effective_policy.enable_rotation_queue
        ):
            rotated_accounts = advance_rotation_timestamps(
                [acc for _prof, acc in eval_pairs], envelope
            )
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

    # Combine synced in-flight account updates and rotation timestamp updates for persistence.
    accounts_to_persist: dict[str, AccountState] = {}
    if account_override is None:
        for acc in synced_accounts:
            accounts_to_persist[acc.account_id] = acc
        for acc in rotated_accounts:
            accounts_to_persist[acc.account_id] = acc

    now = datetime.now(UTC)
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
        for updated_acc in accounts_to_persist.values():
            session.merge(
                AccountStateRow(
                    account_id=updated_acc.account_id,
                    rule_profile_id=updated_acc.rule_profile_id,
                    account_stage=updated_acc.account_stage,
                    enabled_for_scanning=updated_acc.enabled_for_scanning,
                    priority_rank=updated_acc.priority_rank,
                    updated_at_utc=now,
                    payload_json=updated_acc.model_dump_json(),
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
        session_context=session_context,
    )


@router.post("/watchman/session-bars", response_model=SessionBarsResponse)
def upsert_watchman_session_bars(
    payload: SessionBarUpsertRequest,
    container: ContainerDep,
) -> SessionBarsResponse:
    """Append or update closed intraday bars in the persistent session buffer."""
    sess_date = _upsert_session_bars(container, payload.symbol, payload.timeframe, payload.bars)
    resolved_date, bars = _load_session_bars(
        container, payload.symbol, payload.timeframe, sess_date
    )
    session_context = (
        compute_session_context_telemetry(
            bars,
            symbol=payload.symbol,
            timeframe=payload.timeframe,
            clock_utc=bars[-1].timestamp_utc,
        )
        if bars
        else None
    )
    return SessionBarsResponse(
        symbol=payload.symbol,
        timeframe=payload.timeframe,
        session_date_et=resolved_date,
        bars=bars,
        session_context=session_context,
    )


@router.get("/watchman/session-bars", response_model=SessionBarsResponse)
def get_watchman_session_bars(
    container: ContainerDep,
    symbol: Annotated[FuturesRootSymbol, Query()] = "MNQ",
    timeframe: Annotated[SetupTimeframe, Query()] = "5m",
    session_date_et: Annotated[str | None, Query()] = None,
) -> SessionBarsResponse:
    """Fetch buffered closed intraday bars and live session context telemetry."""
    resolved_date, bars = _load_session_bars(container, symbol, timeframe, session_date_et)
    session_context = (
        compute_session_context_telemetry(
            bars,
            symbol=symbol,
            timeframe=timeframe,
            clock_utc=bars[-1].timestamp_utc,
        )
        if bars
        else None
    )
    return SessionBarsResponse(
        symbol=symbol,
        timeframe=timeframe,
        session_date_et=resolved_date,
        bars=bars,
        session_context=session_context,
    )


@router.delete("/watchman/session-bars")
def clear_watchman_session_bars(
    container: ContainerDep,
    symbol: Annotated[FuturesRootSymbol, Query()] = "MNQ",
    timeframe: Annotated[SetupTimeframe, Query()] = "5m",
) -> dict[str, str | int]:
    """Clear buffered session bars for the specified symbol and timeframe."""
    with container.session_factory() as session:
        stmt = delete(SessionBarRow).where(
            SessionBarRow.symbol == symbol,
            SessionBarRow.timeframe == timeframe,
        )
        result = session.execute(stmt)
        session.commit()
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "deleted": int(result.rowcount or 0),  # type: ignore[attr-defined]
    }


@router.post("/evaluate-close", response_model=EvaluateCloseResponse)
def evaluate_bar_close(
    payload: EvaluateCloseRequest,
    container: ContainerDep,
) -> EvaluateCloseResponse:
    """Evaluate a closed intraday bar once via SetupEngine and tailor for 1..N accounts."""
    if payload.bars is not None and len(payload.bars) > 0:
        bars = payload.bars
        symbol = payload.symbol
    elif payload.fixture_id is not None:
        bars, fixture_symbol = _load_fixture_bars(
            payload.fixture_id,
            payload.slice_len,
            start_idx=payload.start_idx,
        )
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
        routing_policy_override=payload.routing_policy,
        unexpected_news_repricing=payload.unexpected_news_repricing,
        pattern_ids=payload.pattern_ids,
        conflict_policy=payload.conflict_policy,
        anchor_override=payload.anchor_override,
        require_session_anchor=payload.require_session_anchor,
        use_session_buffer=payload.use_session_buffer,
        persist_to_session_buffer=payload.persist_to_session_buffer,
    )


@router.post("/watchman/positions/open", response_model=AccountState)
def open_active_position(
    payload: OpenPositionRequest,
    container: ContainerDep,
) -> AccountState:
    """Record a manually taken TailoredOrderPlan as an in-flight position on its account."""
    plan = payload.plan
    if plan.recommended_contracts < 1 or plan.routing_decision not in {
        "EXECUTE_MANUAL",
        "DOWNSIZED_FOR_STATE",
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only actionable plans with recommended_contracts >= 1 can be opened.",
        )

    now = datetime.now(UTC)
    opened_at = payload.opened_at_utc or now
    with container.session_factory() as session:
        acc_row = session.get(AccountStateRow, plan.account_id)
        if acc_row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Account '{plan.account_id}' not found.",
            )
        acc = AccountState.model_validate_json(acc_row.payload_json)
        profile = container.rule_profiles.get(acc.rule_profile_id)
        eff_open = max(
            acc.open_positions_count,
            1 if acc.active_position is not None else 0,
        )
        max_pos = profile.max_concurrent_positions if profile is not None else 1
        if eff_open >= max_pos:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Account '{acc.label}' already has {eff_open}/{max_pos} open position(s).",
            )

        active_pos = ActivePositionState(
            plan_id=plan.plan_id,
            setup_id=plan.setup_id,
            proof_id=payload.proof_id,
            pattern_id=payload.pattern_id,
            setup_grade=payload.setup_grade,
            predicted_probability=payload.predicted_probability,
            symbol=payload.symbol,
            execution_symbol=plan.execution_symbol,
            direction=payload.direction,
            contracts=plan.recommended_contracts,
            entry_price=plan.entry_price,
            stop_loss_price=plan.stop_loss_price,
            take_profit_price=plan.take_profit_price,
            applied_r_multiple=plan.applied_r_multiple,
            dollar_risk_usd=plan.dollar_risk_usd,
            projected_reward_usd=plan.projected_reward_usd,
            opened_at_utc=opened_at,
            peak_favorable_price=plan.entry_price,
            peak_unrealized_pnl_usd=0.0,
            current_unrealized_pnl_usd=0.0,
            bracket_hit_status="OPEN",
        )
        updated_acc = acc.model_copy(
            update={
                "active_position": active_pos,
                "open_positions_count": eff_open + 1,
            }
        )
        acc_row.updated_at_utc = now
        acc_row.payload_json = updated_acc.model_dump_json()
        session.commit()
    return updated_acc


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


@router.get("/proof/{proof_id}/chart.png")
def get_proof_chart_png(proof_id: str, container: ContainerDep) -> Response:
    """Render the annotated Stage 2 candlestick PNG for a stored ProvenanceRecord."""
    with container.session_factory() as session:
        row = session.get(ProvenanceRow, proof_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Proof record '{proof_id}' not found.",
            )
        record = ProvenanceRecord.model_validate_json(row.payload_json)

    tf: SetupTimeframe = (
        record.timeframe if record.timeframe in {"1m", "5m", "15m"} else "5m"  # type: ignore[assignment]
    )
    det = detect_pattern(
        record.input_bars,
        symbol=record.symbol,
        timeframe=tf,
        pattern_id=record.pattern_id,
    )
    direction_sign = 1.0 if det.direction != "short" else -1.0
    ref_target = round(
        det.reference_entry_price + direction_sign * max(det.stop_distance_points, 1.0) * 1.52,
        4,
    )
    png_bytes, _sha = render_annotated_setup_png(
        record.input_bars,
        symbol=record.symbol,
        timeframe=record.timeframe,
        pattern_id=record.pattern_id,
        direction=det.direction,
        entry_price=det.reference_entry_price,
        stop_loss_price=det.structural_stop_price,
        take_profit_price=ref_target,
        htf_context=det.htf_context,
    )
    return Response(content=png_bytes, media_type="image/png")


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
            max_daily = profile.max_daily_loss_usd if profile else 1000.0
            next_open = (
                max(0, acc.open_positions_count - 1)
                if acc.active_position is not None
                else acc.open_positions_count
            )
            next_unrl = 0.0 if next_open == 0 else acc.unrealized_open_pnl_usd

            if outcome.status == "TAKEN_LOSS":
                next_streak = acc.consecutive_losses_today + 1
            elif outcome.status == "TAKEN_WIN":
                next_streak = 0
            else:
                next_streak = acc.consecutive_losses_today

            next_win_days = acc.qualifying_winning_days
            if (
                profile is not None
                and acc.realized_daily_pnl_usd < profile.min_winning_day_profit_usd <= next_daily
            ):
                next_win_days += 1

            next_rem_target = acc.remaining_to_target_usd
            if profile is not None and profile.profit_target_usd is not None:
                next_rem_target = round(
                    max(
                        0.0,
                        (profile.starting_equity_usd + profile.profit_target_usd) - next_balance,
                    ),
                    2,
                )

            interim_acc = acc.model_copy(
                update={
                    "current_balance_usd": next_balance,
                    "high_water_mark_usd": next_hwm,
                    "realized_daily_pnl_usd": next_daily,
                    "unrealized_open_pnl_usd": next_unrl,
                    "open_positions_count": next_open,
                    "active_position": None,
                    "remaining_daily_loss_usd": round(max_daily + next_daily, 2),
                    "remaining_to_target_usd": next_rem_target,
                    "trades_taken_today": acc.trades_taken_today + 1,
                    "consecutive_losses_today": next_streak,
                    "qualifying_winning_days": next_win_days,
                }
            )
            if profile is not None:
                next_dd_left = compute_remaining_drawdown_usd(profile, interim_acc)
                next_stage = derive_account_stage(profile, interim_acc, next_dd_left)
            else:
                raw_floor = next_hwm - 2000.0
                next_dd_left = round(next_balance - raw_floor, 2)
                next_stage = acc.account_stage

            updated_acc = interim_acc.model_copy(
                update={
                    "distance_to_drawdown_floor_usd": next_dd_left,
                    "account_stage": next_stage,
                }
            )
            acc_row.account_stage = updated_acc.account_stage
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


def _verify_bridge_token(request: Request) -> None:
    """Enforce FASTPATH_BRIDGE_TOKEN when configured on the server."""
    expected = os.environ.get("FASTPATH_BRIDGE_TOKEN", "").strip()
    if not expected:
        return
    header_token = request.headers.get("X-FastPath-Bridge-Token", "").strip()
    if not header_token:
        auth_header = request.headers.get("Authorization", "").strip()
        if auth_header.lower().startswith("bearer "):
            header_token = auth_header[7:].strip()
    if not header_token or not hmac.compare_digest(header_token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid bridge token (X-FastPath-Bridge-Token).",
        )


def _persist_market_data_config(container: AppContainer, config: MarketDataFeedConfig) -> None:
    sanitized = config.model_copy(update={"bridge_token_configured": False})
    with container.session_factory() as session:
        session.merge(
            CustomStrategyRow(
                item_id="watchman_market_data_config",
                kind="market_data_config",
                payload_json=sanitized.model_dump_json(),
            )
        )
        session.commit()


def _live_bridge_state(container: AppContainer) -> BridgeHeartbeatState:
    st = container.bridge_state
    if st.last_heartbeat_utc is None or not st.connected:
        return st.model_copy(update={"connected": False, "connection_state": "disconnected"})
    max_age_sec = max(60, container.market_data_config.poll_interval_sec * 4)
    age_sec = (datetime.now(UTC) - st.last_heartbeat_utc.astimezone(UTC)).total_seconds()
    if age_sec > max_age_sec:
        return st.model_copy(update={"connected": False, "connection_state": "disconnected"})
    return st.model_copy(update={"connected": True, "connection_state": "connected"})


def _build_market_data_status(container: AppContainer) -> MarketDataStatusResponse:
    caps = container.ibkr_paper.get_capabilities()
    token_configured = bool(os.environ.get("FASTPATH_BRIDGE_TOKEN", "").strip())
    cfg = container.market_data_config.model_copy(
        update={"bridge_token_configured": token_configured}
    )
    return MarketDataStatusResponse(
        config=cfg,
        bridge=_live_bridge_state(container),
        direct_ibkr_connected=caps.connection_state == "connected",
        direct_ibkr_account_masked=mask_account_id(container.ibkr_paper.account_id),
        direct_ibkr_notes=caps.notes,
    )


def _resolve_masked_bridge_account(
    *,
    account_id: str | None,
    account_id_masked: str | None,
    fallback: str,
) -> str:
    if account_id is not None and account_id.strip():
        safe_id = validate_paper_account_id(account_id)
        return mask_account_id(safe_id)
    if account_id_masked is not None and account_id_masked.strip():
        return account_id_masked.strip()[:24]
    return fallback


@router.get("/watchman/market-data", response_model=MarketDataStatusResponse)
def get_market_data_status(container: ContainerDep) -> MarketDataStatusResponse:
    """Return active market data feed configuration, bridge heartbeat, and direct IBKR status."""
    return _build_market_data_status(container)


@router.put("/watchman/market-data", response_model=MarketDataStatusResponse)
def update_market_data_config(
    payload: MarketDataFeedConfig,
    container: ContainerDep,
) -> MarketDataStatusResponse:
    """Persist non-sensitive market data feed configuration without storing raw secrets."""
    try:
        validate_paper_port(payload.ibkr_port)
    except HITLViolationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    sanitized = payload.model_copy(update={"bridge_token_configured": False})
    container.market_data_config = sanitized
    _persist_market_data_config(container, sanitized)
    if not container.bridge_state.connected:
        container.bridge_state = container.bridge_state.model_copy(
            update={"host": sanitized.ibkr_host, "port": sanitized.ibkr_port}
        )
    return _build_market_data_status(container)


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


@router.post("/watchman/ibkr/connect", response_model=IBKRStatusResponse)
def connect_ibkr_paper_local(
    payload: IBKRConnectRequest,
    container: ContainerDep,
) -> IBKRStatusResponse:
    """Connect local FastPath directly to IBKR Paper TWS/Gateway (DU... only, paper port)."""
    try:
        container.ibkr_paper.connect_local(
            account_id=payload.account_id,
            host=payload.host,
            port=payload.port,
            client_id=payload.client_id,
        )
    except HITLViolationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except CapabilityUnsupportedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return get_ibkr_paper_status(container)


@router.post("/watchman/ibkr/disconnect", response_model=IBKRStatusResponse)
def disconnect_ibkr_paper_local(container: ContainerDep) -> IBKRStatusResponse:
    """Cleanly disconnect any active local IBKR Paper TWS/Gateway socket."""
    container.ibkr_paper.disconnect_local()
    return get_ibkr_paper_status(container)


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

    result = _evaluate_and_persist_bars(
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
        use_session_buffer=True,
        persist_to_session_buffer=True,
    )
    container.latest_live_evaluation = result
    return result


@router.post("/watchman/bridge/heartbeat", response_model=BridgeHeartbeatState)
def post_bridge_heartbeat(
    payload: BridgeHeartbeatRequest,
    request: Request,
    container: ContainerDep,
) -> BridgeHeartbeatState:
    """Record a non-sensitive heartbeat from the local IBKR Paper bar-close bridge."""
    _verify_bridge_token(request)
    try:
        safe_port = validate_paper_port(payload.port)
        masked = _resolve_masked_bridge_account(
            account_id=payload.account_id,
            account_id_masked=payload.account_id_masked,
            fallback=container.bridge_state.account_id_masked,
        )
    except HITLViolationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    now = datetime.now(UTC)
    prev = container.bridge_state
    container.bridge_state = prev.model_copy(
        update={
            "connected": payload.connected,
            "connection_state": "connected" if payload.connected else "disconnected",
            "bridge_id": payload.bridge_id,
            "account_id_masked": masked,
            "host": payload.host,
            "port": safe_port,
            "last_heartbeat_utc": now,
            "last_symbol": payload.symbol or prev.last_symbol,
            "last_timeframe": payload.timeframe or prev.last_timeframe,
            "last_error": payload.last_error,
        }
    )
    return _live_bridge_state(container)


@router.post("/watchman/bridge/ingest", response_model=EvaluateCloseResponse)
def ingest_bridge_bars(
    payload: BridgeBarIngestRequest,
    request: Request,
    container: ContainerDep,
) -> EvaluateCloseResponse:
    """Ingest closed CME bars pushed by the local IBKR bridge and run Verdict Watchman."""
    _verify_bridge_token(request)
    try:
        safe_port = validate_paper_port(payload.port)
        masked = _resolve_masked_bridge_account(
            account_id=payload.account_id,
            account_id_masked=payload.account_id_masked,
            fallback=container.bridge_state.account_id_masked,
        )
    except HITLViolationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    result = _evaluate_and_persist_bars(
        container=container,
        bars=payload.bars,
        symbol=payload.symbol,
        timeframe=payload.timeframe,
        pattern_id=payload.pattern_id,
        pattern_ids=payload.pattern_ids,
        min_rvol=None,
        min_grade=payload.min_grade,
        slack_enabled=payload.slack_enabled,
        clock_utc=payload.bars[-1].timestamp_utc,
        account_override=None,
        use_session_buffer=True,
        persist_to_session_buffer=True,
    )
    now = datetime.now(UTC)
    prev = container.bridge_state
    container.bridge_state = prev.model_copy(
        update={
            "connected": True,
            "connection_state": "connected",
            "bridge_id": payload.bridge_id,
            "account_id_masked": masked,
            "host": payload.host,
            "port": safe_port,
            "last_heartbeat_utc": now,
            "last_bar_timestamp_utc": payload.bars[-1].timestamp_utc,
            "last_symbol": payload.symbol,
            "last_timeframe": payload.timeframe,
            "bars_received_count": prev.bars_received_count + len(payload.bars),
            "last_evaluation_proof_id": result.proof_id,
            "last_error": None,
        }
    )
    container.latest_live_evaluation = result
    return result


@router.get("/watchman/bridge/latest", response_model=BridgeLatestResponse)
def get_bridge_latest(container: ContainerDep) -> BridgeLatestResponse:
    """Return the latest bridge-driven evaluation and live bridge heartbeat status."""
    latest = container.latest_live_evaluation
    eval_resp = latest if isinstance(latest, EvaluateCloseResponse) else None
    return BridgeLatestResponse(
        has_evaluation=eval_resp is not None,
        evaluation=eval_resp,
        bridge=_live_bridge_state(container),
    )


@router.get("/watchman/accounts", response_model=list[AccountState])
def list_watchman_accounts(container: ContainerDep) -> list[AccountState]:
    """List all configured accounts ordered by priority_rank and account_id."""
    return _load_all_accounts(container)


@router.post("/watchman/accounts", response_model=AccountState)
def upsert_watchman_account(
    payload: AccountState,
    container: ContainerDep,
) -> AccountState:
    """Validate and create or update a portfolio AccountState row."""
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
    return payload


@router.delete("/watchman/accounts/{account_id}")
def delete_watchman_account(account_id: str, container: ContainerDep) -> dict[str, str]:
    """Delete an account from the portfolio (refusing to drop the last remaining account)."""
    with container.session_factory() as session:
        rows = session.scalars(
            select(AccountStateRow).order_by(
                AccountStateRow.priority_rank, AccountStateRow.account_id
            )
        ).all()
        target = next((r for r in rows if r.account_id == account_id), None)
        if target is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Account '{account_id}' not found.",
            )
        if len(rows) <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot delete the last remaining account.",
            )
        session.delete(target)
        session.commit()
        if container.active_account_id == account_id:
            remaining = [r for r in rows if r.account_id != account_id]
            container.active_account_id = remaining[0].account_id
    return {"deleted": account_id}


@router.post("/watchman/accounts/seed-demo-portfolio", response_model=WatchmanStateResponse)
def seed_demo_portfolio(container: ContainerDep) -> WatchmanStateResponse:
    """Seed a 4-account diverse Phase 2 prop portfolio and enable multi_account_tailored mode."""
    now = datetime.now(UTC)
    demo_accounts = [
        AccountState(
            account_id="acc-topstep-fresh",
            label="Topstep 50K Fresh",
            rule_profile_id="prop_topstep_50k",
            account_stage="EVAL_FRESH",
            enabled_for_scanning=True,
            priority_rank=1,
            current_balance_usd=50400.0,
            high_water_mark_usd=50800.0,
            realized_daily_pnl_usd=0.0,
            distance_to_drawdown_floor_usd=1600.0,
            remaining_daily_loss_usd=1000.0,
            remaining_to_target_usd=2600.0,
        ),
        AccountState(
            account_id="acc-topstep-near",
            label="Topstep 50K Near Target",
            rule_profile_id="prop_topstep_50k",
            account_stage="EVAL_NEAR_TARGET",
            enabled_for_scanning=True,
            priority_rank=2,
            current_balance_usd=52600.0,
            high_water_mark_usd=52600.0,
            realized_daily_pnl_usd=250.0,
            distance_to_drawdown_floor_usd=2000.0,
            remaining_daily_loss_usd=1250.0,
            remaining_to_target_usd=400.0,
        ),
        AccountState(
            account_id="acc-bulenox-floor",
            label="Bulenox 50K Funded Shield",
            rule_profile_id="prop_bulenox_50k",
            account_stage="FUNDED_NEAR_FLOOR",
            enabled_for_scanning=True,
            priority_rank=3,
            current_balance_usd=48500.0,
            high_water_mark_usd=50000.0,
            realized_daily_pnl_usd=-100.0,
            distance_to_drawdown_floor_usd=1000.0,
            remaining_daily_loss_usd=900.0,
        ),
        AccountState(
            account_id="acc-mffu-payout",
            label="MFFU 50K Payout Ready",
            rule_profile_id="prop_mffu_50k",
            account_stage="FUNDED_PAYOUT_READY",
            enabled_for_scanning=True,
            priority_rank=4,
            current_balance_usd=53800.0,
            high_water_mark_usd=53800.0,
            realized_daily_pnl_usd=0.0,
            distance_to_drawdown_floor_usd=3700.0,
            remaining_daily_loss_usd=1200.0,
        ),
    ]
    with container.session_factory() as session:
        existing = session.scalars(select(AccountStateRow)).all()
        for row in existing:
            session.delete(row)
        for acc in demo_accounts:
            session.add(
                AccountStateRow(
                    account_id=acc.account_id,
                    rule_profile_id=acc.rule_profile_id,
                    account_stage=acc.account_stage,
                    enabled_for_scanning=acc.enabled_for_scanning,
                    priority_rank=acc.priority_rank,
                    updated_at_utc=now,
                    payload_json=acc.model_dump_json(),
                )
            )
        session.commit()

    container.active_account_id = "acc-topstep-fresh"
    container.routing_policy = PortfolioRoutingPolicy(
        mode="multi_account_tailored",
        max_correlated_accounts_per_setup=2,
        max_portfolio_dollar_risk_usd=350.0,
        enable_rotation_queue=True,
    )
    _persist_routing_policy(container, container.routing_policy)
    return get_watchman_state(container)


def _persist_routing_policy(container: AppContainer, policy: PortfolioRoutingPolicy) -> None:
    with container.session_factory() as session:
        session.merge(
            CustomStrategyRow(
                item_id="watchman_routing_policy",
                kind="routing_policy",
                payload_json=policy.model_dump_json(),
            )
        )
        session.commit()


@router.post("/watchman/accounts/reset-single-default", response_model=WatchmanStateResponse)
def reset_single_default_account(container: ContainerDep) -> WatchmanStateResponse:
    """Reset accounts back to the single primary JJ Simon 50K Evaluation account."""
    now = datetime.now(UTC)
    default_profile_id = (
        "prop_jjsimon_50k_eval"
        if "prop_jjsimon_50k_eval" in container.rule_profiles
        else "prop_topstep_50k"
        if "prop_topstep_50k" in container.rule_profiles
        else next(iter(container.rule_profiles.keys()), "prop_jjsimon_50k_eval")
    )
    label = (
        container.rule_profiles[default_profile_id].display_name
        if default_profile_id in container.rule_profiles
        else "JJ Simon 50K Eval (1.5R Pass-Speed)"
    )
    default_acc = AccountState(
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
    with container.session_factory() as session:
        existing = session.scalars(select(AccountStateRow)).all()
        for row in existing:
            session.delete(row)
        session.add(
            AccountStateRow(
                account_id=default_acc.account_id,
                rule_profile_id=default_acc.rule_profile_id,
                account_stage=default_acc.account_stage,
                enabled_for_scanning=default_acc.enabled_for_scanning,
                priority_rank=default_acc.priority_rank,
                updated_at_utc=now,
                payload_json=default_acc.model_dump_json(),
            )
        )
        session.commit()

    container.active_account_id = default_acc.account_id
    container.routing_policy = PortfolioRoutingPolicy(
        mode="single_active",
        max_correlated_accounts_per_setup=1,
        enable_rotation_queue=False,
    )
    _persist_routing_policy(container, container.routing_policy)
    return get_watchman_state(container)


@router.get("/watchman/routing-policy", response_model=PortfolioRoutingPolicy)
def get_routing_policy(container: ContainerDep) -> PortfolioRoutingPolicy:
    """Return the active PortfolioRoutingPolicy."""
    return container.routing_policy


@router.put("/watchman/routing-policy", response_model=PortfolioRoutingPolicy)
def update_routing_policy(
    payload: PortfolioRoutingPolicy,
    container: ContainerDep,
) -> PortfolioRoutingPolicy:
    """Update and persist the active PortfolioRoutingPolicy."""
    container.routing_policy = payload
    _persist_routing_policy(container, payload)
    return payload
