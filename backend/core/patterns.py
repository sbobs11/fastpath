"""Deterministic intraday pattern detectors and HTF context rollups (Stage 0)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from backend.core.schemas import (
    DEFAULT_FUTURES_CONTRACTS,
    ClassicPatternId,
    FuturesRootSymbol,
    MarketRegimeTag,
    MultiTimeframeContext,
    OHLCVBar,
    SessionAnchorOverride,
    SessionAnchorStatus,
    SessionContextTelemetry,
    SetupGrade,
    SetupTimeframe,
    SignalDirection,
    TradeDirection,
    VolatilityBracketTier,
)

_ET_ZONE = ZoneInfo("America/New_York")

_TIMEFRAME_MINUTES: dict[SetupTimeframe, int] = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
}


def round_to_tick(price: float, tick_size: float) -> float:
    """Round a price cleanly to the nearest valid futures tick increment."""
    return round(round(price / tick_size) * tick_size, 4)


def compute_session_vwap(bars: Sequence[OHLCVBar]) -> float:
    """Compute cumulative volume-weighted average price using typical price (H+L+C)/3."""
    if not bars:
        return 0.0
    weighted_sum = 0.0
    total_volume = 0.0
    for bar in bars:
        typical_price = (bar.high + bar.low + bar.close) / 3.0
        weighted_sum += typical_price * bar.volume
        total_volume += bar.volume
    if total_volume <= 0.0:
        return round(bars[-1].close, 4)
    return round(weighted_sum / total_volume, 4)


def compute_atr(bars: Sequence[OHLCVBar], period: int = 14) -> float:
    """Compute simple Average True Range across up to ``period`` closed bars."""
    if not bars:
        return 0.0
    true_ranges: list[float] = []
    for idx, bar in enumerate(bars):
        if idx == 0:
            tr = bar.high - bar.low
        else:
            prev_close = bars[idx - 1].close
            tr = max(
                bar.high - bar.low,
                abs(bar.high - prev_close),
                abs(bar.low - prev_close),
            )
        true_ranges.append(tr)
    window = true_ranges[-period:]
    return round(sum(window) / len(window), 4)


def compute_rvol(bars: Sequence[OHLCVBar]) -> float:
    """Compute relative volume of the latest bar vs. mean volume of prior bars."""
    if len(bars) < 2:
        return 1.0
    prior = bars[:-1]
    mean_prior = sum(bar.volume for bar in prior) / len(prior)
    if mean_prior <= 0.0:
        return 1.0
    return round(bars[-1].volume / mean_prior, 3)


def _orb_bar_count(timeframe: SetupTimeframe) -> int:
    minutes = _TIMEFRAME_MINUTES[timeframe]
    return max(1, 15 // minutes)


_SESSION_BOUNDARIES_ET_EARLY: frozenset[tuple[int, int]] = frozenset(
    {(9, 30), (8, 30), (18, 0), (20, 0)}
)


def _has_any_override_field(anchor_override: SessionAnchorOverride | None) -> bool:
    if anchor_override is None:
        return False
    return any(
        val is not None
        for val in (
            anchor_override.fair_price_anchor,
            anchor_override.opening_candle_range_pts,
            anchor_override.volatility_bracket_tier,
            anchor_override.orb_15m_high,
            anchor_override.orb_15m_low,
        )
    )


def has_session_open_bar(bars: Sequence[OHLCVBar]) -> bool:
    """Return True when bars include a recognized ET session-open boundary bar."""
    for bar in bars:
        et_dt = bar.timestamp_utc.astimezone(_ET_ZONE)
        if (et_dt.hour, et_dt.minute) in _SESSION_BOUNDARIES_ET_EARLY:
            return True
    return False


def _resolve_anchor_status(
    bars: Sequence[OHLCVBar],
    anchor_override: SessionAnchorOverride | None,
) -> SessionAnchorStatus:
    if _has_any_override_field(anchor_override):
        return "ANCHORED_FROM_OVERRIDE"
    if has_session_open_bar(bars):
        return "ANCHORED_FROM_BARS"
    return "SESSION_ANCHOR_MISSING"


def _missing_anchor_message(bars: Sequence[OHLCVBar]) -> str:
    first_et = bars[0].timestamp_utc.astimezone(_ET_ZONE).strftime("%H:%M") if bars else "??:??"
    return (
        f"SESSION_ANCHOR_MISSING: First bar starts at {first_et} ET without 09:30 ET open "
        "— backfill bars or supply SessionAnchorOverride."
    )


def compute_htf_context(
    bars: Sequence[OHLCVBar],
    timeframe: SetupTimeframe,
    *,
    anchor_override: SessionAnchorOverride | None = None,
) -> MultiTimeframeContext:
    """Roll up 15m ORB and simple 15m/1h directional structure from intraday bars."""
    if not bars:
        return MultiTimeframeContext()

    orb_count = min(len(bars), _orb_bar_count(timeframe))
    orb_window = bars[:orb_count]
    orb_high = max(bar.high for bar in orb_window)
    orb_low = min(bar.low for bar in orb_window)
    if anchor_override is not None:
        if anchor_override.orb_15m_high is not None:
            orb_high = anchor_override.orb_15m_high
        if anchor_override.orb_15m_low is not None:
            orb_low = anchor_override.orb_15m_low
        if orb_low > orb_high:
            orb_low = min(bar.low for bar in orb_window)
            orb_high = max(bar.high for bar in orb_window)
    orb_mid = (orb_high + orb_low) / 2.0

    last_close = bars[-1].close
    if last_close > orb_high:
        trend_15m: SignalDirection = "long"
    elif last_close < orb_low:
        trend_15m = "short"
    else:
        trend_15m = "neutral"

    half_idx = max(1, len(bars) // 2)
    early_close = bars[half_idx - 1].close
    if last_close > early_close and last_close > orb_mid:
        trend_1h: SignalDirection = "long"
    elif last_close < early_close and last_close < orb_mid:
        trend_1h = "short"
    else:
        trend_1h = "neutral"

    session_high = max(bar.high for bar in bars)
    session_low = min(bar.low for bar in bars)
    anchor_status = _resolve_anchor_status(bars, anchor_override)
    return MultiTimeframeContext(
        orb_15m_high=round(orb_high, 4),
        orb_15m_low=round(orb_low, 4),
        trend_15m=trend_15m,
        trend_1h=trend_1h,
        nearest_1h_resistance=round(session_high, 4),
        nearest_1h_support=round(session_low, 4),
        prior_day_high=None,
        prior_day_low=None,
        anchor_status=anchor_status,
    )


@dataclass(frozen=True, slots=True)
class ORBDetectionResult:
    """Deterministic account-agnostic result of a 15m ORB Stage 0 scan."""

    detected: bool
    direction: TradeDirection
    orb_high: float
    orb_low: float
    vwap: float
    rvol: float
    atr: float
    reference_entry_price: float
    entry_zone_low: float
    entry_zone_high: float
    structural_stop_price: float
    stop_distance_points: float
    stop_ticks: int
    regime_tag: MarketRegimeTag
    setup_grade: SetupGrade
    calibrated_probability: float
    reason: str
    htf_context: MultiTimeframeContext
    bear_risks: list[str]


def detect_orb_15m(
    bars: Sequence[OHLCVBar],
    *,
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe = "5m",
    min_rvol: float = 1.3,
    anchor_override: SessionAnchorOverride | None = None,
    require_session_anchor: bool = False,
) -> ORBDetectionResult:
    """Evaluate closed intraday bars for a classic 15m Opening Range Breakout."""
    spec = DEFAULT_FUTURES_CONTRACTS[symbol]
    orb_count = _orb_bar_count(timeframe)
    htf_context = compute_htf_context(bars, timeframe, anchor_override=anchor_override)
    has_orb_override = (
        anchor_override is not None
        and anchor_override.orb_15m_high is not None
        and anchor_override.orb_15m_low is not None
    )

    if (
        require_session_anchor
        and htf_context.anchor_status == "SESSION_ANCHOR_MISSING"
        and not has_orb_override
    ):
        last_close = bars[-1].close if bars else 1.0
        return _stand_aside_result(
            orb_high=htf_context.orb_15m_high or last_close,
            orb_low=htf_context.orb_15m_low or last_close,
            vwap=compute_session_vwap(bars),
            rvol=compute_rvol(bars),
            atr=compute_atr(bars),
            close_price=last_close,
            reason=_missing_anchor_message(bars),
            htf_context=htf_context,
            risk_note="Session-open bars are missing; backfill or enter 15m ORB override.",
        )

    if not has_orb_override and len(bars) < orb_count + 1:
        last_close = bars[-1].close if bars else 1.0
        return ORBDetectionResult(
            detected=False,
            direction="flat_stand_aside",
            orb_high=htf_context.orb_15m_high or last_close,
            orb_low=htf_context.orb_15m_low or last_close,
            vwap=compute_session_vwap(bars),
            rvol=compute_rvol(bars),
            atr=compute_atr(bars),
            reference_entry_price=last_close,
            entry_zone_low=last_close,
            entry_zone_high=last_close,
            structural_stop_price=last_close,
            stop_distance_points=0.0,
            stop_ticks=0,
            regime_tag="range_chop",
            setup_grade="PASS",
            calibrated_probability=0.30,
            reason=f"Insufficient bars for 15m ORB ({len(bars)}/{orb_count + 1} required).",
            htf_context=htf_context,
            bear_risks=["Waiting for 15m opening range to finish forming."],
        )

    if (
        has_orb_override
        and anchor_override is not None
        and anchor_override.orb_15m_high is not None
        and anchor_override.orb_15m_low is not None
    ):
        orb_high = round_to_tick(anchor_override.orb_15m_high, spec.tick_size)
        orb_low = round_to_tick(anchor_override.orb_15m_low, spec.tick_size)
    else:
        orb_window = bars[:orb_count]
        orb_high = round_to_tick(max(bar.high for bar in orb_window), spec.tick_size)
        orb_low = round_to_tick(min(bar.low for bar in orb_window), spec.tick_size)
    orb_mid = round_to_tick((orb_high + orb_low) / 2.0, spec.tick_size)

    vwap = compute_session_vwap(bars)
    atr = compute_atr(bars)
    rvol = compute_rvol(bars)
    last = bars[-1]

    bar_range = max(last.high - last.low, spec.tick_size)
    upper_wick_ratio = (last.high - max(last.open, last.close)) / bar_range
    lower_wick_ratio = (min(last.open, last.close) - last.low) / bar_range

    long_break = last.close > orb_high
    short_break = last.close < orb_low

    if not long_break and not short_break:
        return ORBDetectionResult(
            detected=False,
            direction="flat_stand_aside",
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            reference_entry_price=last.close,
            entry_zone_low=last.close,
            entry_zone_high=last.close,
            structural_stop_price=orb_mid,
            stop_distance_points=0.0,
            stop_ticks=0,
            regime_tag="range_chop",
            setup_grade="PASS",
            calibrated_probability=0.32,
            reason=(
                f"Close {last.close:.2f} remains inside 15m ORB box "
                f"({orb_low:.2f} - {orb_high:.2f}) — standing pat."
            ),
            htf_context=htf_context,
            bear_risks=["Price remains trapped inside the opening range."],
        )

    if long_break:
        if upper_wick_ratio >= 0.55:
            return ORBDetectionResult(
                detected=False,
                direction="flat_stand_aside",
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                reference_entry_price=last.close,
                entry_zone_low=last.close,
                entry_zone_high=last.close,
                structural_stop_price=orb_mid,
                stop_distance_points=0.0,
                stop_ticks=0,
                regime_tag="range_chop",
                setup_grade="PASS",
                calibrated_probability=0.31,
                reason=(
                    f"Upper rejection wick trap ({upper_wick_ratio:.0%} wick) above "
                    f"ORB high {orb_high:.2f} — filtered out."
                ),
                htf_context=htf_context,
                bear_risks=["Long upper rejection wick indicates buyer exhaustion."],
            )
        if last.close < vwap:
            return ORBDetectionResult(
                detected=False,
                direction="flat_stand_aside",
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                reference_entry_price=last.close,
                entry_zone_low=last.close,
                entry_zone_high=last.close,
                structural_stop_price=orb_mid,
                stop_distance_points=0.0,
                stop_ticks=0,
                regime_tag="range_chop",
                setup_grade="PASS",
                calibrated_probability=0.35,
                reason=f"Close {last.close:.2f} is below session VWAP {vwap:.2f}.",
                htf_context=htf_context,
                bear_risks=["Breakout lacks session VWAP alignment."],
            )
        if rvol < min_rvol:
            return ORBDetectionResult(
                detected=False,
                direction="flat_stand_aside",
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                reference_entry_price=last.close,
                entry_zone_low=last.close,
                entry_zone_high=last.close,
                structural_stop_price=orb_mid,
                stop_distance_points=0.0,
                stop_ticks=0,
                regime_tag="range_chop",
                setup_grade="PASS",
                calibrated_probability=0.36,
                reason=(
                    f"RVOL {rvol:.2f}x below minimum {min_rvol:.2f}x on breakout "
                    f"above {orb_high:.2f} — quiet veto."
                ),
                htf_context=htf_context,
                bear_risks=["Weak participation elevates false-breakout risk."],
            )

        direction: TradeDirection = "long"
        raw_stop = max(orb_low, min(orb_mid, last.close - max(atr, 4.0 * spec.tick_size)))
        structural_stop = round_to_tick(raw_stop, spec.tick_size)
        if structural_stop >= last.close:
            structural_stop = round_to_tick(last.close - 4.0 * spec.tick_size, spec.tick_size)
    else:
        if lower_wick_ratio >= 0.55:
            return ORBDetectionResult(
                detected=False,
                direction="flat_stand_aside",
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                reference_entry_price=last.close,
                entry_zone_low=last.close,
                entry_zone_high=last.close,
                structural_stop_price=orb_mid,
                stop_distance_points=0.0,
                stop_ticks=0,
                regime_tag="range_chop",
                setup_grade="PASS",
                calibrated_probability=0.31,
                reason=(
                    f"Lower rejection wick trap ({lower_wick_ratio:.0%} wick) below "
                    f"ORB low {orb_low:.2f} — filtered out."
                ),
                htf_context=htf_context,
                bear_risks=["Long lower rejection wick indicates seller exhaustion."],
            )
        if last.close > vwap:
            return ORBDetectionResult(
                detected=False,
                direction="flat_stand_aside",
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                reference_entry_price=last.close,
                entry_zone_low=last.close,
                entry_zone_high=last.close,
                structural_stop_price=orb_mid,
                stop_distance_points=0.0,
                stop_ticks=0,
                regime_tag="range_chop",
                setup_grade="PASS",
                calibrated_probability=0.35,
                reason=f"Close {last.close:.2f} is above session VWAP {vwap:.2f}.",
                htf_context=htf_context,
                bear_risks=["Breakdown lacks session VWAP alignment."],
            )
        if rvol < min_rvol:
            return ORBDetectionResult(
                detected=False,
                direction="flat_stand_aside",
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                reference_entry_price=last.close,
                entry_zone_low=last.close,
                entry_zone_high=last.close,
                structural_stop_price=orb_mid,
                stop_distance_points=0.0,
                stop_ticks=0,
                regime_tag="range_chop",
                setup_grade="PASS",
                calibrated_probability=0.36,
                reason=(
                    f"RVOL {rvol:.2f}x below minimum {min_rvol:.2f}x on breakdown "
                    f"below {orb_low:.2f} — quiet veto."
                ),
                htf_context=htf_context,
                bear_risks=["Weak participation elevates false-breakdown risk."],
            )

        direction = "short"
        raw_stop = min(orb_high, max(orb_mid, last.close + max(atr, 4.0 * spec.tick_size)))
        structural_stop = round_to_tick(raw_stop, spec.tick_size)
        if structural_stop <= last.close:
            structural_stop = round_to_tick(last.close + 4.0 * spec.tick_size, spec.tick_size)

    reference_entry = round_to_tick(last.close, spec.tick_size)
    stop_distance_points = round(abs(reference_entry - structural_stop), 4)
    stop_ticks = max(1, round(stop_distance_points / spec.tick_size))
    entry_zone_low = round_to_tick(reference_entry - 4.0 * spec.tick_size, spec.tick_size)
    entry_zone_high = round_to_tick(reference_entry + 4.0 * spec.tick_size, spec.tick_size)

    if stop_distance_points >= 19.0 or atr >= 12.0:
        regime_tag: MarketRegimeTag = "high_volatility"
        setup_grade: SetupGrade = "A" if rvol >= 1.6 else "B+"
        calibrated_probability = 0.66
    elif rvol >= 1.5:
        regime_tag = "trend_expansion"
        setup_grade = "A"
        calibrated_probability = 0.74
    else:
        regime_tag = "trend_expansion"
        setup_grade = "B+"
        calibrated_probability = 0.68

    vwap_dist = abs(reference_entry - vwap)
    bear_risks: list[str] = [
        (
            f"Entry sits {vwap_dist:.2f} pts from session VWAP ({vwap:.2f}); "
            "favor a limit fill rather than chasing."
        )
    ]
    if regime_tag == "high_volatility":
        bear_risks.append(
            f"Elevated ATR ({atr:.2f} pts) widens stop to {stop_ticks} ticks; "
            "do not tighten stop just to force Mini size."
        )
    else:
        bear_risks.append(
            f"Confirm follow-through holds outside 15m ORB "
            f"({orb_low:.2f} - {orb_high:.2f}) on the next closed bar."
        )

    return ORBDetectionResult(
        detected=True,
        direction=direction,
        orb_high=orb_high,
        orb_low=orb_low,
        vwap=vwap,
        rvol=rvol,
        atr=atr,
        reference_entry_price=reference_entry,
        entry_zone_low=entry_zone_low,
        entry_zone_high=entry_zone_high,
        structural_stop_price=structural_stop,
        stop_distance_points=stop_distance_points,
        stop_ticks=stop_ticks,
        regime_tag=regime_tag,
        setup_grade=setup_grade,
        calibrated_probability=calibrated_probability,
        reason=(
            f"Confirmed 15m ORB {direction} breakout at {reference_entry:.2f} "
            f"(RVOL {rvol:.2f}x, VWAP {vwap:.2f}, stop {stop_ticks} ticks)."
        ),
        htf_context=htf_context,
        bear_risks=bear_risks,
    )


def _stand_aside_result(
    *,
    orb_high: float,
    orb_low: float,
    vwap: float,
    rvol: float,
    atr: float,
    close_price: float,
    reason: str,
    htf_context: MultiTimeframeContext,
    risk_note: str,
) -> ORBDetectionResult:
    return ORBDetectionResult(
        detected=False,
        direction="flat_stand_aside",
        orb_high=orb_high,
        orb_low=orb_low,
        vwap=vwap,
        rvol=rvol,
        atr=atr,
        reference_entry_price=close_price,
        entry_zone_low=close_price,
        entry_zone_high=close_price,
        structural_stop_price=close_price,
        stop_distance_points=0.0,
        stop_ticks=0,
        regime_tag="range_chop",
        setup_grade="PASS",
        calibrated_probability=0.33,
        reason=reason,
        htf_context=htf_context,
        bear_risks=[risk_note],
    )


def detect_vwap_reclaim(
    bars: Sequence[OHLCVBar],
    *,
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe = "5m",
    min_rvol: float = 1.2,
    anchor_override: SessionAnchorOverride | None = None,
    require_session_anchor: bool = False,
) -> ORBDetectionResult:
    """Detect a VWAP reclaim (long) or rejection breakdown (short) on closed intraday bars."""
    del require_session_anchor
    spec = DEFAULT_FUTURES_CONTRACTS[symbol]
    htf_context = compute_htf_context(bars, timeframe, anchor_override=anchor_override)
    orb_high = htf_context.orb_15m_high or (bars[-1].close if bars else 1.0)
    orb_low = htf_context.orb_15m_low or (bars[-1].close if bars else 1.0)
    vwap = compute_session_vwap(bars)
    atr = compute_atr(bars)
    rvol = compute_rvol(bars)

    if len(bars) < 5:
        last_close = bars[-1].close if bars else 1.0
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last_close,
            reason=f"Insufficient bars for VWAP reclaim ({len(bars)}/5 required).",
            htf_context=htf_context,
            risk_note="Waiting for intraday VWAP structure to establish.",
        )

    last = bars[-1]
    prior_pullback = bars[-4:-1]
    bar_range = max(last.high - last.low, spec.tick_size)
    upper_wick_ratio = (last.high - max(last.open, last.close)) / bar_range
    lower_wick_ratio = (min(last.open, last.close) - last.low) / bar_range

    dipped_near_or_below = any(
        b.low <= vwap + 1.5 and b.close <= vwap + 0.5 for b in prior_pullback
    )
    bounced_near_or_above = any(
        b.high >= vwap - 1.5 and b.close >= vwap - 0.5 for b in prior_pullback
    )

    if last.close > vwap and dipped_near_or_below:
        if upper_wick_ratio >= 0.55:
            return _stand_aside_result(
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                close_price=last.close,
                reason=f"VWAP reclaim rejected by {upper_wick_ratio:.0%} upper wick.",
                htf_context=htf_context,
                risk_note="Long upper rejection wick suggests failed reclaim.",
            )
        if rvol < min_rvol:
            return _stand_aside_result(
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                close_price=last.close,
                reason=f"VWAP reclaim RVOL {rvol:.2f}x below minimum {min_rvol:.2f}x.",
                htf_context=htf_context,
                risk_note="Low volume reclaim carries elevated chop risk.",
            )
        direction: TradeDirection = "long"
        pullback_low = min(b.low for b in prior_pullback)
        raw_stop = pullback_low - 4.0 * spec.tick_size
        structural_stop = round_to_tick(
            min(raw_stop, last.close - 4.0 * spec.tick_size), spec.tick_size
        )
    elif last.close < vwap and bounced_near_or_above:
        if lower_wick_ratio >= 0.55:
            return _stand_aside_result(
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                close_price=last.close,
                reason=f"VWAP breakdown rejected by {lower_wick_ratio:.0%} lower wick.",
                htf_context=htf_context,
                risk_note="Long lower rejection wick suggests buyers defending VWAP.",
            )
        if rvol < min_rvol:
            return _stand_aside_result(
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                close_price=last.close,
                reason=f"VWAP breakdown RVOL {rvol:.2f}x below minimum {min_rvol:.2f}x.",
                htf_context=htf_context,
                risk_note="Low volume breakdown carries snapback risk.",
            )
        direction = "short"
        bounce_high = max(b.high for b in prior_pullback)
        raw_stop = bounce_high + 4.0 * spec.tick_size
        structural_stop = round_to_tick(
            max(raw_stop, last.close + 4.0 * spec.tick_size), spec.tick_size
        )
    else:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=f"No clean VWAP reclaim/reject around VWAP {vwap:.2f} — standing pat.",
            htf_context=htf_context,
            risk_note="Price has not reclaimed VWAP from a prior pullback.",
        )

    reference_entry = round_to_tick(last.close, spec.tick_size)
    stop_distance_points = round(abs(reference_entry - structural_stop), 4)
    stop_ticks = max(1, round(stop_distance_points / spec.tick_size))
    entry_zone_low = round_to_tick(reference_entry - 4.0 * spec.tick_size, spec.tick_size)
    entry_zone_high = round_to_tick(reference_entry + 4.0 * spec.tick_size, spec.tick_size)

    if stop_distance_points >= 19.0 or atr >= 12.0:
        regime_tag: MarketRegimeTag = "high_volatility"
        setup_grade: SetupGrade = "A" if rvol >= 1.6 else "B+"
        calibrated_probability = 0.66
    elif rvol >= 1.45:
        regime_tag = "trend_expansion"
        setup_grade = "A"
        calibrated_probability = 0.73
    else:
        regime_tag = "trend_expansion"
        setup_grade = "B+"
        calibrated_probability = 0.67

    return ORBDetectionResult(
        detected=True,
        direction=direction,
        orb_high=orb_high,
        orb_low=orb_low,
        vwap=vwap,
        rvol=rvol,
        atr=atr,
        reference_entry_price=reference_entry,
        entry_zone_low=entry_zone_low,
        entry_zone_high=entry_zone_high,
        structural_stop_price=structural_stop,
        stop_distance_points=stop_distance_points,
        stop_ticks=stop_ticks,
        regime_tag=regime_tag,
        setup_grade=setup_grade,
        calibrated_probability=calibrated_probability,
        reason=(
            f"Confirmed VWAP reclaim ({direction}) at {reference_entry:.2f} "
            f"(VWAP {vwap:.2f}, RVOL {rvol:.2f}x, stop {stop_ticks} ticks)."
        ),
        htf_context=htf_context,
        bear_risks=[
            f"Monitor VWAP ({vwap:.2f}) retest; loss of pullback extreme invalidates thesis.",
            "Confirm follow-through closes cleanly away from VWAP magnet.",
        ],
    )


def detect_bull_flag(
    bars: Sequence[OHLCVBar],
    *,
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe = "5m",
    min_rvol: float = 1.2,
    anchor_override: SessionAnchorOverride | None = None,
    require_session_anchor: bool = False,
) -> ORBDetectionResult:
    """Detect an above-VWAP bull flag continuation breakout on closed intraday bars."""
    del require_session_anchor
    spec = DEFAULT_FUTURES_CONTRACTS[symbol]
    htf_context = compute_htf_context(bars, timeframe, anchor_override=anchor_override)
    orb_high = htf_context.orb_15m_high or (bars[-1].close if bars else 1.0)
    orb_low = htf_context.orb_15m_low or (bars[-1].close if bars else 1.0)
    vwap = compute_session_vwap(bars)
    atr = compute_atr(bars)
    rvol = compute_rvol(bars)

    if len(bars) < 6:
        last_close = bars[-1].close if bars else 1.0
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last_close,
            reason=f"Insufficient bars for bull flag ({len(bars)}/6 required).",
            htf_context=htf_context,
            risk_note="Waiting for impulse leg and flag consolidation to form.",
        )

    last = bars[-1]
    flag_bars = bars[-4:-1]
    impulse_bars = bars[:-4]
    impulse_gain = max(b.high for b in impulse_bars) - impulse_bars[0].open
    flag_high = round_to_tick(max(b.high for b in flag_bars), spec.tick_size)
    flag_low = round_to_tick(min(b.low for b in flag_bars), spec.tick_size)
    bar_range = max(last.high - last.low, spec.tick_size)
    upper_wick_ratio = (last.high - max(last.open, last.close)) / bar_range

    holds_above_vwap = all(b.low >= vwap - 1.0 for b in flag_bars)
    tight_flag = (flag_high - flag_low) <= max(impulse_gain * 0.65, 6.0)
    broke_flag = last.close > flag_high and last.close > vwap

    if impulse_gain < 8.0 or not holds_above_vwap or not tight_flag or not broke_flag:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=(
                f"No confirmed bull flag breakout above {flag_high:.2f} "
                f"(impulse {impulse_gain:.1f} pts) — standing pat."
            ),
            htf_context=htf_context,
            risk_note="Impulse leg or tight above-VWAP flag criteria not met.",
        )

    if upper_wick_ratio >= 0.55:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=f"Bull flag breakout rejected by {upper_wick_ratio:.0%} upper wick.",
            htf_context=htf_context,
            risk_note="Rejection wick above flag high indicates supply absorption.",
        )

    if rvol < min_rvol:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=f"Bull flag RVOL {rvol:.2f}x below minimum {min_rvol:.2f}x.",
            htf_context=htf_context,
            risk_note="Breakout lacks expanding continuation volume.",
        )

    reference_entry = round_to_tick(last.close, spec.tick_size)
    raw_stop = flag_low - 2.0 * spec.tick_size
    structural_stop = round_to_tick(
        min(raw_stop, reference_entry - 4.0 * spec.tick_size), spec.tick_size
    )
    stop_distance_points = round(abs(reference_entry - structural_stop), 4)
    stop_ticks = max(1, round(stop_distance_points / spec.tick_size))
    entry_zone_low = round_to_tick(reference_entry - 4.0 * spec.tick_size, spec.tick_size)
    entry_zone_high = round_to_tick(reference_entry + 4.0 * spec.tick_size, spec.tick_size)

    if stop_distance_points >= 19.0 or atr >= 12.0:
        regime_tag: MarketRegimeTag = "high_volatility"
        setup_grade: SetupGrade = "A" if rvol >= 1.6 else "B+"
        calibrated_probability = 0.67
    elif rvol >= 1.45:
        regime_tag = "trend_expansion"
        setup_grade = "A"
        calibrated_probability = 0.75
    else:
        regime_tag = "trend_expansion"
        setup_grade = "B+"
        calibrated_probability = 0.69

    return ORBDetectionResult(
        detected=True,
        direction="long",
        orb_high=orb_high,
        orb_low=orb_low,
        vwap=vwap,
        rvol=rvol,
        atr=atr,
        reference_entry_price=reference_entry,
        entry_zone_low=entry_zone_low,
        entry_zone_high=entry_zone_high,
        structural_stop_price=structural_stop,
        stop_distance_points=stop_distance_points,
        stop_ticks=stop_ticks,
        regime_tag=regime_tag,
        setup_grade=setup_grade,
        calibrated_probability=calibrated_probability,
        reason=(
            f"Confirmed bull flag breakout above {flag_high:.2f} at {reference_entry:.2f} "
            f"(RVOL {rvol:.2f}x, stop {stop_ticks} ticks)."
        ),
        htf_context=htf_context,
        bear_risks=[
            f"Failure back inside flag ({flag_low:.2f} - {flag_high:.2f}) invalidates breakout.",
            "Watch for extension above session VWAP before chasing market fills.",
        ],
    )


def is_displacement_candle(
    prev_bar: OHLCVBar,
    curr_bar: OHLCVBar,
    direction: Literal["long", "short"],
) -> bool:
    """Return True when curr_bar body exceeds prev_bar body and closes past prev_bar wick."""
    curr_body = abs(curr_bar.close - curr_bar.open)
    prev_body = abs(prev_bar.close - prev_bar.open)
    if curr_body <= prev_body:
        return False
    if direction == "long":
        return curr_bar.close > curr_bar.open and curr_bar.close > prev_bar.high
    return curr_bar.close < curr_bar.open and curr_bar.close < prev_bar.low


_SESSION_BOUNDARIES_ET: frozenset[tuple[int, int]] = frozenset(
    {(9, 30), (8, 30), (18, 0), (20, 0)}
)


def resolve_session_anchor(
    bars: Sequence[OHLCVBar],
    tick_size: float,
) -> tuple[int, float]:
    """Return (session_open_idx, fair_price_anchor), using pre-open 09:29/08:29 body if present."""
    if not bars:
        return 0, 1.0
    for idx in range(1, len(bars)):
        et_dt = bars[idx].timestamp_utc.astimezone(_ET_ZONE)
        if (et_dt.hour, et_dt.minute) in _SESSION_BOUNDARIES_ET:
            gap_sec = (bars[idx].timestamp_utc - bars[idx - 1].timestamp_utc).total_seconds()
            if 0.0 < gap_sec <= 15 * 60:
                pre_bar = bars[idx - 1]
                pre_mid = round_to_tick((pre_bar.open + pre_bar.close) / 2.0, tick_size)
                return idx, pre_mid
    return 0, round_to_tick(bars[0].open, tick_size)


def detect_consolidation_fair_price(
    bars: Sequence[OHLCVBar],
    *,
    session_open_idx: int,
    initial_anchor: float,
    atr: float,
    tick_size: float,
    min_displacement_pts: float,
) -> tuple[float, bool, float | None, float | None]:
    """Relocate Fair Price to the most recent tight horizontal consolidation box."""
    if len(bars) < 6:
        return initial_anchor, False, None, None
    bar_step_sec = abs((bars[1].timestamp_utc - bars[0].timestamp_utc).total_seconds())
    min_box_bars = 6 if (len(bars) >= 10 and bar_step_sec <= 90.0) else 4
    history = bars[session_open_idx + 1 : -1]
    if len(history) < min_box_bars:
        return initial_anchor, False, None, None

    max_allowed_range = max(0.85 * atr, 8.0 * tick_size)
    best: tuple[float, bool, float | None, float | None] = (initial_anchor, False, None, None)
    for start in range(0, len(history) - min_box_bars + 1):
        box = history[start : start + min_box_bars]
        box_high = round_to_tick(max(b.high for b in box), tick_size)
        box_low = round_to_tick(min(b.low for b in box), tick_size)
        box_range = box_high - box_low
        net_drift = abs(box[-1].close - box[0].open)
        box_mid = round_to_tick((box_high + box_low) / 2.0, tick_size)
        if (
            0.0 < box_range <= max_allowed_range
            and net_drift <= 0.55 * box_range
            and abs(box_mid - initial_anchor) >= min_displacement_pts
        ):
            best = (box_mid, True, box_high, box_low)
    return best


def find_prominent_swing_bos(
    bars: Sequence[OHLCVBar],
    direction: Literal["long", "short"],
    *,
    atr: float,
    tick_size: float,
) -> tuple[int, float | None, float, int]:
    """Return (prominent_bos_count, broken_pivot_price, max_prominence_pts, weak_micro_count)."""
    if len(bars) < 4:
        return 0, None, 0.0, 0
    last_close = bars[-1].close
    min_prom = max(0.30 * atr, 8.0 * tick_size)
    prominent_levels: list[tuple[float, float]] = []
    weak_count = 0

    for idx in range(1, len(bars) - 2):
        prev_bar = bars[idx - 1]
        pivot = bars[idx]
        next_bar = bars[idx + 1]
        if direction == "long":
            is_pivot = pivot.high > prev_bar.high and pivot.high > next_bar.high
            is_broken = is_pivot and last_close > pivot.high
            if not is_broken:
                continue
            pullback_low = (
                min(b.low for b in bars[idx + 1 : -1])
                if idx + 1 < len(bars) - 1
                else next_bar.low
            )
            prominence = round(pivot.high - pullback_low, 4)
            is_wide = idx >= 2 and pivot.high >= bars[idx - 2].high
            level = pivot.high
        else:
            is_pivot = pivot.low < prev_bar.low and pivot.low < next_bar.low
            is_broken = is_pivot and last_close < pivot.low
            if not is_broken:
                continue
            bounce_high = (
                max(b.high for b in bars[idx + 1 : -1])
                if idx + 1 < len(bars) - 1
                else next_bar.high
            )
            prominence = round(bounce_high - pivot.low, 4)
            is_wide = idx >= 2 and pivot.low <= bars[idx - 2].low
            level = pivot.low

        if prominence >= min_prom or is_wide:
            prominent_levels.append((level, prominence))
        else:
            weak_count += 1

    if not prominent_levels:
        return 0, None, 0.0, weak_count
    max_prom = max(p for _lvl, p in prominent_levels)
    return len(prominent_levels), prominent_levels[-1][0], round(max_prom, 4), weak_count


def compute_extension_efficiency(
    bars: Sequence[OHLCVBar],
    start_idx: int,
) -> float:
    """Measure impulse velocity vs. overlapping grind ratio across bars[start_idx:-1]."""
    leg = bars[start_idx:-1]
    if len(leg) < 2:
        return 1.0
    anchor_open = leg[0].open
    net_move = max(
        abs(max(b.high for b in leg) - anchor_open),
        abs(anchor_open - min(b.low for b in leg)),
    )
    path_sum = sum(max(b.high - b.low, 0.25) for b in leg)
    if path_sum <= 0.0:
        return 1.0
    return round(min(1.0, max(0.0, net_move / path_sum)), 4)


def count_pivot_bos(
    bars: Sequence[OHLCVBar],
    direction: Literal["long", "short"],
) -> tuple[int, float | None]:
    """Count completed 3-bar pivot extremes broken by bars[-1].close."""
    if len(bars) < 4:
        return 0, None
    last_close = bars[-1].close
    broken_levels: list[float] = []
    for idx in range(1, len(bars) - 2):
        prev_bar = bars[idx - 1]
        pivot = bars[idx]
        next_bar = bars[idx + 1]
        if direction == "long":
            if (
                pivot.high > prev_bar.high
                and pivot.high > next_bar.high
                and last_close > pivot.high
            ):
                broken_levels.append(pivot.high)
        else:
            if pivot.low < prev_bar.low and pivot.low < next_bar.low and last_close < pivot.low:
                broken_levels.append(pivot.low)
    if not broken_levels:
        return 0, None
    return len(broken_levels), broken_levels[-1]


def resolve_volatility_bracket(
    opening_range_pts: float,
    symbol: FuturesRootSymbol,
) -> tuple[float, float, VolatilityBracketTier]:
    """Return (stop_pts, target_pts, tier) for JJ Simon's 25/38 vs. 50/76 bracket model."""
    if symbol in {"MNQ", "NQ"}:
        if opening_range_pts >= 25.0:
            return 50.0, 76.0, "expanded_50_76"
        return 25.0, 38.0, "standard_25_38"
    if opening_range_pts >= 6.25:
        return 12.5, 19.0, "expanded_50_76"
    return 6.25, 9.5, "standard_25_38"


