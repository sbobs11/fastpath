#!/usr/bin/env bash
# Idempotent one-command bootstrap for FastPath cloud deployment:
# Supabase PostgreSQL + Fly.io (FastAPI) + Cloudflare Pages (Vite SPA) + GitHub Actions secrets.
set -euo pipefail

DRY_RUN=0
TRIGGER_DEPLOY=0

usage() {
  cat <<'EOF'
Usage: ./scripts/bootstrap_cloud.sh [--dry-run] [--trigger-deploy] [--help]

Environment variables (prompted interactively when omitted and not using --dry-run):
  FLY_APP_NAME          Fly.io app name (default: fastpath-api)
  CF_PAGES_PROJECT      Cloudflare Pages project name (default: fastpath)
  GITHUB_REPO           GitHub owner/repo (auto-detected via gh, fallback: sbobs11/fastpath)
  SUPABASE_DB_URL       Supabase Session Pooler / direct PostgreSQL URL
  OPENROUTER_API_KEY    OpenRouter API key (stored in Fly.io secrets only)
  CLOUDFLARE_ACCOUNT_ID Cloudflare account ID
  CLOUDFLARE_API_TOKEN  Cloudflare API token with Pages Edit permission

Flags:
  --dry-run         Print planned actions without calling cloud APIs or requiring auth.
  --trigger-deploy  Dispatch .github/workflows/deploy.yml on main after configuring secrets.
  -h, --help        Show this help text.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --trigger-deploy)
      TRIGGER_DEPLOY=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown flag: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

FLY_APP_NAME="${FLY_APP_NAME:-fastpath-api}"
CF_PAGES_PROJECT="${CF_PAGES_PROJECT:-fastpath}"
VITE_API_BASE_URL="https://${FLY_APP_NAME}.fly.dev"
CORS_ORIGIN="https://${CF_PAGES_PROJECT}.pages.dev"

if [[ -x "${REPO_ROOT}/backend/.venv/bin/python" ]]; then
  PYTHON_BIN="${REPO_ROOT}/backend/.venv/bin/python"
else
  PYTHON_BIN="python3"
fi

if [[ -z "${GITHUB_REPO:-}" ]]; then
  if command -v gh >/dev/null 2>&1 && [[ "${DRY_RUN}" -eq 0 ]]; then
    GITHUB_REPO="$(gh repo view --json nameWithOwner -q .nameWithOwner 2>/dev/null || echo "sbobs11/fastpath")"
  else
    GITHUB_REPO="sbobs11/fastpath"
  fi
fi

if [[ "${DRY_RUN}" -eq 1 ]]; then
  echo "[dry-run] Repository:             ${GITHUB_REPO}"
  echo "[dry-run] Fly.io app:             ${FLY_APP_NAME} (${VITE_API_BASE_URL})"
  echo "[dry-run] Cloudflare Pages:       ${CF_PAGES_PROJECT} (${CORS_ORIGIN})"
  echo "[dry-run] 1. Check required CLIs (gh, flyctl, npx, ${PYTHON_BIN}) and auth"
  echo "[dry-run] 2. Apply Supabase schema via scripts/apply_supabase_schema.py"
  PYTHONPATH="${REPO_ROOT}" "${PYTHON_BIN}" scripts/apply_supabase_schema.py --dry-run
  echo "[dry-run] 3. Ensure Fly.io app '${FLY_APP_NAME}', set secrets (FASTPATH_DB_URL, OPENROUTER_API_KEY, FASTPATH_CORS_ORIGINS), mint deploy token"
  echo "[dry-run] 4. Ensure Cloudflare Pages project '${CF_PAGES_PROJECT}' (production branch: main)"
  echo "[dry-run] 5. Upload GitHub secrets (SUPABASE_DB_URL, FLY_API_TOKEN, CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID) & vars (VITE_API_BASE_URL, FLY_APP_NAME, CLOUDFLARE_PAGES_PROJECT)"
  if [[ "${TRIGGER_DEPLOY}" -eq 1 ]]; then
    echo "[dry-run] 6. Dispatch GitHub Actions workflow deploy.yml on main"
  else
    echo "[dry-run] 6. Print next command to merge/push main or dispatch deploy.yml"
  fi
  exit 0
fi

require_cmd() {
  local cmd="$1"
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "Missing required CLI '${cmd}'. Install it before running bootstrap_cloud.sh." >&2
    exit 1
  fi
}

require_cmd gh
require_cmd flyctl
require_cmd npx
require_cmd "${PYTHON_BIN}"

