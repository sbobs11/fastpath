# FastPath — Future Enhancements Registry & Architectural Seams

This document is the running backlog of capabilities phased past the initial V1 single-account Futures Web MVP (`Live Watch` + `Configure`) so the core experience stays calm, minimal, and fast to ship. Every entry documents the architectural seam preserved today so nothing here is precluded later.

> [!NOTE]
> **Active V1 MVP Boundary:** Slices 0–3 target a single active account (`IBKR Paper` or 1 prop firm account), CME Equity Index root futures (`MNQ`, `NQ`, `MES`, `ES`), native `USD` risk math with an optional `≈ CAD` display toggle, and 100% Human-in-the-Loop (HITL) non-executing manual staging (`hitl_locked = True`).

---

## 0. Phase 2 Flagship (Slice 4): Multi-Account State-Aware Routing, Correlated Risk & Rotation Queue

- **Capability Summary:** Simultaneously map a **single account-agnostic `TradeSetup`** across `N` active prop and personal accounts (`Topstep`, `My Funded Futures`, `Bulenox`, `FTMO`, `IBKR Paper`) without blind copy-trading. Outputs a tailored `TailoredOrderPlan` per account based on lifecycle stage (`EVAL_FRESH`, `EVAL_NEAR_TARGET` consistency-cap protection, `FUNDED_NEAR_FLOOR`, `FUNDED_BUILDING_BUFFER`, `FUNDED_PAYOUT_READY`), enforces portfolio-wide correlated-risk caps (`max_correlated_accounts_per_setup`, `max_portfolio_dollar_risk_usd`), and maintains an **Account Rotation / Priority Queue** to decouple losing streaks across sequential intraday setups.
- **Why Phased After V1:** Validates single-account setup quality, prop YAML guardrails, and calm Verdict Watchman UX first before enabling multi-account matrix CRUD and portfolio rotation rules.
- **Architectural Seam Preserved Now (Locked in Slice 0):** `SetupEngine` emits pure `TradeSetup` (zero qty/dollars/firm rules), `RuleProfile` + `AccountState` are decoupled, `AccountEvaluator.evaluate_portfolio(...)` always accepts `accounts: Sequence[tuple[RuleProfile, AccountState]]` and returns `list[TailoredOrderPlan]`, `PortfolioRoutingPolicy` is passed explicitly (`mode="single_active"` in V1), and the `accounts` / `tailored_order_plans` (1-to-N FK) DB tables ship in Slice 0.

---

## 1. Multi-Timeframe (`HTF`) Key Resistance/Support Callouts & Mini-Charts

- **Capability Summary:** Surface higher-timeframe (`15m`, `30m`, `1h`) swing highs/lows, Prior Day High/Low (`PDH`/`PDL`), and Overnight Globex High/Low (`ONH`/`ONL`)—starting as a quiet 1-line distance callout on the Verdict Card and optionally expanding into compact mini-charts.
- **Why Deferred Post-MVP:** Keeping `Live Watch` to a single `5m` spark-candle strip protects visual clarity while learning core setups.
- **Architectural Seam Preserved Now:** Stage 0 deterministically rolls up `15m`, `30m`, and `1h` structure from a single `1m`/`5m` bar stream into `MultiTimeframeContext`, ready to feed both Jev Stage 1 context and compact UI badges or future mini-charts.

## 2. Shorthand Red-Folder Macro News & Economic Calendar Risk Pill

- **Capability Summary:** Display a minimal, color-coded indicator beside the live `ET` clock for high-impact releases (e.g., `CPI 08:30 ET`, `NFP 08:30 ET`, `FOMC 14:00 ET`), shifting from neutral → amber caution → red blackout lock when inside a prop firm's news window.
- **Why Deferred Post-MVP:** Avoids adding an external economic-calendar feed dependency during initial steel-thread validation.
- **Architectural Seam Preserved Now:** The Stage 0 session gate accepts `ScheduledCatalystWindow[]` and `RuleProfile` declares `news_blackout_minutes`, allowing zero-refactor plug-in of a curated JSON calendar or live feed later.

## 3. Historical Rewind, Bar-by-Bar Playback & Weekend Practice Scrubber

- **Capability Summary:** Add a playback scrubber (`-1 bar`, `1x / 5x / 10x`, `+1 bar`) inside the watch bar so learners can rewind historical sessions and practice pattern recognition on evenings and weekends when CME markets are closed.
- **Why Deferred Post-MVP:** Initial focus is validating live/simulated bar-close alerting and prop guardrails without extra scrubber controls on the primary watch bar.
- **Architectural Seam Preserved Now:** `SetupEngine.evaluate_bar_close(bars, clock_utc, strategy)` accepts `(bars[:t], virtual_clock_utc)` as pure parameters—never calling `datetime.now()` inside pattern or risk logic—so rewind/playback reuses 100% of the Live Watch pipeline unchanged.

