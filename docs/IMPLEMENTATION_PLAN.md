# FastPath (`sbobs11/fastpath`) — Architecture & TDD Vertical-Slice Plan

## Goal Description

Refactor the project into **FastPath** (GitHub: `https://github.com/sbobs11/fastpath`, by **Rockson Probabilities**)—an open, web-based + CLI/MCP/Slack **day-trading and swing-trading pattern analysis, risk-math, and human-in-the-loop (HITL) paper/order-staging co-pilot** delivered through **thin, TDD-first vertical slices** that reach a minimally usable, educational IBKR Paper tool as early as possible.

---

## User Review Required

> [!IMPORTANT]
> **Active HITL Non-Execution Preserved (`Slices 0–5`):** In accordance with repository safety governance ([`AGENTS.md`](../AGENTS.md) and [`hitl-safety.md`](../.agents/rules/hitl-safety.md)), all active slices remain **100% HITL Non-Executing** (`hitl_locked = True`, `auto_execute = False`, IBKR Paper `transmit = False` on `DU...` accounts only). The pathway to future automated execution is documented strictly under **Future Considerations (Section 6.4)** and requires an explicit governance rule amendment before any live-order code is ever introduced.

---

## 1. User Personas & Validated Use-Case Matrix

### Core Personas
1. **P1 — The Learning Day Trader ("Alex" · IBKR Paper Educator):** Learning classic price-action patterns and the IBKR ecosystem; wants zero-config pattern detection on real/replayable candles, transparent math, and safe staging into an IBKR Paper (`DU...`) account.
2. **P2 — The Disciplined Intraday / Prop Trader ("Maya" · Fast Triage & Guardrails):** Trades 1–3 repeatable intraday setups (`1m`–`15m`); needs `< 3s` alert triage, adversarial Bear counter-arguments against FOMO, hard daily-loss/trailing-drawdown circuit breakers, and Slack/Web notifications.
3. **P3 — The Part-Time Swing Trader ("Jordan" · Pre-Market / EOD Scanner):** Scans 15–30 daily/4h tickers outside market hours; needs fast watchlist ranking down to the Top-3 setups, earnings/macro risk checks, and multi-day structural brackets.
4. **P4 — The Quant / AI Builder ("Sam" · CLI, Backtest & MCP Tinkerer):** Runs batch historical replays, checks Brier probability calibration, swaps cloud vs. local Ollama/vLLM models, and drives FastPath from scripts or AI coding harnesses.

### Validated Use Cases Against FastPath Slices

| ID | Use Case | Persona | Validated Delivery Slice |
| :--- | :--- | :--- | :--- |
| **UC-1** | Enter a ticker (`SPY` / `MNQ`) with **zero config** and see if a classic pattern (15m ORB) is present on OHLCV bars with exact entry, stop, `2R/3R` targets, and size. | P1, P2 | **Slice 1** |
| **UC-2** | Click **`View Proof & Sources`** (or `./fastpath proof <id>`) as a **separate action** to audit exact input candles, timestamps, formulas, headlines, and model prompts for any result. | P1, P2, P3, P4 | **Slice 1** *(all actions thereafter)* |
| **UC-3** | Pick from a **pre-configured list of classic day/swing patterns** (ORB, VWAP Reclaim, Bull/Bear Flag, Gap-and-Go, Daily 20-EMA Pullback) and see educational detection criteria. | P1, P2, P3 | **Slice 2** |
| **UC-4** | Read live **IBKR Paper (`DU...`)** equity/PnL and stage an **untransmitted (`transmit=False`)** bracket order into TWS / IBKR Gateway for manual review. | P1, P2, P3 | **Slice 2** |
| **UC-5** | Sub-second **System 1 (`DecisionEngine`)** triage gate vetoes noisy/headline-contaminated alerts in `< 500ms` without burning System 2 LLM tokens. | P2, P4 | **Slice 3** |
| **UC-6** | **System 2 (`ReasoningEngine`)** runs an adversarial **Bear Critique** (*top reasons NOT to take this trade*) + Gate 3 Policy Judge before human staging, on **cloud or local (Ollama/vLLM)** models. | P2, P3 | **Slice 3** |
| **UC-7** | Run a **point-in-time historical backtest / bar simulation** of a classic pattern across N days of bars (zero lookahead) to inspect Win Rate, Expectancy (`R`), Max Drawdown, and per-trade proofs. | P1, P2, P4 | **Slice 4** |
| **UC-8** | Rank a **20–30 ticker Swing Watchlist** via System 1 and run multi-analyst (Technical + Macro + Fundamentals/Earnings) Bull vs. Bear debate on the Top-3 candidates. | P3, P4 | **Slice 4** |
| **UC-9** | Receive interactive setup cards in **Slack**, click `[View Proof]` in-thread or `[Stage to IBKR Paper]`, and trigger `/fastpath` slash commands. | P2, P3 | **Slice 5** |
| **UC-10** | Drive pattern detection, risk checks, backtests, and proofs headlessly via `./fastpath --json` CLI or inbound MCP (`./fastpath mcp-serve`). | P4 | **Slice 0–4** |

