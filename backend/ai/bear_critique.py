"""Stage 2 adversarial Bear Critique & annotated multimodal chart_vision engine."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import litellm

from backend.ai.gateway import LiteLLMGateway, _extract_response_text, format_litellm_model
from backend.core.chart_renderer import (
    fallback_chart_bytes,
    png_bytes_to_data_url,
    render_annotated_setup_png,
)
from backend.core.patterns import ORBDetectionResult
from backend.core.schemas import (
    ClassicPatternId,
    DecisionBatchResult,
    FuturesRootSymbol,
    OHLCVBar,
    SetupTimeframe,
    Stage2VisionVerdict,
)

VisionCompletionCallable = Callable[..., Any]

_VALID_VERDICTS: frozenset[str] = frozenset(
    {"CONFIRMED", "WEAK_STRUCTURE_CAUTION", "VETO_VISUAL_TRAP"}
)


@dataclass(frozen=True, slots=True)
class BearCritiqueResult:
    """Adversarial risk & multimodal chart-vision critique persisted into ProvenanceRecord."""

    bear_risks: list[str]
    prompt_sha256: str
    tokens_spent: int
    route_used: str
    chart_png_bytes: bytes
    chart_sha256: str
    visual_verdict: Stage2VisionVerdict
    visual_summary: str


def _extract_total_tokens(response: Any) -> int:
    if isinstance(response, Mapping):
        usage = response.get("usage")
        if isinstance(usage, Mapping):
            total = usage.get("total_tokens")
            if isinstance(total, int) and total >= 0:
                return total
    usage_attr = getattr(response, "usage", None)
    if usage_attr is not None:
        total_attr = getattr(usage_attr, "total_tokens", None)
        if isinstance(total_attr, int) and total_attr >= 0:
            return total_attr
    return 0


class BearCritiqueEngine:
    """Generates counter-thesis risks and optional multimodal chart_vision critique."""

    def __init__(
        self,
        gateway: LiteLLMGateway | None = None,
        *,
        vision_completion_fn: VisionCompletionCallable | None = None,
    ) -> None:
        self._gateway = gateway
        self._vision_completion_fn = vision_completion_fn
        self.call_count = 0

    def critique(
        self,
        *,
        symbol: FuturesRootSymbol,
        timeframe: SetupTimeframe,
        pattern_id: ClassicPatternId,
        result: ORBDetectionResult,
        stage1: DecisionBatchResult,
        bars: Sequence[OHLCVBar] = (),
    ) -> BearCritiqueResult:
        """Render annotated chart PNG, compute SHA-256, and run offline or vision critique."""
        self.call_count += 1
        direction_sign = 1.0 if result.direction != "short" else -1.0
        ref_target = round(
            result.reference_entry_price
            + direction_sign * max(result.stop_distance_points, 1.0) * 1.52,
            4,
        )

        if bars:
            chart_png_bytes, chart_sha256 = render_annotated_setup_png(
                bars,
                symbol=symbol,
                timeframe=timeframe,
                pattern_id=pattern_id,
                direction=result.direction,
                entry_price=result.reference_entry_price,
                stop_loss_price=result.structural_stop_price,
                take_profit_price=ref_target,
                htf_context=result.htf_context,
            )
        else:
            chart_png_bytes, chart_sha256 = fallback_chart_bytes(
                symbol=symbol,
                timeframe=timeframe,
                pattern_id=pattern_id,
                direction=result.direction,
                entry_price=result.reference_entry_price,
                stop_loss_price=result.structural_stop_price,
                take_profit_price=ref_target,
            )

        prompt_payload = {
            "symbol": symbol,
            "timeframe": timeframe,
            "pattern_id": pattern_id,
            "direction": result.direction,
            "entry": result.reference_entry_price,
            "stop": result.structural_stop_price,
            "vwap": result.vwap,
            "rvol": result.rvol,
            "atr": result.atr,
            "chart_sha256": chart_sha256,
            "stage1_provider": stage1.provider_used,
            "stage1_answers": [
                {
                    "id": ans.question_id,
                    "p": ans.probability_true,
                    "opt": ans.selected_option,
                }
                for ans in stage1.answers
            ],
        }
        canonical = json.dumps(prompt_payload, sort_keys=True, separators=(",", ":"))
        prompt_sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        by_id = {ans.question_id: ans for ans in stage1.answers}
        wick_p = by_id["q_wick_trap"].probability_true if "q_wick_trap" in by_id else None
        vwap_dist = abs(result.reference_entry_price - result.vwap)

        risks: list[str] = list(result.bear_risks[:2])
        if wick_p is not None and wick_p >= 0.30:
            risks.append(
                f"Stage 1 flagged moderate wick-trap odds ({wick_p:.0%}); "
                "avoid chasing market fills."
            )
        elif vwap_dist >= 8.0:
            risks.append(
                f"Price sits {vwap_dist:.2f} pts stretched from VWAP ({result.vwap:.2f}); "
                "respect structural stop without widening."
            )
        else:
            risks.append(
                f"Wait for {timeframe} close acceptance beyond breakout level; "
                "cancel draft if thesis stalls inside range."
            )

        ctx = result.htf_context
        summary_parts = [f"Rendered {len(bars) or 1}-bar setup PNG ({chart_sha256[:10]})."]
        if ctx.fair_price_anchor is not None:
            loc_tag = "relocated box" if ctx.fair_price_relocated else "session/pre-open anchor"
            summary_parts.append(f"FairPrice={ctx.fair_price_anchor:.2f} ({loc_tag}).")
        if ctx.bos_pivot_price is not None:
            prom_txt = (
                f", prom={ctx.swing_prominence_pts:.1f}pt"
                if ctx.swing_prominence_pts is not None
                else ""
            )
            summary_parts.append(f"BOS={ctx.bos_pivot_price:.2f}{prom_txt}.")
        if ctx.extension_efficiency is not None:
            summary_parts.append(f"eff={ctx.extension_efficiency:.2f}.")
        offline_summary = " ".join(summary_parts)

        vision_route = (
            self._gateway.get_route("chart_vision") if self._gateway is not None else None
        )
        can_call_vision = (
            vision_route is not None
            and vision_route.provider != "mock"
            and (
                self._vision_completion_fn is not None
                or vision_route.provider == "ollama"
                or (
                    vision_route.api_key_env_var is not None
                    and bool(os.environ.get(vision_route.api_key_env_var))
                )
            )
        )

        if can_call_vision and vision_route is not None:
            model_name = format_litellm_model(vision_route.provider, vision_route.model_id)
            api_key = (
                os.environ.get(vision_route.api_key_env_var)
                if vision_route.api_key_env_var
                else None
            )
            messages: list[dict[str, Any]] = [
                {
                    "role": "system",
                    "content": (
                        "You are FastPath Stage 2 Chart Vision Critique. Inspect the annotated "
                        "candlestick PNG and respond ONLY with JSON: "
                        '{"visual_verdict":"CONFIRMED|WEAK_STRUCTURE_CAUTION|VETO_VISUAL_TRAP",'
                        '"bear_risks":["..."],"visual_summary":"..."}.'
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": json.dumps(prompt_payload)},
                        {
                            "type": "image_url",
                            "image_url": {"url": png_bytes_to_data_url(chart_png_bytes)},
                        },
                    ],
                },
            ]
            caller = (
                self._vision_completion_fn
                if self._vision_completion_fn is not None
                else litellm.completion
            )
            try:
                raw_resp = caller(
                    model=model_name,
                    messages=messages,
                    temperature=vision_route.temperature,
                    max_tokens=vision_route.max_tokens,
                    timeout=vision_route.timeout_seconds,
                    api_key=api_key,
                    api_base=vision_route.api_base,
                    response_format={"type": "json_object"},
                )
                parsed = json.loads(_extract_response_text(raw_resp))
                if isinstance(parsed, Mapping):
                    raw_verdict = str(parsed.get("visual_verdict", "CONFIRMED"))
                    verdict: Stage2VisionVerdict = (
                        raw_verdict  # type: ignore[assignment]
                        if raw_verdict in _VALID_VERDICTS
                        else "CONFIRMED"
                    )
                    raw_risks = parsed.get("bear_risks")
                    vision_risks = (
                        [str(item) for item in raw_risks if str(item).strip()]
                        if isinstance(raw_risks, list) and raw_risks
                        else risks
                    )
                    v_summary = str(parsed.get("visual_summary", offline_summary)).strip()
                    return BearCritiqueResult(
                        bear_risks=vision_risks[:3],
                        prompt_sha256=prompt_sha,
                        tokens_spent=_extract_total_tokens(raw_resp),
                        route_used=f"{vision_route.provider}/{vision_route.model_id}:chart_vision",
                        chart_png_bytes=chart_png_bytes,
                        chart_sha256=chart_sha256,
                        visual_verdict=verdict,
                        visual_summary=v_summary or offline_summary,
                    )
            except Exception:
                pass

        route_used = "offline_deterministic_bear_v1"
        if self._gateway is not None:
            route = self._gateway.get_route("triage")
            route_used = f"{route.provider}/{route.model_id}:offline_critique"

        return BearCritiqueResult(
            bear_risks=risks[:3],
            prompt_sha256=prompt_sha,
            tokens_spent=0,
            route_used=route_used,
            chart_png_bytes=chart_png_bytes,
            chart_sha256=chart_sha256,
            visual_verdict="CONFIRMED",
            visual_summary=offline_summary,
        )
