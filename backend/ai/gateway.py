"""Swappable LiteLLM AI gateway and deterministic offline mock provider."""

from __future__ import annotations

import inspect
import json
import os
import re
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

import litellm

from backend.core.schemas import (
    EODReviewSummary,
    LLMProviderName,
    LLMRouteConfig,
    LLMSetupAssessment,
    MarketContextPayload,
    StrategyDefinition,
    TaskType,
    TradeDirection,
    TradeRecommendationCard,
)

CompletionCallable = Callable[..., Any | Awaitable[Any]]

_TASK_ORDER: Final[tuple[TaskType, ...]] = ("triage", "chart_vision", "eod_review")

DEFAULT_ROUTES: Final[dict[TaskType, LLMRouteConfig]] = {
    "triage": LLMRouteConfig(
        task_type="triage",
        provider="mock",
        model_id="mock/rockson-triage-v1",
        temperature=0.1,
        max_tokens=768,
    ),
    "chart_vision": LLMRouteConfig(
        task_type="chart_vision",
        provider="mock",
        model_id="mock/rockson-vision-v1",
        temperature=0.1,
        max_tokens=1024,
    ),
    "eod_review": LLMRouteConfig(
        task_type="eod_review",
        provider="mock",
        model_id="mock/rockson-eod-v1",
        temperature=0.2,
        max_tokens=1536,
    ),
}

_CODE_FENCE_RE: Final[re.Pattern[str]] = re.compile(
    r"^```(?:json)?\s*\n?(.*?)\n?```$",
    re.DOTALL | re.IGNORECASE,
)


def format_litellm_model(provider: LLMProviderName, model_id: str) -> str:
    """Format a LiteLLM provider-prefixed model identifier."""
    cleaned = model_id.strip()
    if provider == "ollama":
        if cleaned.startswith(("ollama/", "ollama_chat/")):
            return cleaned
        return f"ollama/{cleaned}"
    prefix = f"{provider}/"
    if cleaned.startswith(prefix):
        return cleaned
    return f"{prefix}{cleaned}"


def _strip_markdown_fences(raw_text: str) -> str:
    stripped = raw_text.strip()
    match = _CODE_FENCE_RE.match(stripped)
    if match:
        return match.group(1).strip()
    return stripped


def _extract_response_text(response: Any) -> str:
    """Extract JSON payload text from a LiteLLM completion response or test stub."""
    if isinstance(response, str):
        return _strip_markdown_fences(response)

    if isinstance(response, Mapping):
        choices = response.get("choices")
        if isinstance(choices, list) and choices:
            first_choice = choices[0]
            if isinstance(first_choice, Mapping):
                message = first_choice.get("message")
                if isinstance(message, Mapping):
                    content = message.get("content")
                    if isinstance(content, str):
                        return _strip_markdown_fences(content)
        return json.dumps(dict(response))

    choices_attr = getattr(response, "choices", None)
    if isinstance(choices_attr, list) and choices_attr:
        first_choice = choices_attr[0]
        message_attr = getattr(first_choice, "message", None)
        if message_attr is not None:
            content_attr = getattr(message_attr, "content", None)
            if isinstance(content_attr, str):
                return _strip_markdown_fences(content_attr)
        if isinstance(first_choice, Mapping):
            msg = first_choice.get("message")
            if isinstance(msg, Mapping) and isinstance(msg.get("content"), str):
                return _strip_markdown_fences(str(msg["content"]))

    raise ValueError("Unable to extract text content from LiteLLM completion response.")


