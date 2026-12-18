.PHONY: verify verify-backend verify-frontend verify-quiet

verify: verify-backend verify-frontend

verify-backend:
	PYTHONPATH=$(CURDIR) backend/.venv/bin/ruff check backend scripts
	PYTHONPATH=$(CURDIR) backend/.venv/bin/mypy --config-file backend/pyproject.toml backend scripts
	PYTHONPATH=$(CURDIR) backend/.venv/bin/python scripts/check_contract_parity.py
	PYTHONPATH=$(CURDIR) backend/.venv/bin/python scripts/gen_futures_fixtures.py --check
	PYTHONPATH=$(CURDIR) backend/.venv/bin/pytest -c backend/pyproject.toml -v backend/tests
	./fastpath extensions list --json > /dev/null
	./fastpath schema dump --model MarketContextPayload --json > /dev/null

verify-frontend:
	npm --prefix frontend run typecheck
	npm --prefix frontend test

verify-quiet:
	PYTHONPATH=$(CURDIR) backend/.venv/bin/ruff check -q backend scripts
	PYTHONPATH=$(CURDIR) backend/.venv/bin/mypy --config-file backend/pyproject.toml --no-error-summary backend scripts
	PYTHONPATH=$(CURDIR) backend/.venv/bin/python scripts/check_contract_parity.py --quiet
	PYTHONPATH=$(CURDIR) backend/.venv/bin/python scripts/gen_futures_fixtures.py --check --quiet
	PYTHONPATH=$(CURDIR) backend/.venv/bin/pytest -c backend/pyproject.toml -q --tb=short --disable-warnings backend/tests
	./fastpath extensions list --json > /dev/null
	./fastpath schema dump --model TradeSetup --json > /dev/null
	npm --prefix frontend run --silent typecheck
	npm --prefix frontend run --silent test -- --reporter=dot
