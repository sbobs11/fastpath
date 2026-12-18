# FastPath (`sbobs11/fastpath`) — Architecture & TDD Vertical-Slice Plan

## Goal Description

Build **FastPath** (by **Rockson Probabilities**) as a calm, minimalist, web-first **human-in-the-loop (HITL) CME intraday futures co-pilot**—initially focused on **`MNQ` / `NQ`** (plus **`MES` / `ES`**)—using a **Verdict Watchman (`Live Watch` | `Configure`)** workflow that runs **account-agnostic setup detection once per bar close (`SetupEngine`)** and **deterministically tailors recommendations across `1` account in V1 or `N` simultaneous prop/personal accounts in Phase 2 (`AccountEvaluator`)**.

> [!IMPORTANT]
> **Active HITL Non-Execution Governance:** In accordance with [`AGENTS.md`](../AGENTS.md) and [`hitl-safety.md`](../.agents/rules/hitl-safety.md), FastPath **never** submits, routes, or transmits live orders from any local server or cloud host (`hitl_locked = True`, `execution_mode = "NON_EXECUTING_DRAFT"`, `auto_execute = False`, IBKR Paper `DU...` `transmit = False`). All plans are copied manually into TopstepX, Tradovate, NinjaTrader, or staged untransmitted into IBKR Paper.

---

## 1. Focused Product Wedge & Core UX Decisions

1. **Primary Persona (V1–Phase 2 Core):** **Disciplined Intraday Futures Trader (Learning & Prop Accounts)** — starting on a single account (`IBKR Paper` or 1 prop evaluation), scaling natively to multiple prop accounts (`Topstep`, `My Funded Futures`, `Bulenox`, `FTMO`) without blind copy-trading.
2. **Primary Instruments:** Clean CME root symbols **`MNQ`** / **`NQ`** (primary focus) and **`MES`** / **`ES`**. Futures do **not** use options lettering (`C`/`P`/strikes); quarterly delivery-month codes (`H`/`M`/`U`/`Z` + year, e.g., `H27` for March 2027) are stored purely as metadata (`front_month_code`) for rollover checks and broker ticket export.
3. **Currency Handling (Canadian Trader Lens):** All CME contracts and US futures prop firms settle strictly in `USD`, so all internal sizing math stays in native **`USD`**. The header/config offers an optional **`USD + ≈ CAD`** display toggle (cached daily `USD/CAD` rate). Native `CAD`-base brokerage sizing (`account_currency = "CAD"`, `fx_rate_to_account`) is preserved as a schema seam for future personal accounts.
4. **Ambient Two-View UX (`Verdict Watchman`):**
   - **`Live Watch`:** Prominent live **`ET` exchange clock** + bar-close countdown, explicit **`Pause` / `Resume Live`** toggle, unmistakable **`MNQ · 5m`** scope badge, serene *Armed & Watching* state, and the minimalist **Verdict Card** triggered only on `>= Grade A` (or `A+`) closes—with token/hash/bar details tucked inside the **`Proof`** modal.
   - **`Configure`:** Dedicated setup page for market scope, granularity (`1m` / `5m` / `15m`), `15m`/`1h` HTF context, alert channels (Browser Push + Outbound Slack/Discord Webhook), AI model routing (env var names only), and declarative prop-firm YAML rule sets.
5. **Cloud + Local Persistence & AI Stack:**
   - **Database:** `SQLAlchemy 2.0` supporting local `SQLite` (`:memory:` / file) for offline dev & `pytest` and **Supabase PostgreSQL** (`postgresql+psycopg`) + Auth + Realtime for hosted web deployment (paired with static SPA hosting on Cloudflare Pages / Vercel and a thin Python FastAPI container).
   - **3-Stage Cost-Aware AI Pipeline:** Stage 0 pure Python (`< 2 ms`, `0` tokens) → Stage 1 **`DecisionEngine`** (`typesafe/jev-1.14` via OpenRouter, local `NeoHorse-Jev-4B`, fast LLM JSON fallback, or offline stub; `< 300 ms`, `0` output tokens) → Stage 2 **Adversarial Bear Critique** (`LiteLLMGateway`, cloud or local `Ollama`/`vLLM`, escalated setups only).

