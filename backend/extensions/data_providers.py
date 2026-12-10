"""Built-in deterministic market data provider plugins for FastPath."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from backend.core.schemas import (
    AssetClass,
    ExtensionManifest,
    MarketContextPayload,
    SignalDirection,
)
from backend.extensions.base import DataProviderPlugin, ExtensionError

_FIXED_SNAPSHOT_TIME: Final[datetime] = datetime(2026, 12, 6, 14, 45, tzinfo=UTC)
_ETF_SYMBOLS: Final[frozenset[str]] = frozenset({"SPY", "QQQ", "IWM"})


@dataclass(frozen=True, slots=True)
class _SyntheticInstrumentSpec:
    asset_class: AssetClass
    last_price: float
    point_value_usd: float
    vwap: float
    atr_14: float
    rvol: float
    orb_high: float
    orb_low: float
    signal_hint: SignalDirection = "long"


_PRESET_INSTRUMENTS: Final[dict[str, _SyntheticInstrumentSpec]] = {
    "MNQ": _SyntheticInstrumentSpec(
        asset_class="futures",
        last_price=21150.0,
        point_value_usd=2.0,
        vwap=21125.0,
        atr_14=12.0,
        rvol=1.72,
        orb_high=21142.0,
        orb_low=21105.0,
    ),
    "NQ": _SyntheticInstrumentSpec(
        asset_class="futures",
        last_price=21150.0,
        point_value_usd=20.0,
        vwap=21125.0,
        atr_14=12.0,
        rvol=1.72,
        orb_high=21142.0,
        orb_low=21105.0,
    ),
    "ES": _SyntheticInstrumentSpec(
        asset_class="futures",
        last_price=5956.5,
        point_value_usd=50.0,
        vwap=5949.0,
        atr_14=7.2,
        rvol=1.82,
        orb_high=5954.25,
        orb_low=5941.5,
    ),
    "MES": _SyntheticInstrumentSpec(
        asset_class="futures",
        last_price=5956.5,
        point_value_usd=5.0,
        vwap=5949.0,
        atr_14=7.2,
        rvol=1.82,
        orb_high=5954.25,
        orb_low=5941.5,
    ),
}


def _normalize_symbol_root(symbol: str) -> str:
    if symbol.endswith(("1!", "2!")):
        return symbol[:-2]
    return symbol


class SyntheticBarDataPlugin(DataProviderPlugin):
    """Deterministic OHLCV/VWAP/ORB snapshot provider for offline tests, CLI, and notebooks."""

    def get_manifest(self) -> ExtensionManifest:
        """Return synthetic market feed extension manifest."""
        return ExtensionManifest(
            extension_id="synthetic_market_feed",
            display_name="Deterministic Intraday Market Feed",
            port="data",
            transport="builtin",
            description=(
                "Deterministic OHLCV/VWAP/ORB snapshot generator for offline testing, "
                "CLI runs, and notebooks."
            ),
            input_schema_name="SymbolTimeframeQuery",
            output_schema_name="MarketContextPayload",
            capabilities=["deterministic_snapshot", "futures_point_values", "orb_levels"],
        )

    def fetch_market_context(self, symbol: str, timeframe: str = "5m") -> MarketContextPayload:
        """Produce a realistic deterministic MarketContextPayload for the requested symbol."""
        cleaned_symbol = symbol.strip().upper()
        if not cleaned_symbol:
            raise ExtensionError("Symbol must be a non-empty string.")
        cleaned_timeframe = timeframe.strip() or "5m"

        root = _normalize_symbol_root(cleaned_symbol)
        preset = _PRESET_INSTRUMENTS.get(root)
        if preset is None:
            asset_class: AssetClass = "etf" if root in _ETF_SYMBOLS else "equity"
            preset = _SyntheticInstrumentSpec(
                asset_class=asset_class,
                last_price=245.0,
                point_value_usd=1.0,
                vwap=243.8,
                atr_14=1.45,
                rvol=1.55,
                orb_high=244.4,
                orb_low=242.6,
                signal_hint="long",
            )

        return MarketContextPayload(
            event_id=f"syn-{cleaned_symbol.lower()}-{cleaned_timeframe}",
            timestamp_utc=_FIXED_SNAPSHOT_TIME,
            source_provider="synthetic_market_feed",
            symbol=cleaned_symbol,
            asset_class=preset.asset_class,
            timeframe=cleaned_timeframe,
            last_price=preset.last_price,
            vwap=preset.vwap,
            atr_14=preset.atr_14,
            rvol=preset.rvol,
            orb_high=preset.orb_high,
            orb_low=preset.orb_low,
            point_value_usd=preset.point_value_usd,
            signal_hint=preset.signal_hint,
            metadata={"synthetic": True, "deterministic": True},
        )
