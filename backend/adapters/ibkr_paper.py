"""Local IBKR Paper (DU... only, transmit=False) broker adapter with HITL safety guards."""

from __future__ import annotations

import importlib
import os
import re
from datetime import UTC, datetime
from typing import Any, Final, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.adapters.base import (
    AdapterError,
    BrokerAdapter,
    CapabilityUnsupportedError,
    HITLViolationError,
)
from backend.core.schemas import (
    DEFAULT_FUTURES_CONTRACTS,
    AccountSnapshot,
    CapabilitiesManifest,
    FuturesRootSymbol,
    OHLCVBar,
    OrderTicketDraft,
    PositionSnapshot,
    SetupTimeframe,
    TailoredOrderPlan,
    TradeDirection,
    TradeRecommendationCard,
)

PAPER_ACCOUNT_RE: Final[re.Pattern[str]] = re.compile(r"^DU[A-Z0-9]{4,}$")
FORBIDDEN_LIVE_PORTS: Final[frozenset[int]] = frozenset({7496, 4001})
_ACTIONABLE_ROUTING_DECISIONS: Final[frozenset[str]] = frozenset(
    {"EXECUTE_MANUAL", "DOWNSIZED_FOR_STATE"}
)
_TIMEFRAME_TO_IB_BAR_SIZE: Final[dict[SetupTimeframe, str]] = {
    "1m": "1 min",
    "5m": "5 mins",
    "15m": "15 mins",
}


def validate_paper_account_id(account_id: str) -> str:
    """Enforce IBKR paper-only DU... account prefix; block live accounts unconditionally."""
    cleaned = account_id.strip().upper()
    if not PAPER_ACCOUNT_RE.fullmatch(cleaned):
        raise HITLViolationError(
            "IBKRPaperAdapter strictly requires a paper account ID matching 'DU...' "
            f"(got '{mask_account_id(account_id)}'). Live accounts are hard-blocked."
        )
    return cleaned


def validate_paper_port(port: int) -> int:
    """Block IBKR live TWS/Gateway ports (7496, 4001) and out-of-range TCP ports."""
    if port in FORBIDDEN_LIVE_PORTS:
        raise HITLViolationError(
            f"Port {port} is a known IBKR LIVE port and is permanently blocked. "
            "Use paper port 7497 (TWS Paper) or 4002 (IB Gateway Paper)."
        )
    if not (1 <= port <= 65535):
        raise HITLViolationError(f"Invalid IBKR TCP port: {port}.")
    return port


def mask_account_id(account_id: str | None) -> str:
    """Return a non-sensitive masked display token for an IBKR account identifier."""
    if not account_id or not account_id.strip():
        return "unconfigured"
    cleaned = account_id.strip()
    if len(cleaned) <= 5:
        return f"{cleaned[:2]}***"
    return f"{cleaned[:2]}***{cleaned[-3:]}"


class IBKRUntransmittedBracket(BaseModel):
    """Strictly untransmitted (transmit=False) bracket order staged in IBKR Paper TWS."""

    model_config = ConfigDict(extra="forbid")

    account_id: str = Field(min_length=6)
    symbol: FuturesRootSymbol
    front_month_code: str = Field(min_length=3)
    side: Literal["BUY", "SELL"]
    quantity: int = Field(ge=1)
    entry_limit_price: float = Field(gt=0.0)
    stop_loss_price: float = Field(gt=0.0)
    take_profit_price: float = Field(gt=0.0)
    transmit: Literal[False] = False
    outside_rth: bool = False

    @field_validator("account_id")
    @classmethod
    def _validate_account(cls, value: str) -> str:
        return validate_paper_account_id(value)


class IBKRPaperFill(BaseModel):
    """Normalized execution fill reported by IBKR Paper for TradeOutcome reconciliation."""

    model_config = ConfigDict(extra="forbid")

    execution_id: str = Field(min_length=1)
    symbol: FuturesRootSymbol
    side: Literal["BUY", "SELL"]
    quantity: int = Field(ge=1)
    fill_price: float = Field(gt=0.0)
    commission_usd: float = Field(default=0.0, ge=0.0)
    executed_at_utc: datetime