---

## 2. Core Multi-Account Separation & Module Interfaces

Signal detection and execution sizing are **strictly separated** from Slice 0 onward so scaling from 1 account (V1) to N simultaneous prop accounts (Phase 2) requires **zero refactor** to setup detectors, AI prompts, or database tables:

```python
# backend/core/setup_engine.py (Account-Agnostic, Runs 1x per Bar Close)
class SetupEngine(Protocol):
    async def evaluate_bar_close(
        self,
        *,
        bars: Sequence[OHLCVBar],
        clock_utc: datetime,
        strategy: StrategyDefinition,
    ) -> TradeSetup | None:
        """Emit pure TradeSetup (no qty, no dollar stops, no account rules) or None."""

# backend/core/account_evaluator.py (State-Aware 1 -> N Fan-Out, 0 Extra AI Tokens)
class AccountEvaluator(Protocol):
    def evaluate_portfolio(
        self,
        *,
        setup: TradeSetup,
        accounts: Sequence[tuple[RuleProfile, AccountState]],
        routing_policy: PortfolioRoutingPolicy,
    ) -> SetupEvaluationEnvelope:
        """Tailor 1 TradeSetup across [1..N] accounts and emit list[TailoredOrderPlan]."""
```

*(Existing `RiskEngine` sizing and circuit-breaker invariants in [`.agents/rules/strategy-schema.md`](../.agents/rules/strategy-schema.md) remain preserved and reused inside `AccountEvaluator`.)*

### V1 Single-Account vs. Phase 2 Multi-Account Boundary

| Boundary | Locked In Now (Slice 0–1) | V1 Runtime Mode | Phase 2 Activation (Slice 4) |
| :--- | :--- | :--- | :--- |
| **`TradeSetup`** | Frozen Pydantic/Zod model with `entry_zone`, `structural_stop_price`, `stop_distance_points`, `stop_ticks`, `reference_r_multiples`, `setup_grade`, `calibrated_probability`, `regime_tag`, `bear_risks`. | Emits 1 setup per qualified `MNQ` bar close. | Unchanged. |
| **`RuleProfile` + `AccountState`** | Two-layer contract: immutable firm/platform `RuleProfile` YAML + live `AccountState` (`account_stage`, balance, HWM, distance to DD floor, remaining daily allowance, target progress). | 1 active account row (`PAPER_LEARNING` or 1 prop account preset). | N rows spanning Topstep, MFFU, Bulenox, FTMO, and personal accounts. |
| **`PortfolioRoutingPolicy`** | Passed to `AccountEvaluator.evaluate_portfolio(...)` with `mode`, `max_correlated_accounts_per_setup`, `max_portfolio_dollar_risk_usd`, and rotation queue fields. | Stubbed as `PortfolioRoutingPolicy(mode="single_active")`. | Enforces correlated-risk limits + round-robin/priority **Account Rotation Queue** across sequential intraday setups. |
| **`TailoredOrderPlan` & Matrix** | Output is always `list[TailoredOrderPlan]` with `routing_decision` (`EXECUTE_MANUAL | DOWNSIZED | SKIP | QUEUED_NEXT`), `suitability_score`, `applied_r_multiple`, `dollar_risk_usd`, and `pct_of_dd_floor_risked`. | Single Verdict Card renders `plans[0]` cleanly; supports single-account `EVAL_NEAR_TARGET` downsizing immediately. | Verdict Card expands to the side-by-side **Multi-Account Matrix** with per-account Copy Bracket actions. |

---

## 3. TDD-First Vertical-Slice Roadmap

> [!NOTE]
> **Existing Baseline Preserved:** FastAPI app, SQLite ORM, [`RiskEngine`](../backend/core/risk_engine.py), [`ExtensionRegistry`](../backend/extensions/registry.py), MCP server, `./fastpath` CLI, and React/Tailwind v4 scaffold are present at commit `6a6c1b7`. Every slice below begins with **`[TEST-FIRST]`** deterministic tests.

