# FastPath — Multi-Account Futures System Architecture Pack

> [!IMPORTANT]
> **100% Prop-Firm ToS & HITL Safe:** FastPath **never** routes, modifies, or transmits live orders from any local server or cloud host (`hitl_locked = True`, `execution_mode = "NON_EXECUTING_DRAFT"`, `auto_execute = False`). Every `TailoredOrderPlan` is staged exclusively for manual review and entry in TopstepX, Tradovate, NinjaTrader, or untransmitted IBKR Paper (`DU...`, `transmit = False`).

---

## 1. System Context & Deployment Topology (`1 Setup -> N Accounts`)

FastPath keeps **identical domain logic** across two runtime footprints:
- **Local Dev / Replay Mode:** Vite + React SPA talking to local FastAPI (`Python 3.12+`) and local `SQLite` (`:memory:` in `pytest` or local file DB), optionally connecting to local `Ollama` / `vLLM` or local IBKR Paper (`DU...`).
- **Hosted Web Mode:** Static React SPA on **Cloudflare Pages / Vercel**, Python `FastAPI` container on **Fly.io / Railway / Render / Cloud Run**, and **Supabase** providing **PostgreSQL** (`SQLAlchemy 2.0`), **Auth**, and **Realtime** push updates.

```mermaid
flowchart LR
    subgraph Sources["Universal CME Market Inputs"]
        TV["TradingView Bar-Close Webhooks (MNQ / NQ / MES / ES)"]
        DB["Databento CME MDP 3.0 / Replay Fixtures"]
    end

    subgraph SetupLayer["Account-Agnostic Setup Engine (Runs 1x per Bar Close)"]
        SE["SetupEngine (Stage 0 Python + Stage 1 Jev + Stage 2 Bear Critique)"]
        TS["Immutable TradeSetup (No Qty, No Dollar Stop, No Firm Rules)"]
    end

    subgraph EvalLayer["State-Aware Account Evaluator (0 Extra AI Tokens)"]
        AE["AccountEvaluator (1 -> N Deterministic Fan-Out + PortfolioRoutingPolicy)"]
        V1["V1 Active: 1 Account (IBKR Paper or Single Prop Account)"]
        P2["Phase 2: N Simultaneous Accounts (Topstep, MFFU, Bulenox, FTMO)"]
    end

    subgraph Persistence["Persistence & Realtime Bus"]
        PG["Cloud: Supabase PostgreSQL + Auth + Realtime"]
        SQ["Local Dev/Test: SQLite (:memory: or local file)"]
    end

    subgraph Trader["HITL Manual & Untransmitted Handoff"]
        USER["Verdict Watchman UI (Live Watch | Configure) -> Manual Entry / Copy Bracket"]
    end

    TV -->|"POST /api/webhooks/tradingview"| SE
    DB -->|"Closed OHLCV Bars"| SE
    SE --> TS
    TS --> AE
    AE --> V1
    AE --> P2
    V1 --> USER
    P2 --> USER
    AE <-->|"SQLAlchemy 2.0"| PG
    AE <-->|"SQLAlchemy 2.0"| SQ
    PG -.->|"Realtime Plan Push"| USER
```

---

## 2. Short-Circuit Signal Detection & `1 -> N` Deterministic Fan-Out

Signal detection and account execution sizing are **strictly decoupled**. AI inference runs **at most once per closed `MNQ` bar** to produce a single account-agnostic `TradeSetup`. Mapping that `TradeSetup` across `1` account (V1) or `20` simultaneous prop accounts (Phase 2) runs inside `AccountEvaluator` in pure Python (`< 1 ms`, **0 extra AI tokens**).

