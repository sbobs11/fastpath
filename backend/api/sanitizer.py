"""Strict allowlisted YAML strategy bundle export and sensitive data scrubber."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any, Final

import yaml
from pydantic import BaseModel, ConfigDict, Field

from backend.core.schemas import (
    AccountRiskProfile,
    PortableStrategyBundle,
    StrategyDefinition,
)

_SENSITIVE_EXACT_KEYS: Final[frozenset[str]] = frozenset(
    {
        "api_key",
        "apikey",
        "secret",
        "webhook_secret",
        "client_secret",
        "token",
        "access_token",
        "refresh_token",
        "auth_token",
        "bearer",
        "bearer_token",
        "password",
        "passphrase",
        "account_id",
        "account_number",
        "account_alias",
        "account",
        "account_snapshot",
        "current_equity_usd",
        "high_water_mark_usd",
        "realized_daily_pnl_usd",
        "unrealized_open_pnl_usd",
        "open_positions_count",
        "credentials",
        "credential",
        "auth",
        "authorization",
        "headers",
        "private_key",
        "access_key",
        "signing_key",
        "session_id",
        "cookie",
        "cookies",
        "balance",
        "account_balance",
        "equity_usd",
        "high_water_mark",
    }
)

_SENSITIVE_SEGMENTS: Final[frozenset[str]] = frozenset(
    {
        "secret",
        "token",
        "bearer",
        "password",
        "passphrase",
        "credential",
        "credentials",
        "auth",
        "authorization",
        "headers",
        "apikey",
        "cookie",
        "cookies",
    }
)

_SENSITIVE_SUBSTRINGS: Final[tuple[str, ...]] = (
    "api_key",
    "private_key",
    "access_key",
    "signing_key",
    "webhook_secret",
    "account_id",
    "account_number",
    "account_alias",
    "account_snapshot",
    "current_equity",
    "high_water_mark",
    "daily_pnl",
    "open_pnl",
    "open_positions",
    "account_balance",
)

_INLINE_SECRET_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]+"),
    re.compile(r"\bbearer\s+(?:sk-|eyJ|[A-Za-z0-9._-]{16,})"),
    re.compile(r"\bAIza[A-Za-z0-9_-]+"),
    re.compile(r"\bghp_[A-Za-z0-9]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
)


class ExportResult(BaseModel):
    """Sanitized YAML export response with audit trail of removed fields."""

    model_config = ConfigDict(extra="forbid")

    yaml_content: str
    sanitized_fields_removed: list[str] = Field(default_factory=list)
    bundle: PortableStrategyBundle


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in _SENSITIVE_EXACT_KEYS:
        return True
    if any(sub in lowered for sub in _SENSITIVE_SUBSTRINGS):
        return True
    segments = set(re.split(r"[^a-z0-9]+", lowered))
    return bool(_SENSITIVE_SEGMENTS.intersection(segments))


def _record_removed(removed: list[str], field_name: str) -> None:
    if field_name not in removed:
        removed.append(field_name)


def _collect_nested_sensitive_keys(value: Any, removed: list[str]) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, Mapping):
        for raw_key, nested_val in value.items():
            key_str = str(raw_key)
            if _is_sensitive_key(key_str):
                _record_removed(removed, key_str)
            _collect_nested_sensitive_keys(nested_val, removed)
    elif isinstance(value, list):
        for item in value:
            _collect_nested_sensitive_keys(item, removed)


def _scrub_inline_secrets(text: str) -> tuple[str, bool]:
    updated = text
    changed = False
    for pattern in _INLINE_SECRET_PATTERNS:
        replaced, count = pattern.subn("[REDACTED]", updated)
        if count > 0:
            updated = replaced
            changed = True
    return updated, changed


def _scrub_value(value: Any, removed: list[str], current_field: str = "") -> Any:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")

    if isinstance(value, Mapping):
        cleaned: dict[str, Any] = {}
        for raw_key, nested_val in value.items():
            key_str = str(raw_key)
            if _is_sensitive_key(key_str):
                _record_removed(removed, key_str)
                _collect_nested_sensitive_keys(nested_val, removed)
                continue
            cleaned[key_str] = _scrub_value(nested_val, removed, current_field=key_str)
        return cleaned

    if isinstance(value, list):
        return [
            _scrub_value(item, removed, current_field=current_field)
            for item in value
        ]

    if isinstance(value, str):
        scrubbed_text, changed = _scrub_inline_secrets(value)
        if changed and current_field:
            _record_removed(removed, f"{current_field}:inline_secret")
        return scrubbed_text

    return value


def sanitize_and_export_yaml(
    raw_payload: Mapping[str, Any],
    *,
    strategy_lookup: Callable[[str], StrategyDefinition] | None = None,
    profile_lookup: Callable[[str], AccountRiskProfile] | None = None,
) -> ExportResult:
    """Scrub credentials/account info, validate allowlisted bundle, and export safe YAML."""
    removed: list[str] = []
    scrubbed_obj = _scrub_value(raw_payload, removed)
    if not isinstance(scrubbed_obj, Mapping):
        raise ValueError("Export payload must be a JSON object mapping.")

    raw_strategy = scrubbed_obj.get("strategy")
    raw_strategy_id = scrubbed_obj.get("strategy_id")
    if raw_strategy is not None:
        strategy = StrategyDefinition.model_validate(raw_strategy)
    elif isinstance(raw_strategy_id, str) and raw_strategy_id.strip():
        if strategy_lookup is None:
            raise ValueError("strategy_lookup is required when exporting by 'strategy_id'.")
        strategy = strategy_lookup(raw_strategy_id.strip())
    else:
        raise ValueError("Export payload must include either 'strategy' or 'strategy_id'.")

    # Re-scrub looked-up strategy so inline secrets stored in descriptions/tags are redacted.
    scrubbed_strategy_dict = _scrub_value(strategy.model_dump(mode="python"), removed)
    validated_strategy = StrategyDefinition.model_validate(scrubbed_strategy_dict)

    raw_profile = scrubbed_obj.get("risk_profile")
    raw_profile_id = scrubbed_obj.get("risk_profile_id")
    validated_profile: AccountRiskProfile | None = None
    if raw_profile is not None:
        profile_obj = AccountRiskProfile.model_validate(raw_profile)
        scrubbed_profile_dict = _scrub_value(profile_obj.model_dump(mode="python"), removed)
        validated_profile = AccountRiskProfile.model_validate(scrubbed_profile_dict)
    elif isinstance(raw_profile_id, str) and raw_profile_id.strip():
        if profile_lookup is None:
            raise ValueError("profile_lookup is required when exporting by 'risk_profile_id'.")
        profile_obj = profile_lookup(raw_profile_id.strip())
        scrubbed_profile_dict = _scrub_value(profile_obj.model_dump(mode="python"), removed)
        validated_profile = AccountRiskProfile.model_validate(scrubbed_profile_dict)

    bundle_version_raw = scrubbed_obj.get("bundle_version", "1.0")
    bundle_version = (
        str(bundle_version_raw).strip() if bundle_version_raw else "1.0"
    ) or "1.0"

    bundle = PortableStrategyBundle(
        bundle_version=bundle_version,
        exported_by="FastPath",
        strategy=validated_strategy,
        risk_profile=validated_profile,
    )
    yaml_content = yaml.safe_dump(
        bundle.model_dump(mode="json"),
        sort_keys=False,
        allow_unicode=False,
    )
    return ExportResult(
        yaml_content=yaml_content,
        sanitized_fields_removed=removed,
        bundle=bundle,
    )