def resolve_anchor_and_bracket(
    bars: Sequence[OHLCVBar],
    *,
    symbol: FuturesRootSymbol,
    tick_size: float,
    anchor_override: SessionAnchorOverride | None = None,
) -> tuple[int, float, float, float, float, VolatilityBracketTier, SessionAnchorStatus]:
    """Resolve session open index, anchor, open range, bracket pts/tier, and anchor status."""
    status = _resolve_anchor_status(bars, anchor_override)
    session_idx, bar_anchor = resolve_session_anchor(bars, tick_size)
    open_bar = bars[session_idx] if bars else None
    bar_open_range = round(open_bar.high - open_bar.low, 4) if open_bar is not None else 0.0

    initial_anchor = (
        round_to_tick(anchor_override.fair_price_anchor, tick_size)
        if anchor_override is not None and anchor_override.fair_price_anchor is not None
        else bar_anchor
    )
    open_range = (
        round(anchor_override.opening_candle_range_pts, 4)
        if anchor_override is not None and anchor_override.opening_candle_range_pts is not None
        else bar_open_range
    )

    if anchor_override is not None and anchor_override.volatility_bracket_tier is not None:
        tier = anchor_override.volatility_bracket_tier
        if symbol in {"MNQ", "NQ"}:
            stop_pts, target_pts = (50.0, 76.0) if tier == "expanded_50_76" else (25.0, 38.0)
        else:
            stop_pts, target_pts = (12.5, 19.0) if tier == "expanded_50_76" else (6.25, 9.5)
    else:
        stop_pts, target_pts, tier = resolve_volatility_bracket(open_range, symbol)

    return session_idx, initial_anchor, open_range, stop_pts, target_pts, tier, status


