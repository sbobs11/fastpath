"""Deterministic position sizing, circuit breakers, and YAML preset loaders."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from pathlib import Path

import yaml

from backend.core.schemas import (
    AccountRiskProfile,
    AccountSnapshot,
    RiskCheckResult,
    StrategyDefinition,
    TradeDirection,
)


def load_strategy_yaml(path: Path) -> StrategyDefinition:
    """Load and strictly validate a portable StrategyDefinition YAML file."""
    raw_content = path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw_content)
    if not isinstance(data, Mapping):
        raise ValueError(f"Strategy YAML '{path}' must parse to a mapping object.")
    return StrategyDefinition.model_validate(data)


def load_risk_profile_yaml(path: Path) -> AccountRiskProfile:
    """Load and strictly validate an AccountRiskProfile YAML file."""
    raw_content = path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw_content)
    if not isinstance(data, Mapping):
        raise ValueError(f"Risk profile YAML '{path}' must parse to a mapping object.")
    return AccountRiskProfile.model_validate(data)


class RiskEngine:
    """Deterministic position sizing and personal vs. prop-firm circuit breaker engine."""

    def evaluate_trade(
        self,
        *,
        profile: AccountRiskProfile,
        account: AccountSnapshot,
        entry_price: float,
        stop_loss_price: float,
        take_profit_targets: Sequence[float],
        direction: TradeDirection,
        point_value_usd: float = 1.0,
    ) -> RiskCheckResult:
        """Evaluate trade geometry, circuit breakers, and deterministic contract/share sizing."""
        effective_daily_pnl = account.realized_daily_pnl_usd + (
            account.unrealized_open_pnl_usd
            if profile.trailing_drawdown_mode == "intraday_unrealized"
            else 0.0
        )
        remaining_daily_loss_buffer_usd = profile.max_daily_loss_usd + effective_daily_pnl

        remaining_trailing_dd_buffer_usd: float | None = None
        if (
            profile.profile_type == "prop_firm_guardrails"
            and profile.max_trailing_drawdown_usd is not None
        ):
            floor_equity = account.high_water_mark_usd - profile.max_trailing_drawdown_usd
            effective_equity = account.current_equity_usd + (
                account.unrealized_open_pnl_usd
                if profile.trailing_drawdown_mode == "intraday_unrealized"
                else 0.0
            )
            remaining_trailing_dd_buffer_usd = effective_equity - floor_equity

        if direction == "flat_stand_aside":
            return RiskCheckResult(
                approved=False,
                circuit_breaker_triggered=False,
                recommended_quantity=0,
                dollar_risk_usd=0.0,
                reward_to_risk=0.0,
                remaining_daily_loss_buffer_usd=remaining_daily_loss_buffer_usd,
                remaining_trailing_dd_buffer_usd=remaining_trailing_dd_buffer_usd,
                rejection_reasons=["Direction is flat_stand_aside"],
            )

        rejection_reasons: list[str] = []

        daily_loss_breached = remaining_daily_loss_buffer_usd <= 0.0
        if daily_loss_breached:
            rejection_reasons.append(
                f"Daily loss circuit breaker triggered "
                f"(remaining buffer: ${remaining_daily_loss_buffer_usd:.2f})"
            )

        trailing_dd_breached = (
            remaining_trailing_dd_buffer_usd is not None
            and remaining_trailing_dd_buffer_usd <= 0.0
        )
        if trailing_dd_breached and remaining_trailing_dd_buffer_usd is not None:
            rejection_reasons.append(
                f"Prop-firm trailing drawdown circuit breaker triggered "
                f"(remaining buffer: ${remaining_trailing_dd_buffer_usd:.2f})"
            )

        max_positions_breached = account.open_positions_count >= profile.max_concurrent_positions
        if max_positions_breached:
            rejection_reasons.append(
                f"Max concurrent positions reached "
                f"({account.open_positions_count}/{profile.max_concurrent_positions})"
            )

        circuit_breaker_triggered = (
            daily_loss_breached or trailing_dd_breached or max_positions_breached
        )

        geometry_valid = True
        if point_value_usd <= 0.0:
            geometry_valid = False
            rejection_reasons.append("point_value_usd must be positive")
        if entry_price <= 0.0 or stop_loss_price <= 0.0:
            geometry_valid = False
            rejection_reasons.append("entry_price and stop_loss_price must be positive")
        if not take_profit_targets or take_profit_targets[0] <= 0.0:
            geometry_valid = False
            rejection_reasons.append("At least one positive take_profit_target is required")

        stop_dist = abs(entry_price - stop_loss_price)
        if stop_dist <= 0.0:
            geometry_valid = False
            rejection_reasons.append("Stop distance must be greater than zero")

        if geometry_valid:
            primary_target = take_profit_targets[0]
            if direction == "long":
                if stop_loss_price >= entry_price:
                    geometry_valid = False
                    rejection_reasons.append(
                        "Invalid long geometry: stop_loss_price must be below entry_price"
                    )
                if primary_target <= entry_price:
                    geometry_valid = False
                    rejection_reasons.append(
                        "Invalid long geometry: primary take_profit_target must be above "
                        "entry_price"
                    )
            else:
                if stop_loss_price <= entry_price:
                    geometry_valid = False
                    rejection_reasons.append(
                        "Invalid short geometry: stop_loss_price must be above entry_price"
                    )
                if primary_target >= entry_price:
                    geometry_valid = False
                    rejection_reasons.append(
                        "Invalid short geometry: primary take_profit_target must be below "
                        "entry_price"
                    )

        reward_to_risk = 0.0
        if geometry_valid:
            reward_to_risk = round(abs(take_profit_targets[0] - entry_price) / stop_dist, 3)
            if reward_to_risk < profile.min_reward_to_risk:
                rejection_reasons.append(
                    f"Reward-to-risk {reward_to_risk:.3f} is below minimum "
                    f"{profile.min_reward_to_risk:.2f}"
                )

        target_risk_budget = account.current_equity_usd * (profile.risk_per_trade_pct / 100.0)
        effective_risk_budget = min(
            target_risk_budget,
            max(0.0, remaining_daily_loss_buffer_usd),
        )
        if remaining_trailing_dd_buffer_usd is not None:
            effective_risk_budget = min(
                effective_risk_budget,
                max(0.0, remaining_trailing_dd_buffer_usd),
            )

        per_unit_risk = stop_dist * point_value_usd if geometry_valid else 0.0
        candidate_quantity = 0
        if geometry_valid and per_unit_risk > 0.0:
            raw_qty = math.floor(effective_risk_budget / per_unit_risk)
            candidate_quantity = min(profile.max_contracts_or_shares, max(0, raw_qty))
            if candidate_quantity == 0 and not rejection_reasons:
                rejection_reasons.append("Risk budget insufficient for minimum 1 contract/share")

        approved = len(rejection_reasons) == 0 and candidate_quantity >= 1
        recommended_quantity = candidate_quantity if approved else 0
        dollar_risk_usd = round(recommended_quantity * per_unit_risk, 2) if approved else 0.0

        return RiskCheckResult(
            approved=approved,
            circuit_breaker_triggered=circuit_breaker_triggered,
            recommended_quantity=recommended_quantity,
            dollar_risk_usd=dollar_risk_usd,
            reward_to_risk=reward_to_risk,
            remaining_daily_loss_buffer_usd=remaining_daily_loss_buffer_usd,
            remaining_trailing_dd_buffer_usd=remaining_trailing_dd_buffer_usd,
            rejection_reasons=rejection_reasons,
        )
