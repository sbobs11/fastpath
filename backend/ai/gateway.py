"""Swappable LiteLLM AI gateway and deterministic offline mock provider."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

import litellm

from backend.core.schemas import (
    AIModelCategory,
    AIModelOption,
    AIProviderDiagnosticStatus,
    AIProviderStatusItem,
    AIProviderTestRequest,
    AIProviderTestResponse,
    EODReviewSummary,
    LLMProviderName,
    LLMRouteConfig,
    LLMSetupAssessment,
    MarketContextPayload,
    OpenRouterModelCatalog,
    StrategyDefinition,
    TaskType,
    TradeDirection,
    TradeRecommendationCard,
)

CompletionCallable = Callable[..., Any | Awaitable[Any]]
HttpJsonGetCallable = Callable[[str, dict[str, str]], dict[str, Any]]
HttpJsonPostCallable = Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]]

_OPENROUTER_BASE_URL: Final[str] = "https://openrouter.ai/api/v1"
_CATALOG_TTL_SECONDS: Final[float] = 300.0

_TASK_ORDER: Final[tuple[TaskType, ...]] = ("triage", "chart_vision", "eod_review")

_CURATED_SYSTEM1_DECISION_MODELS: Final[tuple[tuple[str, str], ...]] = (
    ("typesafe/jev-1.16", "TypeSafe: Jev 1.16 (Decision Engine)"),
    ("typesafe/jev-1.14", "TypeSafe: Jev 1.14 (Decision Engine)"),
    ("google/gemini-decision-2", "Google: Gemini Decision 2 (Decisions API)"),
    ("google/gemini-decision-1", "Google: Gemini Decision 1 (Decisions API)"),
    ("liquid/d1.2", "Liquid: D1.2 (Decision Engine)"),
    ("cloudflare/clef-flash", "Cloudflare: Clef Flash (Decision Engine)"),
)

_CURATED_SYSTEM2_LLM_MODELS: Final[tuple[tuple[str, str], ...]] = (
    ("anthropic/claude-sonnet-4.6", "Anthropic: Claude Sonnet 4.6"),
    ("google/gemini-3-flash-preview", "Google: Gemini 3 Flash"),
    ("anthropic/claude-sonnet-4.5", "Anthropic: Claude Sonnet 4.5"),
    ("openrouter/auto", "OpenRouter: Auto Router"),
)

_SYSTEM1_PRIORITY_PREFIXES: Final[tuple[str, ...]] = (
    "typesafe/jev",
    "google/gemini-decision",
    "~typesafe/jev",
    "~google/gemini-decision",
    "liquid/d1",
    "cloudflare/clef",
    "inception/mercury-decide",
    "openai/",
)

_SYSTEM2_PRIORITY_PREFIXES: Final[tuple[str, ...]] = (
    "anthropic/claude-sonnet",
    "google/gemini",
    "openai/gpt",
    "deepseek/",
    "openrouter/auto",
)

_EXCLUDED_VARIANT_SUFFIXES: Final[tuple[str, ...]] = (":batch", ":extended", ":thinking")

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

_PROVIDER_ORDER: Final[tuple[LLMProviderName, ...]] = (
    "openrouter",
    "gemini",
    "anthropic",
    "openai",
    "ollama",
    "mock",
)

_PROVIDER_META: Final[dict[LLMProviderName, tuple[str, str | None, str, str]]] = {
    "openrouter": (
        "OpenRouter",
        "OPENROUTER_API_KEY",
        "anthropic/claude-sonnet-4.6",
        "openrouter.ai/api/v1",
    ),
    "gemini": (
        "Google Gemini",
        "GEMINI_API_KEY",
        "gemini-2.0-flash",
        "generativelanguage.googleapis.com",
    ),
    "anthropic": (
        "Anthropic Claude",
        "ANTHROPIC_API_KEY",
        "claude-3-5-haiku-latest",
        "api.anthropic.com",
    ),
    "openai": (
        "OpenAI",
        "OPENAI_API_KEY",
        "gpt-4o-mini",
        "api.openai.com/v1",
    ),
    "ollama": (
        "Ollama (Local)",
        None,
        "llama3.2",
        "127.0.0.1:11434 (local)",
    ),
    "mock": (
        "Built-In Deterministic Engine",
        None,
        "mock/rockson-triage-v1",
        "in-process deterministic engine",
    ),
}

_SECRET_ERROR_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"sk-[A-Za-z0-9_-]+"),
    re.compile(r"AIza[A-Za-z0-9_-]+"),
    re.compile(r"Bearer\s+\S+", re.IGNORECASE),
)


def _sanitize_probe_error(raw_msg: str) -> str:
    """Scrub token-like substrings and cap probe error diagnostics."""
    cleaned = raw_msg.strip() or "Connection probe failed."
    for pat in _SECRET_ERROR_PATTERNS:
        cleaned = pat.sub("[REDACTED]", cleaned)
    return cleaned[:180]


def _default_http_json_get(url: str, headers: dict[str, str]) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=headers, method="GET")  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=4.0) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw)
            return dict(parsed) if isinstance(parsed, Mapping) else {"data": parsed}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")[:140]
        raise RuntimeError(f"HTTP {exc.code}: {body or exc.reason}") from exc


def _default_http_json_post(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw)
            return dict(parsed) if isinstance(parsed, Mapping) else {"data": parsed}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")[:140]
        raise RuntimeError(f"HTTP {exc.code}: {body or exc.reason}") from exc


def _curated_openrouter_catalog() -> OpenRouterModelCatalog:
    return OpenRouterModelCatalog(
        source="fallback_curated",
        fetched_at_utc=datetime.now(UTC),
        system1_models=[
            AIModelOption(model_id=mid, display_name=label, category="system1_decision")
            for mid, label in _CURATED_SYSTEM1_DECISION_MODELS
        ],
        system2_models=[
            AIModelOption(model_id=mid, display_name=label, category="system2_llm")
            for mid, label in _CURATED_SYSTEM2_LLM_MODELS
        ],
    )


def _priority_rank(model_id: str, prefixes: tuple[str, ...]) -> int:
    lowered = model_id.lower()
    for idx, prefix in enumerate(prefixes):
        if lowered.startswith(prefix):
            return idx
    return len(prefixes)


def _parse_openrouter_models(
    payload: Mapping[str, Any],
    *,
    category: AIModelCategory,
    priority_prefixes: tuple[str, ...],
    exclude_ids: frozenset[str] = frozenset(),
    limit: int = 25,
) -> list[AIModelOption]:
    raw_items = payload.get("data")
    if not isinstance(raw_items, list):
        return []
    seen: set[str] = set()
    entries: list[tuple[int, int, AIModelOption]] = []
    for order_idx, item in enumerate(raw_items):
        if not isinstance(item, Mapping):
            continue
        model_id = str(item.get("id", "")).strip()
        if not model_id or model_id in seen or model_id in exclude_ids:
            continue
        if model_id.endswith(_EXCLUDED_VARIANT_SUFFIXES):
            continue
        if category == "system2_llm":
            out_mods = item.get("architecture", {})
            if isinstance(out_mods, Mapping):
                om = out_mods.get("output_modalities")
                if isinstance(om, list) and om == ["decisions"]:
                    continue
        display_name = str(item.get("name") or model_id).strip()
        seen.add(model_id)
        entries.append(
            (
                _priority_rank(model_id, priority_prefixes),
                order_idx,
                AIModelOption(
                    model_id=model_id,
                    display_name=display_name,
                    category=category,
                ),
            )
        )
    entries.sort(key=lambda tup: (tup[0], tup[1]))
    return [tup[2] for tup in entries[:limit]]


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
        http_json_get: HttpJsonGetCallable | None = None,
        http_json_post: HttpJsonPostCallable | None = None,
    ) -> None:
        self._routes: dict[TaskType, LLMRouteConfig] = dict(DEFAULT_ROUTES)
        if routes is not None:
            for task_type, route in routes.items():
                self._routes[task_type] = route
        self._mock_provider = mock_provider if mock_provider is not None else MockLLMProvider()
        self._completion_fn = completion_fn
        self._http_json_get = http_json_get
        self._http_json_post = http_json_post
        self._provider_test_cache: dict[LLMProviderName, AIProviderTestResponse] = {}
        self._catalog_cache: tuple[float, OpenRouterModelCatalog] | None = None

    def _heal_openrouter_routes(self, catalog: OpenRouterModelCatalog) -> None:
        if catalog.source != "live_catalog":
            return
        s1_ids = {m.model_id for m in catalog.system1_models}
        s2_ids = {m.model_id for m in catalog.system2_models}

        triage = self._routes.get("triage")
        if (
            triage is not None
            and triage.provider == "openrouter"
            and catalog.system1_models
            and triage.model_id not in s1_ids
        ):
            self._routes["triage"] = triage.model_copy(
                update={"model_id": catalog.system1_models[0].model_id}
            )

        vision = self._routes.get("chart_vision")
        if (
            vision is not None
            and vision.provider == "openrouter"
            and catalog.system2_models
            and vision.model_id not in s2_ids
        ):
            self._routes["chart_vision"] = vision.model_copy(
                update={"model_id": catalog.system2_models[0].model_id}
            )

        eod = self._routes.get("eod_review")
        if (
            eod is not None
            and eod.provider == "openrouter"
            and catalog.system2_models
            and eod.model_id not in s2_ids
        ):
            self._routes["eod_review"] = eod.model_copy(
                update={"model_id": catalog.system2_models[0].model_id}
            )

    async def get_openrouter_model_catalog(
        self,
        *,
        force_refresh: bool = False,
    ) -> OpenRouterModelCatalog:
        """Fetch live OpenRouter decision and chat models with curated offline fallback."""
        now_mono = time.monotonic()
        if (
            not force_refresh
            and self._catalog_cache is not None
            and (now_mono - self._catalog_cache[0]) < _CATALOG_TTL_SECONDS
        ):
            return self._catalog_cache[1]

        if (
            (self._completion_fn is not None and self._http_json_get is None)
            or os.environ.get("FASTPATH_OFFLINE_CATALOG") == "1"
        ):
            fallback = _curated_openrouter_catalog()
            self._catalog_cache = (now_mono, fallback)
            return fallback

        get_fn = self._http_json_get or _default_http_json_get
        headers: dict[str, str] = {"Accept": "application/json"}
        api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        decisions_url = f"{_OPENROUTER_BASE_URL}/models?output_modalities=decisions"
        chat_url = (
            f"{_OPENROUTER_BASE_URL}/models"
            "?endpoints=/api/v1/chat/completions&sort=most-popular&limit=40"
        )
        try:
            decisions_raw, chat_raw = await asyncio.gather(
                asyncio.to_thread(get_fn, decisions_url, headers),
                asyncio.to_thread(get_fn, chat_url, headers),
            )
            system1_models = _parse_openrouter_models(
                decisions_raw,
                category="system1_decision",
                priority_prefixes=_SYSTEM1_PRIORITY_PREFIXES,
                limit=25,
            )
            s1_id_set = frozenset(m.model_id for m in system1_models)
            system2_models = _parse_openrouter_models(
                chat_raw,
                category="system2_llm",
                priority_prefixes=_SYSTEM2_PRIORITY_PREFIXES,
                exclude_ids=s1_id_set,
                limit=30,
            )
            if not system1_models and not system2_models:
                raise RuntimeError("OpenRouter returned empty model catalogs.")
            curated = _curated_openrouter_catalog()
            catalog = OpenRouterModelCatalog(
                source="live_catalog",
                fetched_at_utc=datetime.now(UTC),
                system1_models=system1_models or curated.system1_models,
                system2_models=system2_models or curated.system2_models,
            )
            self._heal_openrouter_routes(catalog)
            self._catalog_cache = (now_mono, catalog)
            return catalog
        except Exception:
            fallback = _curated_openrouter_catalog()
            self._catalog_cache = (now_mono, fallback)
            return fallback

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

    def list_provider_statuses(self) -> list[AIProviderStatusItem]:
        """Report env-var readiness, active task assignments, and cached probe results."""
        routes = self.list_routes()
        items: list[AIProviderStatusItem] = []

        for provider_id in _PROVIDER_ORDER:
            display_name, default_env_var, default_model_id, endpoint_hint = _PROVIDER_META[
                provider_id
            ]
            active_tasks = [r.task_type for r in routes if r.provider == provider_id]
            route_env_var = next(
                (
                    r.api_key_env_var
                    for r in routes
                    if r.provider == provider_id and r.api_key_env_var
                ),
                None,
            )
            env_var = route_env_var or default_env_var
            env_var_present = True if env_var is None else bool(os.environ.get(env_var))
            cached = self._provider_test_cache.get(provider_id)

            status: AIProviderDiagnosticStatus
            last_tested_at_utc: datetime | None = None
            latency_ms: float | None = None

            if provider_id == "mock":
                status = "offline_mock"
                status_detail = "Built-in deterministic fallback is always ready (0 API cost)."
                if cached is not None:
                    last_tested_at_utc = cached.tested_at_utc
                    latency_ms = cached.latency_ms
                    status_detail = cached.message
            elif cached is not None and cached.env_var_present == env_var_present:
                status = cached.status
                last_tested_at_utc = cached.tested_at_utc
                latency_ms = cached.latency_ms
                status_detail = cached.message
            elif provider_id == "ollama":
                status = "configured_untested"
                status_detail = (
                    "Local Ollama endpoint configured — click Test Connection to verify."
                )
            elif env_var_present:
                status = "configured_untested"
                status_detail = (
                    f"{env_var} is set on the server — click Test Connection to verify."
                )
            else:
                status = "missing_env_var"
                status_detail = (
                    f"{env_var} is not set in the server environment — FastPath will use "
                    "its deterministic offline fallback until configured."
                )

            items.append(
                AIProviderStatusItem(
                    provider_id=provider_id,
                    display_name=display_name,
                    api_key_env_var=env_var,
                    env_var_present=env_var_present,
                    active_for_tasks=active_tasks,
                    status=status,
                    default_model_id=default_model_id,
                    endpoint_hint=endpoint_hint,
                    last_tested_at_utc=last_tested_at_utc,
                    latency_ms=latency_ms,
                    status_detail=status_detail,
                )
            )
        return items

    async def probe_provider(self, req: AIProviderTestRequest) -> AIProviderTestResponse:
        """Run a lightweight connectivity check against the requested AI provider."""
        provider_id = req.provider_id
        _display_name, default_env_var, default_model_id, _hint = _PROVIDER_META[provider_id]
        routes = self.list_routes()
        route_env_var = next(
            (r.api_key_env_var for r in routes if r.provider == provider_id and r.api_key_env_var),
            None,
        )
        env_var = req.api_key_env_var or route_env_var or default_env_var
        model_tested = (req.model_id or default_model_id).strip()
        started = time.perf_counter()

        def _finish(
            *,
            ok: bool,
            status: AIProviderDiagnosticStatus,
            env_var_present: bool,
            message: str,
        ) -> AIProviderTestResponse:
            elapsed = round(max(0.0, (time.perf_counter() - started) * 1000.0), 2)
            resp = AIProviderTestResponse(
                provider_id=provider_id,
                ok=ok,
                status=status,
                latency_ms=elapsed,
                tested_at_utc=datetime.now(UTC),
                model_tested=model_tested,
                env_var_checked=env_var,
                env_var_present=env_var_present,
                message=message,
            )
            self._provider_test_cache[provider_id] = resp
            return resp

        if provider_id == "mock":
            _ = self._mock_provider.generate_eod_review([], session_date="2026-01-01")
            return _finish(
                ok=True,
                status="offline_mock",
                env_var_present=True,
                message="Deterministic offline engine responded cleanly (0 external API calls).",
            )

        if provider_id == "ollama":
            if self._completion_fn is not None:
                try:
                    result = self._completion_fn(
                        model=format_litellm_model(provider_id, model_tested),
                        messages=[{"role": "user", "content": 'Reply with {"ok":true}'}],
                        max_tokens=12,
                        temperature=0.0,
                        timeout=6.0,
                        api_key=None,
                        api_base=req.api_base,
                    )
                    if inspect.isawaitable(result):
                        await result
                    return _finish(
                        ok=True,
                        status="verified",
                        env_var_present=True,
                        message=f"Connected to local Ollama ({model_tested}).",
                    )
                except Exception as exc:
                    return _finish(
                        ok=False,
                        status="unreachable",
                        env_var_present=True,
                        message=_sanitize_probe_error(str(exc)),
                    )
            base_url = (
                req.api_base or os.environ.get("OLLAMA_API_BASE", "http://127.0.0.1:11434")
            ).rstrip("/")
            tags_url = f"{base_url}/api/tags"

            def _ping_ollama() -> int:
                with urllib.request.urlopen(tags_url, timeout=2.0) as resp:  # noqa: S310
                    return int(getattr(resp, "status", 200))

            try:
                http_code = await asyncio.to_thread(_ping_ollama)
                if 200 <= http_code < 300:
                    return _finish(
                        ok=True,
                        status="verified",
                        env_var_present=True,
                        message=f"Local Ollama reachable at {base_url} (HTTP {http_code}).",
                    )
                return _finish(
                    ok=False,
                    status="unreachable",
                    env_var_present=True,
                    message=f"Local Ollama returned HTTP {http_code} at {base_url}.",
                )
            except Exception as exc:
                sanitized = _sanitize_probe_error(str(exc))
                return _finish(
                    ok=False,
                    status="unreachable",
                    env_var_present=True,
                    message=f"Local Ollama unreachable at {base_url}: {sanitized}",
                )

        env_present = bool(env_var and os.environ.get(env_var))
        if not env_present:
            return _finish(
                ok=False,
                status="missing_env_var",
                env_var_present=False,
                message=(
                    f"{env_var} is not set in the server environment — FastPath will use its "
                    "deterministic offline fallback until configured."
                ),
            )

        if provider_id == "openrouter" and (
            self._completion_fn is None or self._http_json_get is not None
        ):
            api_key = os.environ.get(env_var, "").strip() if env_var else ""
            get_fn = self._http_json_get or _default_http_json_get
            post_fn = self._http_json_post or _default_http_json_post
            auth_headers = {
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            }
            try:
                await asyncio.to_thread(get_fn, f"{_OPENROUTER_BASE_URL}/key", auth_headers)
            except Exception as exc:
                return _finish(
                    ok=False,
                    status="unreachable",
                    env_var_present=True,
                    message=f"OpenRouter key check failed: {_sanitize_probe_error(str(exc))}",
                )

            catalog = await self.get_openrouter_model_catalog(force_refresh=True)
            self._heal_openrouter_routes(catalog)
            triage_route = self.get_route("triage")
            vision_route = self.get_route("chart_vision")
            verified_parts: list[str] = []
            completion_fn = (
                self._completion_fn if self._completion_fn is not None else litellm.acompletion
            )

            try:
                if triage_route.provider == "openrouter":
                    model_tested = triage_route.model_id
                    dec_payload: dict[str, Any] = {
                        "model": triage_route.model_id,
                        "state": "MNQ 5m bar closed above 15m ORB high on 1.6x RVOL.",
                        "questions": {
                            "rvol_ok": {
                                "type": "noul",
                                "instructions": "Is RVOL greater than 1.0?",
                            }
                        },
                    }
                    dec_resp = await asyncio.to_thread(
                        post_fn,
                        f"{_OPENROUTER_BASE_URL}/decisions",
                        dec_payload,
                        auth_headers,
                    )
                    if not isinstance(dec_resp.get("answers"), Mapping):
                        raise RuntimeError("Decisions API returned no answers map.")
                    verified_parts.append(f"S1 {triage_route.model_id}")

                if vision_route.provider == "openrouter":
                    model_tested = vision_route.model_id
                    result = completion_fn(
                        model=format_litellm_model("openrouter", vision_route.model_id),
                        messages=[{"role": "user", "content": "Reply ok"}],
                        max_tokens=6,
                        temperature=0.0,
                        timeout=6.0,
                        api_key=api_key,
                        api_base=req.api_base,
                    )
                    if inspect.isawaitable(result):
                        await result
                    verified_parts.append(f"S2 {vision_route.model_id}")
                elif triage_route.provider != "openrouter" and catalog.system2_models:
                    model_tested = catalog.system2_models[0].model_id

                summary_msg = (
                    f"Connected ({' · '.join(verified_parts)})."
                    if verified_parts
                    else "OpenRouter key verified (both stages Off)."
                )
                return _finish(
                    ok=True,
                    status="verified",
                    env_var_present=True,
                    message=summary_msg,
                )
            except Exception as exc:
                return _finish(
                    ok=False,
                    status="unreachable",
                    env_var_present=True,
                    message=(
                        f"Model check failed ({model_tested}): "
                        f"{_sanitize_probe_error(str(exc))}"
                    ),
                )

        completion_fn = (
            self._completion_fn if self._completion_fn is not None else litellm.acompletion
        )
        try:
            call_kwargs: dict[str, Any] = {
                "model": format_litellm_model(provider_id, model_tested),
                "messages": [{"role": "user", "content": 'Reply with {"ok":true}'}],
                "max_tokens": 12,
                "temperature": 0.0,
                "timeout": 6.0,
                "api_key": os.environ.get(env_var) if env_var else None,
                "api_base": req.api_base,
            }
            result = completion_fn(**call_kwargs)
            if inspect.isawaitable(result):
                await result
            provider_label = _PROVIDER_META[provider_id][0]
            return _finish(
                ok=True,
                status="verified",
                env_var_present=True,
                message=f"Verified live connection to {provider_label} ({model_tested}).",
            )
        except Exception as exc:
            return _finish(
                ok=False,
                status="unreachable",
                env_var_present=True,
                message=_sanitize_probe_error(str(exc)),
            )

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
