"""Account-agnostic 3-stage SetupEngine running once per closed intraday bar."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import uuid4

from backend.ai.bear_critique import BearCritiqueEngine
from backend.ai.decision_engine import DecisionEngine, should_veto_setup
from backend.core.patterns import detect_pattern
from backend.core.schemas import (
    DEFAULT_FUTURES_CONTRACTS,
    ClassicPatternId,
    FuturesRootSymbol,
    OHLCVBar,
    ProvenanceRecord,
    SetupGrade,
    SetupTimeframe,
    TradeSetup,
)


class SetupEngine:
    """Evaluates closed OHLCV bars and emits account-agnostic TradeSetup + ProvenanceRecord."""

    def __init__(
        self,
        *,
        decision_engine: DecisionEngine | None = None,
        bear_critique_engine: BearCritiqueEngine | None = None,
    ) -> None:
        self.decision_engine = decision_engine or DecisionEngine()
        self.bear_critique_engine = bear_critique_engine or BearCritiqueEngine()

    def evaluate_bar_close(
        self,
        *,
        bars: Sequence[OHLCVBar],
        clock_utc: datetime,
        symbol: FuturesRootSymbol,
        timeframe: SetupTimeframe = "5m",
        pattern_id: ClassicPatternId = "orb_15m",
        min_rvol: float | None = None,
        unexpected_news_repricing: bool = False,
    ) -> tuple[TradeSetup | None, ProvenanceRecord]:
        """Run Stage 0 -> Stage 1 veto -> Stage 2 critique with zero account sizing fields."""
        proof_id = f"prf-{uuid4().hex[:12]}"
        if not bars:
            raise ValueError("At least one OHLCVBar is required to evaluate a bar close.")

        default_rvol = (
            1.3
            if pattern_id == "orb_15m"
            else 1.1
            if pattern_id == "opening_drive_bos"
            else 1.0
            if pattern_id == "fair_price_reversion"
            else 1.2
        )
        resolved_min_rvol = min_rvol if min_rvol is not None else default_rvol
        result = detect_pattern(
            bars,
            symbol=symbol,
            timeframe=timeframe,
            pattern_id=pattern_id,
            min_rvol=resolved_min_rvol,
        )
        stage0_trace = (
            f"pattern={pattern_id} symbol={symbol} tf={timeframe} "
            f"orb=[{result.orb_low:.2f}, {result.orb_high:.2f}] "
            f"vwap={result.vwap:.2f} rvol={result.rvol:.2f}x atr={result.atr:.2f} -> "
            f"{result.reason}"
        )

        # Stage 0 short-circuit: quiet / chop bars never touch Stage 1 or Stage 2.
        if not result.detected:
            provenance = ProvenanceRecord(
                proof_id=proof_id,
                created_at_utc=clock_utc,
                symbol=symbol,
                timeframe=timeframe,
                pattern_id=pattern_id,
                input_bars=list(bars),
                stage0_passed=False,
                stage0_trace=stage0_trace,
                tokens_spent=0,
            )
            return None, provenance

        # Stage 1 System-1 triage: fast calibrated probabilities and wick-trap veto.
        stage1 = self.decision_engine.evaluate_setup_context(
            bars,
            result,
            symbol=symbol,
            pattern_id=pattern_id,
            unexpected_news_repricing=unexpected_news_repricing,
        )
        vetoed, veto_reason = should_veto_setup(stage1)
        if vetoed:
            provenance = ProvenanceRecord(
                proof_id=proof_id,
                created_at_utc=clock_utc,
                symbol=symbol,
                timeframe=timeframe,
                pattern_id=pattern_id,
                input_bars=list(bars),
                stage0_passed=True,
                stage0_trace=f"{stage0_trace} | {veto_reason}",
                stage1_decision=stage1,
                stage2_prompt_sha256=None,
                tokens_spent=stage1.input_tokens,
            )
            return None, provenance

        # Stage 2 adversarial Bear Critique + annotated chart PNG runs ONLY on cleared setups.
        critique = self.bear_critique_engine.critique(
            symbol=symbol,
            timeframe=timeframe,
            pattern_id=pattern_id,
            result=result,
            stage1=stage1,
            bars=bars,
        )

        by_id = {ans.question_id: ans for ans in stage1.answers}
        aligned_p = (
            by_id["q_trend_aligned"].probability_true
            if "q_trend_aligned" in by_id
            and by_id["q_trend_aligned"].probability_true is not None
            else result.calibrated_probability
        )
        blended_prob = round(
            max(0.05, min(0.95, 0.55 * result.calibrated_probability + 0.45 * aligned_p)), 4
        )
        setup_grade: SetupGrade = result.setup_grade
        if blended_prob >= 0.78 and result.rvol >= 1.7:
            setup_grade = "A+"
        if critique.visual_verdict == "WEAK_STRUCTURE_CAUTION" and setup_grade == "A+":
            setup_grade = "A"

        provenance = ProvenanceRecord(
            proof_id=proof_id,
            created_at_utc=clock_utc,
            symbol=symbol,
            timeframe=timeframe,
            pattern_id=pattern_id,
            input_bars=list(bars),
            stage0_passed=True,
            stage0_trace=(
                f"{stage0_trace} | Stage 2 chart_vision veto: VETO_VISUAL_TRAP"
                if critique.visual_verdict == "VETO_VISUAL_TRAP"
                else stage0_trace
            ),
            stage1_decision=stage1,
            stage2_prompt_sha256=critique.prompt_sha256,
            stage2_chart_sha256=critique.chart_sha256,
            stage2_vision_verdict=critique.visual_verdict,
            stage2_vision_notes=critique.visual_summary,
            tokens_spent=stage1.input_tokens + critique.tokens_spent,
        )

        if critique.visual_verdict == "VETO_VISUAL_TRAP":
            return None, provenance

        base_window = 60 if timeframe == "1m" else 180 if timeframe == "5m" else 300
        if pattern_id == "opening_drive_bos" and bars:
            elapsed = max(0.0, (bars[-1].timestamp_utc - bars[0].timestamp_utc).total_seconds())
            validity_window_seconds = max(30, min(base_window, int(900 - elapsed)))
        else:
            validity_window_seconds = base_window
        valid_until_utc = clock_utc + timedelta(seconds=validity_window_seconds)

        spec = DEFAULT_FUTURES_CONTRACTS[symbol]
        reference_r_multiples = (
            [1.52, 2.0, 3.0]
            if pattern_id in {"opening_drive_bos", "fair_price_reversion"}
            else [1.5, 2.0, 3.0]
        )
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
            reference_r_multiples=reference_r_multiples,
            setup_grade=setup_grade,
            calibrated_probability=blended_prob,
            regime_tag=result.regime_tag,
            htf_context=result.htf_context,
            thesis_summary=result.reason,
            bear_risks=critique.bear_risks,
            validity_window_seconds=validity_window_seconds,
            valid_until_utc=valid_until_utc,
        )
        return setup, provenance