### Slice 0: Token-Saving Tooling & `1 -> N` Schema/DB Envelope
- **Goal:** Eliminate repetitive LLM rework and freeze the `1 -> N` contracts and SQLAlchemy tables once.
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_contract_parity.py`: validates golden `MNQ` / `MES` JSON fixtures and strict Pydantic ↔ Zod parity for `TradeSetup`, `RuleProfile`, `AccountState`, `TailoredOrderPlan`, `SetupEvaluationEnvelope`, and `ProvenanceRecord`.
- **Changes:**
  - #### [NEW] `scripts/check_contract_parity.py`, `scripts/gen_futures_fixtures.py`, & `make verify-quiet`
    - Automated `< 0.2s` Pydantic ↔ Zod schema diff, deterministic 5m `MNQ` / `MES` OHLCV fixture generator (ORB breakout, wick trap, wide ATR stop), and failure-focused verification output.
  - #### [MODIFY] [`schemas.py`](../backend/core/schemas.py), [`contracts.ts`](../frontend/src/types/contracts.ts), [`models.py`](../backend/db/models.py), & [`session.py`](../backend/db/session.py)
    - Add `FuturesContractSpec` (root symbol `"MNQ" | "NQ" | "MES" | "ES"` + optional `front_month_code`), `OHLCVBar`, `TradeSetup`, `RuleProfile`, `AccountState` (`account_stage` enum), `PortfolioRoutingPolicy`, `TailoredOrderPlan`, `SetupEvaluationEnvelope`, `ProvenanceRecord`, and additive compatibility with `AccountRiskProfile` / `AccountSnapshot`.
    - Add ORM tables `accounts`, `trade_setups`, `tailored_order_plans` (1-to-N FK), and `provenance_ledger` with `postgresql+psycopg` Supabase support alongside SQLite.

### Slice 1: Steel-Thread Verdict Watchman (`MNQ` 15m ORB + Single-Account `AccountEvaluator` + `Live Watch | Configure`)
- **Goal:** Ship the complete, usable minimalist web app for **1 active account** (`IBKR Paper` or 1 prop firm preset) with zero AI key required to test.
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_setup_engine_orb.py`: tests exact 15m ORB extraction, RVOL/VWAP confirmation, `15m`/`1h` HTF context rollup, and proves `TradeSetup` contains **zero** contract quantities or dollar-risk fields.
  - `backend/tests/unit/test_account_evaluator_single.py`: tests drawdown floor lock, daily loss breaker, `NQ → MNQ` Micro auto-downshift, `EVAL_NEAR_TARGET` consistency-cap downsizing, and `PortfolioRoutingPolicy(mode="single_active")`.
  - `backend/tests/integration/test_proof_and_yaml_api.py`: tests `POST /api/evaluate-close`, `GET /api/proof/{proof_id}`, and strict YAML prop-rule validation rejecting credential keys.
- **Changes:**
  - #### [NEW] `backend/core/patterns.py`, `backend/core/setup_engine.py`, `backend/core/account_evaluator.py`, & `backend/api/routes/proof.py`
  - #### [NEW] `strategies/presets/prop_topstep_50k.yaml`, `prop_mffu_50k.yaml`, `prop_bulenox_50k.yaml`, `ibkr_paper_learning.yaml`
  - #### [MODIFY] [`App.tsx`](../frontend/src/App.tsx) + [NEW] `LiveWatchView.tsx`, `ConfigureView.tsx`, `ProofModal.tsx`, `HistoryModal.tsx`
    - Matches the approved [`fastpath_verdict_watchman.html`](../docs/ARCHITECTURE.md) design: prominent `ET` clock + countdown, `Pause`/`Resume Live`, clean **`MNQ · 5m`** badge, Armed resting card, single-account Verdict Card, `USD + ≈ CAD` toggle, and YAML prop-rule editor.