def detect_opening_drive_bos(
    bars: Sequence[OHLCVBar],
    *,
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe = "5m",
    min_rvol: float = 1.1,
    anchor_override: SessionAnchorOverride | None = None,
    require_session_anchor: bool = False,
) -> ORBDetectionResult:
    """Detect an opening-drive continuation within 15m of session open with 25/38 or 50/76."""
    spec = DEFAULT_FUTURES_CONTRACTS[symbol]
    base_htf = compute_htf_context(bars, timeframe, anchor_override=anchor_override)
    orb_high = base_htf.orb_15m_high or (bars[-1].close if bars else 1.0)
    orb_low = base_htf.orb_15m_low or (bars[-1].close if bars else 1.0)
    vwap = compute_session_vwap(bars)
    atr = compute_atr(bars)
    rvol = compute_rvol(bars)

    if len(bars) < 2:
        last_close = bars[-1].close if bars else 1.0
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last_close,
            reason=f"Insufficient bars for opening drive BOS ({len(bars)}/2 required).",
            htf_context=base_htf,
            risk_note="Waiting for opening candle and confirmation bar.",
        )

    (
        session_idx,
        anchor,
        open_range,
        stop_pts,
        target_pts,
        tier,
        anchor_status,
    ) = resolve_anchor_and_bracket(
        bars,
        symbol=symbol,
        tick_size=spec.tick_size,
        anchor_override=anchor_override,
    )
    open_bar = bars[session_idx]
    last = bars[-1]
    open_body = abs(open_bar.close - open_bar.open)
    htf_context = base_htf.model_copy(
        update={
            "anchor_status": anchor_status,
            "initial_open_anchor": anchor,
            "fair_price_anchor": anchor,
            "opening_candle_range_pts": open_range,
            "volatility_bracket_tier": tier,
        }
    )

    if require_session_anchor and anchor_status == "SESSION_ANCHOR_MISSING":
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=_missing_anchor_message(bars),
            htf_context=htf_context,
            risk_note="Opening-drive detection requires the 09:30 ET session-open candle.",
        )

    elapsed_sec = (last.timestamp_utc - open_bar.timestamp_utc).total_seconds()
    if elapsed_sec > 15 * 60:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=(
                f"Opening drive continuation window expired "
                f"({int(elapsed_sec // 60)}m > 15m from session open)."
            ),
            htf_context=htf_context,
            risk_note="Opening continuations are restricted to the first 15m of the session.",
        )

    if open_range <= 0.0 or open_bar.close == open_bar.open or (open_body / open_range) < 0.45:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason="Indecisive opening candle wick trap — skipping continuation.",
            htf_context=htf_context,
            risk_note="Opening candle body must be >= 45% of its range for drive continuation.",
        )

    direction: Literal["long", "short"] = "long" if open_bar.close > open_bar.open else "short"
    bar_range = max(last.high - last.low, spec.tick_size)
    opposing_wick_ratio = (
        (last.high - max(last.open, last.close)) / bar_range
        if direction == "long"
        else (min(last.open, last.close) - last.low) / bar_range
    )
    if opposing_wick_ratio >= 0.55:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=(
                f"Opening drive {direction} rejected by {opposing_wick_ratio:.0%} opposing wick."
            ),
            htf_context=htf_context,
            risk_note="Large opposing wick signals failed opening-drive follow-through.",
        )

    if rvol < min_rvol:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=f"Opening drive RVOL {rvol:.2f}x below minimum {min_rvol:.2f}x.",
            htf_context=htf_context,
            risk_note="Weak participation raises false-drive reversal risk.",
        )

    disp = is_displacement_candle(bars[-2], last, direction)
    bos_count, bos_pivot_price, max_prom_pts, _weak_bos = find_prominent_swing_bos(
        bars, direction, atr=atr, tick_size=spec.tick_size
    )
    if bos_pivot_price is not None:
        htf_context = htf_context.model_copy(
            update={
                "bos_pivot_price": round_to_tick(bos_pivot_price, spec.tick_size),
                "swing_prominence_pts": max_prom_pts,
            }
        )
    broke_open_extreme = (
        last.close > open_bar.high if direction == "long" else last.close < open_bar.low
    )
    if not ((disp or bos_count >= 1) and broke_open_extreme):
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=(
                f"Opening drive {direction} lacks displacement/BOS close beyond opening extreme."
            ),
            htf_context=htf_context,
            risk_note="Wait for displacement candle or pivot BOS closing beyond the opening bar.",
        )

    reference_entry = round_to_tick(last.close, spec.tick_size)
    raw_stop = reference_entry - stop_pts if direction == "long" else reference_entry + stop_pts
    structural_stop = round_to_tick(raw_stop, spec.tick_size)
    stop_ticks = max(1, round(stop_pts / spec.tick_size))
    entry_zone_low = round_to_tick(reference_entry - 4.0 * spec.tick_size, spec.tick_size)
    entry_zone_high = round_to_tick(reference_entry + 4.0 * spec.tick_size, spec.tick_size)

    regime_tag: MarketRegimeTag = (
        "high_volatility" if tier == "expanded_50_76" else "trend_expansion"
    )
    if disp and bos_count >= 1:
        setup_grade: SetupGrade = "A+"
        calibrated_probability = 0.79
    elif disp or rvol >= 1.25:
        setup_grade = "A"
        calibrated_probability = 0.74
    else:
        setup_grade = "B+"
        calibrated_probability = 0.68

    bear_risks = [
        (
            f"Opening candle ranged {open_range:.1f} pts ({tier}); using "
            f"{stop_pts:.2f}/{target_pts:.2f} pt bracket without tightening stop."
        ),
        "Switch from continuation to reversion bias if follow-through stalls.",
    ]
    return ORBDetectionResult(
        detected=True,
        direction=direction,
        orb_high=orb_high,
        orb_low=orb_low,
        vwap=vwap,
        rvol=rvol,
        atr=atr,
        reference_entry_price=reference_entry,
        entry_zone_low=entry_zone_low,
        entry_zone_high=entry_zone_high,
        structural_stop_price=structural_stop,
        stop_distance_points=stop_pts,
        stop_ticks=stop_ticks,
        regime_tag=regime_tag,
        setup_grade=setup_grade,
        calibrated_probability=calibrated_probability,
        reason=(
            f"Confirmed opening-drive BOS ({direction}) at {reference_entry:.2f} "
            f"(open range {open_range:.1f} pts, tier={tier}, "
            f"stop {stop_pts:.2f} / target {target_pts:.2f})."
        ),
        htf_context=htf_context,
        bear_risks=bear_risks,
    )


