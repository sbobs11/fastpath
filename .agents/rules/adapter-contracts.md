---
trigger: glob
globs: "backend/adapters/**/*.py"
description: Enforces BrokerAdapter, ChartingAdapter, and CapabilitiesManifest interface compliance across all provider adapters.
---

# Provider Adapter Contract Rules

1. **Mandatory Base Class Inheritance:**
   - Every broker integration MUST subclass `BrokerAdapter` from `backend/adapters/base.py`.
   - Every charting/webhook integration MUST subclass `ChartingAdapter` from `backend/adapters/base.py`.
2. **Accurate Capability Reporting:**
   - `get_capabilities()` MUST return a frozen `CapabilitiesManifest` accurately reflecting `can_stream_quotes`, `can_receive_webhooks`, `can_read_positions`, `can_draft_orders`, `supports_mcp`, and `connection_state`.
   - If `can_draft_orders` is `False`, `draft_order_ticket()` MUST raise `CapabilityUnsupportedError`.
3. **Zero Live Execution & Sanitized Payloads:**
   - Never define forbidden execution methods (`place_order`, `submit_order`, `execute_order`, `send_live_order`, `auto_trade`, `market_order_live`) — `__init_subclass__` rejects them at import time.
   - Strip credential/token/account fields from incoming webhook `metadata` dictionaries inside `parse_webhook()`.
