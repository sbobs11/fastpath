"""Mock read-only broker adapter with non-executing order ticket draft staging."""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from backend.adapters.base import AdapterError, BrokerAdapter, CapabilityUnsupportedError
from backend.core.schemas import (
    AccountSnapshot,
    CapabilitiesManifest,
    OrderTicketDraft,
    PositionSnapshot,
    TradeRecommendationCard,
)


def _default_snapshot() -> AccountSnapshot:
    return AccountSnapshot(
        account_alias="SIM-PROP-50K",
        current_equity_usd=50400.0,
        high_water_mark_usd=50600.0,
        realized_daily_pnl_usd=150.0,
        unrealized_open_pnl_usd=0.0,
        open_positions_count=0,
    )


class MockBrokerAdapter(BrokerAdapter):
    """Simulated read-only broker adapter that stages unsigned HITL ticket drafts only."""

    def __init__(
        self,
        initial_snapshot: AccountSnapshot | None = None,
        positions: list[PositionSnapshot] | None = None,
        can_draft_orders: bool = True,
    ) -> None:
        self._snapshot: AccountSnapshot = (
            initial_snapshot if initial_snapshot is not None else _default_snapshot()
        )
        self._positions: list[PositionSnapshot] = list(positions) if positions is not None else []
        self._can_draft_orders: bool = can_draft_orders

    def update_account_snapshot(self, snapshot: AccountSnapshot) -> None:
        """Replace the in-memory account snapshot for simulation scenarios."""
        self._snapshot = snapshot

    def set_positions(self, positions: list[PositionSnapshot]) -> None:
        """Replace the in-memory open position list for simulation scenarios."""
        self._positions = list(positions)

    def get_capabilities(self) -> CapabilitiesManifest:
        """Return explicit simulated broker capabilities."""
        return CapabilitiesManifest(
            provider_id="mock_broker",
            display_name="Rockson Sim Broker (Read-Only + Draft)",
            adapter_type="broker",
            can_stream_quotes=False,
            can_receive_webhooks=False,
            can_read_positions=True,
            can_draft_orders=self._can_draft_orders,
            supports_mcp=False,
            connection_state="mock",
        )

    def get_account_snapshot(self) -> AccountSnapshot:
        """Return the current read-only account equity and PnL snapshot."""
        return self._snapshot

    def get_positions(self) -> list[PositionSnapshot]:
        """Return currently open simulated positions."""
        return list(self._positions)

    def draft_order_ticket(self, card: TradeRecommendationCard) -> OrderTicketDraft:
        """Stage a strictly non-executing order ticket draft for manual trader review."""
        if not self._can_draft_orders:
            raise CapabilityUnsupportedError(
                "MockBrokerAdapter capability 'can_draft_orders' is disabled."
            )

        if (
            card.action_status == "BLOCKED_BY_RISK_ENGINE"
            or card.action_status == "DISMISSED"
            or card.direction == "flat_stand_aside"
            or card.recommended_quantity < 1
            or not card.risk_check.approved
            or card.risk_check.circuit_breaker_triggered
        ):
            raise AdapterError(
                f"Cannot stage order ticket draft for card '{card.card_id}': "
                f"status={card.action_status}, direction={card.direction}, "
                f"recommended_quantity={card.recommended_quantity}."
            )

        side: Literal["BUY", "SELL"] = "BUY" if card.direction == "long" else "SELL"
        return OrderTicketDraft(
            draft_id=f"draft-{uuid4().hex[:10]}",
            broker_provider_id="mock_broker",
            symbol=card.symbol,
            side=side,
            quantity=card.recommended_quantity,
            entry_type="LIMIT",
            limit_price=card.entry_price,
            stop_loss_price=card.stop_loss_price,
            take_profit_price=card.take_profit_targets[0],
            execution_mode="NON_EXECUTING_DRAFT",
            auto_execute=False,
            human_confirmation_instructions=(
                "NON-EXECUTING DRAFT ONLY: Review price levels and submit manually "
                "in your broker terminal."
            ),
        )
