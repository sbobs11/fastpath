-- FastPath (by Rockson Probabilities) — Supabase PostgreSQL Schema
-- Mirrors backend/db/models.py exactly (safe to run repeatedly with IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS recommendation_cards (
    card_id         VARCHAR(128) PRIMARY KEY,
    created_at_utc  TIMESTAMPTZ NOT NULL,
    symbol          VARCHAR(32) NOT NULL,
    strategy_id     VARCHAR(128) NOT NULL,
    risk_profile_id VARCHAR(128) NOT NULL,
    action_status   VARCHAR(64) NOT NULL,
    payload_json    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_recommendation_cards_created_at_utc ON recommendation_cards (created_at_utc);
CREATE INDEX IF NOT EXISTS ix_recommendation_cards_symbol ON recommendation_cards (symbol);
CREATE INDEX IF NOT EXISTS ix_recommendation_cards_strategy_id ON recommendation_cards (strategy_id);
CREATE INDEX IF NOT EXISTS ix_recommendation_cards_risk_profile_id ON recommendation_cards (risk_profile_id);
CREATE INDEX IF NOT EXISTS ix_recommendation_cards_action_status ON recommendation_cards (action_status);

CREATE TABLE IF NOT EXISTS llm_routes (
    task_type    VARCHAR(32) PRIMARY KEY,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS custom_strategies (
    item_id      VARCHAR(128) PRIMARY KEY,
    kind         VARCHAR(32) NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_custom_strategies_kind ON custom_strategies (kind);

CREATE TABLE IF NOT EXISTS custom_extensions (
    extension_id VARCHAR(128) PRIMARY KEY,
    port         VARCHAR(32) NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_custom_extensions_port ON custom_extensions (port);

CREATE TABLE IF NOT EXISTS rule_profiles (
    profile_id      VARCHAR(128) PRIMARY KEY,
    firm_name       VARCHAR(128) NOT NULL,
    platform_target VARCHAR(64) NOT NULL,
    payload_json    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rule_profiles_firm_name ON rule_profiles (firm_name);
CREATE INDEX IF NOT EXISTS ix_rule_profiles_platform_target ON rule_profiles (platform_target);

CREATE TABLE IF NOT EXISTS accounts (
    account_id           VARCHAR(128) PRIMARY KEY,
    rule_profile_id      VARCHAR(128) NOT NULL,
    account_stage        VARCHAR(64) NOT NULL,
    enabled_for_scanning BOOLEAN NOT NULL,
    priority_rank        INTEGER NOT NULL,
    updated_at_utc       TIMESTAMPTZ NOT NULL,
    payload_json         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_accounts_rule_profile_id ON accounts (rule_profile_id);
CREATE INDEX IF NOT EXISTS ix_accounts_account_stage ON accounts (account_stage);
CREATE INDEX IF NOT EXISTS ix_accounts_enabled_for_scanning ON accounts (enabled_for_scanning);
CREATE INDEX IF NOT EXISTS ix_accounts_priority_rank ON accounts (priority_rank);
CREATE INDEX IF NOT EXISTS ix_accounts_updated_at_utc ON accounts (updated_at_utc);

CREATE TABLE IF NOT EXISTS trade_setups (
    setup_id         VARCHAR(128) PRIMARY KEY,
    proof_id         VARCHAR(128) NOT NULL,
    evaluated_at_utc TIMESTAMPTZ NOT NULL,
    symbol           VARCHAR(32) NOT NULL,
    timeframe        VARCHAR(16) NOT NULL,
    pattern_id       VARCHAR(64) NOT NULL,
    setup_grade      VARCHAR(16) NOT NULL,
    payload_json     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_trade_setups_proof_id ON trade_setups (proof_id);
CREATE INDEX IF NOT EXISTS ix_trade_setups_evaluated_at_utc ON trade_setups (evaluated_at_utc);
CREATE INDEX IF NOT EXISTS ix_trade_setups_symbol ON trade_setups (symbol);
CREATE INDEX IF NOT EXISTS ix_trade_setups_pattern_id ON trade_setups (pattern_id);
CREATE INDEX IF NOT EXISTS ix_trade_setups_setup_grade ON trade_setups (setup_grade);

CREATE TABLE IF NOT EXISTS tailored_order_plans (
    plan_id               VARCHAR(128) PRIMARY KEY,
    setup_id              VARCHAR(128) NOT NULL,
    account_id            VARCHAR(128) NOT NULL,
    routing_decision      VARCHAR(64) NOT NULL,
    recommended_contracts INTEGER NOT NULL,
    payload_json          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_tailored_order_plans_setup_id ON tailored_order_plans (setup_id);
CREATE INDEX IF NOT EXISTS ix_tailored_order_plans_account_id ON tailored_order_plans (account_id);
CREATE INDEX IF NOT EXISTS ix_tailored_order_plans_routing_decision ON tailored_order_plans (routing_decision);

CREATE TABLE IF NOT EXISTS provenance_ledger (
    proof_id       VARCHAR(128) PRIMARY KEY,
    created_at_utc TIMESTAMPTZ NOT NULL,
    symbol         VARCHAR(32) NOT NULL,
    pattern_id     VARCHAR(64) NOT NULL,
    tokens_spent   INTEGER NOT NULL DEFAULT 0,
    payload_json   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_provenance_ledger_created_at_utc ON provenance_ledger (created_at_utc);
CREATE INDEX IF NOT EXISTS ix_provenance_ledger_symbol ON provenance_ledger (symbol);
CREATE INDEX IF NOT EXISTS ix_provenance_ledger_pattern_id ON provenance_ledger (pattern_id);

CREATE TABLE IF NOT EXISTS trade_outcomes (
    outcome_id      VARCHAR(128) PRIMARY KEY,
    recorded_at_utc TIMESTAMPTZ NOT NULL,
    account_id      VARCHAR(128) NOT NULL,
    setup_id        VARCHAR(128) NOT NULL,
    plan_id         VARCHAR(128) NOT NULL,
    proof_id        VARCHAR(128) NOT NULL,
    pattern_id      VARCHAR(64) NOT NULL,
    status          VARCHAR(32) NOT NULL,
    payload_json    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_trade_outcomes_recorded_at_utc ON trade_outcomes (recorded_at_utc);
CREATE INDEX IF NOT EXISTS ix_trade_outcomes_account_id ON trade_outcomes (account_id);
CREATE INDEX IF NOT EXISTS ix_trade_outcomes_setup_id ON trade_outcomes (setup_id);
CREATE INDEX IF NOT EXISTS ix_trade_outcomes_plan_id ON trade_outcomes (plan_id);
CREATE INDEX IF NOT EXISTS ix_trade_outcomes_proof_id ON trade_outcomes (proof_id);
CREATE INDEX IF NOT EXISTS ix_trade_outcomes_pattern_id ON trade_outcomes (pattern_id);
CREATE INDEX IF NOT EXISTS ix_trade_outcomes_status ON trade_outcomes (status);

CREATE TABLE IF NOT EXISTS session_bars (
    bar_key         VARCHAR(160) PRIMARY KEY,
    symbol          VARCHAR(32) NOT NULL,
    timeframe       VARCHAR(16) NOT NULL,
    session_date_et VARCHAR(16) NOT NULL,
    timestamp_utc   TIMESTAMPTZ NOT NULL,
    payload_json    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_session_bars_symbol ON session_bars (symbol);
CREATE INDEX IF NOT EXISTS ix_session_bars_timeframe ON session_bars (timeframe);
CREATE INDEX IF NOT EXISTS ix_session_bars_session_date_et ON session_bars (session_date_et);
CREATE INDEX IF NOT EXISTS ix_session_bars_timestamp_utc ON session_bars (timestamp_utc);

-- Optional Row Level Security (enable when adding Supabase Auth in Phase 2):
-- ALTER TABLE accounts ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE trade_outcomes ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE provenance_ledger ENABLE ROW LEVEL SECURITY;
-- Backend FastAPI connects using the server-side DB URL (never exposed to the browser).
