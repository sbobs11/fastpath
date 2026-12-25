"""Tests for Slice 6: AI provider status reporting and live/offline connectivity probes."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app


def test_ai_status_lists_all_providers_without_secret_leakage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret_val = "sk-proj-supersecretvalue987654321"
    monkeypatch.setenv("OPENROUTER_API_KEY", secret_val)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    app = create_app(db_url="sqlite:///:memory:")
    client = TestClient(app)

    resp = client.get("/api/providers/ai-status")
    assert resp.status_code == 200
    assert secret_val not in resp.text

    items = resp.json()
    by_id = {item["provider_id"]: item for item in items}
    assert set(by_id.keys()) == {"openrouter", "gemini", "anthropic", "openai", "ollama", "mock"}
    assert by_id["mock"]["status"] == "offline_mock"
    assert by_id["openrouter"]["env_var_present"] is True
    assert by_id["openrouter"]["status"] == "configured_untested"
    assert by_id["gemini"]["env_var_present"] is False
    assert by_id["gemini"]["status"] == "missing_env_var"


def test_ai_probe_mock_missing_env_verified_and_secret_scrubbing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    secret_val = "sk-live-secret-token-ABCDEF123"
    monkeypatch.setenv("OPENROUTER_API_KEY", secret_val)

    app = create_app(db_url="sqlite:///:memory:")
    client = TestClient(app)

    # 1. Mock probe succeeds immediately offline
    mock_resp = client.post("/api/providers/ai-test", json={"provider_id": "mock"})
    assert mock_resp.status_code == 200
    mock_data = mock_resp.json()
    assert mock_data["ok"] is True
    assert mock_data["status"] == "offline_mock"

    # 2. Missing env var reports missing_env_var gracefully
    missing_resp = client.post("/api/providers/ai-test", json={"provider_id": "openai"})
    assert missing_resp.status_code == 200
    missing_data = missing_resp.json()
    assert missing_data["ok"] is False
    assert missing_data["status"] == "missing_env_var"
    assert missing_data["env_var_present"] is False

    # 3. Verified live probe via injected completion_fn updates cached ai-status
    async def _ok_completion(**_kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": '{"ok":true}'}}]}

    app.state.container.gateway._completion_fn = _ok_completion  # noqa: SLF001
    ok_resp = client.post("/api/providers/ai-test", json={"provider_id": "openrouter"})
    assert ok_resp.status_code == 200
    ok_data = ok_resp.json()
    assert ok_data["ok"] is True
    assert ok_data["status"] == "verified"
    assert secret_val not in ok_resp.text

    status_after = {
        item["provider_id"]: item for item in client.get("/api/providers/ai-status").json()
    }
    assert status_after["openrouter"]["status"] == "verified"
    assert status_after["openrouter"]["last_tested_at_utc"] is not None

    # 4. Failing probe scrubs raw API key tokens from error diagnostics
    async def _failing_completion(**_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError(f"Auth rejected Bearer {secret_val} upstream")

    app.state.container.gateway._completion_fn = _failing_completion  # noqa: SLF001
    fail_resp = client.post("/api/providers/ai-test", json={"provider_id": "openrouter"})
    assert fail_resp.status_code == 200
    fail_data = fail_resp.json()
    assert fail_data["ok"] is False
    assert fail_data["status"] == "unreachable"
    assert secret_val not in fail_data["message"]
    assert "[REDACTED]" in fail_data["message"]


def test_ai_probe_rejects_raw_secret_in_api_key_env_var() -> None:
    app = create_app(db_url="sqlite:///:memory:")
    client = TestClient(app)

    resp = client.post(
        "/api/providers/ai-test",
        json={"provider_id": "openrouter", "api_key_env_var": "sk-not-an-env-var"},
    )
    assert resp.status_code == 422
