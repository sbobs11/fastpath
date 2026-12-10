---
name: add-provider-adapter
description: Step-by-step checklist for adding a capability-aware broker or charting provider adapter to FastPath.
---

# Adding a Provider Adapter to FastPath

Follow this checklist whenever adding a new broker, prop-firm read-only wrapper, or charting/webhook adapter:

1. **Declare `CapabilitiesManifest` accurately**
   - Define `provider_id`, `display_name`, `adapter_type` (`"broker" | "charting" | "hybrid"`), and explicit booleans:
     - `can_stream_quotes`
     - `can_receive_webhooks`
     - `can_read_positions`
     - `can_draft_orders`
     - `supports_mcp`
   - Set `connection_state` accurately (`"connected" | "degraded" | "disconnected" | "mock"`).

2. **Implement the Frozen Base Contract (`backend/adapters/base.py`)**
   - Subclass `BrokerAdapter` or `ChartingAdapter` in `backend/adapters/<provider_id>.py`.
   - Never implement live execution methods (`place_order`, `submit_order`, `execute_order`, `send_live_order`, `auto_trade`, `market_order_live`).
   - For `BrokerAdapter.draft_order_ticket(card)`:
     - Check `self.get_capabilities().can_draft_orders` and raise `CapabilityUnsupportedError` if `False`.
     - Return `OrderTicketDraft` with `execution_mode="NON_EXECUTING_DRAFT"` and `auto_execute=False`.
   - For `ChartingAdapter.parse_webhook(raw_payload)`:
     - Normalize into `MarketContextPayload` and strip any secret/token/account keys from `metadata`.

3. **Configure MCP & Read-Only Guardrails (if `supports_mcp = True`)**
   - Add an entry with `${ENV_VAR}` placeholders (never raw credentials) to `.agents/mcp_config.json.example`.
   - Register only read-only or non-executing draft tool names in `backend/mcp/manager.py` and confirm live-order tool names remain blocked.

4. **Register Capability Discovery in API**
   - Expose the adapter's `get_capabilities()` output in `backend/api/routes/providers.py` (`GET /api/providers/capabilities`) so the frontend `ProviderCapabilitiesBar` updates automatically.

5. **Add Tests & Run Verification Gate**
   - Add adapter capability, normalization, and `CapabilityUnsupportedError` tests in `backend/tests/`.
   - Confirm AST + runtime HITL checks in `backend/tests/test_e2e_and_hitl_invariants.py` pass.
   - Run `make verify` from the repository root and verify exit code `0`.
