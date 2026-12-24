"""TradingView webhook adapter normalizing alert payloads to MarketContextPayload."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Final
from uuid import uuid4

from backend.adapters.base import ChartingAdapter, WebhookValidationError
from backend.core.schemas import (
    AssetClass,
    CapabilitiesManifest,
    MarketContextPayload,
    SessionAnchorOverride,
    SignalDirection,
)

_FUTURES_SYMBOLS: Final[frozenset[str]] = frozenset({"MNQ", "NQ", "MES", "ES", "CL", "GC"})
_ETF_SYMBOLS: Final[frozenset[str]] = frozenset({"SPY", "QQQ", "IWM"})
_POINT_VALUE_DEFAULTS: Final[dict[str, float]] = {
    "MNQ": 2.0,
    "NQ": 20.0,
    "MES": 5.0,
    "ES": 50.0,
}
_ALLOWED_ASSET_CLASSES: Final[frozenset[str]] = frozenset(
    {"equity", "futures", "etf", "forex", "crypto"}
)

_SENSITIVE_EXACT_KEYS: Final[frozenset[str]] = frozenset(
    {
        "secret",
        "webhook_secret",
        "passphrase",
        "token",
        "api_key",
        "apikey",
        "account",
        "account_id",
        "account_number",
        "account_alias",
        "auth",
        "authorization",
        "password",
        "bearer",
        "credential",
        "credentials",
        "private_key",
        "access_key",
    }
)
_SENSITIVE_TOKEN_SEGMENTS: Final[frozenset[str]] = frozenset(
    {
        "secret",
        "passphrase",
        "token",
        "apikey",
        "password",
        "auth",
        "authorization",
        "bearer",
        "credential",
        "credentials",
        "account",
    }
)
_CONSUMED_KEYS: Final[frozenset[str]] = frozenset(
    {
        "event_id",
        "timestamp_utc",
        "source_provider",
        "symbol",
        "ticker",
        "asset_class",
        "timeframe",
        "interval",
        "last_price",
        "close",
        "price",
        "vwap",
        "atr_14",
        "atr",
        "rvol",
        "orb_high",
        "orb_low",
        "point_value_usd",
        "point_value",
        "signal_hint",
        "signal",
        "side",
        "chart_snapshot_url",
        "chart_url",
        "metadata",
    }
)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in _SENSITIVE_EXACT_KEYS:
        return True
    if "api_key" in lowered or "webhook_secret" in lowered or "account_id" in lowered:
        return True
    if "account_number" in lowered or "private_key" in lowered or "access_key" in lowered:
        return True
    segments = set(re.split(r"[^a-z0-9]+", lowered))
    return bool(_SENSITIVE_TOKEN_SEGMENTS.intersection(segments))


def _first_present(payload: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in payload and payload[key] is not None:
            return payload[key]
    return None


def _parse_required_positive_float(value: Any, field_label: str) -> float:
    if value is None or isinstance(value, bool):
        raise WebhookValidationError(f"Missing or non-numeric '{field_label}' in webhook payload.")
    if isinstance(value, (int, float)):
        parsed = float(value)
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise WebhookValidationError(f"Empty '{field_label}' in webhook payload.")
        try:
            parsed = float(stripped)
        except ValueError as exc:
            raise WebhookValidationError(
                f"Non-numeric '{field_label}' in webhook payload: {value!r}"
            ) from exc
    else:
        raise WebhookValidationError(
            f"Non-numeric '{field_label}' in webhook payload: {type(value).__name__}"
        )

    if not math.isfinite(parsed) or parsed <= 0.0:
        raise WebhookValidationError(
            f"'{field_label}' must be a positive finite number, got {parsed!r}."
        )
    return parsed


def _parse_optional_float(
    payload: Mapping[str, Any],
    *keys: str,
    allow_zero: bool = False,
) -> float | None:
    raw_value = _first_present(payload, *keys)
    if raw_value is None:
        return None
    if isinstance(raw_value, str) and not raw_value.strip():
        return None
    if isinstance(raw_value, bool):
        raise WebhookValidationError(f"Field '{keys[0]}' must be numeric, got bool.")

    if isinstance(raw_value, (int, float)):
        parsed = float(raw_value)
    elif isinstance(raw_value, str):
        try:
            parsed = float(raw_value.strip())
        except ValueError as exc:
            raise WebhookValidationError(
                f"Field '{keys[0]}' must be numeric, got {raw_value!r}."
            ) from exc
    else:
        raise WebhookValidationError(
            f"Field '{keys[0]}' must be numeric, got {type(raw_value).__name__}."
        )

    if not math.isfinite(parsed):
        raise WebhookValidationError(f"Field '{keys[0]}' must be finite.")
    if allow_zero:
        if parsed < 0.0:
            raise WebhookValidationError(f"Field '{keys[0]}' must be >= 0, got {parsed}.")
    elif parsed <= 0.0:
        raise WebhookValidationError(f"Field '{keys[0]}' must be > 0, got {parsed}.")
    return parsed


def _parse_timestamp(raw_value: Any) -> datetime:
    if raw_value is None:
        return datetime.now(UTC)
    if isinstance(raw_value, datetime):
        if raw_value.tzinfo is None:
            return raw_value.replace(tzinfo=UTC)
        return raw_value.astimezone(UTC)
    if isinstance(raw_value, str):
        stripped = raw_value.strip()
        if not stripped:
            return datetime.now(UTC)
        normalized = stripped[:-1] + "+00:00" if stripped.endswith("Z") else stripped
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise WebhookValidationError(
                f"Invalid ISO timestamp_utc value: {raw_value!r}"
            ) from exc
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    raise WebhookValidationError(
        f"Invalid timestamp_utc type: {type(raw_value).__name__}"
    )


def _normalize_symbol_root(symbol: str) -> str:
    if symbol.endswith(("1!", "2!")):
        return symbol[:-2]
    return symbol


def _infer_asset_class(symbol: str, explicit_asset_class: Any) -> AssetClass:
    if explicit_asset_class is not None:
        if not isinstance(explicit_asset_class, str):
            raise WebhookValidationError("asset_class must be a string.")
        normalized = explicit_asset_class.strip().lower()
        if normalized not in _ALLOWED_ASSET_CLASSES:
            raise WebhookValidationError(f"Unsupported asset_class: {explicit_asset_class!r}")
        if normalized == "equity":
            return "equity"
        if normalized == "futures":
            return "futures"
        if normalized == "etf":
            return "etf"
        if normalized == "forex":
            return "forex"
        return "crypto"

    root = _normalize_symbol_root(symbol)
    if root in _FUTURES_SYMBOLS:
        return "futures"
    if root in _ETF_SYMBOLS:
        return "etf"
    return "equity"


def _normalize_signal_hint(raw_signal: Any) -> SignalDirection:
    if not isinstance(raw_signal, str):
        return "neutral"
    lowered = raw_signal.strip().lower()
    if lowered in {"long", "buy", "bull", "bullish"}:
        return "long"
    if lowered in {"short", "sell", "bear", "bearish"}:
        return "short"
    return "neutral"


def _sanitize_metadata(raw_payload: Mapping[str, Any]) -> dict[str, str | float | int | bool]:
    sanitized: dict[str, str | float | int | bool] = {}

    nested_meta = raw_payload.get("metadata")
    if isinstance(nested_meta, Mapping):
        for key, value in nested_meta.items():
            key_str = str(key)
            if _is_sensitive_key(key_str):
                continue
            if isinstance(value, (str, bool, int, float)):
                if isinstance(value, float) and not math.isfinite(value):
                    continue
                sanitized[key_str] = value

    for key, value in raw_payload.items():
        key_str = str(key)
        if key_str in _CONSUMED_KEYS or _is_sensitive_key(key_str):
            continue
        if isinstance(value, (str, bool, int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                continue
            sanitized[key_str] = value

    return sanitized


class TradingViewWebhookAdapter(ChartingAdapter):
    """Normalizes incoming TradingView alert JSON payloads into MarketContextPayload."""

    def get_capabilities(self) -> CapabilitiesManifest:
        """Return explicit TradingView webhook adapter capabilities."""
        return CapabilitiesManifest(
            provider_id="tradingview_webhook",
            display_name="TradingView Alert Webhook",
            adapter_type="charting",
            can_stream_quotes=False,
            can_receive_webhooks=True,
            can_read_positions=False,
            can_draft_orders=False,
            supports_mcp=False,
            connection_state="connected",
        )

    def parse_webhook(self, raw_payload: Mapping[str, Any]) -> MarketContextPayload:
        """Validate, normalize, and sanitize a TradingView webhook payload."""
        if not isinstance(raw_payload, Mapping):
            raise WebhookValidationError("Webhook payload must be a JSON object mapping.")

        raw_symbol = raw_payload.get("symbol")
        if not isinstance(raw_symbol, str) or not raw_symbol.strip():
            raw_symbol = raw_payload.get("ticker")
        if not isinstance(raw_symbol, str) or not raw_symbol.strip():
            raise WebhookValidationError("Missing or empty 'symbol'/'ticker' in webhook payload.")
        symbol = raw_symbol.strip().upper()

        raw_price = _first_present(raw_payload, "last_price", "close", "price")
        last_price = _parse_required_positive_float(raw_price, "price")

        raw_timeframe = _first_present(raw_payload, "timeframe", "interval")
        if isinstance(raw_timeframe, str) and raw_timeframe.strip():
            timeframe = raw_timeframe.strip()
        elif isinstance(raw_timeframe, int) and not isinstance(raw_timeframe, bool):
            timeframe = str(raw_timeframe)
        else:
            timeframe = "5m"

        raw_event_id = raw_payload.get("event_id")
        if isinstance(raw_event_id, str) and raw_event_id.strip():
            event_id = raw_event_id.strip()
        else:
            event_id = f"tv-{uuid4().hex[:10]}"

        timestamp_utc = _parse_timestamp(raw_payload.get("timestamp_utc"))
        asset_class = _infer_asset_class(symbol, raw_payload.get("asset_class"))

        explicit_point_value = _parse_optional_float(
            raw_payload, "point_value_usd", "point_value", allow_zero=False
        )
        point_value_usd = (
            explicit_point_value
            if explicit_point_value is not None
            else _POINT_VALUE_DEFAULTS.get(_normalize_symbol_root(symbol), 1.0)
        )

        vwap = _parse_optional_float(raw_payload, "vwap", allow_zero=False)
        atr_14 = _parse_optional_float(raw_payload, "atr_14", "atr", allow_zero=False)
        rvol = _parse_optional_float(raw_payload, "rvol", allow_zero=True)
        orb_high = _parse_optional_float(raw_payload, "orb_high", allow_zero=False)
        orb_low = _parse_optional_float(raw_payload, "orb_low", allow_zero=False)

        raw_signal = _first_present(raw_payload, "signal_hint", "signal", "side")
        signal_hint = _normalize_signal_hint(raw_signal)

        raw_chart_url = _first_present(raw_payload, "chart_snapshot_url", "chart_url")
        chart_snapshot_url = (
            raw_chart_url.strip()
            if isinstance(raw_chart_url, str) and raw_chart_url.strip()
            else None
        )

        metadata = _sanitize_metadata(raw_payload)

        return MarketContextPayload(
            event_id=event_id,
            timestamp_utc=timestamp_utc,
            source_provider="tradingview_webhook",
            symbol=symbol,
            asset_class=asset_class,
            timeframe=timeframe,
            last_price=last_price,
            vwap=vwap,
            atr_14=atr_14,
            rvol=rvol,
            orb_high=orb_high,
            orb_low=orb_low,
            point_value_usd=point_value_usd,
            signal_hint=signal_hint,
            chart_snapshot_url=chart_snapshot_url,
            metadata=metadata,
        )


def extract_anchor_override_from_context(
    context: MarketContextPayload,
) -> SessionAnchorOverride | None:
    """Build a SessionAnchorOverride from TradingView webhook ORB/metadata fields if present."""
    meta = context.metadata
    raw_fp = meta.get("fair_price_anchor")
    if raw_fp is None:
        raw_fp = meta.get("session_open_price")
    fair_price_anchor: float | None = None
    if isinstance(raw_fp, (int, float)) and not isinstance(raw_fp, bool) and raw_fp > 0.0:
        fair_price_anchor = float(raw_fp)

    raw_range = meta.get("opening_candle_range_pts")
    open_range_pts: float | None = None
    if (
        isinstance(raw_range, (int, float))
        and not isinstance(raw_range, bool)
        and raw_range >= 0.0
    ):
        open_range_pts = float(raw_range)

    orb_high = context.orb_high
    orb_low = context.orb_low
    if (
        fair_price_anchor is None
        and open_range_pts is None
        and orb_high is None
        and orb_low is None
    ):
        return None
    if orb_high is not None and orb_low is not None and orb_low > orb_high:
        orb_high = None
        orb_low = None
    return SessionAnchorOverride(
        fair_price_anchor=fair_price_anchor,
        opening_candle_range_pts=open_range_pts,
        orb_15m_high=orb_high,
        orb_15m_low=orb_low,
    )