class MockLLMProvider:
    """Deterministic offline provider for setup triage, vision simulation, and EOD review."""

    def assess_setup(
        self,
        market: MarketContextPayload,
        strategy: StrategyDefinition,
    ) -> LLMSetupAssessment:
        """Deterministically derive direction, levels, and calibrated confidence score."""
        direction = self._derive_direction(market)
        entry = float(market.last_price)

        raw_stop_dist = (
            1.5 * market.atr_14 if market.atr_14 is not None else entry * 0.0025
        )
        stop_dist = round(min(raw_stop_dist, entry * 0.2), 6)
        if stop_dist <= 0.0:
            stop_dist = max(round(entry * 0.0025, 6), 1e-4)

        if direction == "short":
            stop_loss = round(entry + stop_dist, 6)
            actual_risk = abs(stop_loss - entry)
            tp1 = round(max(1e-4, entry - 2.0 * actual_risk), 6)
            tp2 = round(max(1e-4, entry - 3.0 * actual_risk), 6)
        else:
            stop_loss = round(max(1e-4, entry - stop_dist), 6)
            actual_risk = abs(entry - stop_loss)
            tp1 = round(entry + 2.0 * actual_risk, 6)
            tp2 = round(entry + 3.0 * actual_risk, 6)

        # Guarantee primary target delivers >= 2.0R without float-rounding drift.
        if actual_risk > 0.0 and abs(tp1 - entry) / actual_risk < 2.0:
            if direction == "short":
                tp1 = round(max(1e-4, entry - 2.0001 * actual_risk), 6)
            else:
                tp1 = round(entry + 2.0001 * actual_risk, 6)

        filters = strategy.quantitative_filters
        rvol_ok = (
            True
            if filters.min_rvol == 0.0
            else (market.rvol is not None and market.rvol >= filters.min_rvol)
        )
        atr_ok = (
            True
            if filters.min_atr is None
            else (market.atr_14 is not None and market.atr_14 >= filters.min_atr)
        )
        vwap_ok = self._check_vwap_alignment(market, filters.vwap_relation)
        orb_ok = self._check_orb_alignment(
            market=market,
            direction=direction,
            orb_window_minutes=filters.orb_window_minutes,
        )

        failed_checks: list[str] = []
        if direction == "flat_stand_aside":
            failed_checks.append("neutral directional context")
        if not rvol_ok:
            failed_checks.append(
                f"RVOL ({market.rvol if market.rvol is not None else 'missing'}) "
                f"< min_rvol ({filters.min_rvol})"
            )
        if not atr_ok:
            failed_checks.append(
                f"ATR ({market.atr_14 if market.atr_14 is not None else 'missing'}) "
                f"< min_atr ({filters.min_atr})"
            )
        if not vwap_ok:
            failed_checks.append(f"VWAP alignment failed rule '{filters.vwap_relation}'")
        if not orb_ok:
            failed_checks.append("price not aligned with opening range breakout level")

        all_aligned = len(failed_checks) == 0
        confidence_score = 0.78 if all_aligned else 0.48

        rvol_text = f"{market.rvol:.2f}x" if market.rvol is not None else "n/a"
        vwap_text = f"{market.vwap:.2f}" if market.vwap is not None else "n/a"
        if all_aligned:
            thesis_summary = (
                f"[{strategy.name}] {market.symbol} ({market.timeframe}) {direction} setup "
                f"at {entry:.2f} satisfies quantitative filters (RVOL={rvol_text}, "
                f"VWAP={vwap_text}) with 2.0R/3.0R structural targets."
            )
        else:
            thesis_summary = (
                f"[{strategy.name}] {market.symbol} ({market.timeframe}) {direction} setup "
                f"at {entry:.2f} shows reduced confidence due to: {'; '.join(failed_checks)}."
            )

        primary_invalidation = strategy.llm_criteria.invalidation_signals[0]
        invalidation_reason = (
            f"Setup invalidated beyond stop {stop_loss:.2f} or upon: {primary_invalidation}"
        )

        return LLMSetupAssessment(
            direction=direction,
            entry_price=entry,
            stop_loss_price=stop_loss,
            take_profit_targets=[tp1, tp2],
            confidence_score=confidence_score,
            thesis_summary=thesis_summary,
            invalidation_reason=invalidation_reason,
        )

    def generate_eod_review(
        self,
        cards: list[TradeRecommendationCard],
        session_date: str | None = None,
    ) -> EODReviewSummary:
        """Generate a deterministic end-of-day discipline and edge review."""
        resolved_date = session_date or datetime.now(UTC).date().isoformat()
        total_cards = len(cards)

        if total_cards == 0:
            return EODReviewSummary(
                session_date=resolved_date,
                discipline_score=0.85,
                edge_observations=[
                    "No trade recommendation cards logged during this session window."
                ],
                risk_adherence_notes=[
                    "Zero risk-engine overrides or unauthorized live executions recorded."
                ],
                next_session_focus=(
                    "Monitor RTH open relative volume and VWAP alignment before staging setups."
                ),
            )

        blocked_count = sum(
            1 for card in cards if card.action_status == "BLOCKED_BY_RISK_ENGINE"
        )
        drafted_cards = [
            card for card in cards if card.action_status == "DRAFTED_NON_EXECUTING"
        ]
        avg_confidence = sum(card.confidence_score for card in cards) / total_cards
        avg_rr = sum(card.reward_to_risk for card in cards) / total_cards

        low_confidence_drafts = sum(1 for card in drafted_cards if card.confidence_score < 0.65)
        discipline_score = 0.92 - (0.15 * low_confidence_drafts)
        if blocked_count > 0 and low_confidence_drafts == 0:
            discipline_score = 0.94
        discipline_score = max(0.0, min(1.0, round(discipline_score, 2)))

        symbols = sorted({card.symbol for card in cards})
        edge_observations = [
            f"Evaluated {total_cards} setup(s) across {', '.join(symbols)} with mean "
            f"confidence {avg_confidence:.2f} and mean R:R {avg_rr:.2f}.",
            f"Staged {len(drafted_cards)} non-executing HITL ticket draft(s) for manual review.",
        ]
        risk_adherence_notes = [
            f"Risk Engine blocked {blocked_count} setup(s) under configured circuit breakers.",
            "All drafted tickets enforced NON_EXECUTING_DRAFT and hitl_locked=True invariants.",
        ]
        next_session_focus = (
            "Prioritize high-RVOL A+ setups (>= 0.70 confidence) and maintain strict "
            "daily loss and trailing drawdown discipline."
        )

        return EODReviewSummary(
            session_date=resolved_date,
            discipline_score=discipline_score,
            edge_observations=edge_observations,
            risk_adherence_notes=risk_adherence_notes,
            next_session_focus=next_session_focus,
        )

    @staticmethod
    def _derive_direction(market: MarketContextPayload) -> TradeDirection:
        if market.signal_hint == "long":
            return "long"
        if market.signal_hint == "short":
            return "short"
        if market.orb_high is not None and market.last_price > market.orb_high:
            return "long"
        if market.orb_low is not None and market.last_price < market.orb_low:
            return "short"
        if market.vwap is not None:
            return "long" if market.last_price >= market.vwap else "short"
        return "flat_stand_aside"

    @staticmethod
    def _check_vwap_alignment(
        market: MarketContextPayload,
        vwap_relation: str,
    ) -> bool:
        if vwap_relation == "any":
            return True
        if market.vwap is None:
            return False
        if vwap_relation == "above":
            return market.last_price >= market.vwap
        if vwap_relation == "below":
            return market.last_price <= market.vwap
        if vwap_relation == "near":
            tolerance = (
                max(market.atr_14 * 1.5, market.vwap * 0.005)
                if market.atr_14 is not None
                else market.vwap * 0.005
            )
            return abs(market.last_price - market.vwap) <= tolerance
        return True

    @staticmethod
    def _check_orb_alignment(
        *,
        market: MarketContextPayload,
        direction: TradeDirection,
        orb_window_minutes: int | None,
    ) -> bool:
        if orb_window_minutes is None:
            return True
        if direction == "long" and market.orb_high is not None:
            return market.last_price >= market.orb_high
        if direction == "short" and market.orb_low is not None:
            return market.last_price <= market.orb_low
        return True


