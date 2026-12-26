# FastPath — Deployment & Local IBKR Paper Setup Guide

This guide connects **Supabase PostgreSQL** (`$0`), **Cloudflare Pages** (`$0`), **Fly.io** (`$0–$3/mo`), **OpenRouter** (pay-as-you-go), and your local **IBKR Paper TWS/Gateway** (`DU...` account, `transmit=False`).

---

## 1. Supabase PostgreSQL (`$0/mo` Free Tier)

1. Create a new project in [Supabase](https://supabase.com/).
2. Open **SQL Editor** and run [`docs/supabase_schema.sql`](supabase_schema.sql) (creates all tables and indexes idempotently).
3. Copy your **Session pooler** or direct PostgreSQL connection string (`postgresql://postgres...:...`).
4. Set it as `FASTPATH_DB_URL` — `backend/db/session.py` automatically normalizes `postgres://` / `postgresql://` to `postgresql+psycopg://`.

> **Security Rule:** Never expose `FASTPATH_DB_URL` or raw API keys to the frontend bundle or commit them to git.

---

## 2. OpenRouter AI Key (Single Key for Stage 1 + Stage 2)

1. Create an [OpenRouter](https://openrouter.ai/) account and generate an API key.
2. Add it to your local shell env and Fly.io secrets as `OPENROUTER_API_KEY`:
   ```bash
   export OPENROUTER_API_KEY="sk-or-..."
   ```

---

## 3. Local IBKR Paper Mode (Simulating a Topstep 50K Environment)

> **Why Local?** IBKR TWS / IB Gateway only listens on `127.0.0.1:7497` (or `4002` for Gateway). Running FastPath locally beside TWS while pointing `FASTPATH_DB_URL` at Supabase gives you live CME bars **and** permanent cloud outcome/proof logging.

1. In IBKR Client Portal, enable **CME Real-Time Non-Professional** futures data (~`$1.25–$5 USD/mo`).
2. Start **TWS Paper Trading** (port `7497`; live ports `7496`/`4001` are permanently blocked by FastPath).
   - *Edit → Global Configuration → API → Settings*: enable **ActiveX and Socket Clients** on port `7497`.
3. Install the optional `ib-async` dependency locally:
   ```bash
   backend/.venv/bin/pip install "ib-async>=1.0.3"
   ```
4. Export environment variables and start the API:
   ```bash
   export FASTPATH_DB_URL="postgresql://..."   # or omit for local SQLite
   export IBKR_ACCOUNT_ID="DU1234567"          # MUST start with DU...
   export IBKR_HOST="127.0.0.1"
   export IBKR_PORT="7497"
   export OPENROUTER_API_KEY="sk-or-..."
   PYTHONPATH=. backend/.venv/bin/uvicorn backend.api.main:app --port 8000
   ```
5. In **Configure**, select **`Topstep 50K Combine`** (`prop_topstep_50k`) to simulate Topstep's `$2,000` EOD trailing drawdown, `$1,000` daily loss pause, 50% consistency cap, and `16:45 ET` flatten rule against your IBKR Paper executions.
6. Every bracket staged via `POST /api/watchman/ibkr/stage-plan` enforces **`transmit=False`** — you must manually review and click **Transmit** inside TWS.

### Cloud-First Option: Minimal Local IBKR Bridge → Fly.io

To keep the web UI, API, AI models, and database in the cloud while pulling real-time CME bars from TWS/Gateway Paper on your PC:

1. *(Recommended)* Set a shared token secret on Fly.io:
   ```bash
   fly secrets set FASTPATH_BRIDGE_TOKEN="your-random-secret"
   ```
2. On your PC (with TWS Paper on port `7497` or IB Gateway Paper on `4002` running):
   ```bash
   export IBKR_ACCOUNT_ID="DU1234567"
   export FASTPATH_BRIDGE_TOKEN="your-random-secret"
   ./fastpath ibkr-bridge --target https://<FLY_APP_NAME>.fly.dev --symbol MNQ --timeframe 5m --port 7497
   ```
3. In **Configure → Market Data & Broker Feed**, select **`IBKR Paper · Local Bridge (Cloud-First)`** to see live heartbeat, masked account ID, and last bar-close timestamp.

---

## 4. Automated Cloud Deployment (Zero-CLI GitHub Actions)

Every push to `main` (or manual **Run workflow** in the GitHub Actions tab) triggers the self-provisioning 4-job pipeline in `.github/workflows/deploy.yml`:

1. **`verify`** — runs `make verify` and builds the production Vite bundle.
2. **`migrate-supabase`** — idempotently applies `docs/supabase_schema.sql` via `scripts/apply_supabase_schema.py` when `SUPABASE_DB_URL` is configured.
3. **`deploy-backend`** — creates the **Fly.io** app if missing, stages `FASTPATH_DB_URL`, `OPENROUTER_API_KEY`, and `FASTPATH_CORS_ORIGINS`, deploys the FastAPI container (`flyctl deploy --remote-only`), and smoke-checks `GET /api/health`.
4. **`deploy-frontend`** — creates the **Cloudflare Pages** project if missing, builds the Vite SPA with `VITE_API_BASE_URL`, and publishes `frontend/dist`.

### Option A — 100% Browser-Only via GitHub Actions (Recommended, Zero Local CLI)

Add these **5 secrets** (and optional variables) in **GitHub → Repo Settings → Secrets and variables → Actions**:

| GitHub Scope | Name | Required | Purpose |
| :--- | :--- | :--- | :--- |
| **Secret** | `SUPABASE_DB_URL` | Yes | Used by `migrate-supabase` and synced to Fly.io as `FASTPATH_DB_URL` |
| **Secret** | `OPENROUTER_API_KEY` | Yes | Synced to Fly.io secrets for Stage 1/2 AI calls |
| **Secret** | `FLY_API_TOKEN` | Yes | Fly.io **Personal/Org token** (from Fly dashboard → Tokens) so first-time app creation works |
| **Secret** | `CLOUDFLARE_API_TOKEN` | Yes | Cloudflare API token with **Pages Edit** permission |
| **Secret** | `CLOUDFLARE_ACCOUNT_ID` | Yes | Cloudflare account ID |
| **Variable** | `FLY_APP_NAME` | Optional | Fly.io app name (default: `fastpath-api`) |
| **Variable** | `CLOUDFLARE_PAGES_PROJECT` | Optional | Cloudflare Pages project name (default: `fastpath`) |
| **Variable** | `VITE_API_BASE_URL` | Optional | Public Fly.io API origin (default: `https://<FLY_APP_NAME>.fly.dev`) |
| **Variable** | `FASTPATH_CORS_ORIGINS` | Optional | Allowed browser origins (default: `https://<CLOUDFLARE_PAGES_PROJECT>.pages.dev`) |

Once saved, merge to `main` (or click **Actions → Deploy → Run workflow**). No local CLI installs or commands are required for cloud deployment. *(Local PC setup is only needed when connecting live IBKR Paper TWS/Gateway on `127.0.0.1:7497`.)*

### Option B — One-Command Local Bootstrap CLI

If you prefer running setup from a terminal with `gh auth login` and `flyctl auth login`:

```bash
# Preview actions safely without calling cloud APIs:
./scripts/bootstrap_cloud.sh --dry-run

# Provision Supabase schema, Fly.io app & secrets, Cloudflare Pages project, and GitHub secrets/vars:
./scripts/bootstrap_cloud.sh --trigger-deploy
```

### Option C — Manual Fallback

#### Supabase Schema
```bash
SUPABASE_DB_URL="postgresql://..." PYTHONPATH=. backend/.venv/bin/python scripts/apply_supabase_schema.py
```

#### Fly.io Backend Container (`$0–$3/mo`, `auto_stop_machines`)
```bash
fly launch --no-deploy --copy-config
fly secrets set \
  FASTPATH_DB_URL="postgresql://..." \
  OPENROUTER_API_KEY="sk-or-..." \
  FASTPATH_CORS_ORIGINS="https://fastpath.pages.dev"
fly tokens create deploy -x 87600h
```
Save the token as GitHub repo secret **`FLY_API_TOKEN`**.

#### Cloudflare Pages Frontend (`$0/mo`, Unlimited Bandwidth)
1. Create a Cloudflare Pages project named `fastpath`.
2. Add GitHub repo **Secrets**:
   - `CLOUDFLARE_API_TOKEN` (Pages Edit permission)
   - `CLOUDFLARE_ACCOUNT_ID`
3. Add GitHub repo **Variables**:
   - `VITE_API_BASE_URL` = `https://fastpath-api.fly.dev` (your Fly.io app URL)
   - `FLY_APP_NAME` = `fastpath-api`
   - `CLOUDFLARE_PAGES_PROJECT` = `fastpath`

Once configured, pushing to `main` automatically runs verification, migrates Supabase, deploys both backend and frontend, and verifies `/api/health`.
