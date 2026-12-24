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
    ConflictResolutionPolicy,
    FuturesRootSymbol,
    OHLCVBar,
    PlaybookArbitrationOutcome,
    ProvenanceRecord,
    SessionAnchorOverride,
    SessionPlaybookPreset,
    SetupGrade,
    SetupTimeframe,
    TradeSetup,
)

PLAYBOOK_PRESET_PATTERNS: dict[SessionPlaybookPreset, tuple[ClassicPatternId, ...]] = {
    "jjsimon_full_session": ("opening_drive_bos", "fair_price_reversion"),
    "classic_momentum": ("orb_15m", "vwap_reclaim", "bull_flag"),
    "all_patterns": (
        "orb_15m",
        "opening_drive_bos",
        "vwap_reclaim",
        "bull_flag",
        "fair_price_reversion",
    ),
    "single_custom": ("orb_15m",),
}

_GRADE_RANK: dict[SetupGrade, int] = {
    "A+": 4,
    "A": 3,
    "B+": 2,
    "B": 1,
    "PASS": 0,
}


def _default_min_rvol(pattern_id: ClassicPatternId) -> float:
    if pattern_id == "orb_15m":
        return 1.3
    if pattern_id == "opening_drive_bos":
        return 1.1
    if pattern_id == "fair_price_reversion":
        return 1.0
    return 1.2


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
        anchor_override: SessionAnchorOverride | None = None,
        require_session_anchor: bool = False,
    ) -> tuple[TradeSetup | None, ProvenanceRecord]:
        """Run Stage 0 -> Stage 1 veto -> Stage 2 critique for a single pattern."""
        return self.evaluate_playbook_bar_close(
            bars=bars,
            clock_utc=clock_utc,
            symbol=symbol,
            timeframe=timeframe,
            pattern_ids=[pattern_id],
            min_rvol=min_rvol,
            unexpected_news_repricing=unexpected_news_repricing,
            anchor_override=anchor_override,
            require_session_anchor=require_session_anchor,
            conflict_policy="stand_aside",
        )

    def evaluate_playbook_bar_close(
        self,
        *,
        bars: Sequence[OHLCVBar],
        clock_utc: datetime,
        symbol: FuturesRootSymbol,
        timeframe: SetupTimeframe = "5m",
        pattern_ids: Sequence[ClassicPatternId] = ("orb_15m",),
        min_rvol: float | None = None,
        unexpected_news_repricing: bool = False,
        anchor_override: SessionAnchorOverride | None = None,
        require_session_anchor: bool = False,
        conflict_policy: ConflictResolutionPolicy = "stand_aside",
    ) -> tuple[TradeSetup | None, ProvenanceRecord]:
        """Run Stage 0 across 1..N armed detectors, arbitrate, and escalate primary once."""
        proof_id = f"prf-{uuid4().hex[:12]}"
        if not bars:
            raise ValueError("At least one OHLCVBar is required to evaluate a bar close.")

        deduped_ids: list[ClassicPatternId] = []
        for pid in pattern_ids:
            if pid not in deduped_ids:
                deduped_ids.append(pid)
        if not deduped_ids:
            raise ValueError("At least one pattern_id is required to evaluate a bar close.")

        traces: list[str] = []
        passed: list[tuple[int, ClassicPatternId, str]] = []
        results_by_pid = {}

        for idx, pid in enumerate(deduped_ids):
            resolved_min_rvol = min_rvol if min_rvol is not None else _default_min_rvol(pid)
            res = detect_pattern(
                bars,
                symbol=symbol,
                timeframe=timeframe,
                pattern_id=pid,
                min_rvol=resolved_min_rvol,
                anchor_override=anchor_override,
                require_session_anchor=require_session_anchor,
            )
            results_by_pid[pid] = res
            trace = (
                f"pattern={pid} symbol={symbol} tf={timeframe} "
                f"orb=[{res.orb_low:.2f}, {res.orb_high:.2f}] "
                f"vwap={res.vwap:.2f} rvol={res.rvol:.2f}x atr={res.atr:.2f} -> "
                f"{res.reason}"
            )
            traces.append(trace)
            if res.detected:
                passed.append((idx, pid, trace))

        combined_trace = " | ".join(traces)

        # Stage 0 short-circuit: quiet / chop bars never touch Stage 1 or Stage 2.
        if not passed:
            provenance = ProvenanceRecord(
                proof_id=proof_id,
                created_at_utc=clock_utc,
                symbol=symbol,
                timeframe=timeframe,
                pattern_id=deduped_ids[0],
                input_bars=list(bars),
                stage0_passed=False,
                stage0_trace=combined_trace,
                tokens_spent=0,
                evaluated_patterns=deduped_ids,
                confluence_patterns=[],
                arbitration_outcome="NONE_DETECTED",
            )
            return None, provenance

        long_passed = [
            (idx, pid, tr)
            for idx, pid, tr in passed
            if results_by_pid[pid].direction == "long"
        ]
        short_passed = [
            (idx, pid, tr)
            for idx, pid, tr in passed
            if results_by_pid[pid].direction == "short"
        ]
        arbitration_outcome: PlaybookArbitrationOutcome = "SINGLE_DETECTED"
        same_dir_passed = passed

        if long_passed and short_passed:
            long_names = ", ".join(pid for _i, pid, _t in long_passed)
            short_names = ", ".join(pid for _i, pid, _t in short_passed)
            if conflict_policy == "stand_aside":
                conflict_note = (
                    f"Playbook conflict: {long_names} (long) vs {short_names} (short) "
                    "— standing aside."
                )
                provenance = ProvenanceRecord(
                    proof_id=proof_id,
                    created_at_utc=clock_utc,
                    symbol=symbol,
                    timeframe=timeframe,
                    pattern_id=passed[0][1],
                    input_bars=list(bars),
                    stage0_passed=False,
                    stage0_trace=f"{conflict_note} | {combined_trace}",
                    tokens_spent=0,
                    evaluated_patterns=deduped_ids,
                    confluence_patterns=[],
                    arbitration_outcome="CONFLICT_STAND_ASIDE",
                )
                return None, provenance
            priority_dir = results_by_pid[passed[0][1]].direction
            same_dir_passed = long_passed if priority_dir == "long" else short_passed
            arbitration_outcome = "PRIORITY_RESOLVED"

        same_dir_passed.sort(
            key=lambda item: (
                _GRADE_RANK[results_by_pid[item[1]].setup_grade],
                results_by_pid[item[1]].calibrated_probability,
                -item[0],
            ),
            reverse=True,
        )
        _winner_idx, pattern_id, stage0_trace = same_dir_passed[0]
        result = results_by_pid[pattern_id]
        confluence_pids = [pid for _i, pid, _t in same_dir_passed[1:]]
        if arbitration_outcome != "PRIORITY_RESOLVED":
            arbitration_outcome = "CONFLUENCE_BOOSTED" if confluence_pids else "SINGLE_DETECTED"
        if len(deduped_ids) > 1:
            stage0_trace = (
                f"playbook={','.join(deduped_ids)} outcome={arbitration_outcome} "
                f"primary={pattern_id}"
                + (f" confluence={','.join(confluence_pids)}" if confluence_pids else "")
                + f" | {stage0_trace}"
            )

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
                evaluated_patterns=deduped_ids,
                confluence_patterns=confluence_pids,
                arbitration_outcome=arbitration_outcome,
            )
            return None, provenance

        # Stage 2 adversarial Bear Critique + annotated chart PNG runs ONCE on primary setup.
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
        confluence_bonus = 0.03 * min(2, len(confluence_pids))
        blended_prob = round(
            max(
                0.05,
                min(
                    0.95,
                    0.55 * result.calibrated_probability + 0.45 * aligned_p + confluence_bonus,
                ),
            ),
            4,
        )
        setup_grade: SetupGrade = result.setup_grade
        if blended_prob >= 0.78 and result.rvol >= 1.7:
            setup_grade = "A+"
        if (
            confluence_pids
            and blended_prob >= 0.76
            and setup_grade == "A"
            and critique.visual_verdict != "WEAK_STRUCTURE_CAUTION"
        ):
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
            evaluated_patterns=deduped_ids,
            confluence_patterns=confluence_pids,
            arbitration_outcome=arbitration_outcome,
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
        thesis_summary = result.reason
        if confluence_pids:
            conf_tags = ", ".join(f"+{pid}" for pid in confluence_pids)
            thesis_summary = f"{thesis_summary} [Confluence: {conf_tags}]"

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
            thesis_summary=thesis_summary,
            bear_risks=critique.bear_risks,
            validity_window_seconds=validity_window_seconds,
            valid_until_utc=valid_until_utc,
            confluence_patterns=confluence_pids,
            arbitration_outcome=arbitration_outcome,
        )
        return setup, provenance
