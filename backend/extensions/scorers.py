"""Built-in and external ML/LLM setup scorer plugins for FastPath."""

from __future__ import annotations

import asyncio
import json
import math
import os
import shlex
from typing import Final

import httpx
from pydantic import ValidationError

from backend.ai.gateway import LiteLLMGateway
from backend.core.schemas import (
    ExtensionManifest,
    LLMSetupAssessment,
    MarketContextPayload,
    StrategyDefinition,
    TradeDirection,
)
from backend.extensions.base import ExtensionError, ModelScorerPlugin

_MIN_CONFIDENCE: Final[float] = 0.05
_MAX_CONFIDENCE: Final[float] = 0.95
_LOGIT_CLAMP: Final[float] = 20.0
_DEFAULT_ALLOWED_ENV_KEYS: Final[tuple[str, ...]] = ("PATH", "PYTHONPATH", "HOME", "LANG")


def _sigmoid(logit: float) -> float:
    """Compute numerically stable logistic sigmoid."""
    bounded = max(-_LOGIT_CLAMP, min(_LOGIT_CLAMP, logit))
    if bounded >= 0.0:
        return 1.0 / (1.0 + math.exp(-bounded))
    exp_val = math.exp(bounded)
    return exp_val / (1.0 + exp_val)


class LiteLLMScorerPlugin(ModelScorerPlugin):
    """Wraps LiteLLMGateway as a pluggable ModelScorerPlugin."""

    def __init__(self, gateway: LiteLLMGateway) -> None:
        self._gateway = gateway

    def get_manifest(self) -> ExtensionManifest:
        """Return LiteLLM scorer manifest."""
        return ExtensionManifest(
            extension_id="litellm_gateway",
            display_name="LiteLLM Multi-Model Gateway",
            port="model_scorer",
            transport="builtin",
            description=(
                "Task-routed LLM setup evaluation "
                "(Gemini, Anthropic, OpenAI, OpenRouter, Ollama, or deterministic mock)."
            ),
            input_schema_name="MarketContextPayload",
            output_schema_name="LLMSetupAssessment",
            capabilities=["triage", "chart_vision", "structured_json"],
        )

    async def score_setup(
        self,
        market: MarketContextPayload,
        strategy: StrategyDefinition,
    ) -> LLMSetupAssessment:
        """Score setup using configured LiteLLMGateway route."""
        assessment, _ = await self._gateway.assess_setup(market, strategy)
        return assessment


