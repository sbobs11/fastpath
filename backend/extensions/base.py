"""Abstract extension port contracts enforcing strict HITL non-execution invariants."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from backend.adapters.base import AdapterError, _assert_no_forbidden_execution_methods
from backend.core.schemas import (
    ExtensionManifest,
    LLMSetupAssessment,
    MarketContextPayload,
    StrategyDefinition,
    TradeRecommendationCard,
    VisualizationOverlayPayload,
)


class ExtensionError(AdapterError):
    """Raised when an extension plugin fails execution or contract validation."""


class DataProviderPlugin(ABC):
    """Port for pull/stream market data and feature-engineering providers."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        _assert_no_forbidden_execution_methods(cls)

    @abstractmethod
    def get_manifest(self) -> ExtensionManifest:
        """Return explicit plugin capabilities and transport metadata."""

    @abstractmethod
    def fetch_market_context(self, symbol: str, timeframe: str = "5m") -> MarketContextPayload:
        """Fetch or synthesize a normalized MarketContextPayload for symbol/timeframe."""


class ModelScorerPlugin(ABC):
    """Port for LLM, statistical, ML (PyTorch/XGBoost/ONNX), or HTTP/CLI setup scorers."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        _assert_no_forbidden_execution_methods(cls)

    @abstractmethod
    def get_manifest(self) -> ExtensionManifest:
        """Return explicit scorer capabilities and transport metadata."""

    @abstractmethod
    async def score_setup(
        self,
        market: MarketContextPayload,
        strategy: StrategyDefinition,
    ) -> LLMSetupAssessment:
        """Return calibrated confidence score, direction, stops, and targets."""


class VisualizationPlugin(ABC):
    """Port for declarative chart overlays and probability density visualizations."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        _assert_no_forbidden_execution_methods(cls)

    @abstractmethod
    def get_manifest(self) -> ExtensionManifest:
        """Return explicit visualization plugin metadata."""

    @abstractmethod
    def build_overlay(
        self,
        market: MarketContextPayload,
        card: TradeRecommendationCard | None = None,
    ) -> VisualizationOverlayPayload:
        """Generate structured chart series and probability curves for the web UI."""