class IBKRPaperTransport(Protocol):
    """Injectable transport protocol allowing offline cassette tests without TWS."""

    def is_connected(self) -> bool: ...

    def fetch_account_summary(self, account_id: str) -> AccountSnapshot: ...

    def fetch_positions(self, account_id: str) -> list[PositionSnapshot]: ...

    def fetch_historical_bars(
        self,
        *,
        symbol: FuturesRootSymbol,
        front_month_code: str,
        timeframe: SetupTimeframe,
        bar_count: int,
    ) -> list[OHLCVBar]: ...

    def stage_untransmitted_bracket(self, bracket: IBKRUntransmittedBracket) -> str: ...

    def fetch_recent_fills(self, account_id: str) -> list[IBKRPaperFill]: ...


def _to_futures_root(symbol: str) -> FuturesRootSymbol:
    normalized = symbol.strip().upper()
    if normalized == "MNQ" or normalized.startswith("MNQ"):
        return "MNQ"
    if normalized == "NQ" or normalized.startswith("NQ"):
        return "NQ"
    if normalized == "MES" or normalized.startswith("MES"):
        return "MES"
    if normalized == "ES" or normalized.startswith("ES"):
        return "ES"
    raise AdapterError(
        f"IBKRPaperAdapter currently supports futures roots MNQ/NQ/MES/ES (got '{symbol}')."
    )


def _front_month_to_yyyymm(front_month_code: str, symbol: FuturesRootSymbol) -> str:
    """Convert metadata code like MNQH27 -> 202703 for IBKR Future contract lookup."""
    month_map = {"H": "03", "M": "06", "U": "09", "Z": "12"}
    suffix = front_month_code.upper().removeprefix(symbol)
    if len(suffix) == 3 and suffix[0] in month_map and suffix[1:].isdigit():
        return f"20{suffix[1:]}{month_map[suffix[0]]}"
    return "202703"