---

## 2. Key Architectural Decisions Resolved

1. **Cloud + Local/On-Prem AI Supported Immediately (`DecisionEngine` + `ReasoningEngine`):**
   - Supporting both cloud and local right away is *simpler* than retrofitting because both speak HTTP JSON (`api_base` + `api_key_env_var`).
   - **`DecisionEngine` (System 1 — `Noul` / `Choice` / `Score`):** Ships with 4 swappable backends: (a) `JevCloudAdapter` (`api.typesafe.ai/v1/systemone` or OpenRouter `typesafe/jev-1.14`), (b) `LocalOpenDecisionAdapter` (`api_base` pointing to local vLLM/SGLang decision models like `NeoHorse-Jev-4B`), (c) `LiteLLMStructuredDecisionFallback` (cloud Flash/Haiku or local `ollama/...` single-pass JSON schema), and (d) `OfflineQuantDecisionStub` (`< 1ms` zero-network fallback).
   - **`ReasoningEngine` (System 2 — Adversarial Synthesis & Debate):** Wraps [`LiteLLMGateway`](../backend/ai/gateway.py) supporting Gemini, Anthropic, OpenAI, OpenRouter, and local **Ollama / vLLM** endpoints via `api_base`.
2. **Python 3.12+ (Not Rust) for Core Backend:**
   - End-to-end latency is dominated by broker/data I/O and AI inference (`150ms–3,000ms`), whereas Python indicator/risk math runs in `< 1ms` (backed by Rust-powered `pydantic-core` and C/Rust SIMD kernels when using `numpy`/`polars`). Keeping Python preserves instant velocity across IBKR APIs and ML tooling, while [`SubprocessCLIScorerPlugin`](../backend/extensions/scorers.py) / `PyO3` leaves a zero-refactor door open if a future tick-level backtest kernel ever wants Rust.
3. **Separate On-Demand Proof & Provenance Ledger (`ProvenanceRecord`):**
   - Every operation persists an immutable `ProvenanceRecord` (`proof_id`) in SQLite `provenance_ledger` and returns **only** `proof_id` on the primary response payload (keeping primary UI cards fast and uncluttered). Calling `GET /api/proof/{proof_id}` or `./fastpath proof <proof_id>` retrieves the full evidence chain: raw input OHLCV bars & timestamps, indicator calculations, external source URLs/headlines, exact model prompts + SHA-256 hashes, System 1 calibrated probabilities, System 2 Bull/Bear transcript, and [`RiskEngine`](../backend/core/risk_engine.py) step-by-step sizing math.
4. **Shared-Code Point-in-Time Backtesting & Simulation:**
   - Backtesting reuses the **exact** `ClassicPatternDetector` + `quant_context.py` + `RiskEngine` code path over sliding historical slices `bars[:t]` (preventing lookahead bias and live-vs-backtest drift), simulating bracket fills on `bars[t+1:]` with configurable slippage and conservative stop-first tie-breaking when both stop and target touch within the same bar.

---

## 3. System Architecture & Proof Flow (`FastPath`)

