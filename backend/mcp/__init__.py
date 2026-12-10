"""MCP client configuration loader and strict HITL non-execution tool guard."""

from backend.mcp.manager import FORBIDDEN_MCP_TOOLS, MCPClientManager

__all__ = [
    "FORBIDDEN_MCP_TOOLS",
    "MCPClientManager",
]
