"""Declarative visualization overlay plugins for FastPath."""

from __future__ import annotations

import math
from typing import Final

from backend.core.schemas import (
    ExtensionManifest,
    MarketContextPayload,
    TradeDirection,
    TradeRecommendationCard,
    VisualizationOverlayPayload,
    VisualizationPoint,
    VisualizationSeries,
)
from backend.extensions.base import VisualizationPlugin

_R_BINS: Final[tuple[tuple[str, float], ...]] = (
    ("-1.5R", -1.5),
    ("-1.0R", -1.0),
    ("-0.5R", -0.5),
    ("0.0R", 0.0),
    ("+1.0R", 1.0),
    ("+2.0R", 2.0),
    ("+3.0R", 3.0),
)
_DENSITY_SIGMA: Final[float] = 1.15


def _infer_market_direction(market: MarketContextPayload) -> TradeDirection:
    if market.signal_hint == "long":
        return "long"
    if market.signal_hint == "short":
        return "short"
    if market.orb_high is not None and market.last_price > market.orb_high:
        return "long"
    if market.orb_low is not None and market.last_price < market.orb_low:
        return "short"
    if market.vwap is not None and market.last_price < market.vwap:
        return "short"
    return "long"


class PayoffDistributionVisualizerPlugin(VisualizationPlugin):
    """Builds declarative entry/stop/target levels and R-multiple probability densities."""

    def get_manifest(self) -> ExtensionManifest:
        """Return payoff & confidence visualization manifest."""
        return ExtensionManifest(
            extension_id="fastpath_payoff_band",
            display_name="Expected R-Distribution & Structural Levels",
            port="visualization",
            transport="builtin",
            description=(
                "Builds declarative price levels (entry/stop/target) and expected "
                "R-multiple probability density curves."
            ),
            input_schema_name="MarketContextPayload",
            output_schema_name="VisualizationOverlayPayload",
            capabilities=["payoff_density", "structural_levels", "expected_value_metrics"],
        )

    def build_overlay(
        self,
        market: MarketContextPayload,
        card: TradeRecommendationCard | None = None,
    ) -> VisualizationOverlayPayload:
        """Build structural level points and confidence-tilted R probability density curve."""
        if card is not None:
            entry = float(card.entry_price)
            stop = float(card.stop_loss_price)
            target_1 = float(card.take_profit_targets[0])
            confidence = float(card.confidence_score)
            rr = float(card.reward_to_risk)
            direction: TradeDirection = card.direction
            overlay_id = f"overlay-{card.card_id}"
        else:
            confidence = 0.72
            rr = 2.0
            direction = _infer_market_direction(market)
            entry = float(market.last_price)
            raw_stop_dist = (
                round(1.25 * market.atr_14, 6)
                if market.atr_14 is not None
                else round(entry * 0.0025, 6)
            )
            stop_dist = min(raw_stop_dist, round(entry * 0.25, 6))
            if stop_dist <= 0.0:
                stop_dist = max(round(entry * 0.0025, 6), 1e-4)

            if direction == "short":
                stop = round(entry + stop_dist, 6)
                actual_risk = abs(stop - entry)
                target_1 = round(max(1e-4, entry - rr * actual_risk), 6)
            else:
                stop = round(max(1e-4, entry - stop_dist), 6)
                actual_risk = abs(entry - stop)
                target_1 = round(entry + rr * actual_risk, 6)
            overlay_id = f"overlay-{market.event_id}"

        structural_series = VisualizationSeries(
            series_id="structural_levels",
            label="Structural Levels",
            kind="level",
            points=[
                VisualizationPoint(x="Stop", y=round(stop, 6), label=f"Stop {stop:.2f}"),
                VisualizationPoint(x="Entry", y=round(entry, 6), label=f"Entry {entry:.2f}"),
                VisualizationPoint(
                    x="Target 1",
                    y=round(target_1, 6),
                    label=f"Target 1 {target_1:.2f}",
                ),
            ],
        )

        # Shift mean of the R-distribution smoothly toward positive R as confidence rises.
        mu = -1.1 + 2.9 * max(0.0, min(1.0, confidence))
        raw_weights = [
            math.exp(-0.5 * ((r_val - mu) / _DENSITY_SIGMA) ** 2)
            for _, r_val in _R_BINS
        ]
        total_weight = sum(raw_weights)
        density_points = [
            VisualizationPoint(
                x=r_label,
                y=round(weight / total_weight, 4),
                label=f"{r_label}: {(weight / total_weight) * 100:.1f}%",
            )
            for (r_label, _), weight in zip(_R_BINS, raw_weights, strict=True)
        ]

        density_series = VisualizationSeries(
            series_id="r_probability_density",
            label="Expected R-Multiple Density",
            kind="probability_density",
            points=density_points,
        )

        summary_metrics: dict[str, str | float | int | bool] = {
            "confidence_score": round(confidence, 3),
            "reward_to_risk": round(rr, 2),
            "expected_value_r": round(confidence * rr - (1.0 - confidence), 3),
            "direction": direction,
        }

        return VisualizationOverlayPayload(
            overlay_id=overlay_id,
            source_extension_id="fastpath_payoff_band",
            symbol=market.symbol,
            title=f"{market.symbol} ({market.timeframe}) Payoff & Confidence Density",
            series=[structural_series, density_series],
            summary_metrics=summary_metrics,
        )
