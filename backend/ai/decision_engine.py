"""Stage 1 System-1 DecisionEngine (Jev / NeoHorse-Jev / deterministic offline driver)."""

from __future__ import annotations

import json
import os
import time
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from backend.core.patterns import ORBDetectionResult
from backend.core.schemas import (
    ClassicPatternId,
    DecisionAnswer,
    DecisionBatchResult,
    DecisionDriverName,
    DecisionQuestion,
    FuturesRootSymbol,
    OHLCVBar,
)

if TYPE_CHECKING:
    from backend.ai.gateway import LiteLLMGateway

HttpCaller = Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]]


def _post_json_stdlib(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")  # noqa: S310
    with urllib.request.urlopen(req, timeout=3.5) as resp:  # noqa: S310
        raw = resp.read().decode("utf-8")
        parsed = json.loads(raw)
        return dict(parsed) if isinstance(parsed, Mapping) else {}


def _parse_decisions_api_answers(answers_raw: Any) -> list[DecisionAnswer]:
    if isinstance(answers_raw, list) and answers_raw:
        return [DecisionAnswer.model_validate(item) for item in answers_raw]
    if not isinstance(answers_raw, Mapping):
        return []
    parsed: list[DecisionAnswer] = []
    for qid, entry in answers_raw.items():
        if not isinstance(entry, Mapping):
            continue
        ans_type = str(entry.get("type", ""))
        if ans_type == "noul" and isinstance(entry.get("noul"), (int, float)):
            p_true = _clamp_prob(float(entry["noul"]))
            conf_raw = entry.get("confidence")
            conf = (
                _clamp_prob(float(conf_raw))
                if isinstance(conf_raw, (int, float))
                else _clamp_prob(max(p_true, 1.0 - p_true))
            )
            parsed.append(
                DecisionAnswer(
                    question_id=str(qid),
                    kind="noul",
                    probability_true=p_true,
                    confidence=conf,
                )
            )
        elif ans_type == "choice" and isinstance(entry.get("choice"), str):
            probs_raw = entry.get("probabilities")
            opt_probs: dict[str, float] = {}
            if isinstance(probs_raw, Mapping):
                opt_probs = {
                    str(k): round(max(0.0, min(1.0, float(v))), 4)
                    for k, v in probs_raw.items()
                    if isinstance(v, (int, float))
                }
            conf_raw = entry.get("confidence")
            conf = (
                _clamp_prob(float(conf_raw))
                if isinstance(conf_raw, (int, float))
                else _clamp_prob(opt_probs.get(str(entry["choice"]), 0.7))
            )
            parsed.append(
                DecisionAnswer(
                    question_id=str(qid),
                    kind="choice",
                    selected_option=str(entry["choice"]),
                    option_probabilities=opt_probs,
                    confidence=conf,
                )
            )
    return parsed


def build_setup_questions(
    result: ORBDetectionResult,
    symbol: FuturesRootSymbol,
    pattern_id: ClassicPatternId,
) -> list[DecisionQuestion]:
    """Construct the 3 typed System-1 triage questions for a Stage 0 candidate setup."""
    return [
        DecisionQuestion(
            question_id="q_wick_trap",
            kind="noul",
            prompt=(
                f"On {symbol} ({pattern_id}), is the breakout bar an exhaustion "
                "or rejection wick trap?"
            ),
        ),
        DecisionQuestion(
            question_id="q_trend_aligned",
            kind="noul",
            prompt=(
                f"On {symbol} ({pattern_id}), is the {result.direction} setup aligned "
                "with session VWAP and higher-timeframe structure?"
            ),
        ),
        DecisionQuestion(
            question_id="q_regime",
            kind="choice",
            prompt=f"Classify the current {symbol} intraday regime.",
            options=["trend_expansion", "range_chop", "high_volatility"],
        ),
    ]


def _clamp_prob(value: float) -> float:
    return round(max(0.01, min(0.99, value)), 4)


def _offline_evaluate(
    bars: Sequence[OHLCVBar],
    result: ORBDetectionResult,
    driver_label: str,
    started_at: float,
    *,
    pattern_id: ClassicPatternId = "orb_15m",
    unexpected_news_repricing: bool = False,
) -> DecisionBatchResult:
    last = bars[-1]
    bar_range = max(last.high - last.low, 0.25)
    if result.direction == "short":
        rejection_wick_ratio = (min(last.open, last.close) - last.low) / bar_range
    else:
        rejection_wick_ratio = (last.high - max(last.open, last.close)) / bar_range

    if pattern_id == "fair_price_reversion":
        anchor = result.htf_context.fair_price_anchor
        if anchor is not None:
            anchor_aligned = (
                last.close > anchor if result.direction == "short" else last.close < anchor
            )
        else:
            anchor_aligned = True
        vwap_aligned = anchor_aligned
        htf_aligned = not unexpected_news_repricing
    elif result.direction == "short":
        vwap_aligned = last.close < result.vwap
        htf_aligned = result.htf_context.trend_15m == "short"
    else:
        vwap_aligned = last.close > result.vwap
        htf_aligned = result.htf_context.trend_15m in {"long", "neutral"}

    wick_trap_prob = _clamp_prob(
        0.08 + rejection_wick_ratio * 0.85 + (0.14 if result.rvol < 1.15 else 0.0)
    )
    trend_aligned_prob = _clamp_prob(
        0.48
        + (0.18 if vwap_aligned else -0.20)
        + (0.12 if htf_aligned else -0.10)
        + (0.08 if result.rvol >= 1.4 else -0.06)
    )
    if unexpected_news_repricing and pattern_id == "fair_price_reversion":
        news_drift_safe_prob = 0.08
    else:
        news_drift_safe_prob = 0.92

    if result.regime_tag == "high_volatility":
        option_probs = {"trend_expansion": 0.28, "range_chop": 0.12, "high_volatility": 0.60}
        selected = "high_volatility"
    elif result.regime_tag == "trend_expansion":
        option_probs = {"trend_expansion": 0.72, "range_chop": 0.13, "high_volatility": 0.15}
        selected = "trend_expansion"
    else:
        option_probs = {"trend_expansion": 0.18, "range_chop": 0.68, "high_volatility": 0.14}
        selected = "range_chop"

    elapsed_ms = round((time.perf_counter() - started_at) * 1000.0, 3)
    answers = [
        DecisionAnswer(
            question_id="q_wick_trap",
            kind="noul",
            probability_true=wick_trap_prob,
            confidence=_clamp_prob(1.0 - abs(wick_trap_prob - 0.5)),
        ),
        DecisionAnswer(
            question_id="q_trend_aligned",
            kind="noul",
            probability_true=trend_aligned_prob,
            confidence=_clamp_prob(trend_aligned_prob),
        ),
        DecisionAnswer(
            question_id="q_regime",
            kind="choice",
            selected_option=selected,
            option_probabilities=option_probs,
            confidence=option_probs[selected],
        ),
    ]
    if unexpected_news_repricing and pattern_id == "fair_price_reversion":
        answers.append(
            DecisionAnswer(
                question_id="q_news_drift_safe",
                kind="noul",
                probability_true=news_drift_safe_prob,
                confidence=0.92,
            )
        )
    return DecisionBatchResult(
        provider_used=driver_label,
        latency_ms=elapsed_ms,
        input_tokens=0,
        answers=answers,
    )


class DecisionEngine:
    """Evaluates Stage 0 candidates with zero-output-token calibrated System-1 answers."""

    def __init__(
        self,
        *,
        driver: DecisionDriverName = "offline_deterministic",
        api_key_env_var: str = "OPENROUTER_API_KEY",
        local_base_url: str = "http://127.0.0.1:8080/v1",
        http_caller: HttpCaller | None = None,
        gateway: LiteLLMGateway | None = None,
    ) -> None:
        self.driver = driver
        self.api_key_env_var = api_key_env_var
        self.local_base_url = local_base_url.rstrip("/")
        self._http_caller = http_caller
        self._gateway = gateway

    def evaluate_setup_context(
        self,
        bars: Sequence[OHLCVBar],
        result: ORBDetectionResult,
        *,
        symbol: FuturesRootSymbol,
        pattern_id: ClassicPatternId,
        driver_override: DecisionDriverName | None = None,
        unexpected_news_repricing: bool = False,
    ) -> DecisionBatchResult:
        """Run Stage 1 triage returning calibrated probabilities; degrades gracefully offline."""
        started = time.perf_counter()
        active_driver: DecisionDriverName = driver_override or self.driver
        questions = build_setup_questions(result, symbol, pattern_id)

        if unexpected_news_repricing and pattern_id == "fair_price_reversion":
            return _offline_evaluate(
                bars,
                result,
                "news_drift_veto",
                started,
                pattern_id=pattern_id,
                unexpected_news_repricing=True,
            )

        triage_route = self._gateway.get_route("triage") if self._gateway is not None else None
        use_gateway_openrouter = (
            driver_override is None
            and self.driver == "offline_deterministic"
            and triage_route is not None
            and triage_route.provider == "openrouter"
        )

        if active_driver == "offline_deterministic" and not use_gateway_openrouter:
            return _offline_evaluate(
                bars,
                result,
                "offline_deterministic",
                started,
                pattern_id=pattern_id,
                unexpected_news_repricing=unexpected_news_repricing,
            )

        if use_gateway_openrouter and triage_route is not None:
            env_name = triage_route.api_key_env_var or self.api_key_env_var
            api_key = os.environ.get(env_name, "").strip()
            if not api_key:
                return _offline_evaluate(
                    bars,
                    result,
                    "openrouter:offline_fallback",
                    started,
                    pattern_id=pattern_id,
                    unexpected_news_repricing=unexpected_news_repricing,
                )
            caller = self._http_caller or _post_json_stdlib
            endpoint = "https://openrouter.ai/api/v1/decisions"
            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {api_key}",
            }
            model_id = triage_route.model_id
            state_summary = json.dumps(
                {
                    "symbol": symbol,
                    "pattern_id": pattern_id,
                    "direction": result.direction,
                    "vwap": result.vwap,
                    "rvol": result.rvol,
                    "atr": result.atr,
                    "last_bar": bars[-1].model_dump(mode="json") if bars else {},
                }
            )
            payload: dict[str, Any] = {
                "model": model_id,
                "state": state_summary,
                "questions": {
                    "q_wick_trap": {
                        "type": "noul",
                        "instructions": questions[0].prompt,
                    },
                    "q_trend_aligned": {
                        "type": "noul",
                        "instructions": questions[1].prompt,
                    },
                    "q_regime": {
                        "type": "choice",
                        "instructions": questions[2].prompt,
                        "criteria": {
                            "trend_expansion": "Clean directional expansion with volume",
                            "range_chop": "Overlapping rotational chop inside range",
                            "high_volatility": "Wide-range volatility expansion",
                        },
                    },
                },
            }
            try:
                raw = caller(endpoint, payload, headers)
                answers = _parse_decisions_api_answers(raw.get("answers"))
                usage = raw.get("usage", {})
                if answers:
                    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                    in_toks = (
                        int(usage.get("input_tokens", usage.get("prompt_tokens", 0)))
                        if isinstance(usage, Mapping)
                        else 0
                    )
                    return DecisionBatchResult(
                        provider_used=f"openrouter:{model_id}",
                        latency_ms=elapsed_ms,
                        input_tokens=in_toks,
                        answers=answers,
                    )
            except Exception:
                pass
            return _offline_evaluate(
                bars,
                result,
                "openrouter:fallback",
                started,
                pattern_id=pattern_id,
                unexpected_news_repricing=unexpected_news_repricing,
            )

        api_key = os.environ.get(self.api_key_env_var, "")
        if self._http_caller is None or (active_driver != "neohorse_local" and not api_key):
            fallback_label = f"{active_driver}:offline_fallback"
            return _offline_evaluate(
                bars,
                result,
                fallback_label,
                started,
                pattern_id=pattern_id,
                unexpected_news_repricing=unexpected_news_repricing,
            )

        endpoint = (
            f"{self.local_base_url}/chat/completions"
            if active_driver == "neohorse_local"
            else "https://openrouter.ai/api/v1/decisions"
        )
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        model_id = (
            "neohorse/jev-4b"
            if active_driver == "neohorse_local"
            else "google/gemini-decision-2"
            if active_driver == "flash_fallback"
            else "typesafe/jev-1.16"
        )
        payload = {
            "model": model_id,
            "max_tokens": 1,
            "temperature": 0.0,
            "logprobs": True,
            "messages": [
                {
                    "role": "system",
                    "content": "Respond with calibrated System-1 decision probabilities.",
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "symbol": symbol,
                            "pattern_id": pattern_id,
                            "direction": result.direction,
                            "vwap": result.vwap,
                            "rvol": result.rvol,
                            "atr": result.atr,
                            "questions": [q.model_dump(mode="json") for q in questions],
                        }
                    ),
                },
            ],
        }
        try:
            raw = self._http_caller(endpoint, payload, headers)
            answers = _parse_decisions_api_answers(raw.get("answers"))
            usage = raw.get("usage", {})
            if answers:
                elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                return DecisionBatchResult(
                    provider_used=f"{active_driver}:{model_id}",
                    latency_ms=elapsed_ms,
                    input_tokens=int(usage.get("prompt_tokens", usage.get("input_tokens", 0))),
                    answers=answers,
                )
        except Exception:
            pass

        return _offline_evaluate(
            bars,
            result,
            f"{active_driver}:fallback",
            started,
            pattern_id=pattern_id,
            unexpected_news_repricing=unexpected_news_repricing,
        )


