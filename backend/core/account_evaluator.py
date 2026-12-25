"""State-aware 1 -> N AccountEvaluator and sanitized RuleProfile YAML loader."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import yaml

from backend.api.sanitizer import _INLINE_SECRET_PATTERNS, _is_sensitive_key
from backend.core.patterns import round_to_tick
from backend.core.schemas import (
    DEFAULT_FUTURES_CONTRACTS,
    AccountRoutingDecision,
    AccountStage,
    AccountState,
    ActiveBracketStatus,
    ContractSizeTier,
    FuturesContractSpec,
    FuturesRootSymbol,
    OHLCVBar,
    PlatformTarget,
    PortfolioRoutingPolicy,
    RuleProfile,
    ScheduledCatalystWindow,
    SetupEvaluationEnvelope,
    SetupGrade,
    TailoredOrderPlan,
    TradeSetup,
)

_ET_ZONE = ZoneInfo("America/New_York")
_INDEX_FAMILIES: dict[FuturesRootSymbol, str] = {
    "MNQ": "NQ",
    "NQ": "NQ",
    "MES": "ES",
    "ES": "ES",
}
_SETUP_GRADE_RANK: dict[SetupGrade, int] = {
    "A+": 4,
    "A": 3,
    "B+": 2,
    "B": 1,
    "PASS": 0,
}


class RuleProfileSanitizationError(ValueError):
    """Raised when an imported RuleProfile YAML contains forbidden secret or account keys."""


def _scan_forbidden_yaml_content(value: Any, path_prefix: str = "") -> None:
    if isinstance(value, Mapping):
        for raw_key, nested_val in value.items():
            key_str = str(raw_key)
            full_path = f"{path_prefix}.{key_str}" if path_prefix else key_str
            if _is_sensitive_key(key_str):
                raise RuleProfileSanitizationError(
                    f"Forbidden credential or account field '{full_path}' in RuleProfile YAML."
                )
            _scan_forbidden_yaml_content(nested_val, full_path)
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _scan_forbidden_yaml_content(item, f"{path_prefix}[{idx}]")
    elif isinstance(value, str):
        for pattern in _INLINE_SECRET_PATTERNS:
            if pattern.search(value):
                raise RuleProfileSanitizationError(
                    f"Inline secret pattern detected inside '{path_prefix or 'root'}'."
                )


def parse_rule_profile_yaml(yaml_content: str) -> RuleProfile:
    """Strictly sanitize and validate a declarative RuleProfile YAML string."""
    parsed = yaml.safe_load(yaml_content)
    if not isinstance(parsed, Mapping):
        raise ValueError("RuleProfile YAML must parse to a mapping object.")
    _scan_forbidden_yaml_content(parsed)
    return RuleProfile.model_validate(parsed)


def load_rule_profile_yaml(path: Path) -> RuleProfile:
    """Load, sanitize, and validate a RuleProfile YAML file from disk."""
    return parse_rule_profile_yaml(path.read_text(encoding="utf-8"))


def _parse_flatten_time_et(value: str) -> time | None:
    cleaned = value.upper().replace("ET", "").strip()
    parts = cleaned.split(":")
    if len(parts) != 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
        return time(hour=hour, minute=minute)
    except ValueError:
        return None


def _is_within_flatten_cutoff(clock_utc: datetime, flatten_et_str: str | None) -> bool:
    if not flatten_et_str:
        return False
    cutoff = _parse_flatten_time_et(flatten_et_str)
    if cutoff is None:
        return False
    et_now = clock_utc.astimezone(_ET_ZONE)
    now_minutes = et_now.hour * 60 + et_now.minute
    cutoff_minutes = cutoff.hour * 60 + cutoff.minute
    # Block new intraday entries starting 15 minutes before mandatory flatten up to 17:00 ET.
    return (cutoff_minutes - 15) <= now_minutes < (17 * 60)


def _is_past_session_cutoff(clock_utc: datetime, cutoff_et_str: str | None) -> bool:
    if not cutoff_et_str:
        return False
    cutoff = _parse_flatten_time_et(cutoff_et_str)
    if cutoff is None:
        return False
    et_now = clock_utc.astimezone(_ET_ZONE)
    now_minutes = et_now.hour * 60 + et_now.minute
    cutoff_minutes = cutoff.hour * 60 + cutoff.minute
    # Block new RTH entries from cutoff (e.g. 11:00 ET) through 17:00 ET Globex reset.
    return cutoff_minutes <= now_minutes < (17 * 60)


def compute_drawdown_floor_usd(
    profile: RuleProfile,
    account: AccountState,
) -> float | None:
    """Compute the active drawdown floor respecting static, EOD, intraday, and lock rules."""
    if profile.max_trailing_drawdown_usd is None:
        return None
    if profile.trailing_drawdown_mode == "static":
        return round(profile.starting_equity_usd - profile.max_trailing_drawdown_usd, 2)
    if profile.trailing_drawdown_mode == "intraday_unrealized":
        peak_unrl = max(
            0.0,
            account.unrealized_open_pnl_usd,
            account.active_position.peak_unrealized_pnl_usd
            if account.active_position is not None
            else 0.0,
        )
        eff_hwm = max(
            account.high_water_mark_usd,
            round(account.current_balance_usd + peak_unrl, 2),
        )
    else:
        eff_hwm = account.high_water_mark_usd

    raw_floor = eff_hwm - profile.max_trailing_drawdown_usd
    if profile.drawdown_lock_equity_usd is not None:
        return round(min(raw_floor, profile.drawdown_lock_equity_usd), 2)
    return round(raw_floor, 2)


def compute_remaining_drawdown_usd(
    profile: RuleProfile,
    account: AccountState,
) -> float:
    """Compute remaining drawdown buffer using static, EOD, or intraday trailing math."""
    floor = compute_drawdown_floor_usd(profile, account)
    if floor is None:
        return round(account.distance_to_drawdown_floor_usd, 2)
    if profile.trailing_drawdown_mode == "intraday_unrealized":
        live_unrl = (
            account.active_position.current_unrealized_pnl_usd
            if account.active_position is not None
            else account.unrealized_open_pnl_usd
        )
        eff_equity = account.current_balance_usd + live_unrl
    else:
        eff_equity = account.current_balance_usd
    return round(eff_equity - floor, 2)


def derive_account_stage(
    profile: RuleProfile,
    account: AccountState,
    remaining_dd: float,
) -> AccountStage:
    """Auto-derive lifecycle stage from live equity, target proximity, and payout buffers."""
    if not account.auto_lifecycle_stage or account.account_stage == "PAPER_LEARNING":
        return account.account_stage

    if account.account_stage in {"EVAL_FRESH", "EVAL_NEAR_TARGET"}:
        if profile.profit_target_usd is not None:
            rem_target: float | None = round(
                max(
                    0.0,
                    (profile.starting_equity_usd + profile.profit_target_usd)
                    - account.current_balance_usd,
                ),
                2,
            )
        else:
            rem_target = account.remaining_to_target_usd
        if rem_target is not None and rem_target <= profile.near_target_threshold_usd:
            return "EVAL_NEAR_TARGET"
        return "EVAL_FRESH"

    if account.account_stage in {
        "FUNDED_NEAR_FLOOR",
        "FUNDED_BUILDING_BUFFER",
        "FUNDED_PAYOUT_READY",
    }:
        if remaining_dd <= profile.funded_near_floor_buffer_usd:
            return "FUNDED_NEAR_FLOOR"
        profit_above_start = account.current_balance_usd - profile.starting_equity_usd
        if profile.funded_payout_buffer_usd is not None:
            if (
                profit_above_start >= profile.funded_payout_buffer_usd
                and account.qualifying_winning_days >= profile.min_winning_days_for_payout
            ):
                return "FUNDED_PAYOUT_READY"
            return "FUNDED_BUILDING_BUFFER"
        if account.account_stage == "FUNDED_PAYOUT_READY":
            return "FUNDED_PAYOUT_READY"
        return "FUNDED_BUILDING_BUFFER"

    return account.account_stage


def update_active_position_from_bars(
    account: AccountState,
    profile: RuleProfile,
    bars: Sequence[OHLCVBar],
    bar_symbol: FuturesRootSymbol,
) -> AccountState:
    """Track MFE, intraday trailing HWM ratchet, and stop/target hits on an open position."""
    pos = account.active_position
    if pos is None or not bars:
        return account
    if _INDEX_FAMILIES[bar_symbol] != _INDEX_FAMILIES[pos.symbol]:
        return account

    exec_spec = DEFAULT_FUTURES_CONTRACTS[pos.execution_symbol]
    eligible_bars = [b for b in bars if b.timestamp_utc > pos.opened_at_utc]
    mtm_bar = eligible_bars[-1] if eligible_bars else bars[-1]

    peak_price = pos.peak_favorable_price
    bracket_status: ActiveBracketStatus = pos.bracket_hit_status
    for bar in eligible_bars:
        if pos.direction == "long":
            peak_price = max(peak_price, bar.high)
            if bracket_status == "OPEN":
                if bar.low <= pos.stop_loss_price:
                    bracket_status = "STOP_HIT"
                elif bar.high >= pos.take_profit_price:
                    bracket_status = "TARGET_HIT"
        else:
            peak_price = min(peak_price, bar.low)
            if bracket_status == "OPEN":
                if bar.high >= pos.stop_loss_price:
                    bracket_status = "STOP_HIT"
                elif bar.low <= pos.take_profit_price:
                    bracket_status = "TARGET_HIT"

    favorable_pts = max(
        0.0,
        (peak_price - pos.entry_price)
        if pos.direction == "long"
        else (pos.entry_price - peak_price),
    )
    peak_unrl = round(
        max(
            pos.peak_unrealized_pnl_usd,
            favorable_pts * exec_spec.point_value_usd * pos.contracts,
        ),
        2,
    )
    curr_pts = (
        (mtm_bar.close - pos.entry_price)
        if pos.direction == "long"
        else (pos.entry_price - mtm_bar.close)
    )
    curr_unrl = round(curr_pts * exec_spec.point_value_usd * pos.contracts, 2)

    updated_pos = pos.model_copy(
        update={
            "peak_favorable_price": peak_price,
            "peak_unrealized_pnl_usd": peak_unrl,
            "current_unrealized_pnl_usd": curr_unrl,
            "bracket_hit_status": bracket_status,
        }
    )

    if profile.trailing_drawdown_mode == "intraday_unrealized":
        next_hwm = max(
            account.high_water_mark_usd,
            round(account.current_balance_usd + peak_unrl, 2),
        )
    else:
        next_hwm = account.high_water_mark_usd

    interim = account.model_copy(
        update={
            "active_position": updated_pos,
            "high_water_mark_usd": next_hwm,
            "unrealized_open_pnl_usd": curr_unrl,
            "open_positions_count": max(1, account.open_positions_count),
        }
    )
    eff_daily_pnl = interim.realized_daily_pnl_usd + (
        curr_unrl if profile.trailing_drawdown_mode == "intraday_unrealized" else 0.0
    )
    next_daily_left = round(profile.max_daily_loss_usd + eff_daily_pnl, 2)
    next_dd_left = compute_remaining_drawdown_usd(profile, interim)
    return interim.model_copy(
        update={
            "remaining_daily_loss_usd": next_daily_left,
            "distance_to_drawdown_floor_usd": next_dd_left,
        }
    )


def _is_in_news_blackout(
    clock_utc: datetime,
    blackout_minutes: int,
    catalysts: Sequence[ScheduledCatalystWindow],
) -> ScheduledCatalystWindow | None:
    if blackout_minutes <= 0 or not catalysts:
        return None
    window_seconds = blackout_minutes * 60.0
    for catalyst in catalysts:
        if catalyst.impact != "high":
            continue
        delta = abs((clock_utc - catalyst.release_at_utc).total_seconds())
        if delta <= window_seconds:
            return catalyst
    return None


def _effective_contract_caps(
    profile: RuleProfile,
    current_balance_usd: float,
) -> tuple[int, int]:
    max_micro = profile.max_micro_contracts
    max_mini = profile.max_mini_contracts
    if profile.scaling_tiers:
        profit_buffer = max(0.0, current_balance_usd - profile.starting_equity_usd)
        eligible = [
            tier for tier in profile.scaling_tiers if profit_buffer >= tier.min_profit_buffer_usd
        ]
        if eligible:
            best = max(eligible, key=lambda tier: tier.min_profit_buffer_usd)
            max_micro = min(max_micro, best.max_micro_contracts)
            max_mini = min(max_mini, best.max_mini_contracts)
    return max_micro, max_mini


def _format_atm_template_hint(
    platform_target: PlatformTarget,
    stop_ticks: int,
    target_ticks: int,
    stop_loss_price: float,
    take_profit_price: float,
) -> str:
    if platform_target in {"topstepx", "tradovate", "ninjatrader"}:
        if stop_ticks == 100 and target_ticks == 152:
            return "ATM 25/38 · 100t SL / 152t TP"
        if stop_ticks == 200 and target_ticks == 304:
            return "ATM 50/76 · 200t SL / 304t TP"
        return f"Custom ATM · {stop_ticks}t SL / {target_ticks}t TP"
    if platform_target == "ibkr_paper":
        return f"IBKR Paper Bracket (transmit=False) · {stop_ticks}t SL / {target_ticks}t TP"
    return f"Price Ticket · SL {stop_loss_price:.2f} / TP {take_profit_price:.2f}"


def _non_actionable_plan(
    *,
    setup: TradeSetup,
    account: AccountState,
    decision: AccountRoutingDecision,
    suitability_score: float,
    remaining_daily: float,
    remaining_dd: float,
    rationale: str,
    applied_r: float = 2.0,
    platform_target: PlatformTarget = "generic",
) -> TailoredOrderPlan:
    spec = DEFAULT_FUTURES_CONTRACTS[setup.symbol]
    direction_sign = 1.0 if setup.direction == "long" else -1.0
    take_profit = round_to_tick(
        setup.reference_entry_price + direction_sign * setup.stop_distance_points * applied_r,
        spec.tick_size,
    )
    target_ticks = max(1, round(setup.stop_ticks * applied_r))
    contract_tier: ContractSizeTier = "MINI" if spec.micro_pair_symbol is not None else "MICRO"
    return TailoredOrderPlan(
        plan_id=f"pln-{uuid4().hex[:12]}",
        setup_id=setup.setup_id,
        account_id=account.account_id,
        account_label=account.label,
        account_stage=account.account_stage,
        routing_decision=decision,
        suitability_score=suitability_score,
        hitl_locked=True,
        execution_symbol=setup.symbol,
        downshifted_from_symbol=None,
        recommended_contracts=0,
        entry_price=setup.reference_entry_price,
        stop_loss_price=setup.structural_stop_price,
        take_profit_price=take_profit,
        stop_ticks=setup.stop_ticks,
        target_ticks=target_ticks,
        applied_r_multiple=applied_r,
        dollar_risk_usd=0.0,
        projected_reward_usd=0.0,
        pct_of_dd_floor_risked=0.0,
        post_stop_daily_buffer_usd=round(remaining_daily, 2),
        post_stop_dd_buffer_usd=round(remaining_dd, 2),
        tailoring_rationale=rationale,
        platform_target=platform_target,
        contract_tier=contract_tier,
        worst_acceptable_entry_price=None,
        atm_template_hint=None,
        order_ticket_draft=None,
    )


class AccountEvaluator:
    """Maps one account-agnostic TradeSetup across 1..N (RuleProfile, AccountState) pairs."""

    def evaluate_portfolio(
        self,
        *,
        setup: TradeSetup,
        accounts: Sequence[tuple[RuleProfile, AccountState]],
        routing_policy: PortfolioRoutingPolicy | None = None,
        clock_utc: datetime | None = None,
        catalysts: Sequence[ScheduledCatalystWindow] = (),
    ) -> tuple[SetupEvaluationEnvelope, list[str]]:
        """Return a SetupEvaluationEnvelope and audit traces with 0 extra AI tokens."""
        if not accounts:
            raise ValueError("At least one (RuleProfile, AccountState) pair is required.")

        policy = routing_policy or PortfolioRoutingPolicy(
            mode="single_active",
            max_correlated_accounts_per_setup=1,
            enable_rotation_queue=False,
        )
        if policy.mode == "multi_account_tailored":
            def _a_plus_funded_boost(acc: AccountState) -> int:
                if policy.prefer_funded_on_a_plus and setup.setup_grade == "A+":
                    return (
                        0
                        if acc.account_stage in {"FUNDED_BUILDING_BUFFER", "FUNDED_NEAR_FLOOR"}
                        else 1
                    )
                return 0

            if policy.enable_rotation_queue:
                epoch_min = datetime.min.replace(tzinfo=UTC)
                ordered = sorted(
                    accounts,
                    key=lambda pair: (
                        _a_plus_funded_boost(pair[1]),
                        0 if pair[1].last_routed_setup_at_utc is None else 1,
                        pair[1].last_routed_setup_at_utc or epoch_min,
                        pair[1].priority_rank,
                        pair[1].account_id,
                    ),
                )
            else:
                ordered = sorted(
                    accounts,
                    key=lambda pair: (
                        _a_plus_funded_boost(pair[1]),
                        pair[1].priority_rank,
                        pair[1].account_id,
                    ),
                )
        else:
            ordered = list(accounts)

        plans: list[TailoredOrderPlan] = []
        traces: list[str] = []
        portfolio_warnings: list[str] = []
        actionable_count = 0
        cumulative_risk_usd = 0.0

        for profile, account in ordered:
            live_unrl = (
                account.active_position.current_unrealized_pnl_usd
                if account.active_position is not None
                else account.unrealized_open_pnl_usd
            )
            effective_daily_pnl = account.realized_daily_pnl_usd + (
                live_unrl
                if profile.trailing_drawdown_mode == "intraday_unrealized"
                else 0.0
            )
            remaining_daily = round(profile.max_daily_loss_usd + effective_daily_pnl, 2)
            remaining_dd = compute_remaining_drawdown_usd(profile, account)

            plan = self._evaluate_single(
                setup=setup,
                profile=profile,
                account=account,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                clock_utc=clock_utc,
                catalysts=catalysts,
            )

            # Enforce multi-account correlated-risk & rotation queue caps
            if policy.mode == "multi_account_tailored" and plan.recommended_contracts >= 1:
                hit_count_cap = actionable_count >= policy.max_correlated_accounts_per_setup
                hit_dollar_cap = (
                    policy.max_portfolio_dollar_risk_usd is not None
                    and cumulative_risk_usd + plan.dollar_risk_usd
                    > policy.max_portfolio_dollar_risk_usd
                )
                if hit_count_cap or hit_dollar_cap:
                    if hit_dollar_cap and not hit_count_cap:
                        queue_reason = (
                            f"Queued under portfolio dollar risk cap "
                            f"(${cumulative_risk_usd + plan.dollar_risk_usd:.2f} > "
                            f"${policy.max_portfolio_dollar_risk_usd:.2f})."
                        )
                        warning_msg = (
                            f"{account.label}: deferred by portfolio dollar risk cap "
                            f"({setup.symbol})."
                        )
                    else:
                        queue_reason = (
                            f"Queued under anti-correlation cap "
                            f"({actionable_count}/{policy.max_correlated_accounts_per_setup} "
                            f"accounts filled on this {setup.symbol} setup)."
                        )
                        warning_msg = (
                            f"{account.label}: deferred by correlated-risk cap ({setup.symbol})."
                        )
                    plan = _non_actionable_plan(
                        setup=setup,
                        account=account,
                        decision="QUEUED_ROTATION_GUARD",
                        suitability_score=round(min(0.75, plan.suitability_score), 2),
                        remaining_daily=remaining_daily,
                        remaining_dd=remaining_dd,
                        rationale=queue_reason,
                        applied_r=plan.applied_r_multiple,
                    )
                    portfolio_warnings.append(warning_msg)

            if plan.recommended_contracts >= 1:
                actionable_count += 1
                cumulative_risk_usd = round(cumulative_risk_usd + plan.dollar_risk_usd, 2)

            plans.append(plan)
            traces.append(
                f"{account.label} [{account.account_stage}] -> {plan.routing_decision}: "
                f"{plan.recommended_contracts}x {plan.execution_symbol} "
                f"(risk=${plan.dollar_risk_usd:.2f}, R={plan.applied_r_multiple:.2f}) — "
                f"{plan.tailoring_rationale}"
            )

        evaluated_at = clock_utc or setup.evaluated_at_utc
        envelope = SetupEvaluationEnvelope(
            envelope_id=f"env-{uuid4().hex[:12]}",
            evaluated_at_utc=evaluated_at,
            setup=setup,
            routing_policy=policy,
            account_plans=plans,
            portfolio_warnings=portfolio_warnings,
        )
        return envelope, traces

    def _evaluate_single(
        self,
        *,
        setup: TradeSetup,
        profile: RuleProfile,
        account: AccountState,
        remaining_daily: float,
        remaining_dd: float,
        clock_utc: datetime | None,
        catalysts: Sequence[ScheduledCatalystWindow],
    ) -> TailoredOrderPlan:
        # 1. Hard circuit breakers & session cutoffs
        if remaining_daily <= 0.0:
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="BLOCKED_CIRCUIT_BREAKER",
                suitability_score=0.0,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    f"Daily loss circuit breaker triggered "
                    f"(remaining buffer: ${remaining_daily:.2f})."
                ),
            )
        if remaining_dd <= 0.0:
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="BLOCKED_CIRCUIT_BREAKER",
                suitability_score=0.0,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    f"Drawdown floor circuit breaker triggered "
                    f"(remaining buffer: ${remaining_dd:.2f})."
                ),
            )
        live_unrl = (
            account.active_position.current_unrealized_pnl_usd
            if account.active_position is not None
            else account.unrealized_open_pnl_usd
        )
        eff_open = max(
            account.open_positions_count,
            1 if account.active_position is not None else 0,
        )
        if eff_open > 0 and live_unrl < 0.0:
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="BLOCKED_CIRCUIT_BREAKER",
                suitability_score=0.0,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    "Layering prohibited while open position is in unrealized drawdown."
                ),
            )
        if eff_open >= profile.max_concurrent_positions:
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="BLOCKED_CIRCUIT_BREAKER",
                suitability_score=0.0,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    f"Max concurrent positions reached "
                    f"({eff_open}/{profile.max_concurrent_positions})."
                ),
            )
        if (
            profile.max_trades_per_day is not None
            and account.trades_taken_today >= profile.max_trades_per_day
        ):
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="BLOCKED_CIRCUIT_BREAKER",
                suitability_score=0.0,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    f"Daily trade frequency cap reached "
                    f"({account.trades_taken_today}/{profile.max_trades_per_day})."
                ),
            )
        if (
            profile.max_consecutive_losses_per_day is not None
            and account.consecutive_losses_today >= profile.max_consecutive_losses_per_day
        ):
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="BLOCKED_CIRCUIT_BREAKER",
                suitability_score=0.0,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    f"Consecutive loss stop-rule triggered "
                    f"({account.consecutive_losses_today}/"
                    f"{profile.max_consecutive_losses_per_day} losses today)."
                ),
            )
        if clock_utc is not None and _is_past_session_cutoff(
            clock_utc, profile.session_cutoff_time_et
        ):
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="BLOCKED_CIRCUIT_BREAKER",
                suitability_score=0.0,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    f"Session entry cutoff reached ({profile.session_cutoff_time_et} ET) "
                    "— standing aside during post-cutoff chop."
                ),
            )
        if clock_utc is not None and _is_within_flatten_cutoff(
            clock_utc, profile.mandatory_flatten_time_et
        ):
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="BLOCKED_CIRCUIT_BREAKER",
                suitability_score=0.0,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    f"Mandatory flatten cutoff approaching "
                    f"({profile.mandatory_flatten_time_et} ET)."
                ),
            )
        if clock_utc is not None:
            active_catalyst = _is_in_news_blackout(
                clock_utc, profile.news_blackout_minutes, catalysts
            )
            if active_catalyst is not None:
                return _non_actionable_plan(
                    setup=setup,
                    account=account,
                    decision="BLOCKED_CIRCUIT_BREAKER",
                    suitability_score=0.0,
                    remaining_daily=remaining_daily,
                    remaining_dd=remaining_dd,
                    rationale=(
                        f"Macro blackout window active for '{active_catalyst.label}' "
                        f"(+/- {profile.news_blackout_minutes}m)."
                    ),
                )

        # 1b. Stage-gated setup grade suitability (eval throughput vs. funded selectivity)
        grade_rank = _SETUP_GRADE_RANK[setup.setup_grade]
        if account.account_stage == "FUNDED_NEAR_FLOOR" and grade_rank < 3:
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="SKIP_SETUP_GRADE_FOR_STAGE",
                suitability_score=0.30,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    f"FUNDED_NEAR_FLOOR requires Grade A or A+ confirmation "
                    f"(setup is Grade {setup.setup_grade}); preserving drawdown shield."
                ),
            )
        if (
            account.account_stage in {"FUNDED_BUILDING_BUFFER", "EVAL_NEAR_TARGET"}
            and grade_rank < 2
        ):
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="SKIP_SETUP_GRADE_FOR_STAGE",
                suitability_score=0.35,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    f"{account.account_stage} requires at least Grade B+ confirmation "
                    f"(setup is Grade {setup.setup_grade})."
                ),
            )

        # 2. Lifecycle stage tailoring
        target_budget = account.risk_per_trade_override_usd or profile.default_risk_per_trade_usd
        base_budget = max(0.0, min(target_budget, remaining_daily, remaining_dd))
        if (
            setup.pattern_id in {"opening_drive_bos", "fair_price_reversion"}
            and profile.eval_target_r_multiple >= 1.5
        ):
            applied_r = setup.reference_r_multiples[0]
        else:
            applied_r = profile.eval_target_r_multiple
        decision: AccountRoutingDecision = "EXECUTE_MANUAL"
        stage_notes: list[str] = []
        suitability = round(min(0.98, max(0.50, setup.calibrated_probability + 0.16)), 2)

        if account.account_stage == "FUNDED_PAYOUT_READY":
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="SKIP_BUFFER_PRESERVATION",
                suitability_score=0.15,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale="Variance shield: preserving payout-ready balance.",
            )

        consistency_limit: float | None = None
        if account.account_stage == "EVAL_NEAR_TARGET":
            if profile.profit_target_usd is not None and profile.consistency_cap_pct is not None:
                consistency_limit = round(
                    profile.profit_target_usd * (profile.consistency_cap_pct / 100.0), 2
                )
            if (
                consistency_limit is not None
                and account.realized_daily_pnl_usd >= consistency_limit
            ):
                return _non_actionable_plan(
                    setup=setup,
                    account=account,
                    decision="SKIP_CONSISTENCY_GUARD",
                    suitability_score=0.20,
                    remaining_daily=remaining_daily,
                    remaining_dd=remaining_dd,
                    rationale=(
                        f"Daily PnL ${account.realized_daily_pnl_usd:.2f} reached "
                        f"consistency cap ${consistency_limit:.2f}."
                    ),
                    platform_target=profile.platform_target,
                )
            base_budget = round(base_budget * 0.45, 2)
            applied_r = min(1.33, max(profile.min_reward_to_risk, 1.25))
            decision = "DOWNSIZED_FOR_STATE"
            suitability = 0.84
            stage_notes.append(
                f"EVAL_NEAR_TARGET: downsized risk & {applied_r:.2f}R base-hit target "
                "to protect consistency rule."
            )
        elif account.account_stage == "FUNDED_NEAR_FLOOR":
            base_budget = round(base_budget * 0.35, 2)
            applied_r = 1.5
            decision = "DOWNSIZED_FOR_STATE"
            suitability = 0.72
            stage_notes.append(
                "FUNDED_NEAR_FLOOR: strict minimum sizing shield protecting account lifespan."
            )
        elif account.account_stage == "FUNDED_BUILDING_BUFFER":
            if setup.setup_grade == "A+":
                base_budget = round(base_budget * 0.90, 2)
                applied_r = 2.0
                decision = "EXECUTE_MANUAL"
                suitability = 0.94
                stage_notes.append(
                    "FUNDED_BUILDING_BUFFER (Grade A+): 0.90x risk & 2.00R runner capture."
                )
            else:
                base_budget = round(base_budget * 0.75, 2)
                applied_r = 1.75
                decision = "EXECUTE_MANUAL"
                suitability = 0.85
                stage_notes.append(
                    "FUNDED_BUILDING_BUFFER: balanced 0.75x risk & 1.75R target "
                    "building payout cushion."
                )

        # 2b. Fair Price 20% Overshoot Cap (at most 20% of target distance past Fair Price)
        if (
            setup.pattern_id == "fair_price_reversion"
            and setup.htf_context is not None
            and setup.htf_context.fair_price_anchor is not None
        ):
            anchor = setup.htf_context.fair_price_anchor
            room_pts = abs(setup.reference_entry_price - anchor)
            max_target_pts = round(room_pts * 1.25, 4)
            if (
                setup.stop_distance_points > 0.0
                and (setup.stop_distance_points * applied_r) > max_target_pts
            ):
                clamped_fp_r = round(max_target_pts / setup.stop_distance_points, 2)
                if clamped_fp_r < profile.min_reward_to_risk:
                    return _non_actionable_plan(
                        setup=setup,
                        account=account,
                        decision="BLOCKED_CIRCUIT_BREAKER",
                        suitability_score=0.0,
                        remaining_daily=remaining_daily,
                        remaining_dd=remaining_dd,
                        rationale=(
                            f"Fair Price anchor ({anchor:.2f}) leaves only {room_pts:.1f} pts "
                            f"room ({clamped_fp_r:.2f}R < min {profile.min_reward_to_risk:.2f}R "
                            "under 20% overshoot cap)."
                        ),
                        platform_target=profile.platform_target,
                    )
                applied_r = clamped_fp_r
                stage_notes.append(
                    f"Clamped target to {applied_r:.2f}R (<=20% past Fair Price {anchor:.2f})."
                )

        # 3. Sizing & Automatic Mini -> Micro Downshift
        max_micro, max_mini = _effective_contract_caps(profile, account.current_balance_usd)
        req_spec: FuturesContractSpec = DEFAULT_FUTURES_CONTRACTS[setup.symbol]
        exec_spec: FuturesContractSpec = req_spec
        downshifted_from: FuturesRootSymbol | None = None

        req_cap = max_mini if req_spec.micro_pair_symbol is not None else max_micro
        per_unit_risk = setup.stop_distance_points * req_spec.point_value_usd
        qty = (
            min(req_cap, math.floor(base_budget / per_unit_risk)) if per_unit_risk > 0.0 else 0
        )

        if qty == 0 and req_spec.micro_pair_symbol is not None and base_budget > 0.0:
            micro_spec = DEFAULT_FUTURES_CONTRACTS[req_spec.micro_pair_symbol]
            micro_risk = setup.stop_distance_points * micro_spec.point_value_usd
            micro_qty = (
                min(max_micro, math.floor(base_budget / micro_risk)) if micro_risk > 0.0 else 0
            )
            if micro_qty >= profile.min_contracts:
                exec_spec = micro_spec
                per_unit_risk = micro_risk
                qty = micro_qty
                downshifted_from = req_spec.symbol
                stage_notes.append(
                    f"Auto-downshifted {req_spec.symbol} -> {micro_spec.symbol} "
                    f"to fit ${base_budget:.2f} risk budget."
                )

        if account.account_stage == "FUNDED_NEAR_FLOOR" and qty > 1:
            qty = 1
            stage_notes.append("Capped at 1 contract under FUNDED_NEAR_FLOOR shield.")

        if qty < profile.min_contracts:
            return _non_actionable_plan(
                setup=setup,
                account=account,
                decision="BLOCKED_CIRCUIT_BREAKER",
                suitability_score=0.0,
                remaining_daily=remaining_daily,
                remaining_dd=remaining_dd,
                rationale=(
                    f"Risk budget ${base_budget:.2f} is insufficient for minimum "
                    f"{profile.min_contracts} {exec_spec.symbol} "
                    f"(${per_unit_risk:.2f}/contract stop risk)."
                ),
                applied_r=applied_r,
                platform_target=profile.platform_target,
            )

        # 3b. Exact goal / consistency-cap clamping on EVAL_NEAR_TARGET
        if account.account_stage == "EVAL_NEAR_TARGET":
            cap_candidates: list[tuple[float, str]] = []
            if consistency_limit is not None:
                cons_room = round(consistency_limit - account.realized_daily_pnl_usd, 2)
                if cons_room > 0.0:
                    cap_candidates.append((cons_room, "consistency cap"))
            rem_goal: float | None = None
            if (
                account.remaining_to_target_usd is not None
                and account.remaining_to_target_usd > 0.0
            ):
                rem_goal = account.remaining_to_target_usd
            elif profile.profit_target_usd is not None:
                rem_goal = max(
                    0.0,
                    (profile.starting_equity_usd + profile.profit_target_usd)
                    - account.current_balance_usd,
                )
            if rem_goal is not None and 0.0 < rem_goal <= profile.near_target_threshold_usd:
                cap_candidates.append((round(rem_goal, 2), "eval pass goal"))
            if cap_candidates:
                cap_usd, cap_label = min(cap_candidates, key=lambda item: item[0])
                if qty * per_unit_risk * applied_r > cap_usd:
                    needed_qty = max(
                        profile.min_contracts,
                        math.ceil(cap_usd / max(per_unit_risk * applied_r, 0.01)),
                    )
                    if needed_qty < qty:
                        qty = needed_qty
                    raw_clamped_r = round(cap_usd / max(qty * per_unit_risk, 0.01), 2)
                    if cap_label == "consistency cap" and raw_clamped_r < 0.25:
                        return _non_actionable_plan(
                            setup=setup,
                            account=account,
                            decision="SKIP_CONSISTENCY_GUARD",
                            suitability_score=0.20,
                            remaining_daily=remaining_daily,
                            remaining_dd=remaining_dd,
                            rationale=(
                                f"Remaining consistency room (${cap_usd:.2f}) too small "
                                f"for 1 {exec_spec.symbol}."
                            ),
                            platform_target=profile.platform_target,
                        )
                    applied_r = max(
                        0.50 if cap_label == "eval pass goal" else 0.25, raw_clamped_r
                    )
                    stage_notes.append(
                        f"Clamped to {qty}x {exec_spec.symbol} @ {applied_r:.2f}R "
                        f"(${cap_usd:.2f} {cap_label})."
                    )

        dollar_risk = round(qty * per_unit_risk, 2)
        projected_reward = round(dollar_risk * applied_r, 2)
        direction_sign = 1.0 if setup.direction == "long" else -1.0
        take_profit_price = round_to_tick(
            setup.reference_entry_price
            + direction_sign * setup.stop_distance_points * applied_r,
            exec_spec.tick_size,
        )
        target_ticks = max(1, round(setup.stop_ticks * applied_r))
        pct_dd_risked = round((dollar_risk / remaining_dd) * 100.0, 2) if remaining_dd > 0 else 0.0

        eff_r_min = min(applied_r, profile.min_reward_to_risk)
        rr_slip = (
            setup.stop_distance_points * max(0.0, applied_r - eff_r_min)
        ) / (1.0 + eff_r_min)
        max_slip_pts = min(rr_slip, 0.25 * setup.stop_distance_points, 16.0 * exec_spec.tick_size)
        max_slip_pts = max(exec_spec.tick_size, max_slip_pts)
        worst_entry_price = round_to_tick(
            setup.reference_entry_price + direction_sign * max_slip_pts,
            exec_spec.tick_size,
        )
        contract_tier: ContractSizeTier = (
            "MINI" if exec_spec.micro_pair_symbol is not None else "MICRO"
        )
        atm_hint = _format_atm_template_hint(
            profile.platform_target,
            setup.stop_ticks,
            target_ticks,
            setup.structural_stop_price,
            take_profit_price,
        )

        if not stage_notes:
            stage_notes.append(
                f"Full {applied_r:.1f}R target capture ({pct_dd_risked:.1f}% of drawdown buffer)."
            )

        return TailoredOrderPlan(
            plan_id=f"pln-{uuid4().hex[:12]}",
            setup_id=setup.setup_id,
            account_id=account.account_id,
            account_label=account.label,
            account_stage=account.account_stage,
            routing_decision=decision,
            suitability_score=suitability,
            hitl_locked=True,
            execution_symbol=exec_spec.symbol,
            downshifted_from_symbol=downshifted_from,
            recommended_contracts=qty,
            entry_price=setup.reference_entry_price,
            stop_loss_price=setup.structural_stop_price,
            take_profit_price=take_profit_price,
            stop_ticks=setup.stop_ticks,
            target_ticks=target_ticks,
            applied_r_multiple=applied_r,
            dollar_risk_usd=dollar_risk,
            projected_reward_usd=projected_reward,
            pct_of_dd_floor_risked=pct_dd_risked,
            post_stop_daily_buffer_usd=round(remaining_daily - dollar_risk, 2),
            post_stop_dd_buffer_usd=round(remaining_dd - dollar_risk, 2),
            tailoring_rationale=" ".join(stage_notes),
            platform_target=profile.platform_target,
            contract_tier=contract_tier,
            worst_acceptable_entry_price=worst_entry_price,
            atm_template_hint=atm_hint,
            order_ticket_draft=None,
        )


def advance_rotation_timestamps(
    accounts: Sequence[AccountState],
    envelope: SetupEvaluationEnvelope,
) -> list[AccountState]:
    """Update last_routed_setup_at_utc on every account that received an actionable plan."""
    routed_ids = {
        plan.account_id
        for plan in envelope.account_plans
        if plan.recommended_contracts >= 1
    }
    return [
        acc.model_copy(update={"last_routed_setup_at_utc": envelope.evaluated_at_utc})
        if acc.account_id in routed_ids
        else acc
        for acc in accounts
    ]