def detect_fair_price_reversion(
    bars: Sequence[OHLCVBar],
    *,
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe = "5m",
    min_rvol: float = 1.0,
    anchor_override: SessionAnchorOverride | None = None,
    require_session_anchor: bool = False,
) -> ORBDetectionResult:
    """Detect Fair Price mean-reversion back to session open anchor via displacement/BOS."""
    spec = DEFAULT_FUTURES_CONTRACTS[symbol]
    base_htf = compute_htf_context(bars, timeframe, anchor_override=anchor_override)
    orb_high = base_htf.orb_15m_high or (bars[-1].close if bars else 1.0)
    orb_low = base_htf.orb_15m_low or (bars[-1].close if bars else 1.0)
    vwap = compute_session_vwap(bars)
    atr = compute_atr(bars)
    rvol = compute_rvol(bars)

    if len(bars) < 5:
        last_close = bars[-1].close if bars else 1.0
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last_close,
            reason=f"Insufficient bars for fair price reversion ({len(bars)}/5 required).",
            htf_context=base_htf,
            risk_note="Waiting for unfair extension and swing pivot structure.",
        )

    (
        session_idx,
        initial_anchor,
        open_range,
        stop_pts,
        target_pts,
        tier,
        anchor_status,
    ) = resolve_anchor_and_bracket(
        bars,
        symbol=symbol,
        tick_size=spec.tick_size,
        anchor_override=anchor_override,
    )
    last = bars[-1]
    min_ext = 15.0 if symbol in {"MNQ", "NQ"} else 4.0
    min_room = 10.0 if symbol in {"MNQ", "NQ"} else 2.75

    if require_session_anchor and anchor_status == "SESSION_ANCHOR_MISSING":
        missing_htf = base_htf.model_copy(
            update={
                "anchor_status": "SESSION_ANCHOR_MISSING",
                "initial_open_anchor": None,
                "fair_price_anchor": None,
                "opening_candle_range_pts": None,
                "volatility_bracket_tier": None,
            }
        )
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=_missing_anchor_message(bars),
            htf_context=missing_htf,
            risk_note=(
                "Fair Price reversion requires the 09:30 ET open bar or a manual "
                "SessionAnchorOverride."
            ),
        )

    box_start_idx = (
        -1
        if anchor_status == "ANCHORED_FROM_OVERRIDE" and not has_session_open_bar(bars)
        else session_idx
    )
    anchor, relocated, box_high, box_low = detect_consolidation_fair_price(
        bars,
        session_open_idx=box_start_idx,
        initial_anchor=initial_anchor,
        atr=atr,
        tick_size=spec.tick_size,
        min_displacement_pts=min_ext,
    )
    efficiency = compute_extension_efficiency(bars, session_idx)
    htf_context = base_htf.model_copy(
        update={
            "anchor_status": anchor_status,
            "initial_open_anchor": initial_anchor,
            "fair_price_anchor": anchor,
            "opening_candle_range_pts": open_range,
            "volatility_bracket_tier": tier,
            "fair_price_relocated": relocated,
            "consolidation_box_high": box_high,
            "consolidation_box_low": box_low,
            "extension_efficiency": efficiency,
        }
    )

    prior_bars = bars[session_idx:-1]
    up_ext = max(b.high for b in prior_bars) - anchor
    down_ext = anchor - min(b.low for b in prior_bars)

    if up_ext >= min_ext and (last.close - anchor) >= min_room:
        rev_dir: Literal["long", "short"] = "short"
    elif down_ext >= min_ext and (anchor - last.close) >= min_room:
        rev_dir = "long"
    else:
        reloc_note = (
            f" (relocated to consolidation box {box_low:.2f}-{box_high:.2f})"
            if relocated and box_low is not None and box_high is not None
            else ""
        )
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=(
                f"Insufficient unfair extension away from Fair Price anchor {anchor:.2f}"
                f"{reloc_note} (up={up_ext:.1f}, down={down_ext:.1f}, min={min_ext:.1f})."
            ),
            htf_context=htf_context,
            risk_note="Requires >= 15 pts unfair extension (MNQ/NQ) with room back to anchor.",
        )

    bar_range = max(last.high - last.low, spec.tick_size)
    opposing_wick_ratio = (
        (last.high - max(last.open, last.close)) / bar_range
        if rev_dir == "long"
        else (min(last.open, last.close) - last.low) / bar_range
    )
    if opposing_wick_ratio >= 0.55:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=(
                f"Fair price reversion ({rev_dir}) rejected by "
                f"{opposing_wick_ratio:.0%} opposing wick."
            ),
            htf_context=htf_context,
            risk_note="Opposing rejection wick weakens reversion momentum.",
        )

    if rvol < min_rvol:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=f"Fair price reversion RVOL {rvol:.2f}x below minimum {min_rvol:.2f}x.",
            htf_context=htf_context,
            risk_note="Low participation reduces odds of clean mean reversion.",
        )

    disp = is_displacement_candle(bars[-2], last, rev_dir)
    bos_count, bos_pivot_price, max_prom_pts, weak_micro_count = find_prominent_swing_bos(
        bars, rev_dir, atr=atr, tick_size=spec.tick_size
    )
    if bos_pivot_price is not None:
        htf_context = htf_context.model_copy(
            update={
                "bos_pivot_price": round_to_tick(bos_pivot_price, spec.tick_size),
                "swing_prominence_pts": max_prom_pts,
            }
        )
    et_dt = last.timestamp_utc.astimezone(_ET_ZONE)
    is_post_11am_rth = 11 <= et_dt.hour < 16

    if len(prior_bars) >= 6 and efficiency < 0.26 and not (disp and bos_count >= 1):
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=(
                f"Orderly overlapping trend grind (low impulse efficiency {efficiency:.2f}) "
                "— refusing single-trigger mean-reversion fade."
            ),
            htf_context=htf_context,
            risk_note="Avoid fading slow institutional value-building trend grinds.",
        )

    if weak_micro_count > 0 and bos_count == 0 and not disp:
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=(
                "Weak internal micro-BOS filtered out (insufficient swing prominence) "
                "— waiting for major structure break."
            ),
            htf_context=htf_context,
            risk_note="Internal 3-bar pauses inside steep legs are not prominent BOS pivots.",
        )

    if is_post_11am_rth:
        if not (bos_count >= 2 or (bos_count >= 1 and disp)):
            return _stand_aside_result(
                orb_high=orb_high,
                orb_low=orb_low,
                vwap=vwap,
                rvol=rvol,
                atr=atr,
                close_price=last.close,
                reason=(
                    "Post-11:00 ET reversion requires double-BOS (or BOS + displacement) "
                    f"confirmation (bos_count={bos_count}, disp={disp})."
                ),
                htf_context=htf_context,
                risk_note="Midday liquidity drop-off requires stricter BOS confirmation.",
            )
    elif not (disp or bos_count >= 1):
        return _stand_aside_result(
            orb_high=orb_high,
            orb_low=orb_low,
            vwap=vwap,
            rvol=rvol,
            atr=atr,
            close_price=last.close,
            reason=(
                f"Fair price reversion ({rev_dir}) lacks displacement or pivot BOS confirmation."
            ),
            htf_context=htf_context,
            risk_note="Never fade blindly; wait for displacement close or pivot BOS.",
        )

    reference_entry = round_to_tick(last.close, spec.tick_size)
    raw_stop = reference_entry - stop_pts if rev_dir == "long" else reference_entry + stop_pts
    structural_stop = round_to_tick(raw_stop, spec.tick_size)
    stop_ticks = max(1, round(stop_pts / spec.tick_size))
    entry_zone_low = round_to_tick(reference_entry - 4.0 * spec.tick_size, spec.tick_size)
    entry_zone_high = round_to_tick(reference_entry + 4.0 * spec.tick_size, spec.tick_size)

    regime_tag: MarketRegimeTag = (
        "high_volatility" if tier == "expanded_50_76" else "trend_expansion"
    )
    if disp and bos_count >= 1:
        setup_grade: SetupGrade = "A+"
        calibrated_probability = 0.78
    elif not is_post_11am_rth and rvol >= 1.2:
        setup_grade = "A"
        calibrated_probability = 0.73
    else:
        setup_grade = "B+"
        calibrated_probability = 0.67

    room_to_anchor = abs(reference_entry - anchor)
    bear_risks = [
        (
            f"Verify move away from anchor {anchor:.2f} ({room_to_anchor:.1f} pts room) "
            "is not unscheduled shock news repricing."
        ),
        (
            f"Two consecutive reversion stop-outs confirm trend day; "
            f"respect {stop_pts:.2f}/{target_pts:.2f} pt bracket ({tier})."
        ),
    ]
    return ORBDetectionResult(
        detected=True,
        direction=rev_dir,
        orb_high=orb_high,
        orb_low=orb_low,
        vwap=vwap,
        rvol=rvol,
        atr=atr,
        reference_entry_price=reference_entry,
        entry_zone_low=entry_zone_low,
        entry_zone_high=entry_zone_high,
        structural_stop_price=structural_stop,
        stop_distance_points=stop_pts,
        stop_ticks=stop_ticks,
        regime_tag=regime_tag,
        setup_grade=setup_grade,
        calibrated_probability=calibrated_probability,
        reason=(
            f"Confirmed fair-price reversion ({rev_dir}) at {reference_entry:.2f} "
            f"toward anchor {anchor:.2f} ({room_to_anchor:.1f} pts room, tier={tier}, "
            f"disp={disp}, bos={bos_count})."
        ),
        htf_context=htf_context,
        bear_risks=bear_risks,
    )