echo "Checking CLI authentication..."
gh auth status >/dev/null
flyctl auth whoami >/dev/null

prompt_secret() {
  local var_name="$1"
  local prompt_label="$2"
  local current="${!var_name:-}"
  if [[ -z "${current}" ]]; then
    read -rsp "${prompt_label}: " current
    echo ""
  fi
  if [[ -z "${current}" ]]; then
    echo "Value for ${var_name} cannot be empty." >&2
    exit 1
  fi
  printf -v "${var_name}" '%s' "${current}"
}

prompt_value() {
  local var_name="$1"
  local prompt_label="$2"
  local current="${!var_name:-}"
  if [[ -z "${current}" ]]; then
    read -rp "${prompt_label}: " current
  fi
  if [[ -z "${current}" ]]; then
    echo "Value for ${var_name} cannot be empty." >&2
    exit 1
  fi
  printf -v "${var_name}" '%s' "${current}"
}

prompt_secret SUPABASE_DB_URL "Supabase PostgreSQL URL (Session Pooler)"
prompt_secret OPENROUTER_API_KEY "OpenRouter API key"
prompt_value CLOUDFLARE_ACCOUNT_ID "Cloudflare Account ID"
prompt_secret CLOUDFLARE_API_TOKEN "Cloudflare API token (Pages Edit)"

echo "1/4 Applying Supabase schema..."
SUPABASE_DB_URL="${SUPABASE_DB_URL}" PYTHONPATH="${REPO_ROOT}" "${PYTHON_BIN}" scripts/apply_supabase_schema.py

echo "2/4 Provisioning Fly.io app '${FLY_APP_NAME}' and staging secrets..."
if ! flyctl status --app "${FLY_APP_NAME}" >/dev/null 2>&1; then
  flyctl apps create "${FLY_APP_NAME}"
fi
flyctl secrets set --stage --app "${FLY_APP_NAME}" \
  FASTPATH_DB_URL="${SUPABASE_DB_URL}" \
  OPENROUTER_API_KEY="${OPENROUTER_API_KEY}" \
  FASTPATH_CORS_ORIGINS="${CORS_ORIGIN}" >/dev/null
FLY_API_TOKEN="$(flyctl tokens create deploy --app "${FLY_APP_NAME}" -x 87600h)"

echo "3/4 Ensuring Cloudflare Pages project '${CF_PAGES_PROJECT}' exists..."
CLOUDFLARE_API_TOKEN="${CLOUDFLARE_API_TOKEN}" \
  CLOUDFLARE_ACCOUNT_ID="${CLOUDFLARE_ACCOUNT_ID}" \
  npx --yes wrangler pages project create "${CF_PAGES_PROJECT}" --production-branch=main || true

echo "4/4 Uploading GitHub Actions secrets & variables to ${GITHUB_REPO}..."
printf '%s' "${SUPABASE_DB_URL}" | gh secret set SUPABASE_DB_URL --repo "${GITHUB_REPO}"
printf '%s' "${FLY_API_TOKEN}" | gh secret set FLY_API_TOKEN --repo "${GITHUB_REPO}"
printf '%s' "${CLOUDFLARE_API_TOKEN}" | gh secret set CLOUDFLARE_API_TOKEN --repo "${GITHUB_REPO}"
printf '%s' "${CLOUDFLARE_ACCOUNT_ID}" | gh secret set CLOUDFLARE_ACCOUNT_ID --repo "${GITHUB_REPO}"

gh variable set VITE_API_BASE_URL --repo "${GITHUB_REPO}" --body "${VITE_API_BASE_URL}"
gh variable set FLY_APP_NAME --repo "${GITHUB_REPO}" --body "${FLY_APP_NAME}"
gh variable set CLOUDFLARE_PAGES_PROJECT --repo "${GITHUB_REPO}" --body "${CF_PAGES_PROJECT}"

echo ""
echo "Cloud bootstrap complete for ${GITHUB_REPO}."
echo "  Backend URL:  ${VITE_API_BASE_URL}"
echo "  Frontend URL: ${CORS_ORIGIN}"

if [[ "${TRIGGER_DEPLOY}" -eq 1 ]]; then
  echo "Dispatching deploy.yml on main..."
  gh workflow run deploy.yml --ref main --repo "${GITHUB_REPO}"
else
  echo ""
  echo "Next: merge/push to 'main' (or run):"
  echo "  gh workflow run deploy.yml --ref main --repo ${GITHUB_REPO}"
fi