```mermaid
flowchart TD
    Inputs["Inputs: Ticker / OHLCV Bars / TradingView Webhook / 20-Ticker Swing List"]
    Patterns["Stage 0 (Deterministic Python): ClassicPatternDetector + QuantContext (ORB, VWAP Reclaim, Flag, Gap-and-Go, 20-EMA Swing)"]
    Sys1["Stage 1 (System 1 DecisionEngine < 500ms): Atomic Nouls + Rubric Score + Anchor Choice (Cloud Jev / Fast LLM / Local vLLM-Ollama)"]
    Sys2["Stage 2 (System 2 ReasoningEngine): Intraday Fast (< 3-5s) OR Swing Deep Multi-Analyst Bull vs Bear Debate"]
    Judge["Stage 3 (System 1 Policy Judge + Deterministic RiskEngine): Bracket Geometry + Position Size + Drawdown Breakers"]
    Surfaces["Outputs: Web Cockpit + IBKR Paper (DU..., transmit=False) + Slack Interactive Card + ./fastpath CLI & MCP"]
    Proof[("Immutable SQLite ProvenanceLedger: Separate GET /api/proof/{proof_id} & ./fastpath proof <id>")]

    Inputs --> Patterns --> Sys1
    Sys1 -->|"Vetoed (< 500ms, 0 Sys2 tokens)"| Surfaces
    Sys1 -->|"Escalated"| Sys2 --> Judge --> Surfaces
    Patterns -.->|"Bars + Formulas"| Proof
    Sys1 -.->|"Questions + Calibrated p"| Proof
    Sys2 -.->|"Role Prompts + Debate"| Proof
    Judge -.->|"Sizing & Policy Audit"| Proof
```

---

## 4. Refactored TDD-First Vertical-Slice Roadmap (Minimally Usable First)

> [!NOTE]
> **Existing Baseline Leveraged:** Baseline FastAPI app, SQLite ORM, [`RiskEngine`](../backend/core/risk_engine.py), [`ExtensionRegistry`](../backend/extensions/registry.py), MCP server, `./fastpath` CLI, and React/Tailwind v4 scaffold are verified passing (`33` backend + `10` frontend tests). Each vertical slice below starts with **`[TEST-FIRST]`** golden-fixture tests and delivers an immediately runnable, user-testable increment.

---

### Slice 0: `FastPath` Contract Envelope & Golden TDD Fixture Corpus
- **Goal:** Freeze additive schemas (`OHLCVBar`, `ProvenanceRecord`, `DecisionQuestion`) so Slices 1–5 require zero breaking DB/contract migrations; commit golden OHLCV + headline fixtures.
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_contract_parity.py`: validates golden JSON fixtures (`intraday_spy_orb_bars.json`, `intraday_mnq_fomc_trap.json`, `swing_nvda_pullback_bars.json`) across both Pydantic v2 and Vitest Zod `.strict()`.
- **Changes:**
  - #### [MODIFY] [`schemas.py`](../backend/core/schemas.py), [`contracts.ts`](../frontend/src/types/contracts.ts) & [`models.py`](../backend/db/models.py)
    - Add `OHLCVBar`, `ClassicPatternId`, `PatternDetectionResult`, `ProvenanceRecord` (`ProvenanceRow` table), `DecisionQuestion` (`Noul`/`Choice`/`Score`), `DecisionBatchResult`, and additive Bear-critique / `proof_id` / `entry_zone` / `setup_grade` fields on [`TradeRecommendationCard`](../backend/core/schemas.py#L256-L280).

---

### Slice 1: Minimally Usable "Steel Thread" (Zero-Config 15m ORB Detector + Deterministic Bracket + Separate Proof Action)
- **Goal:** Fastest path to a genuinely useful, educational tool with **zero configuration clutter**: input **one symbol** (`SPY`, `MNQ`, `NVDA`) → detect **15m Opening Range Breakout** on actual 5m OHLCV bars → output plain-English pattern walkthrough + exact paper bracket (`entry_zone`, structural stop, `2R/3R` targets, share/contract count) + separate **`View Proof & Sources`** retrieval.
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_pattern_orb_and_quant.py`: tests exact 15m ORB high/low extraction, breakout candle confirmation, RVOL/VWAP filter, false-breakout rejection, deterministic bracket geometry, and `ProvenanceRecord` creation.
  - `backend/tests/integration/test_proof_endpoint.py`: asserts primary evaluation returns `proof_id` and `GET /api/proof/{proof_id}` (and `./fastpath proof <proof_id> --json`) returns the exact input bars, timestamps, and formula breakdown.