class QuantBayesianScorerPlugin(ModelScorerPlugin):
    """Pure statistical Bayesian log-odds setup scorer without LLM calls."""

    _PRIOR_LOGIT: Final[float] = -0.05
    _FLAT_PRIOR_LOGIT: Final[float] = -1.80
    _W_RVOL: Final[float] = 1.15
    _W_VWAP: Final[float] = 0.45
    _W_ORB: Final[float] = 0.75

    def get_manifest(self) -> ExtensionManifest:
        """Return Quant Bayesian log-odds scorer manifest."""
        return ExtensionManifest(
            extension_id="quant_bayesian_scorer",
            display_name="Quant Bayesian Log-Odds Scorer",
            port="model_scorer",
            transport="builtin",
            description=(
                "Pure statistical log-odds probability model over RVOL, VWAP distance in "
                "ATR units, and ORB displacement."
            ),
            input_schema_name="MarketContextPayload",
            output_schema_name="LLMSetupAssessment",
            capabilities=["deterministic_ml", "log_odds_calibration", "offline_zero_latency"],
        )

    async def score_setup(
        self,
        market: MarketContextPayload,
        strategy: StrategyDefinition,
    ) -> LLMSetupAssessment:
        """Evaluate setup probabilistically via Bayesian log-odds over quantitative features."""
        direction = self._derive_direction(market)
        entry = float(market.last_price)

        raw_stop_dist = (
            round(1.25 * market.atr_14, 6)
            if market.atr_14 is not None
            else round(entry * 0.0025, 6)
        )
        if raw_stop_dist <= 0.0:
            raw_stop_dist = max(round(entry * 0.0025, 6), 1e-4)
        stop_dist = min(raw_stop_dist, round(entry * 0.25, 6))
        if stop_dist <= 0.0:
            stop_dist = max(round(entry * 0.0025, 6), 1e-4)

        if direction == "short":
            stop_loss = round(entry + stop_dist, 6)
            actual_risk = abs(stop_loss - entry)
            tp1 = round(max(1e-4, entry - 2.0 * actual_risk), 6)
            tp2 = round(max(1e-4, entry - 3.2 * actual_risk), 6)
        else:
            stop_loss = round(max(1e-4, entry - stop_dist), 6)
            actual_risk = abs(entry - stop_loss)
            tp1 = round(entry + 2.0 * actual_risk, 6)
            tp2 = round(entry + 3.2 * actual_risk, 6)

        if actual_risk > 0.0 and abs(tp1 - entry) / actual_risk < 2.0:
            if direction == "short":
                tp1 = round(max(1e-4, entry - 2.0001 * actual_risk), 6)
            else:
                tp1 = round(entry + 2.0001 * actual_risk, 6)

        filters = strategy.quantitative_filters
        atr_eff = (
            float(market.atr_14)
            if market.atr_14 is not None
            else max(entry * 0.0025, 1e-4)
        )

        # 1. RVOL excess relative to strategy threshold
        if market.rvol is not None:
            rvol_excess = max(-2.0, min(3.0, float(market.rvol) - float(filters.min_rvol)))
        else:
            rvol_excess = -0.35 if filters.min_rvol > 0.0 else 0.0

        # 2. VWAP alignment z-score in ATR units
        vwap_z = self._compute_vwap_z(
            market=market,
            direction=direction,
            vwap_relation=filters.vwap_relation,
            atr_eff=atr_eff,
        )

        # 3. ORB breakout displacement in ATR units
        orb_disp = self._compute_orb_displacement(
            market=market,
            direction=direction,
            orb_window_minutes=filters.orb_window_minutes,
            atr_eff=atr_eff,
        )

        # Optional min_atr structural volatility penalty
        atr_penalty = 0.0
        if filters.min_atr is not None and (
            market.atr_14 is None or market.atr_14 < filters.min_atr
        ):
            atr_penalty = -0.50

        prior_logit = (
            self._FLAT_PRIOR_LOGIT if direction == "flat_stand_aside" else self._PRIOR_LOGIT
        )
        logit = (
            prior_logit
            + self._W_RVOL * rvol_excess
            + self._W_VWAP * vwap_z
            + self._W_ORB * orb_disp
            + atr_penalty
        )
        raw_prob = _sigmoid(logit)
        confidence_score = round(max(_MIN_CONFIDENCE, min(_MAX_CONFIDENCE, raw_prob)), 4)

        thesis_summary = (
            f"[{strategy.name}] Quant Bayesian log-odds for {market.symbol} "
            f"({market.timeframe}, {direction}): prior={prior_logit:+.2f}, "
            f"rvol_excess={rvol_excess:+.2f} (w={self._W_RVOL:.2f}), "
            f"vwap_z={vwap_z:+.2f} (w={self._W_VWAP:.2f}), "
            f"orb_disp={orb_disp:+.2f} (w={self._W_ORB:.2f}), "
            f"atr_adj={atr_penalty:+.2f} -> logit={logit:+.3f}, "
            f"confidence={confidence_score:.4f}."
        )
        primary_invalidation = strategy.llm_criteria.invalidation_signals[0]
        invalidation_reason = (
            f"Bayesian thesis invalidated beyond stop {stop_loss:.2f} or upon: "
            f"{primary_invalidation}"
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
            if market.last_price > market.vwap:
                return "long"
            if market.last_price < market.vwap:
                return "short"
        return "flat_stand_aside"

    @staticmethod
    def _compute_vwap_z(
        *,
        market: MarketContextPayload,
        direction: TradeDirection,
        vwap_relation: str,
        atr_eff: float,
    ) -> float:
        if market.vwap is None:
            return -0.25 if vwap_relation != "any" else 0.0

        raw_z = (market.last_price - market.vwap) / atr_eff
        if vwap_relation == "above":
            if direction == "long":
                return max(-3.0, min(3.0, raw_z))
            if direction == "short":
                return max(-3.0, -0.5 - max(0.0, -raw_z))
            return max(-3.0, min(1.0, raw_z))

        if vwap_relation == "below":
            if direction == "short":
                return max(-3.0, min(3.0, -raw_z))
            if direction == "long":
                return max(-3.0, -0.5 - max(0.0, raw_z))
            return max(-3.0, min(1.0, -raw_z))

        if vwap_relation == "near":
            return max(-2.5, min(1.5, 1.2 - abs(raw_z)))

        dir_sign = 1.0 if direction == "long" else (-1.0 if direction == "short" else 0.0)
        return max(-3.0, min(3.0, dir_sign * raw_z))

    @staticmethod
    def _compute_orb_displacement(
        *,
        market: MarketContextPayload,
        direction: TradeDirection,
        orb_window_minutes: int | None,
        atr_eff: float,
    ) -> float:
        if direction == "long" and market.orb_high is not None:
            return max(-3.0, min(3.0, (market.last_price - market.orb_high) / atr_eff))
        if direction == "short" and market.orb_low is not None:
            return max(-3.0, min(3.0, (market.orb_low - market.last_price) / atr_eff))
        if orb_window_minutes is not None:
            return -0.20
        return 0.0


class EnsembleScorerPlugin(ModelScorerPlugin):
    """Blends quantitative Bayesian log-odds prior with qualitative LiteLLM evaluation."""

    def __init__(
        self,
        quant_scorer: QuantBayesianScorerPlugin,
        llm_scorer: LiteLLMScorerPlugin,
        quant_weight: float = 0.5,
    ) -> None:
        if not (0.0 <= quant_weight <= 1.0):
            raise ValueError(f"quant_weight must be in [0.0, 1.0], got {quant_weight!r}")
        self._quant_scorer = quant_scorer
        self._llm_scorer = llm_scorer
        self._quant_weight = float(quant_weight)

    def get_manifest(self) -> ExtensionManifest:
        """Return Hybrid Ensemble scorer manifest."""
        return ExtensionManifest(
            extension_id="hybrid_ensemble_scorer",
            display_name="Hybrid Quant + LLM Ensemble",
            port="model_scorer",
            transport="builtin",
            description=(
                "Blends quantitative Bayesian log-odds prior with qualitative LiteLLM "
                "rubric assessment."
            ),
            input_schema_name="MarketContextPayload",
            output_schema_name="LLMSetupAssessment",
            capabilities=["ensemble_blending", "quant_prior", "llm_rubric"],
        )

    async def score_setup(
        self,
        market: MarketContextPayload,
        strategy: StrategyDefinition,
    ) -> LLMSetupAssessment:
        """Run both quant and LLM scorers and combine confidence and thesis."""
        quant, llm = await asyncio.gather(
            self._quant_scorer.score_setup(market, strategy),
            self._llm_scorer.score_setup(market, strategy),
        )
        w = self._quant_weight
        blended = round(w * quant.confidence_score + (1.0 - w) * llm.confidence_score, 4)
        confidence_score = max(0.0, min(1.0, blended))

        primary = llm if llm.direction != "flat_stand_aside" else quant
        thesis_summary = (
            f"Ensemble blend (quant_w={w:.2f}, quant={quant.confidence_score:.4f}, "
            f"llm={llm.confidence_score:.4f} -> {confidence_score:.4f}): "
            f"{llm.thesis_summary} | Prior: {quant.thesis_summary}"
        )

        return LLMSetupAssessment(
            direction=primary.direction,
            entry_price=primary.entry_price,
            stop_loss_price=primary.stop_loss_price,
            take_profit_targets=list(primary.take_profit_targets),
            confidence_score=confidence_score,
            thesis_summary=thesis_summary,
            invalidation_reason=primary.invalidation_reason,
        )


class HttpWebhookScorerPlugin(ModelScorerPlugin):
    """Calls an external HTTP ML endpoint conforming to MarketContext -> LLMSetupAssessment."""

    def __init__(
        self,
        manifest: ExtensionManifest,
        *,
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        if manifest.port != "model_scorer":
            raise ExtensionError(
                f"HttpWebhookScorerPlugin requires port='model_scorer', got {manifest.port!r}."
            )
        if manifest.transport != "http_webhook":
            raise ExtensionError(
                f"HttpWebhookScorerPlugin requires transport='http_webhook', "
                f"got {manifest.transport!r}."
            )
        endpoint = manifest.endpoint_or_command
        if not endpoint or not endpoint.startswith(("http://", "https://")):
            raise ExtensionError(
                f"HttpWebhookScorerPlugin requires an http:// or https:// endpoint, "
                f"got {endpoint!r}."
            )
        if timeout_seconds <= 0.0:
            raise ExtensionError("timeout_seconds must be positive.")

        self._manifest = manifest
        self._endpoint = endpoint
        self._http_client = http_client
        self._timeout_seconds = timeout_seconds

    def get_manifest(self) -> ExtensionManifest:
        """Return HTTP webhook scorer manifest."""
        return self._manifest

    async def score_setup(
        self,
        market: MarketContextPayload,
        strategy: StrategyDefinition,
    ) -> LLMSetupAssessment:
        """POST setup JSON to remote ML endpoint and validate LLMSetupAssessment response."""
        payload = {
            "market_context": market.model_dump(mode="json"),
            "strategy": strategy.model_dump(mode="json"),
        }
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._manifest.auth_env_var:
            token = os.environ.get(self._manifest.auth_env_var)
            if token and token.strip():
                headers["Authorization"] = f"Bearer {token.strip()}"

        try:
            if self._http_client is not None:
                response = await self._http_client.post(
                    self._endpoint,
                    json=payload,
                    headers=headers,
                    timeout=self._timeout_seconds,
                )
            else:
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.post(
                        self._endpoint,
                        json=payload,
                        headers=headers,
                    )
            response.raise_for_status()
            raw_json = response.json()
            return LLMSetupAssessment.model_validate(raw_json)
        except (httpx.HTTPError, ValueError, ValidationError) as exc:
            raise ExtensionError(
                f"HTTP scorer '{self._manifest.extension_id}' failed: {exc}"
            ) from exc


class SubprocessCLIScorerPlugin(ModelScorerPlugin):
    """Executes a local CLI scorer subprocess with shell=False and sanitized environment."""

    def __init__(
        self,
        manifest: ExtensionManifest,
        *,
        timeout_seconds: float = 10.0,
    ) -> None:
        if manifest.port != "model_scorer":
            raise ExtensionError(
                f"SubprocessCLIScorerPlugin requires port='model_scorer', got {manifest.port!r}."
            )
        if manifest.transport != "cli_subprocess":
            raise ExtensionError(
                f"SubprocessCLIScorerPlugin requires transport='cli_subprocess', "
                f"got {manifest.transport!r}."
            )
        if timeout_seconds <= 0.0:
            raise ExtensionError("timeout_seconds must be positive.")

        command = manifest.endpoint_or_command
        if not command or not command.strip():
            raise ExtensionError(
                "SubprocessCLIScorerPlugin requires a non-empty endpoint_or_command."
            )
        try:
            argv = shlex.split(command)
        except ValueError as exc:
            raise ExtensionError(f"Invalid CLI command syntax: {exc}") from exc
        if not argv:
            raise ExtensionError("SubprocessCLIScorerPlugin parsed empty argument list.")

        self._manifest = manifest
        self._argv = argv
        self._timeout_seconds = timeout_seconds

    def get_manifest(self) -> ExtensionManifest:
        """Return CLI subprocess scorer manifest."""
        return self._manifest

    async def score_setup(
        self,
        market: MarketContextPayload,
        strategy: StrategyDefinition,
    ) -> LLMSetupAssessment:
        """Pipe JSON setup to subprocess stdin and validate LLMSetupAssessment from stdout."""
        sanitized_env: dict[str, str] = {}
        for key in _DEFAULT_ALLOWED_ENV_KEYS:
            value = os.environ.get(key)
            if value is not None:
                sanitized_env[key] = value
        if self._manifest.auth_env_var:
            auth_val = os.environ.get(self._manifest.auth_env_var)
            if auth_val is not None:
                sanitized_env[self._manifest.auth_env_var] = auth_val

        payload_bytes = json.dumps(
            {
                "market_context": market.model_dump(mode="json"),
                "strategy": strategy.model_dump(mode="json"),
            }
        ).encode("utf-8")

        try:
            proc = await asyncio.create_subprocess_exec(
                *self._argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=sanitized_env,
            )
        except OSError as exc:
            raise ExtensionError(
                f"Failed to launch CLI scorer '{self._manifest.extension_id}': {exc}"
            ) from exc

        try:
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(input=payload_bytes),
                timeout=self._timeout_seconds,
            )
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise ExtensionError(
                f"CLI scorer '{self._manifest.extension_id}' timed out after "
                f"{self._timeout_seconds:.1f}s."
            ) from exc

        if proc.returncode != 0:
            stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
            raise ExtensionError(
                f"CLI scorer '{self._manifest.extension_id}' exited with code "
                f"{proc.returncode}: {stderr_text or 'no stderr output'}"
            )

        stdout_text = stdout_bytes.decode("utf-8", errors="replace").strip()
        try:
            return LLMSetupAssessment.model_validate_json(stdout_text)
        except ValidationError as exc:
            raise ExtensionError(
                f"CLI scorer '{self._manifest.extension_id}' returned invalid "
                f"LLMSetupAssessment JSON: {exc}"
            ) from exc