## 4. Point-in-Time Zero-Lookahead Backtester & Jev Brier Calibration Suite

- **Capability Summary:** Run multi-day historical replays across classic setups with conservative same-bar stop-before-target tie-breaking, configurable tick slippage, prop-rule drawdown compliance tracking, expectancy (`R`), and Stage 1 Brier probability calibration scoring.
- **Why Deferred Post-MVP:** Meaningful backtesting depends on finalized Stage 0 pattern detectors and `ProvenanceRecord` fixtures first.
- **Architectural Seam Preserved Now:** `BatchEvaluationResponse.brier_score` already exists in `backend/core/schemas.py`, and shared sliding-slice `bars[:t]` design prevents live-vs-backtest drift.

## 5. Session Log, Canadian Bookkeeping CSV & Sanitized Proof Bundle Export

- **Capability Summary:** One-click export of session trade logs and `ProvenanceRecord` audit trails to CSV (including optional date-stamped `USD -> CAD` FX reference rates for Canadian tax bookkeeping) and sanitized portable JSON/YAML proof bundles.
- **Why Deferred Post-MVP:** In-app `History` and `Proof` modals cover immediate learning and review needs.
- **Architectural Seam Preserved Now:** Every scan and outcome persists immutable structured JSON in `provenance_ledger` (`SQLite` / `Supabase PostgreSQL`), and exports route through `backend/api/sanitizer.py` to strip credentials, account numbers, and balances.

## 6. Automatic CME / NYMEX Futures Rollover Cycle Warnings & Volume Crossover Checks

- **Capability Summary:** Automatically flag upcoming contract roll windows—using the deterministic CME Equity Index calendar (`H`/`M`/`U`/`Z`; expiration on the 3rd Friday at `09:30 ET`, institutional roll starting 8 days earlier on the prior Thursday)—to warn beginners away from illiquid expiring months and catch continuous-chart (`MNQ1!`) cost-of-carry price gaps vs. active front-month quotes (`front_month_code = "MNQH27"`). Later upgrade to verify live front- vs. next-month daily volume crossover.
- **Why Deferred Post-MVP:** Pure calendar math is trivial to add as a follow-up warning pill; live volume-crossover detection requires an active market-data API feed.
- **Architectural Seam Preserved Now:** `FuturesContractSpec` keeps clean root symbol (`MNQ`) separate from optional `front_month_code` (`MNQH27`) and roll-rule schedule (`cme_quarterly_equity_index`, `nymex_monthly`), enabling zero-refactor roll banners and webhook contract-mismatch checks.

## 7. Native Multi-Currency Account Base (`CAD` Personal Brokerage Accounts)

- **Capability Summary:** Extend beyond the V1 `USD` sizing + `≈ CAD` display toggle to support personal Canadian brokerage accounts denominated natively in `CAD` (e.g., IBKR Canada trading either `USD` US futures/equities or `CAD` TSX tickers) with full `fx_rate_to_account` budget conversion.
- **Why Deferred Post-MVP:** All CME futures and US futures prop firms settle strictly in `USD`, so keeping prop math in native `USD` avoids unnecessary FX rounding drift during V1.
- **Architectural Seam Preserved Now:** `account_currency`, `quote_currency`, and `fx_rate_to_account` (defaulting to `"USD"` and `1.0`) sit explicitly in the domain ERD and `RuleProfile` / `AccountState` contracts.

## 8. Additional Trading Vehicles — Equities/ETFs, Stock Swing Funnel & Options Translator

- **Capability Summary:** Expand beyond intraday CME index futures to support (a) linear US/TSX equities and ETFs (`point_value_usd = 1.0`), (b) a 20–30 ticker pre-market/EOD Swing Watchlist funnel escalating Top-3 candidates with `days_to_earnings` risk checks, and (c) an `OptionsContractSelector` plugin mapping underlying directional signals into strike/DTE/Delta/IV/bid-ask brackets.
- **Why Deferred Post-MVP:** Focusing Slices 0–3 on 4 linear futures contracts (`MNQ`, `NQ`, `MES`, `ES`) avoids equity earnings calendars, PDT rules, and non-linear options Greeks complexity during early validation.
- **Architectural Seam Preserved Now:** `MarketContextPayload` already carries `asset_class` and `point_value_usd`, allowing equities immediately and non-linear options via a downstream translator plugin without altering `SetupEngine` or `AccountEvaluator`.

## 9. Expanded Alert Channels & Surfaces (Interactive Slack Bot, Mobile PWA, SMS & Native App)

