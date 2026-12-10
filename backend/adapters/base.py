"""Abstract provider adapter contracts enforcing HITL non-execution invariants."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any, Final

from backend.core.schemas import (
    AccountSnapshot,
    CapabilitiesManifest,
    MarketContextPayload,
    OrderTicketDraft,
    PositionSnapshot,
    TradeRecommendationCard,
)

FORBIDDEN_EXECUTION_METHODS: Final[frozenset[str]] = frozenset(
    {
        "place_order",
        "submit_order",
        "execute_order",
        "send_live_order",
        "auto_trade",
        "market_order_live",
    }
)


class AdapterError(Exception):
    """Base exception for provider adapter failures."""


class CapabilityUnsupportedError(AdapterError):
    """Raised when an adapter is asked to perform an unsupported capability."""


class HITLViolationError(AdapterError):
    """Raised when code or configuration attempts to bypass human-in-the-loop safety."""


class WebhookValidationError(AdapterError):
    """Raised when an incoming charting webhook payload fails normalization."""


def _assert_no_forbidden_execution_methods(cls: type[Any]) -> None:
    forbidden = FORBIDDEN_EXECUTION_METHODS.intersection(cls.__dict__.keys())
    if forbidden:
        joined = ", ".join(sorted(forbidden))
        raise HITLViolationError(
            f"Adapter class '{cls.__name__}' defines forbidden live execution method(s): {joined}"
        )


class BrokerAdapter(ABC):
    """Read-only broker state and non-executing order ticket drafting interface."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        _assert_no_forbidden_execution_methods(cls)

    @abstractmethod
    def get_capabilities(self) -> CapabilitiesManifest:
        """Return explicit broker capabilities so callers degrade gracefully."""

    @abstractmethod
    def get_account_snapshot(self) -> AccountSnapshot:
        """Read current equity, high-water mark, and PnL state."""

    @abstractmethod
    def get_positions(self) -> list[PositionSnapshot]:
        """Read currently open broker positions."""

    @abstractmethod
    def draft_order_ticket(self, card: TradeRecommendationCard) -> OrderTicketDraft:
        """Stage a non-executing order ticket draft for manual trader confirmation."""


class ChartingAdapter(ABC):
    """Charting / alert provider interface normalizing signals to MarketContextPayload."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        _assert_no_forbidden_execution_methods(cls)

    @abstractmethod
    def get_capabilities(self) -> CapabilitiesManifest:
        """Return explicit charting capabilities."""

    @abstractmethod
    def parse_webhook(self, raw_payload: Mapping[str, Any]) -> MarketContextPayload:
        """Normalize a raw provider webhook into a validated MarketContextPayload."""