### Slice 2: Stage 1 Jev `DecisionEngine` + Stage 2 Bear Critique + Classic Setup Pack + Alerts
- **Goal:** Add sub-300ms contextual triage (`Jev 1.14` / local `NeoHorse-Jev-4B` / Flash fallback), concise adversarial Bear risks, 2 additional classic setups, and Grade-gated notifications.
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_decision_engine_and_short_circuit.py`: proves Stage 1 `Noul` wick-trap veto skips Stage 2 (`call_count == 0`) and records calibrated `p` in `ProvenanceRecord`.
  - `backend/tests/unit/test_notifications.py`: tests Grade filter (`A+` vs. `>= A`) and outbound Slack/Discord webhook payload formatting.
- **Changes:**
  - #### [NEW] `backend/ai/decision_engine.py`, `backend/extensions/notifications.py`, & `./fastpath dev scaffold-pattern`
  - #### [MODIFY] `backend/core/patterns.py` (add `VWAP Reclaim` & `Bull Flag`) and `Configure` AI/alerts controls.

### Slice 3: Local IBKR Paper Adapter (`DU...`, `transmit=False`) & Cloud Supabase Deployment
- **Goal:** Connect V1 learning mode directly to IBKR Paper (untransmitted brackets only) and package the app for Supabase + cloud container hosting.
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_ibkr_paper_adapter.py`: cassette tests enforcing `DU...` paper-only prefix (`HITLViolationError` otherwise), `transmit=False`, and graceful offline fallback.
- **Changes:**
  - #### [NEW] `backend/adapters/ibkr_paper.py`, `backend/Dockerfile`, & Supabase schema/RLS setup doc (`docs/DEPLOY_SUPABASE.md`).

### Slice 4 (Phase 2 Flagship): Multi-Account State-Aware Matrix, Stage Optimizers & Rotation Queue
- **Goal:** Flip from 1 active account to **N simultaneous prop/personal accounts** (`Topstep`, `MFFU`, `Bulenox`, `FTMO`, `IBKR Paper`) with **zero refactor** to `SetupEngine`, `TradeSetup`, or database schema.
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_multi_account_portfolio.py`: evaluates 1 `MNQ` `TradeSetup` across 4 diverse accounts simultaneously, asserting:
    - `EVAL_FRESH` → full `2.0R` capture within DD budget,
    - `EVAL_NEAR_TARGET` → downsized contracts/target respecting consistency cap,
    - `FUNDED_NEAR_FLOOR` → strict min sizing or `SKIP`,
    - `FUNDED_PAYOUT_READY` → variance shield / `SKIP` preserving payout eligibility,
    - `PortfolioRoutingPolicy` enforces `max_correlated_accounts_per_setup` and advances the **Account Rotation Queue** across sequential same-day `MNQ` setups.
- **Changes:**
  - #### [MODIFY] `backend/core/account_evaluator.py`, `ConfigureView.tsx` (multi-account CRUD table), and `LiveWatchView.tsx` (Verdict Card expands to the side-by-side `TailoredOrderPlan` Matrix).

---

## 4. Verification Gate

Every slice exits `0` on the unified root verification gate (`make verify` or token-lean `make verify-quiet`):
1. `ruff check backend`
2. `mypy --config-file backend/pyproject.toml backend` (`--strict`)
3. `python scripts/check_contract_parity.py` (added in Slice 0)
4. `pytest -c backend/pyproject.toml backend/tests` (100% offline golden fixtures & cassettes)
5. `npm --prefix frontend run typecheck && npm --prefix frontend test`

---

## 5. Deferred Capabilities Backlog

All deferred items—including HTF mini-charts, macro news pill, rewind/playback scrubber, zero-lookahead backtester & Brier calibration, CSV/`CAD` bookkeeping export, automatic CME rollover warnings, native `CAD`-base brokerage accounts, equities/options, interactive Slack/PWA/SMS/mobile app, `Jev 1.14` vision, visual strategy composer, and governed autonomy—are tracked with preserved seams in [`docs/FUTURE_ENHANCEMENTS.md`](FUTURE_ENHANCEMENTS.md).
