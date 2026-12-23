"""Outcome analytics rollup (win rate, profit factor, Brier score, vetoes) and CSV export."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Sequence

from backend.core.schemas import (
    AnalyticsSummary,
    PatternPerformanceBucket,
    ProvenanceRecord,
    TradeOutcome,
)

_TAKEN_STATUSES: frozenset[str] = frozenset({"TAKEN_WIN", "TAKEN_LOSS", "TAKEN_BREAKEVEN"})
_SKIPPED_STATUSES: frozenset[str] = frozenset({"SKIPPED", "MISSED", "BLOCKED"})

_CSV_COLUMNS: tuple[str, ...] = (
    "outcome_id",
    "recorded_at_utc",
    "account_id",
    "setup_id",
    "plan_id",
    "proof_id",
    "symbol",
    "execution_symbol",
    "pattern_id",
    "setup_grade",
    "predicted_probability",
    "status",
    "contracts",
    "planned_entry_price",
    "actual_fill_price",
    "actual_exit_price",
    "slippage_ticks",
    "fees_usd",
    "realized_pnl_usd",
    "realized_r_multiple",
    "adherence_tags",
    "notes",
    "broker_execution_id",
)


def _build_buckets(
    outcomes: Sequence[TradeOutcome],
    key_fn: str,
) -> list[PatternPerformanceBucket]:
    grouped: dict[str, list[TradeOutcome]] = defaultdict(list)
    for item in outcomes:
        key = str(getattr(item, key_fn))
        grouped[key].append(item)

    buckets: list[PatternPerformanceBucket] = []
    for key in sorted(grouped.keys()):
        items = grouped[key]
        taken = [o for o in items if o.status in _TAKEN_STATUSES]
        wins = sum(1 for o in taken if o.status == "TAKEN_WIN")
        losses = sum(1 for o in taken if o.status == "TAKEN_LOSS")
        win_rate = round(wins / len(taken), 4) if taken else 0.0
        avg_r = round(sum(o.realized_r_multiple for o in taken) / len(taken), 4) if taken else 0.0
        net_pnl = round(sum(o.realized_pnl_usd for o in taken), 2)
        buckets.append(
            PatternPerformanceBucket(
                key=key,
                total_logged=len(items),
                taken_count=len(taken),
                win_count=wins,
                loss_count=losses,
                win_rate=win_rate,
                avg_r_multiple=avg_r,
                net_pnl_usd=net_pnl,
            )
        )
    return buckets


def compute_analytics_summary(
    proofs: Sequence[ProvenanceRecord],
    outcomes: Sequence[TradeOutcome],
) -> AnalyticsSummary:
    """Compute strategy edge metrics, slippage, Stage 1 veto count, and Brier calibration."""
    total_evaluations = len(proofs)
    stage0_pass_count = sum(1 for p in proofs if p.stage0_passed)
    stage1_veto_count = sum(
        1
        for p in proofs
        if p.stage0_passed and p.stage1_decision is not None and p.stage2_prompt_sha256 is None
    )
    total_tokens_spent = sum(p.tokens_spent for p in proofs)

    taken = [o for o in outcomes if o.status in _TAKEN_STATUSES]
    skipped_or_missed = sum(1 for o in outcomes if o.status in _SKIPPED_STATUSES)
    wins = sum(1 for o in taken if o.status == "TAKEN_WIN")
    win_rate = round(wins / len(taken), 4) if taken else 0.0

    gross_wins = sum(o.realized_pnl_usd for o in taken if o.realized_pnl_usd > 0.0)
    gross_losses = sum(o.realized_pnl_usd for o in taken if o.realized_pnl_usd < 0.0)
    profit_factor = (
        round(gross_wins / abs(gross_losses), 4) if gross_losses < 0.0 else None
    )
    avg_realized_r = (
        round(sum(o.realized_r_multiple for o in taken) / len(taken), 4) if taken else 0.0
    )
    net_realized_pnl_usd = round(sum(o.realized_pnl_usd for o in taken), 2)
    avg_slippage_ticks = (
        round(sum(o.slippage_ticks for o in taken) / len(taken), 4) if taken else 0.0
    )

    binary_outcomes = [o for o in taken if o.status in {"TAKEN_WIN", "TAKEN_LOSS"}]
    if binary_outcomes:
        brier_sum = sum(
            (o.predicted_probability - (1.0 if o.status == "TAKEN_WIN" else 0.0)) ** 2
            for o in binary_outcomes
        )
        brier_score: float | None = round(brier_sum / len(binary_outcomes), 4)
    else:
        brier_score = None

    return AnalyticsSummary(
        total_evaluations=total_evaluations,
        stage0_pass_count=stage0_pass_count,
        stage1_veto_count=stage1_veto_count,
        total_outcomes=len(outcomes),
        taken_trades=len(taken),
        skipped_or_missed=skipped_or_missed,
        win_rate=win_rate,
        profit_factor=profit_factor,
        avg_realized_r=avg_realized_r,
        net_realized_pnl_usd=net_realized_pnl_usd,
        avg_slippage_ticks=avg_slippage_ticks,
        brier_score=brier_score,
        total_tokens_spent=total_tokens_spent,
        by_pattern=_build_buckets(outcomes, "pattern_id"),
        by_grade=_build_buckets(outcomes, "setup_grade"),
    )


def outcomes_to_csv(outcomes: Sequence[TradeOutcome]) -> str:
    """Serialize TradeOutcome records into RFC-4180 CSV for spreadsheet/notebook analysis."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(_CSV_COLUMNS), lineterminator="\n")
    writer.writeheader()
    for item in outcomes:
        row = item.model_dump(mode="json")
        row["adherence_tags"] = "|".join(item.adherence_tags)
        writer.writerow({col: row.get(col, "") for col in _CSV_COLUMNS})
    return buffer.getvalue()
