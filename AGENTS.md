# FastPath (by Rockson Probabilities) — Repository Agent Guide

**FastPath** is a local-first, modular, human-in-the-loop (HITL) intraday chart analysis, calibrated confidence scoring (`0.0–1.0`), risk-guarded trade recommendation, and end-of-day review workstation built for **Rockson Probabilities**.

## Monorepo Layout

- `backend/` — Python 3.12+ FastAPI service, Pydantic v2 domain contracts, deterministic risk engine, capability-aware broker/charting adapters, LiteLLM task router, MCP read-only/draft manager, SQLite persistence, and `pytest` suite.
  - `backend/core/schemas.py` — Canonical frozen Pydantic v2 models (`ConfigDict(extra="forbid")`).
  - `backend/core/risk_engine.py` — Position sizing and personal vs. prop-firm circuit breakers.
  - `backend/adapters/` — `BrokerAdapter` and `ChartingAdapter` base contracts and provider implementations.
  - `backend/extensions/` — Pluggable `ExtensionRegistry` and `DataProviderPlugin`, `ModelScorerPlugin` (LiteLLM, Bayesian, Ensemble, HTTP webhook, CLI subprocess), and `VisualizationPlugin` ports.
  - `backend/ai/gateway.py` — Unified LiteLLM task router (`triage`, `chart_vision`, `eod_review`) with offline `MockLLMProvider`.
  - `backend/mcp/manager.py` & `backend/mcp/server.py` — Outbound MCP client guard plus inbound `FastPathMCPServer` (`stdio` & `POST /api/mcp/rpc`) for external harnesses.
  - `backend/cli.py` & `./fastpath` — Agent- and pipeline-friendly CLI (`--json` / NDJSON batch scoring, schema dump, risk checks, MCP serve).
  - `backend/api/` — FastAPI routes (`/api/extensions`, `/api/schemas`, `/api/analysis/batch`, `/api/visualizations/overlay`, `/api/mcp/rpc`) and YAML strategy sanitization/export.
- `frontend/` — TypeScript + React + Vite + Tailwind CSS v4 + Zod intraday workstation (`Vitest` + Testing Library).
  - `frontend/src/types/contracts.ts` — 1:1 Zod `.strict()` schemas aligned with `backend/core/schemas.py`.
- `strategies/presets/` — Portable YAML strategy definitions and account risk profile presets.
- `.agents/` — Scoped governance rules, reusable skills (`add-provider-adapter`, `add-ml-or-data-extension`), and `.agents/mcp_config.json.example`.

## Non-Negotiable Architectural Invariants

1. **Strict Human-in-the-Loop (HITL) Non-Execution:**
   - The application MUST NEVER submit, route, or execute live market/limit orders.
   - `BrokerAdapter`, `ExtensionRegistry` plugins, `FastPathMCPServer`, and `MCPClientManager` are strictly restricted to read-only inspection, scoring/visualization, and staging unsigned, non-executing order ticket drafts (`execution_mode="NON_EXECUTING_DRAFT"`, `auto_execute=False`, `hitl_locked=True`).
   - Any method named `place_order`, `submit_order`, `execute_order`, `send_live_order`, `auto_trade`, or `market_order_live` is hard-blocked at class definition time and by CI AST tests.
2. **Swappable AI Gateway (LiteLLM):**
   - All LLM calls route through `backend/ai/gateway.py` supporting `gemini`, `anthropic`, `openai`, `openrouter`, `ollama`, and `mock`.
   - Raw API keys are NEVER stored in config files, databases, or strategy bundles—reference environment variable names only (`api_key_env_var`).
3. **Capability-Aware Provider Adapters:**
   - Every broker and charting adapter exposes an explicit `CapabilitiesManifest` (`can_stream_quotes`, `can_receive_webhooks`, `can_read_positions`, `can_draft_orders`, `supports_mcp`). Unsupported actions raise `CapabilityUnsupportedError` and degrade gracefully in the UI.
4. **Decoupled, Sanitized YAML Strategies:**
   - `StrategyDefinition` (signal filters + LLM rubric) is strictly separate from `AccountRiskProfile` (`personal_compounding` vs. `prop_firm_guardrails`).
   - Strategy exports MUST pass through `backend/api/sanitizer.py` to strip credentials, tokens, account IDs, balances, and high-water marks.

## Verification Gate

Run the full verification suite from the repository root before declaring any task complete:

```bash
make verify
```

`make verify` runs:
1. `ruff check backend`
2. `mypy --config-file backend/pyproject.toml backend` (`--strict`)
3. `pytest -c backend/pyproject.toml -v backend/tests`
4. `npm --prefix frontend run typecheck` (`tsc --noEmit`)
5. `npm --prefix frontend test` (`vitest run`)

## Coding Conventions

- **Python 3.12+:** Use absolute imports (`from backend.core.schemas import ...`), full type annotations (`mypy --strict`), `ruff` formatting/linting, and Pydantic v2 models with `ConfigDict(extra="forbid")`.
- **TypeScript:** Strict mode (`strict: true`, `noUnusedLocals: true`), validate external/API payloads with Zod schemas from `frontend/src/types/contracts.ts`, and keep every interactive element accessible with unique `id` attributes.
