.PHONY: verify verify-backend verify-frontend

verify: verify-backend verify-frontend

verify-backend:
	PYTHONPATH=$(CURDIR) backend/.venv/bin/ruff check backend
	PYTHONPATH=$(CURDIR) backend/.venv/bin/mypy --config-file backend/pyproject.toml backend
	PYTHONPATH=$(CURDIR) backend/.venv/bin/pytest -c backend/pyproject.toml -v backend/tests
	./fastpath extensions list --json > /dev/null
	./fastpath schema dump --model MarketContextPayload --json > /dev/null

verify-frontend:
	npm --prefix frontend run typecheck
	npm --prefix frontend test