class LiteLLMGateway:
    """Task-scoped AI gateway supporting Gemini, Anthropic, OpenAI, OpenRouter, Ollama, and Mock."""

    def __init__(
        self,
        routes: Mapping[TaskType, LLMRouteConfig] | None = None,
        *,
        mock_provider: MockLLMProvider | None = None,
        completion_fn: CompletionCallable | None = None,
    ) -> None:
        self._routes: dict[TaskType, LLMRouteConfig] = dict(DEFAULT_ROUTES)
        if routes is not None:
            for task_type, route in routes.items():
                self._routes[task_type] = route
        self._mock_provider = mock_provider if mock_provider is not None else MockLLMProvider()
        self._completion_fn = completion_fn

    def list_routes(self) -> list[LLMRouteConfig]:
        """Return configured routes in canonical task order."""
        return [self._routes[task] for task in _TASK_ORDER if task in self._routes]

    def get_route(self, task_type: TaskType) -> LLMRouteConfig:
        """Return the active route configuration for a given task type."""
        return self._routes[task_type]

    def update_route(self, config: LLMRouteConfig) -> LLMRouteConfig:
        """Update the route configuration for a task type and return it."""
        self._routes[config.task_type] = config
        return config

    async def assess_setup(
        self,
        market: MarketContextPayload,
        strategy: StrategyDefinition,
    ) -> tuple[LLMSetupAssessment, str]:
        """Evaluate an intraday setup via chart_vision or triage route."""
        task_type: TaskType = (
            "chart_vision"
            if strategy.llm_criteria.require_chart_vision and bool(market.chart_snapshot_url)
            else "triage"
        )
        route = self.get_route(task_type)
        route_label = f"{route.provider}/{route.model_id}"

        if route.provider == "mock":
            return self._mock_provider.assess_setup(market, strategy), route_label

        schema_json = json.dumps(LLMSetupAssessment.model_json_schema(), indent=2)
        system_prompt = (
            "You are FastPath, an institutional intraday chart analyst. "
            "Respond ONLY with valid JSON matching the exact schema below. "
            "Never advise live order auto-execution.\n"
            f"JSON Schema:\n{schema_json}"
        )
        user_payload = {
            "task_type": task_type,
            "market_context": market.model_dump(mode="json"),
            "strategy": strategy.model_dump(mode="json"),
        }
        user_text = json.dumps(user_payload, indent=2)

        user_content: str | list[dict[str, Any]]
        if task_type == "chart_vision" and market.chart_snapshot_url:
            user_content = [
                {"type": "text", "text": user_text},
                {"type": "image_url", "image_url": {"url": market.chart_snapshot_url}},
            ]
        else:
            user_content = user_text

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]
        raw_json = await self._invoke_completion(route=route, messages=messages)
        assessment = LLMSetupAssessment.model_validate_json(raw_json)
        return assessment, route_label

    async def generate_eod_review(
        self,
        cards: list[TradeRecommendationCard],
        session_date: str | None = None,
    ) -> EODReviewSummary:
        """Generate an end-of-day review summary using the eod_review route."""
        route = self.get_route("eod_review")
        resolved_date = session_date or datetime.now(UTC).date().isoformat()

        if route.provider == "mock":
            return self._mock_provider.generate_eod_review(cards, session_date=resolved_date)

        schema_json = json.dumps(EODReviewSummary.model_json_schema(), indent=2)
        system_prompt = (
            "You are FastPath performing an end-of-day trading discipline and edge review. "
            "Respond ONLY with valid JSON matching the exact schema below.\n"
            f"JSON Schema:\n{schema_json}"
        )
        user_payload = {
            "session_date": resolved_date,
            "recommendation_cards": [card.model_dump(mode="json") for card in cards],
        }
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, indent=2)},
        ]
        raw_json = await self._invoke_completion(route=route, messages=messages)
        return EODReviewSummary.model_validate_json(raw_json)

    async def _invoke_completion(
        self,
        *,
        route: LLMRouteConfig,
        messages: list[dict[str, Any]],
    ) -> str:
        model_name = format_litellm_model(route.provider, route.model_id)
        api_key = os.environ.get(route.api_key_env_var) if route.api_key_env_var else None

        call_kwargs: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "temperature": route.temperature,
            "max_tokens": route.max_tokens,
            "timeout": route.timeout_seconds,
            "api_key": api_key,
            "api_base": route.api_base,
            "response_format": {"type": "json_object"},
        }

        completion_fn = (
            self._completion_fn if self._completion_fn is not None else litellm.acompletion
        )
        result = completion_fn(**call_kwargs)
        if inspect.isawaitable(result):
            result = await result
        return _extract_response_text(result)
