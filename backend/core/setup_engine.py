"""Account-agnostic SetupEngine running once per closed intraday bar."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import uuid4

from backend.core.patterns import detect_orb_15m
from backend.core.schemas import (
    DEFAULT_FUTURES_CONTRACTS,
    ClassicPatternId,
    FuturesRootSymbol,
    OHLCVBar,
    ProvenanceRecord,
    SetupTimeframe,
    TradeSetup,
)


class SetupEngine:
    """Evaluates closed OHLCV bars and emits account-agnostic TradeSetup + ProvenanceRecord."""

    def evaluate_bar_close(
        self,
        *,
        bars: Sequence[OHLCVBar],
        clock_utc: datetime,
        symbol: FuturesRootSymbol,
        timeframe: SetupTimeframe = "5m",
        pattern_id: ClassicPatternId = "orb_15m",
        min_rvol: float = 1.3,
    ) -> tuple[TradeSetup | None, ProvenanceRecord]:
        """Run deterministic Stage 0 detection with zero account sizing fields or LLM calls."""
        proof_id = f"prf-{uuid4().hex[:12]}"
        if not bars:
            raise ValueError("At least one OHLCVBar is required to evaluate a bar close.")

        if pattern_id != "orb_15m":
            provenance = ProvenanceRecord(
                proof_id=proof_id,
                created_at_utc=clock_utc,
                symbol=symbol,
                timeframe=timeframe,
                pattern_id=pattern_id,
                input_bars=list(bars),
                stage0_passed=False,
                stage0_trace=f"Pattern '{pattern_id}' is scheduled for Slice 2.",
                tokens_spent=0,
            )
            return None, provenance

        result = detect_orb_15m(
            bars,
            symbol=symbol,
            timeframe=timeframe,
            min_rvol=min_rvol,
        )
        stage0_trace = (
            f"pattern={pattern_id} symbol={symbol} tf={timeframe} "
            f"orb=[{result.orb_low:.2f}, {result.orb_high:.2f}] "
            f"vwap={result.vwap:.2f} rvol={result.rvol:.2f}x atr={result.atr:.2f} -> "
            f"{result.reason}"
        )

        provenance = ProvenanceRecord(
            proof_id=proof_id,
            created_at_utc=clock_utc,
            symbol=symbol,
            timeframe=timeframe,
            pattern_id=pattern_id,
            input_bars=list(bars),
            stage0_passed=result.detected,
            stage0_trace=stage0_trace,
            tokens_spent=0,
        )

        if not result.detected:
            return None, provenance

        spec = DEFAULT_FUTURES_CONTRACTS[symbol]
        setup = TradeSetup(
            setup_id=f"stp-{uuid4().hex[:12]}",
            proof_id=proof_id,
            evaluated_at_utc=clock_utc,
            symbol=symbol,
            front_month_code=spec.front_month_code,
            timeframe=timeframe,
            pattern_id=pattern_id,
            direction=result.direction,
            entry_zone_low=result.entry_zone_low,
            entry_zone_high=result.entry_zone_high,
            reference_entry_price=result.reference_entry_price,
            structural_stop_price=result.structural_stop_price,
            stop_distance_points=result.stop_distance_points,
            stop_ticks=result.stop_ticks,
            setup_grade=result.setup_grade,
            calibrated_probability=result.calibrated_probability,
            regime_tag=result.regime_tag,
            htf_context=result.htf_context,
            thesis_summary=result.reason,
            bear_risks=result.bear_risks,
        )
        return setup, provenance
