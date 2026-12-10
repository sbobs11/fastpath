---
name: add-ml-or-data-extension
description: Step-by-step checklist for plugging custom ML scorers, data providers, visualizations, CLI scripts, or MCP tools into FastPath.
---

# Adding an ML Scorer, Data Provider, or Visualization Extension

FastPath exposes pluggable domain ports (`DataProviderPlugin`, `ModelScorerPlugin`, `VisualizationPlugin`) across four transports (`builtin` / `python_entrypoint`, `http_webhook`, `cli_subprocess`, `mcp`).

## Option A: Native Python Plugin (`python_entrypoint` / `builtin`)

1. **Subclass the Frozen Port (`backend/extensions/base.py`):**
   - Data feeds: subclass `DataProviderPlugin` and return a `MarketContextPayload`.
   - Custom ML models (PyTorch, XGBoost, LightGBM, ONNX, Bayesian): subclass `ModelScorerPlugin` and return a validated `LLMSetupAssessment` (`confidence_score` in `[0.0, 1.0]`).
   - Chart/probability overlays: subclass `VisualizationPlugin` and return `VisualizationOverlayPayload`.
   - Never define forbidden execution methods (`place_order`, `submit_order`, `execute_order`, `send_live_order`, `auto_trade`, `market_order_live`) — `__init_subclass__` enforces this at import time.
2. **Register with `ExtensionRegistry`:**
   - Call `registry.register_model_scorer(...)`, `register_data_provider(...)`, or `register_visualizer(...)`, or publish a Python entry point under group `"rockson.extensions"` in `pyproject.toml`.

## Option B: Zero-Code External HTTP ML Endpoint or Local CLI Script

1. **Conform to the Frozen JSON Contract:**
   - **Input JSON** (`POST` body or `stdin`): `{"market_context": <MarketContextPayload>, "strategy": <StrategyDefinition>}` (inspect exact JSON schemas via `./fastpath schema dump --json` or `GET /api/schemas`).
   - **Output JSON** (HTTP response or `stdout`): validated `LLMSetupAssessment` JSON (`direction`, `entry_price`, `stop_loss_price`, `take_profit_targets`, `confidence_score`, `thesis_summary`, `invalidation_reason`).
2. **Register via API or UI:**
   - `POST /api/extensions/register` (or via the **Extension Registry** panel in the web UI) with `port: "model_scorer"`, `transport: "http_webhook"` (or `"cli_subprocess"`), `endpoint_or_command`, and optional `auth_env_var` (uppercase env var name ONLY — never raw tokens!).
   - CLI subprocesses always execute with `shell=False` via `shlex.split`.

## Option C: Driving FastPath from External Agents & Notebooks

- **CLI Pipes:** `./fastpath evaluate --input setup.json --scorer quant_bayesian_scorer --json` or `./fastpath batch-score --input setups.ndjson --json` (returns calibrated `brier_score` when `realized_outcome` labels are supplied).
- **Inbound MCP Server:** `./fastpath mcp-serve` (`stdio`) or `POST /api/mcp/rpc` (JSON-RPC 2.0) exposes read-only evaluation, risk checks, visualization overlays, and non-executing ticket staging while blocking live order execution.

## Verification

Always run `make verify` from repository root after adding any extension.
