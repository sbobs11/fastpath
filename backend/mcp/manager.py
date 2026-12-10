"""MCP configuration loader and strict read-only / non-executing draft tool guard."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from backend.adapters.base import HITLViolationError
from backend.core.schemas import AdapterType, CapabilitiesManifest, ConnectionState

FORBIDDEN_MCP_TOOLS: Final[frozenset[str]] = frozenset(
    {
        "place_order",
        "submit_order",
        "execute_order",
        "send_live_order",
        "auto_trade",
        "cancel_all_live",
        "modify_live_order",
        "market_order_live",
    }
)

_ENV_PLACEHOLDER_RE: Final[re.Pattern[str]] = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")

_DISPLAY_NAMES: Final[dict[str, str]] = {
    "ibkr_hosted_mcp": "IBKR Hosted MCP (Read-Only + Draft)",
    "tradingview_remote_mcp": "TradingView Remote MCP (Read-Only)",
    "prop_readonly_wrapper": "Prop-Firm Read-Only Wrapper MCP",
}


@dataclass(frozen=True, slots=True)
class MCPServerSpec:
    """Parsed read-only / draft-only MCP server configuration entry."""

    server_id: str
    description: str
    transport: str
    read_only: bool
    draft_only: bool
    allowed_tools: tuple[str, ...]
    env_placeholders: tuple[str, ...]


def _extract_placeholders(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str):
        found.extend(_ENV_PLACEHOLDER_RE.findall(value))
    elif isinstance(value, Mapping):
        for nested in value.values():
            found.extend(_extract_placeholders(nested))
    elif isinstance(value, list):
        for item in value:
            found.extend(_extract_placeholders(item))
    return found


def _default_mcp_config_path() -> Path:
    repo_root = Path(__file__).resolve().parents[2]
    local_cfg = repo_root / ".agents" / "mcp_config.json"
    if local_cfg.exists():
        return local_cfg
    return repo_root / ".agents" / "mcp_config.json.example"


def _infer_adapter_type(server_id: str, tools: frozenset[str]) -> AdapterType:
    has_chart_tools = bool(
        tools.intersection(
            {
                "get_active_chart_context",
                "get_indicator_values",
                "capture_chart_snapshot",
            }
        )
    ) or "tradingview" in server_id.lower()
    has_broker_tools = bool(
        tools.intersection(
            {
                "get_account_summary",
                "get_positions",
                "get_open_positions",
                "get_prop_drawdown_state",
                "get_daily_pnl",
                "get_quote",
                "stage_order_ticket_draft",
            }
        )
    )
    if has_chart_tools and has_broker_tools:
        return "hybrid"
    if has_chart_tools:
        return "charting"
    return "broker"


def _resolve_connection_state(env_placeholders: tuple[str, ...]) -> ConnectionState:
    if not env_placeholders:
        return "connected"

    token_vars = [
        name
        for name in env_placeholders
        if any(marker in name for marker in ("TOKEN", "KEY", "SECRET", "AUTH"))
    ]
    vars_to_check = token_vars if token_vars else list(env_placeholders)
    for var_name in vars_to_check:
        if not os.environ.get(var_name, "").strip():
            return "disconnected"
    return "connected"


class MCPClientManager:
    """Manages MCP capability discovery and enforces strict HITL tool call allowlisting."""

    def __init__(self, config_path: Path | str | None = None) -> None:
        self._config_path = (
            Path(config_path) if config_path is not None else _default_mcp_config_path()
        )
        self._servers: dict[str, MCPServerSpec] = self._load_config(self._config_path)

    @property
    def config_path(self) -> Path:
        """Return the resolved MCP configuration file path."""
        return self._config_path

    def list_server_ids(self) -> list[str]:
        """Return configured MCP server identifiers."""
        return list(self._servers.keys())

    def get_allowed_tools(self, server_id: str) -> tuple[str, ...]:
        """Return safe allowed tools for a configured server."""
        spec = self._servers.get(server_id)
        if spec is None:
            raise HITLViolationError(f"Unknown MCP server '{server_id}'.")
        return spec.allowed_tools

    def validate_tool_call(self, server_id: str, tool_name: str) -> None:
        """Verify an MCP tool invocation is strictly read-only or non-executing draft."""
        normalized_tool = tool_name.strip()
        if normalized_tool in FORBIDDEN_MCP_TOOLS:
            raise HITLViolationError(
                f"MCP tool '{normalized_tool}' on server '{server_id}' is hard-banned "
                f"by FastPath HITL non-execution safety rules."
            )

        spec = self._servers.get(server_id)
        if spec is None:
            raise HITLViolationError(
                f"MCP server '{server_id}' is not registered in MCP configuration."
            )

        if normalized_tool not in spec.allowed_tools:
            raise HITLViolationError(
                f"MCP tool '{normalized_tool}' is not in allowlisted tools for "
                f"server '{server_id}'."
            )

    def discover_capabilities(self) -> list[CapabilitiesManifest]:
        """Return explicit capability manifests for all configured MCP servers."""
        manifests: list[CapabilitiesManifest] = []
        for server_id, spec in self._servers.items():
            safe_tools = frozenset(spec.allowed_tools) - FORBIDDEN_MCP_TOOLS
            adapter_type = _infer_adapter_type(server_id, safe_tools)
            can_stream_quotes = "get_quote" in safe_tools
            can_read_positions = bool(
                safe_tools.intersection(
                    {
                        "get_positions",
                        "get_open_positions",
                        "get_account_summary",
                        "get_prop_drawdown_state",
                    }
                )
            )
            can_draft_orders = (
                spec.draft_only
                and not spec.read_only
                and "stage_order_ticket_draft" in safe_tools
            )
            connection_state = _resolve_connection_state(spec.env_placeholders)

            display_name = _DISPLAY_NAMES.get(
                server_id, server_id.replace("_", " ").title()
            )
            notes = (
                f"{spec.description} (transport={spec.transport}, "
                f"tools={len(spec.allowed_tools)})"
                if spec.description
                else f"transport={spec.transport}, tools={len(spec.allowed_tools)}"
            )

            manifests.append(
                CapabilitiesManifest(
                    provider_id=server_id,
                    display_name=display_name,
                    adapter_type=adapter_type,
                    can_stream_quotes=can_stream_quotes,
                    can_receive_webhooks=False,
                    can_read_positions=can_read_positions,
                    can_draft_orders=can_draft_orders,
                    supports_mcp=True,
                    connection_state=connection_state,
                    notes=notes,
                )
            )
        return manifests

    @staticmethod
    def _load_config(path: Path) -> dict[str, MCPServerSpec]:
        if not path.exists():
            return {}
        raw_data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw_data, Mapping):
            raise ValueError(f"MCP config '{path}' must be a JSON object.")
        servers_raw = raw_data.get("mcpServers", {})
        if not isinstance(servers_raw, Mapping):
            raise ValueError(f"MCP config '{path}' field 'mcpServers' must be an object.")

        specs: dict[str, MCPServerSpec] = {}
        for server_id_raw, entry in servers_raw.items():
            server_id = str(server_id_raw)
            if not isinstance(entry, Mapping):
                continue

            raw_tools = entry.get("allowed_tools", [])
            allowed_tools = tuple(
                str(tool)
                for tool in (raw_tools if isinstance(raw_tools, list) else [])
                if str(tool) not in FORBIDDEN_MCP_TOOLS
            )
            placeholders_ordered: list[str] = []
            seen: set[str] = set()
            for candidate in (
                entry.get("url"),
                entry.get("headers"),
                entry.get("env"),
            ):
                for placeholder in _extract_placeholders(candidate):
                    if placeholder not in seen:
                        seen.add(placeholder)
                        placeholders_ordered.append(placeholder)

            specs[server_id] = MCPServerSpec(
                server_id=server_id,
                description=str(entry.get("description", "")),
                transport=str(entry.get("transport", "stdio")),
                read_only=bool(entry.get("read_only", True)),
                draft_only=bool(entry.get("draft_only", False)),
                allowed_tools=allowed_tools,
                env_placeholders=tuple(placeholders_ordered),
            )
        return specs
