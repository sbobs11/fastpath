---
trigger: always_on
description: Enforces strict human-in-the-loop non-execution invariants and mandatory credential/account scrubbing on strategy exports in FastPath.
---

# Human-in-the-Loop (HITL) Safety & Export Sanitization

1. **Hard Ban on Live Order Execution:**
   - Never add methods, endpoints, or MCP tool bindings that place, submit, route, modify, or execute live orders (`place_order`, `submit_order`, `execute_order`, `send_live_order`, `auto_trade`, `market_order_live`).
   - All staged broker tickets MUST construct `OrderTicketDraft` with `execution_mode = "NON_EXECUTING_DRAFT"` and `auto_execute = False` (`Literal[False]`).
   - All `TradeRecommendationCard` instances MUST maintain `hitl_locked = True` (`Literal[True]`).
   - If the Risk Engine triggers a circuit breaker or rejects a setup, `recommended_quantity` MUST be `0`, `action_status` MUST be `"BLOCKED_BY_RISK_ENGINE"`, and ticket drafting MUST be refused.

2. **Mandatory Secret & Account Sanitization on Export:**
   - Never persist or export raw API keys, bearer tokens, webhook secrets, passphrases, account numbers, account aliases, equity balances, or high-water marks in YAML strategy bundles.
   - All strategy exports MUST run through `backend/api/sanitizer.py` using strict allowlisted Pydantic models (`PortableStrategyBundle`) plus defensive key/pattern scrubbing before YAML serialization.