```mermaid
sequenceDiagram
    autonumber
    participant In as "Bar-Close Input (MNQ / 5m)"
    participant S0 as "Stage 0: SetupEngine Math (< 2ms, 0 tok)"
    participant S1 as "Stage 1: DecisionEngine / Jev 1.14 (< 300ms, 0 out tok)"
    participant S2 as "Stage 2: Bear Critique LLM (< 3s, ~600 tok)"
    participant S3 as "Stage 3: AccountEvaluator (< 1ms, 0 tok)"
    participant DB as "SQLAlchemy Store (Postgres / SQLite)"
    participant UI as "Live Watch UI"

    In->>S0: "OHLCV bars + virtual_clock_utc + StrategyDefinition"
    Note over S0: "Extract ORB/VWAP/Flag, HTF 15m/1h levels, RVOL, ATR, directional geometry (no qty or dollars)"

    alt "Stage 0 Rejects (~85% of bar closes)"
        S0->>DB: "Persist quiet heartbeat proof_id"
        S0-->>UI: "Quiet heartbeat update (0 tokens, no alert)"
    else "Stage 0 Detects Candidate Geometry"
        S0->>S1: "Compact state + parallel Noul/Choice/Score questions"
        alt "Stage 1 Vetoes (wick trap, flat VWAP chop)"
            S1->>DB: "Persist Stage 0 + Stage 1 calibrated p (proof_id)"
            S1-->>UI: "Quietly filtered (Stage 2 skipped, no alert)"
        else "Stage 1 Escalates (>= Grade A)"
            S1->>S2: "Request concise adversarial Bear critique"
            S2-->>S0: "Immutable TradeSetup (entry zone, stop ticks, R targets, grade, bear risks)"
            S0->>S3: "TradeSetup + Active [AccountState, RuleProfile] list + PortfolioRoutingPolicy"
            Note over S3: "Apply drawdown/daily buffers, stage-aware R caps, consistency cap, Micro downshift, anti-correlation rotation queue"
            S3->>DB: "Save TradeSetup + N TailoredOrderPlans + ProvenanceRecord (proof_id)"
            S3-->>UI: "SetupEvaluationEnvelope (1 Verdict Card in V1 | N-Row Matrix in Phase 2)"
            UI->>DB: "On click Proof -> GET /api/proof/{proof_id}"
        end
    end
```

---

## 3. Separated Multi-Account Domain ERD

Root futures symbols (`MNQ`, `NQ`, `MES`, `ES`) are canonical keys—no options lettering exists. Optional quarterly CME delivery codes (`H`/`M`/`U`/`Z` + year, e.g., `MNQH27` for March 2027) live purely as metadata (`front_month_code`) for rollover checks and broker ticket export.

```mermaid
erDiagram
    FUTURES_CONTRACT_SPEC {
        string symbol PK
        string front_month_code
        string micro_pair_symbol
        float tick_size
        float tick_value_usd
        float point_value_usd
        string quote_currency
    }

    RULE_PROFILE {
        string profile_id PK
        string firm_name
        string platform_target
        string account_currency
        string trailing_drawdown_mode
        float max_trailing_drawdown_usd
        float drawdown_lock_equity_usd
        float max_daily_loss_usd
        float profit_target_usd
        float consistency_cap_pct
        int min_contracts
        int max_micro_contracts
        json scaling_tiers_json
        string mandatory_flatten_time_et
        string execution_constraint
    }

    ACCOUNT_STATE {
        string account_id PK
        string rule_profile_id FK
        string label
        string account_stage
        bool enabled_for_scanning
        int priority_rank
        float current_balance_usd
        float high_water_mark_usd
        float distance_to_drawdown_floor_usd
        float remaining_daily_loss_usd
        float remaining_to_target_usd
        float realized_daily_pnl_usd
        float unrealized_open_pnl_usd
    }

    TRADE_SETUP {
        string setup_id PK
        string proof_id FK
        string symbol FK
        string timeframe
        string pattern_id
        string direction
        float entry_zone_low
        float entry_zone_high
        float reference_entry_price
        float structural_stop_price
        float stop_distance_points
        int stop_ticks
        json reference_r_multiples_json
        string setup_grade
        float calibrated_probability
        string regime_tag
        json bear_risks_json
    }

    TAILORED_ORDER_PLAN {
        string plan_id PK
        string setup_id FK
        string account_id FK
        string routing_decision
        float suitability_score
        bool hitl_locked
        string execution_symbol
        int recommended_contracts
        float entry_price
        float stop_loss_price
        float take_profit_price
        float applied_r_multiple
        float dollar_risk_usd
        float pct_of_dd_floor_risked
        string tailoring_rationale
    }

    PROVENANCE_LEDGER {
        string proof_id PK
        json input_ohlcv_bars_json
        text setup_trace
        json account_evaluations_json
        float stage1_calibrated_p
        string stage2_prompt_sha256
        int tokens_spent
    }

    FUTURES_CONTRACT_SPEC ||--o{ TRADE_SETUP : "defines ticks"
    RULE_PROFILE ||--o{ ACCOUNT_STATE : "governs"
    TRADE_SETUP ||--o{ TAILORED_ORDER_PLAN : "fans out 1-to-N"
    ACCOUNT_STATE ||--o{ TAILORED_ORDER_PLAN : "tailors"
    PROVENANCE_LEDGER ||--|| TRADE_SETUP : "audits"
```