- **Capability Summary:** Graduate from V1 Browser Push + Outbound Slack/Discord Webhook alerts to (a) interactive Slack Block Kit buttons (`[View Proof]`, `[Log Outcome]`, `/fastpath` slash commands), (b) an installable desktop/mobile PWA (`manifest.webmanifest`), (c) optional A2P-10DLC-registered Twilio SMS, and (d) a future Expo/React Native companion app for biometric review and drawdown widgets.
- **Why Deferred Post-MVP:** Browser Push + simple outgoing webhooks deliver \$0 Day-1 phone/desktop alerts without telecom registration or App Store D-U-N-S paperwork.
- **Architectural Seam Preserved Now:** Outbound alerts sit behind a swappable `NotificationChannel` interface, and `frontend/src/types/contracts.ts` (strict Zod schemas) can be imported directly by a future mobile companion.

## 10. Prop-Firm & Brokerage Ecosystem Bridges + AI Rule-Importer

- **Capability Summary:** Add read-only account equity/PnL sync and CSV fill imports for **ProjectX/TopstepX**, **Tradovate**, **Rithmic**, and **FTMO** (staying 100% compliant with prop-firm cloud automation bans), local **IBKR Paper (`DU...`, `transmit=False`)** socket staging, plus a **"Paste Prop Firm FAQ → Validated `RuleProfile` YAML"** converter so users never hand-author firm rule files.
- **Why Deferred Post-MVP:** Fast 10-second manual session updates + declarative YAML presets cover V1 with zero vendor API subscription fees (`$14.50–$100/mo`) or TWS socket setup friction.
- **Architectural Seam Preserved Now:** Capability-aware `BrokerAdapter` manifests (`can_read_positions`, `can_draft_orders`) and strict Pydantic/Zod YAML validation (`RuleProfile`) cleanly decouple manual entry from future read-only sync or IBKR Paper connectors.

## 11. `Jev 1.14` Multimodal Chart-Vision & Bounding-Box (`Box`) Triage

- **Capability Summary:** Feed TradingView chart snapshot images directly into `typesafe/jev-1.14` (or future open-weights multimodal decision models) using visual `Noul`, `Score`, and `Box` primitives (e.g., *"Is price breaking directly into a major multi-hour overhead supply shelf?"*) in `< 300 ms` with `0` generative output tokens.
- **Why Deferred Post-MVP:** Numerical OHLCV + rolled-up HTF structure covers V1 reliability deterministically with zero screenshot pipeline overhead.
- **Architectural Seam Preserved Now:** `MarketContextPayload.chart_snapshot_url` already exists and `DecisionEngine` isolates structured state + optional visual payload behind one port (`JevCloudAdapter`, `LocalOpenDecisionAdapter`, `LiteLLMStructuredFallback`, `OfflineDecisionStub`).

## 12. Visual / Natural-Language "Build-Your-Own Strategy" Composer

- **Capability Summary:** Allow users to compose custom setup rules visually or from plain-English descriptions, compiling down to strictly validated `StrategyDefinition` YAML with an immediate historical replay preview before arming live alerts.
- **Why Deferred Post-MVP:** Mastering 2–3 battle-tested classic intraday setups (`15m ORB`, `VWAP Reclaim`, `Bull Flag`) prevents curve-fitting and keeps the UI calm.
- **Architectural Seam Preserved Now:** Every built-in pattern compiles to portable, sanitized `StrategyDefinition` YAML decoupled from `RuleProfile`.

## 13. Governed "Earned Autonomy" Promotion Gate (Strictly Disabled Under HITL Rules)

- **Capability Summary:** Optional future pathway for automated execution **only** on personal brokerage accounts that permit it (never on prop accounts that prohibit cloud bots), requiring an explicit amendment to `hitl-safety.md` and passing a 4-stage gate:
  1. Walk-forward out-of-sample backtest expectancy net of slippage & max drawdown compliance,
  2. Forward IBKR Paper burn-in (`N >= 30` trades matching backtest tolerances with zero faults),
  3. Cryptographically signed `ApprovedAutomationManifest` pinning `strategy_sha256`, model route, allowed symbols, session hours, and max daily dollar risk, and
  4. Isolated local execution daemon with atomic exchange-side OCO brackets and an instant web/Slack kill switch.
- **Why Deferred Post-MVP:** Explicitly prohibited by current repository HITL governance (`AGENTS.md` and `.agents/rules/hitl-safety.md`) and incompatible with major futures prop-firm cloud-automation bans.
- **Architectural Seam Preserved Now:** Strict AST-enforced separation prevents any live order method from entering the research, pattern, or AI codebase.
