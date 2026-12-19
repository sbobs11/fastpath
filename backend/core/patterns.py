"""Deterministic intraday pattern detectors and HTF context rollups (Stage 0)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from backend.core.schemas import (
    DEFAULT_FUTURES_CONTRACTS,
    ClassicPatternId,
    FuturesRootSymbol,
    MarketRegimeTag,
    MultiTimeframeContext,
    OHLCVBar,
    SetupGrade,
    SetupTimeframe,
    SignalDirection,
    TradeDirection,
)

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


def compute_htf_context(
    bars: Sequence[OHLCVBar],
    timeframe: SetupTimeframe,
) -> MultiTimeframeContext:
    """Roll up 15m ORB and simple 15m/1h directional structure from intraday bars."""
    if not bars:
        return MultiTimeframeContext()

    orb_count = min(len(bars), _orb_bar_count(timeframe))
    orb_window = bars[:orb_count]
    orb_high = max(bar.high for bar in orb_window)
    orb_low = min(bar.low for bar in orb_window)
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
    return MultiTimeframeContext(
        orb_15m_high=round(orb_high, 4),
        orb_15m_low=round(orb_low, 4),
        trend_15m=trend_15m,
        trend_1h=trend_1h,
        nearest_1h_resistance=round(session_high, 4),
        nearest_1h_support=round(session_low, 4),
        prior_day_high=None,
        prior_day_low=None,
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
) -> ORBDetectionResult:
    """Evaluate closed intraday bars for a classic 15m Opening Range Breakout."""
    spec = DEFAULT_FUTURES_CONTRACTS[symbol]
    orb_count = _orb_bar_count(timeframe)
    htf_context = compute_htf_context(bars, timeframe)

    if len(bars) < orb_count + 1:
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
) -> ORBDetectionResult:
    """Detect a VWAP reclaim (long) or rejection breakdown (short) on closed intraday bars."""
    spec = DEFAULT_FUTURES_CONTRACTS[symbol]
    htf_context = compute_htf_context(bars, timeframe)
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
) -> ORBDetectionResult:
    """Detect an above-VWAP bull flag continuation breakout on closed intraday bars."""
    spec = DEFAULT_FUTURES_CONTRACTS[symbol]
    htf_context = compute_htf_context(bars, timeframe)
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


def detect_pattern(
    bars: Sequence[OHLCVBar],
    *,
    symbol: FuturesRootSymbol,
    timeframe: SetupTimeframe = "5m",
    pattern_id: ClassicPatternId = "orb_15m",
    min_rvol: float = 1.3,
) -> ORBDetectionResult:
    """Dispatch deterministic Stage 0 setup detection across supported classic patterns."""
    if pattern_id == "orb_15m":
        return detect_orb_15m(bars, symbol=symbol, timeframe=timeframe, min_rvol=min_rvol)
    if pattern_id == "vwap_reclaim":
        return detect_vwap_reclaim(bars, symbol=symbol, timeframe=timeframe, min_rvol=min_rvol)
    if pattern_id == "bull_flag":
        return detect_bull_flag(bars, symbol=symbol, timeframe=timeframe, min_rvol=min_rvol)
    raise ValueError(f"Unsupported pattern_id '{pattern_id}'.")