- **Changes:**
  - #### [NEW] `backend/core/patterns.py` & `backend/core/quant_context.py`
    - Deterministic `detect_orb_15m(bars)` + `finalize_bracket_geometry(...)` (zero LLM math).
  - #### [NEW] `backend/api/routes/proof.py` (`GET /api/proof/{proof_id}`) & `POST /api/quick-scan`
    - Zero-config endpoint (`{"symbol": "SPY"}`) using fixed `orb_breakout` + default \$50k paper guardrails, logging every input bar and formula step to `ProvenanceRow`.
  - #### [MODIFY] `frontend/src/App.tsx` + [NEW] `frontend/src/components/QuickPatternScanner.tsx` & `ProofInspectorModal.tsx`
    - Focused top-of-page **Quick Pattern Scan** bar (`#input-quick-symbol`, `#btn-quick-scan`) + separate **`View Proof & Sources`** (`#btn-view-proof-${card_id}`) drawer/modal.

---

### Slice 2: IBKR Paper Mode (`DU...`, `transmit=False`) + Pre-Configured Classic Pattern Library
- **Goal:** Bring educational pattern detection directly into **IBKR Paper Mode** and expand from 1 fixed pattern to a **5-Pattern Classic Dropdown** (still zero YAML writing required).
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_classic_pattern_catalog.py`: golden-bar positive & negative detection tests for all 5 classic patterns (**15m ORB**, **VWAP Reclaim**, **Bull/Bear Flag Pullback**, **Morning Gap-and-Go**, **Daily 20-EMA Swing Pullback**).
  - `backend/tests/unit/test_ibkr_paper_adapter.py`: recorded IBKR Client Portal / TWS Paper cassette tests enforcing: (a) hard rejection (`HITLViolationError`) if account ID does not start with paper prefix `DU`, (b) `transmit=False` on all staged bracket payloads, and (c) seamless paper-sim fallback when local IBKR Gateway is offline.
- **Changes:**
  - #### [NEW] `backend/adapters/ibkr_paper.py` (`IBKRPaperBrokerAdapter(BrokerAdapter)`)
    - Reads paper `DU...` equity/positions/PnL, fetches intraday/daily bars when connected, and stages **untransmitted** parent+bracket child drafts (`transmit=False`, `execution_mode="NON_EXECUTING_DRAFT"`), recording IBKR contract/conid metadata into `ProvenanceRecord`.
  - #### [MODIFY] `backend/core/patterns.py` & `strategies/presets/*.yaml`
    - Implement detectors + plain-English educational "What to Look For / Classic Traps" cards for all 5 pre-configured patterns.

---

### Slice 3: System 1 (`DecisionEngine`) Triage Gate + System 2 Adversarial Bear Check (Cloud & Local)
- **Goal:** Add fast AI filtering (`< 500ms`) and adversarial **Bull vs. Bear** critique (`< 3–5s` intraday DAG) supporting both **Cloud** (Jev / Gemini / Anthropic / OpenAI / OpenRouter) and **Local** (Ollama / vLLM) endpoints out of the box.
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_decision_engine_and_short_circuit.py`: proves System 1 `Noul` vetoes headline-whipsaw setups with **`ReasoningEngine.call_count == 0`**, tests cloud Jev + local `api_base` + LLM structured fallback, and tests Gate 3 Post-Synthesis Policy Judge vetoing self-contradictory recommendations.
  - `backend/tests/unit/test_intraday_adversarial_dag.py`: proves parallel Technical + Catalyst analysts feed adversarial Bear critique (`top_bear_risks`, `setup_grade`, confidence penalty) and log prompt hashes + probabilities into `ProvenanceRecord`.
- **Changes:**
  - #### [NEW] `backend/ai/decision_engine.py` & `backend/ai/orchestrator.py`
  - #### [MODIFY] [`RecommendationFeed.tsx`](../frontend/src/components/RecommendationFeed.tsx) & [`ModelRoutingPanel.tsx`](../frontend/src/components/ModelRoutingPanel.tsx)
    - Display System 1 gate status/latency badge, **Setup Grade (`A+`..`PASS`)**, and prominent **Adversarial Bear Risks** callout before IBKR Paper staging; allow switching System 1 & System 2 between Cloud and Local (`http://localhost:11434` Ollama / vLLM).

---

### Slice 4: Point-in-Time Bar-Replay Backtester & Swing Watchlist Debate Funnel
- **Goal:** Validate whether classic patterns (and optional System 1 filtering) actually have historical edge, and enable multi-ticker Swing scanning (`15–30` daily candidates → System 1 Top-3 → `swing_deep` Bull vs. Bear debate).
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_backtest_engine.py`: verifies **zero lookahead bias** (mutating future bars `bars[t+1:]` never alters signal detection at `t`), conservative same-bar stop-before-target tie-breaking, slippage deduction, equity/drawdown curve accuracy, Brier score calculation, and per-trade `proof_id` generation.
  - `backend/tests/unit/test_swing_watchlist_funnel.py`: verifies 20-candidate batch ranks via `DecisionEngine` and escalates only Top-3 to `swing_deep` multi-turn debate (including `days_to_earnings <= 5` gap-risk penalty).
- **Changes:**
  - #### [NEW] `backend/core/backtester.py`, `POST /api/backtest/run`, `./fastpath backtest` CLI, and `frontend/src/components/BacktestAndSwingPanel.tsx`

---

### Slice 5: Interactive Slack Co-Pilot Channel, Live Webhooks & Installable PWA
- **Goal:** Meet the trader where they work during the day via **Slack** (and mobile browser PWA) without building premature App Store binaries.
- **`[TEST-FIRST]` Tasks:**
  - `backend/tests/unit/test_slack_channel_adapter.py`: verifies Block Kit payload formatting, signature verification, interactive button handlers (`view_proof` thread reply, `stage_ibkr_paper` strictly enforcing `transmit=False`), and `/fastpath` command parsing.
- **Changes:**
  - #### [NEW] `backend/extensions/channels.py` (`ChannelNotificationPlugin` + `SlackChannelAdapter`) & `POST /api/channels/slack/events`
  - #### [NEW] `frontend/public/manifest.webmanifest` (installable desktop/mobile PWA)

---

## 5. Verification Plan

Every slice must exit `0` on the unified root verification gate before moving to the next slice:
```bash
make verify
```
1. `ruff check backend`
2. `mypy --config-file backend/pyproject.toml backend` (`--strict`)
3. `pytest -c backend/pyproject.toml -v backend/tests` (all offline, deterministic golden fixtures & cassettes; zero live LLM tokens or market-hours dependency)
4. `./fastpath extensions list --json` & `./fastpath schema dump --json`
5. `npm --prefix frontend run typecheck` (`tsc --noEmit`) & `npm --prefix frontend test` (`vitest run`)

---

## 6. Explicit Future Considerations (Scoped Out of MVP Slices, Interface-Ready Now)

1. **Visual / AI "Build-Your-Own Strategy" Composer:**
   - MVP uses the 5 pre-configured classic patterns + portable YAML presets so the UI stays simple and fast. Because patterns compile down to `StrategyDefinition` + composable `PatternRule` predicates, a visual rule-builder (or natural-language → validated YAML composer with immediate Slice 4 backtest preview) drops cleanly on top post-Slice 5.
2. **Additional Charting & Brokerage Connectors:**
   - *Charting/Data:* Built-in TradingView `Lightweight Charts` interactive candlestick canvas fed by Databento, Polygon, or Alpaca WebSockets via [`DataProviderPlugin`](../backend/extensions/base.py#L25-L39).
   - *Brokers:* Alpaca, Schwab, Tradier, and Tradovate/Rithmic behind [`BrokerAdapter`](../backend/adapters/base.py#L51-L72).
3. **Native Mobile Companion App (Expo / React Native):**
   - Defer App Store / Play Store binaries until web workflows stabilize and Organization (D-U-N-S) accounts + Financial Services declarations are ready. When built, scope strictly to a **Companion App** (APNs/FCM push alerts, biometric HITL setup review, drawdown widgets) importing [`contracts.ts`](../frontend/src/types/contracts.ts) directly.
4. **Governed Promotion Gate for Future Automated Execution ("Earned Autonomy"):**
   - Kept **strictly disabled** under current HITL rules. If pursued in a future major release, automation must never allow direct LLM order placement; instead it should require a **4-Stage Promotion Gate**:
     1. *Walk-Forward Out-of-Sample Backtest Gate* (Slice 4 engine verifying positive R-expectancy net of slippage & max DD compliance on unseen windows),
     2. *Live-Market IBKR Paper Burn-In Gate* (`N >= 30` forward paper trades matching backtest slippage/win-rate tolerances with zero circuit-breaker faults),
     3. *Cryptographically Signed Strategy Lock* (`ApprovedAutomationManifest` pinning exact `strategy_sha256`, model route, allowed symbols, market hours, and max daily dollar risk—any drift auto-reverts to HITL), and
     4. *Isolated Execution Daemon + Atomic Exchange-Side OCO Brackets + Instant Slack/Web Kill-Switch* (separate from the FastPath research server so an app crash can never leave an unprotected position).
