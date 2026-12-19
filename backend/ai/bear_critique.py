"""Stage 2 adversarial Bear Critique engine escalating only Stage-1-cleared setups."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from backend.ai.gateway import LiteLLMGateway
from backend.core.patterns import ORBDetectionResult
from backend.core.schemas import (
    ClassicPatternId,
    DecisionBatchResult,
    FuturesRootSymbol,
    SetupTimeframe,
)


@dataclass(frozen=True, slots=True)
class BearCritiqueResult:
    """Adversarial risk critique metadata persisted into ProvenanceRecord."""

    bear_risks: list[str]
    prompt_sha256: str
    tokens_spent: int
    route_used: str


class BearCritiqueEngine:
    """Generates concise counter-thesis risks only for setups cleared by Stage 1."""

    def __init__(self, gateway: LiteLLMGateway | None = None) -> None:
        self._gateway = gateway
        self.call_count = 0

    def critique(
        self,
        *,
        symbol: FuturesRootSymbol,
        timeframe: SetupTimeframe,
        pattern_id: ClassicPatternId,
        result: ORBDetectionResult,
        stage1: DecisionBatchResult,
    ) -> BearCritiqueResult:
        """Compute deterministic prompt SHA-256 and adversarial bear risks."""
        self.call_count += 1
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

        route_used = "offline_deterministic_bear_v1"
        if self._gateway is not None:
            route = self._gateway.get_route("triage")
            route_used = f"{route.provider}/{route.model_id}:offline_critique"

        return BearCritiqueResult(
            bear_risks=risks[:3],
            prompt_sha256=prompt_sha,
            tokens_spent=0,
            route_used=route_used,
        )