def detect_pattern(
    bars: Sequence[OHLCVBar],
    *,
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe = "5m",
    pattern_id: ClassicPatternId = "orb_15m",
    min_rvol: float = 1.3,
    anchor_override: SessionAnchorOverride | None = None,
    require_session_anchor: bool = False,
) -> ORBDetectionResult:
    """Dispatch deterministic Stage 0 setup detection across supported classic patterns."""
    if pattern_id == "orb_15m":
        return detect_orb_15m(
            bars,
            symbol=symbol,
            timeframe=timeframe,
            min_rvol=min_rvol,
            anchor_override=anchor_override,
            require_session_anchor=require_session_anchor,
        )
    if pattern_id == "vwap_reclaim":
        return detect_vwap_reclaim(
            bars,
            symbol=symbol,
            timeframe=timeframe,
            min_rvol=min_rvol,
            anchor_override=anchor_override,
            require_session_anchor=require_session_anchor,
        )
    if pattern_id == "bull_flag":
        return detect_bull_flag(
            bars,
            symbol=symbol,
            timeframe=timeframe,
            min_rvol=min_rvol,
            anchor_override=anchor_override,
            require_session_anchor=require_session_anchor,
        )
    if pattern_id == "opening_drive_bos":
        return detect_opening_drive_bos(
            bars,
            symbol=symbol,
            timeframe=timeframe,
            min_rvol=min_rvol,
            anchor_override=anchor_override,
            require_session_anchor=require_session_anchor,
        )
    if pattern_id == "fair_price_reversion":
        return detect_fair_price_reversion(
            bars,
            symbol=symbol,
            timeframe=timeframe,
            min_rvol=min_rvol,
            anchor_override=anchor_override,
            require_session_anchor=require_session_anchor,
        )
    raise ValueError(f"Unsupported pattern_id '{pattern_id}'.")


