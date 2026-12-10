---
trigger: model_decision
description: Rules for editing StrategyDefinition and AccountRiskProfile YAML schemas and personal vs prop-firm drawdown sizing math.
---

# Strategy & Account Risk Profile Schema Rules

1. **Strict Separation of Signal Logic and Risk Guardrails:**
   - `StrategyDefinition` contains ONLY portable market filters (`QuantitativeFilters`) and AI qualitative evaluation criteria (`QualitativeLLMCriteria`). Never embed equity balances, daily loss caps, or broker credentials inside a strategy file.
   - `AccountRiskProfile` governs sizing and ruin protection (`personal_compounding` vs. `prop_firm_guardrails`).

2. **Position Sizing & Circuit Breaker Math:**
   - `risk_per_trade_budget = account.current_equity_usd * (profile.risk_per_trade_pct / 100.0)`
   - Daily loss remaining buffer: `remaining_daily_loss = profile.max_daily_loss_usd + account.realized_daily_pnl_usd + (account.unrealized_open_pnl_usd if profile.trailing_drawdown_mode == "intraday_unrealized" else 0.0)` (verify non-positive buffer triggers circuit breaker).
   - Prop-firm trailing drawdown (`profile_type == "prop_firm_guardrails"`):
     - `max_trailing_drawdown_usd` MUST be specified and `trailing_drawdown_mode != "none"`.
     - `floor_equity = account.high_water_mark_usd - profile.max_trailing_drawdown_usd`
     - `effective_equity = account.current_equity_usd + (account.unrealized_open_pnl_usd if profile.trailing_drawdown_mode == "intraday_unrealized" else 0.0)`
     - `remaining_trailing_dd = effective_equity - floor_equity`
   - `effective_risk_usd = min(risk_per_trade_budget, max(0.0, remaining_daily_loss), max(0.0, remaining_trailing_dd) if prop else inf)`
   - `per_unit_risk = abs(entry_price - stop_loss_price) * point_value_usd`
   - `recommended_quantity = min(profile.max_contracts_or_shares, math.floor(effective_risk_usd / per_unit_risk))`

3. **Schema Parity:**
   - Any field addition or rename in `backend/core/schemas.py` MUST be mirrored 1:1 in `frontend/src/types/contracts.ts`.