---

## 4. Explicit V1 vs. Phase 2 Interface & Stub Boundary

| Component / Contract | Locked In Now (V1 Code & DB Tables) | V1 Single-Account Simplification | Activated in Phase 2 (Zero Refactor) |
| :--- | :--- | :--- | :--- |
| **`TradeSetup`** | Pure, account-agnostic schema (entry zone, structural stop ticks, R multiples, grade, regime tag, Bear risks). Zero qty/dollar/firm fields. | Emits 1 setup per qualified `MNQ` bar close. | Unchanged—1 `TradeSetup` fans out to N accounts. |
| **`RuleProfile` + `AccountState`** | Two-layer separation (`RuleProfile` immutable YAML rules + `AccountState` mutable balance/HWM/stage snapshot). Compatible with legacy `AccountRiskProfile` / `AccountSnapshot`. | `Configure` edits 1 active account (`PAPER_LEARNING` or 1 prop account preset). | CRUD list of N accounts across Topstep, MFFU, Bulenox, FTMO, and personal brokerages. |
| **`AccountEvaluator.evaluate_portfolio(...)`** | Signature always accepts `accounts: Sequence[tuple[RuleProfile, AccountState]]` and returns `SetupEvaluationEnvelope` containing `plans: list[TailoredOrderPlan]`. | Called with `[active_account]` (`len(plans) == 1`); supports `EVAL_NEAR_TARGET` single-account tailoring immediately. | Evaluates `[account_1..account_N]` in parallel with stage-aware R/risk optimizers (`EVAL_FRESH`, `EVAL_NEAR_TARGET`, `FUNDED_NEAR_FLOOR`, `FUNDED_PAYOUT_READY`). |
| **`PortfolioRoutingPolicy`** | Interface passed to `AccountEvaluator` declaring `mode`, `max_correlated_accounts_per_setup`, `max_portfolio_dollar_risk_usd`, and rotation queue hook. | Stubbed with `PortfolioRoutingPolicy(mode="single_active")`. | Enables anti-copy-trade correlation caps + round-robin/priority **Account Rotation Queue** decoupling losing streaks across sequential setups. |
| **Database Tables** | `accounts`, `trade_setups`, `tailored_order_plans` (1-to-N FK), and `provenance_ledger` created in Slice 0 (SQLite + Supabase `postgresql+psycopg`). | `accounts` table holds 1 active row; `tailored_order_plans` holds 1 row per setup. | `accounts` holds N rows; zero DB migration needed to emit N `tailored_order_plans` per `setup_id`. |
| **Verdict Watchman UI** | `Live Watch` renders `TradeSetup` header + chart + Bear note on top, separated from the plan slot below. | Plan slot renders the crisp single-account Verdict footer (`Buy 5 MNQ`, `-60t`, `+120t`). | Plan slot expands cleanly into the side-by-side **Multi-Account Matrix** with per-account Copy Bracket & `SKIP` / `QUEUED` rationales. |

---

## 5. Build-Time Token Efficiency Tooling (Slice 0 Automation)

Beyond runtime `0`-token `1 -> N` fan-out, four small deterministic scripts in Slice 0 keep AI build sessions fast and token-lean:

| Tool / Target | Purpose | Token & Cost Impact |
| :--- | :--- | :--- |
| `scripts/check_contract_parity.py` | Diffs Pydantic JSON Schemas (`backend/core/schemas.py`) against Zod schemas (`frontend/src/types/contracts.ts`) in `< 0.2s`. | Eliminates manual cross-file schema reading across turns. |
| `scripts/gen_futures_fixtures.py` | Generates deterministic 5m `MNQ` / `MES` OHLCV test sessions (ORB breakout, wick trap, wide ATR stop) with exact VWAP/ATR math. | Zero LLM output tokens wasted hand-writing JSON candle arrays. |
| `./fastpath dev scaffold-pattern` | Emits boilerplate detector stub, preset YAML, and `pytest` skeleton for additional setups (`VWAP Reclaim`, `Bull Flag`). | AI tokens spent only on ~25 lines of core pattern logic. |
| `make verify-quiet` | Wraps `ruff`, `mypy --strict`, `pytest -q`, `tsc`, and `vitest` to print only failures + summary lines. | Prevents hundreds of lines of passing test logs from bloating context. |