def should_veto_setup(
    batch: DecisionBatchResult,
    *,
    wick_trap_threshold: float = 0.65,
    min_alignment_prob: float = 0.45,
) -> tuple[bool, str]:
    """Return (True, reason) when Stage 1 System-1 probabilities veto Stage 2 escalation."""
    by_id = {ans.question_id: ans for ans in batch.answers}
    news_safe = by_id.get("q_news_drift_safe")
    if (
        news_safe is not None
        and news_safe.probability_true is not None
        and news_safe.probability_true < 0.50
    ):
        return (
            True,
            (
                "Stage 1 veto: unexpected_news_repricing=True — unscheduled shock news "
                "permanently shifts fair price; mean-reversion fade blocked."
            ),
        )

    wick = by_id.get("q_wick_trap")
    if (
        wick is not None
        and wick.probability_true is not None
        and wick.probability_true >= wick_trap_threshold
    ):
        return (
            True,
            (
                f"Stage 1 veto: q_wick_trap={wick.probability_true:.2f} "
                f">= {wick_trap_threshold:.2f} ({batch.provider_used})."
            ),
        )

    aligned = by_id.get("q_trend_aligned")
    if (
        aligned is not None
        and aligned.probability_true is not None
        and aligned.probability_true < min_alignment_prob
    ):
        return (
            True,
            (
                f"Stage 1 veto: q_trend_aligned={aligned.probability_true:.2f} "
                f"< {min_alignment_prob:.2f} ({batch.provider_used})."
            ),
        )

    return False, ""