class IBAsyncPaperTransport:
    """Optional live transport using ``ib_async`` against local TWS Paper / IB Gateway Paper."""

    def __init__(self, *, host: str = "127.0.0.1", port: int = 7497, client_id: int = 41) -> None:
        self.host = host
        self.port = validate_paper_port(port)
        self.client_id = client_id
        self._ib: Any = None

    def connect(self) -> None:
        """Lazy-import ``ib_async`` and connect to local paper TWS/Gateway."""
        ib_mod = importlib.import_module("ib_async")
        ib = ib_mod.IB()
        ib.connect(self.host, self.port, clientId=self.client_id, readonly=False)
        self._ib = ib

    def disconnect(self) -> None:
        """Close the local TWS/Gateway socket cleanly."""
        if self._ib is not None and self._ib.isConnected():
            self._ib.disconnect()

    def is_connected(self) -> bool:
        """Return True when an active TWS/Gateway socket exists."""
        return bool(self._ib is not None and self._ib.isConnected())

    def fetch_account_summary(self, account_id: str) -> AccountSnapshot:
        """Read paper account equity snapshot from TWS."""
        safe_id = validate_paper_account_id(account_id)
        if not self.is_connected():
            raise CapabilityUnsupportedError("IBKR Paper TWS/Gateway is not connected.")
        summary = self._ib.accountSummary(safe_id)
        values: dict[str, float] = {}
        for item in summary:
            try:
                values[str(item.tag)] = float(item.value)
            except (TypeError, ValueError):
                continue
        equity = max(0.01, values.get("NetLiquidation", 50000.0))
        daily_pnl = values.get("RealizedPnL", 0.0)
        unrealized = values.get("UnrealizedPnL", 0.0)
        positions = self.fetch_positions(safe_id)
        return AccountSnapshot(
            account_alias=mask_account_id(safe_id),
            current_equity_usd=round(equity, 2),
            high_water_mark_usd=round(max(equity, 50000.0), 2),
            realized_daily_pnl_usd=round(daily_pnl, 2),
            unrealized_open_pnl_usd=round(unrealized, 2),
            open_positions_count=len(positions),
        )

    def fetch_positions(self, account_id: str) -> list[PositionSnapshot]:
        """Read currently open paper positions from TWS."""
        safe_id = validate_paper_account_id(account_id)
        if not self.is_connected():
            raise CapabilityUnsupportedError("IBKR Paper TWS/Gateway is not connected.")
        result: list[PositionSnapshot] = []
        for pos in self._ib.positions(safe_id):
            qty = float(pos.position)
            if qty == 0.0:
                continue
            avg_cost = float(pos.avgCost)
            result.append(
                PositionSnapshot(
                    symbol=str(pos.contract.symbol),
                    quantity=int(round(qty)),
                    average_entry_price=max(0.01, avg_cost),
                    unrealized_pnl_usd=0.0,
                )
            )
        return result

    def fetch_historical_bars(
        self,
        *,
        symbol: FuturesRootSymbol,
        front_month_code: str,
        timeframe: SetupTimeframe,
        bar_count: int,
    ) -> list[OHLCVBar]:
        """Pull recent closed CME futures RTH bars from TWS."""
        if not self.is_connected():
            raise CapabilityUnsupportedError("IBKR Paper TWS/Gateway is not connected.")
        ib_mod = importlib.import_module("ib_async")
        expiry = _front_month_to_yyyymm(front_month_code, symbol)
        contract = ib_mod.Future(symbol=symbol, lastTradeDateOrContractMonth=expiry, exchange="CME")
        self._ib.qualifyContracts(contract)
        bar_size = _TIMEFRAME_TO_IB_BAR_SIZE[timeframe]
        duration_sec = max(3600, bar_count * 60 * 15)
        raw_bars = self._ib.reqHistoricalData(
            contract,
            endDateTime="",
            durationStr=f"{duration_sec} S",
            barSizeSetting=bar_size,
            whatToShow="TRADES",
            useRTH=True,
            formatDate=2,
        )
        bars: list[OHLCVBar] = []
        for bar in list(raw_bars)[-bar_count:]:
            dt = bar.date if isinstance(bar.date, datetime) else datetime.now(UTC)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            bars.append(
                OHLCVBar(
                    timestamp_utc=dt.astimezone(UTC),
                    open=float(bar.open),
                    high=float(bar.high),
                    low=float(bar.low),
                    close=float(bar.close),
                    volume=max(0.0, float(bar.volume)),
                )
            )
        return bars

    def stage_untransmitted_bracket(self, bracket: IBKRUntransmittedBracket) -> str:
        """Stage a parent/TP/SL bracket order in TWS Paper with transmit=False on every leg."""
        safe_id = validate_paper_account_id(bracket.account_id)
        if not self.is_connected():
            raise CapabilityUnsupportedError("IBKR Paper TWS/Gateway is not connected.")
        ib_mod = importlib.import_module("ib_async")
        expiry = _front_month_to_yyyymm(bracket.front_month_code, bracket.symbol)
        contract = ib_mod.Future(
            symbol=bracket.symbol,
            lastTradeDateOrContractMonth=expiry,
            exchange="CME",
        )
        self._ib.qualifyContracts(contract)

        legs = self._ib.bracketOrder(
            action=bracket.side,
            quantity=bracket.quantity,
            limitPrice=bracket.entry_limit_price,
            takeProfitPrice=bracket.take_profit_price,
            stopLossPrice=bracket.stop_loss_price,
        )
        for leg in legs:
            leg.account = safe_id
            leg.transmit = False
            leg.outsideRth = bracket.outside_rth
            if leg.transmit is not False:
                raise HITLViolationError("Refusing to stage IBKR order leg with transmit != False.")

        staged_id = f"ibkr-draft-{uuid4().hex[:10]}"
        for leg in legs:
            trade = self._ib.placeOrder(contract, leg)
            if getattr(trade, "order", None) is not None and getattr(trade.order, "orderId", None):
                staged_id = f"ibkr-paper-{trade.order.orderId}"
        return staged_id

    def fetch_recent_fills(self, account_id: str) -> list[IBKRPaperFill]:
        """Read recent execution fills from TWS Paper for TradeOutcome logging."""
        safe_id = validate_paper_account_id(account_id)
        if not self.is_connected():
            raise CapabilityUnsupportedError("IBKR Paper TWS/Gateway is not connected.")
        fills: list[IBKRPaperFill] = []
        for fill in self._ib.fills():
            execution = fill.execution
            if str(getattr(execution, "acctNumber", "")) != safe_id:
                continue
            exec_time = getattr(execution, "time", datetime.now(UTC))
            if exec_time.tzinfo is None:
                exec_time = exec_time.replace(tzinfo=UTC)
            comm_report = getattr(fill, "commissionReport", None)
            commission = float(getattr(comm_report, "commission", 0.0) or 0.0)
            root = _to_futures_root(str(fill.contract.symbol))
            side_raw = str(getattr(execution, "side", "BOT")).upper()
            side: Literal["BUY", "SELL"] = "BUY" if side_raw in {"BOT", "BUY"} else "SELL"
            fills.append(
                IBKRPaperFill(
                    execution_id=str(execution.execId),
                    symbol=root,
                    side=side,
                    quantity=max(1, int(round(float(execution.shares)))),
                    fill_price=float(execution.price),
                    commission_usd=max(0.0, commission),
                    executed_at_utc=exec_time.astimezone(UTC),
                )
            )
        return fills