def compute_session_context_telemetry(
    bars: Sequence[OHLCVBar],
    *,
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe = "5m",
    clock_utc: datetime | None = None,
    anchor_override: SessionAnchorOverride | None = None,
) -> SessionContextTelemetry:
    """Compute always-on per-bar session telemetry (VWAP, RVOL, ORB, Fair Price, bracket tier)."""
    spec = DEFAULT_FUTURES_CONTRACTS[symbol]
    base_htf = compute_htf_context(bars, timeframe, anchor_override=anchor_override)
    vwap = compute_session_vwap(bars)
    rvol = compute_rvol(bars)
    atr = compute_atr(bars)
    last_close = bars[-1].close if bars else 1.0
    evaluated_at = clock_utc or (bars[-1].timestamp_utc if bars else datetime.now(_ET_ZONE))

    (
        session_idx,
        initial_anchor,
        open_range,
        _stop_pts,
        _target_pts,
        tier,
        anchor_status,
    ) = resolve_anchor_and_bracket(
        bars,
        symbol=symbol,
        tick_size=spec.tick_size,
        anchor_override=anchor_override,
    )
    min_ext = 15.0 if symbol in {"MNQ", "NQ"} else 4.0

    if anchor_status == "SESSION_ANCHOR_MISSING":
        return SessionContextTelemetry(
            symbol=symbol,
            timeframe=timeframe,
            evaluated_at_utc=evaluated_at,
            bar_count=len(bars),
            last_close=round(last_close, 4),
            session_vwap=vwap,
            rvol=rvol,
            atr_14=atr,
            anchor_status="SESSION_ANCHOR_MISSING",
            initial_open_anchor=None,
            fair_price_anchor=None,
            fair_price_relocated=False,
            consolidation_box_high=None,
            consolidation_box_low=None,
            opening_candle_range_pts=None,
            volatility_bracket_tier=None,
            orb_15m_high=base_htf.orb_15m_high,
            orb_15m_low=base_htf.orb_15m_low,
            extension_efficiency=compute_extension_efficiency(bars, 0) if bars else None,
            trend_15m=base_htf.trend_15m,
            trend_1h=base_htf.trend_1h,
        )

    box_start_idx = (
        -1
        if anchor_status == "ANCHORED_FROM_OVERRIDE" and not has_session_open_bar(bars)
        else session_idx
    )
    anchor, relocated, box_high, box_low = detect_consolidation_fair_price(
        bars,
        session_open_idx=box_start_idx,
        initial_anchor=initial_anchor,
        atr=atr,
        tick_size=spec.tick_size,
        min_displacement_pts=min_ext,
    )
    efficiency = compute_extension_efficiency(bars, session_idx) if bars else None
    return SessionContextTelemetry(
        symbol=symbol,
        timeframe=timeframe,
        evaluated_at_utc=evaluated_at,
        bar_count=len(bars),
        last_close=round(last_close, 4),
        session_vwap=vwap,
        rvol=rvol,
        atr_14=atr,
        anchor_status=anchor_status,
        initial_open_anchor=initial_anchor,
        fair_price_anchor=anchor,
        fair_price_relocated=relocated,
        consolidation_box_high=box_high,
        consolidation_box_low=box_low,
        opening_candle_range_pts=open_range,
        volatility_bracket_tier=tier,
        orb_15m_high=base_htf.orb_15m_high,
        orb_15m_low=base_htf.orb_15m_low,
        extension_efficiency=efficiency,
        trend_15m=base_htf.trend_15m,
        trend_1h=base_htf.trend_1h,
    )