class IBKRPaperAdapter(BrokerAdapter):
    """Capability-aware read-only & untransmitted-bracket adapter for IBKR Paper (DU...)."""

    def __init__(
        self,
        *,
        account_id: str | None = None,
        host: str = "127.0.0.1",
        port: int = 7497,
        client_id: int = 41,
        transport: IBKRPaperTransport | None = None,
    ) -> None:
        self.host = host
        self.port = validate_paper_port(port)
        self.client_id = client_id
        self.account_id: str | None = (
            validate_paper_account_id(account_id)
            if account_id is not None and account_id.strip()
            else None
        )
        self._transport = transport

    @classmethod
    def from_env(cls) -> IBKRPaperAdapter:
        """Build an IBKRPaperAdapter from environment variables without crashing when unset."""
        raw_account = os.environ.get("IBKR_ACCOUNT_ID", "").strip()
        host = os.environ.get("IBKR_HOST", "127.0.0.1").strip() or "127.0.0.1"
        raw_port = os.environ.get("IBKR_PORT", "7497").strip() or "7497"
        raw_client_id = os.environ.get("IBKR_CLIENT_ID", "41").strip() or "41"
        port = validate_paper_port(int(raw_port))
        client_id = int(raw_client_id)
        return cls(
            account_id=raw_account or None,
            host=host,
            port=port,
            client_id=client_id,
            transport=None,
        )

    def is_connected(self) -> bool:
        """Return True only when a valid DU... account and live transport are connected."""
        return bool(
            self.account_id is not None
            and self._transport is not None
            and self._transport.is_connected()
        )

    def connect_local(
        self,
        *,
        account_id: str,
        host: str = "127.0.0.1",
        port: int = 7497,
        client_id: int = 41,
    ) -> None:
        """Connect to local IBKR TWS Paper / IB Gateway Paper using ``ib_async``."""
        safe_id = validate_paper_account_id(account_id)
        safe_port = validate_paper_port(port)
        clean_host = host.strip() or "127.0.0.1"

        self.disconnect_local()
        transport = IBAsyncPaperTransport(host=clean_host, port=safe_port, client_id=client_id)
        try:
            transport.connect()
        except ModuleNotFoundError as exc:
            raise CapabilityUnsupportedError(
                "Optional dependency 'ib-async' is not installed. "
                "Install it with: backend/.venv/bin/pip install 'ib-async>=1.0.3'"
            ) from exc
        except Exception as exc:
            raise CapabilityUnsupportedError(
                f"Failed to connect to IBKR Paper TWS/Gateway at {clean_host}:{safe_port}: {exc}"
            ) from exc

        self.account_id = safe_id
        self.host = clean_host
        self.port = safe_port
        self.client_id = client_id
        self._transport = transport

    def disconnect_local(self) -> None:
        """Cleanly close any active local IBKR Paper transport socket."""
        transport = self._transport
        if transport is not None:
            disconnect_fn = getattr(transport, "disconnect", None)
            if callable(disconnect_fn):
                try:
                    disconnect_fn()
                except Exception:
                    pass
        self._transport = None

    def _require_connected(self) -> tuple[str, IBKRPaperTransport]:
        if self.account_id is None:
            raise CapabilityUnsupportedError(
                "IBKR_ACCOUNT_ID (DU...) is not configured. Run FastPath locally beside TWS Paper."
            )
        safe_id = validate_paper_account_id(self.account_id)
        if self._transport is None or not self._transport.is_connected():
            raise CapabilityUnsupportedError(
                f"IBKR Paper TWS/Gateway is disconnected ({self.host}:{self.port})."
            )
        return safe_id, self._transport

    def get_capabilities(self) -> CapabilitiesManifest:
        """Return explicit IBKR Paper capabilities degrading cleanly when offline."""
        connected = self.is_connected()
        masked = mask_account_id(self.account_id)
        notes = (
            f"Paper-only ({masked}, transmit=False) on {self.host}:{self.port}."
            if connected
            else (
                f"Offline — set IBKR_ACCOUNT_ID=DU... and start TWS Paper ({self.host}:{self.port})"
                " to poll CME bars and stage untransmitted brackets."
            )
        )
        return CapabilitiesManifest(
            provider_id="ibkr_paper",
            display_name="IBKR Paper (TWS/Gateway DU... Untransmitted)",
            adapter_type="broker",
            can_stream_quotes=connected,
            can_receive_webhooks=False,
            can_read_positions=connected,
            can_draft_orders=connected,
            supports_mcp=False,
            connection_state="connected" if connected else "disconnected",
            notes=notes,
        )

    def get_account_snapshot(self) -> AccountSnapshot:
        """Read paper account equity snapshot."""
        safe_id, transport = self._require_connected()
        return transport.fetch_account_summary(safe_id)

    def get_positions(self) -> list[PositionSnapshot]:
        """Read open paper positions."""
        safe_id, transport = self._require_connected()
        return transport.fetch_positions(safe_id)

    def fetch_closed_bars(
        self,
        symbol: FuturesRootSymbol,
        timeframe: SetupTimeframe = "5m",
        bar_count: int = 12,
    ) -> list[OHLCVBar]:
        """Fetch recent closed CME futures bars from IBKR Paper."""
        _safe_id, transport = self._require_connected()
        spec = DEFAULT_FUTURES_CONTRACTS[symbol]
        code = spec.front_month_code or f"{symbol}H27"
        return transport.fetch_historical_bars(
            symbol=symbol,
            front_month_code=code,
            timeframe=timeframe,
            bar_count=bar_count,
        )

    def fetch_recent_fills(self) -> list[IBKRPaperFill]:
        """Read recent IBKR Paper fills for TradeOutcome reconciliation."""
        safe_id, transport = self._require_connected()
        return transport.fetch_recent_fills(safe_id)

    def draft_order_ticket(self, card: TradeRecommendationCard) -> OrderTicketDraft:
        """Stage an untransmitted IBKR Paper bracket from a legacy TradeRecommendationCard."""
        safe_id, transport = self._require_connected()
        if (
            card.action_status == "BLOCKED_BY_RISK_ENGINE"
            or card.action_status == "DISMISSED"
            or card.direction == "flat_stand_aside"
            or card.recommended_quantity < 1
            or not card.risk_check.approved
            or card.risk_check.circuit_breaker_triggered
        ):
            raise AdapterError(
                f"Cannot stage IBKR Paper bracket for card '{card.card_id}': "
                f"status={card.action_status}, direction={card.direction}, "
                f"recommended_quantity={card.recommended_quantity}."
            )

        root = _to_futures_root(card.symbol)
        spec = DEFAULT_FUTURES_CONTRACTS[root]
        side: Literal["BUY", "SELL"] = "BUY" if card.direction == "long" else "SELL"
        bracket = IBKRUntransmittedBracket(
            account_id=safe_id,
            symbol=root,
            front_month_code=spec.front_month_code or f"{root}H27",
            side=side,
            quantity=card.recommended_quantity,
            entry_limit_price=card.entry_price,
            stop_loss_price=card.stop_loss_price,
            take_profit_price=card.take_profit_targets[0],
            transmit=False,
        )
        draft_ref = transport.stage_untransmitted_bracket(bracket)
        return OrderTicketDraft(
            draft_id=draft_ref,
            broker_provider_id="ibkr_paper",
            symbol=root,
            side=side,
            quantity=card.recommended_quantity,
            entry_type="LIMIT",
            limit_price=card.entry_price,
            stop_loss_price=card.stop_loss_price,
            take_profit_price=card.take_profit_targets[0],
            execution_mode="NON_EXECUTING_DRAFT",
            auto_execute=False,
            human_confirmation_instructions=(
                "STAGED UNTRANSMITTED IN IBKR PAPER (transmit=False): "
                "Review levels in TWS and click Transmit manually."
            ),
        )

    def stage_tailored_plan(
        self,
        plan: TailoredOrderPlan,
        *,
        direction: TradeDirection,
        front_month_code: str | None = None,
    ) -> OrderTicketDraft:
        """Stage an untransmitted IBKR Paper bracket from a Slice 1+ TailoredOrderPlan."""
        safe_id, transport = self._require_connected()
        if (
            plan.routing_decision not in _ACTIONABLE_ROUTING_DECISIONS
            or plan.recommended_contracts < 1
            or direction == "flat_stand_aside"
        ):
            raise AdapterError(
                f"Cannot stage IBKR Paper bracket for plan '{plan.plan_id}': "
                f"routing_decision={plan.routing_decision}, contracts={plan.recommended_contracts}."
            )

        spec = DEFAULT_FUTURES_CONTRACTS[plan.execution_symbol]
        resolved_code = front_month_code or spec.front_month_code or f"{plan.execution_symbol}H27"
        side: Literal["BUY", "SELL"] = "BUY" if direction == "long" else "SELL"
        bracket = IBKRUntransmittedBracket(
            account_id=safe_id,
            symbol=plan.execution_symbol,
            front_month_code=resolved_code,
            side=side,
            quantity=plan.recommended_contracts,
            entry_limit_price=plan.entry_price,
            stop_loss_price=plan.stop_loss_price,
            take_profit_price=plan.take_profit_price,
            transmit=False,
        )
        draft_ref = transport.stage_untransmitted_bracket(bracket)
        return OrderTicketDraft(
            draft_id=draft_ref,
            broker_provider_id="ibkr_paper",
            symbol=plan.execution_symbol,
            side=side,
            quantity=plan.recommended_contracts,
            entry_type="LIMIT",
            limit_price=plan.entry_price,
            stop_loss_price=plan.stop_loss_price,
            take_profit_price=plan.take_profit_price,
            execution_mode="NON_EXECUTING_DRAFT",
            auto_execute=False,
            human_confirmation_instructions=(
                "STAGED UNTRANSMITTED IN IBKR PAPER (transmit=False): "
                "Review levels in TWS and click Transmit manually."
            ),
        )
