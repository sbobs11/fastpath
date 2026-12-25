"""Slice 8 tests: live OpenRouter catalog, Decisions API probe/engine, and slug migration."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend.ai.decision_engine import DecisionEngine
from backend.ai.gateway import LiteLLMGateway
from backend.api.main import create_app
from backend.core.patterns import detect_orb_15m
from backend.core.schemas import LLMRouteConfig, OHLCVBar
from backend.db.models import LLMRouteRow

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_fixture_bars(name: str) -> list[OHLCVBar]:
    payload = json.loads((_FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return [OHLCVBar.model_validate(item) for item in payload["bars"][:8]]


def test_openrouter_models_endpoint_filters_and_heals_stale_routes(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key-placeholder")
    monkeypatch.delenv("FASTPATH_OFFLINE_CATALOG", raising=False)

    db_url = f"sqlite:///{tmp_path / 'slice8_catalog.db'}"
    app = create_app(db_url=db_url)
    container = app.state.container

    # Seed stale retired triage route before calling catalog endpoint
    container.gateway.update_route(
        LLMRouteConfig(
            task_type="triage",
            provider="openrouter",
            model_id="google/gemini-2.0-flash-lite-001",
            temperature=0.0,
            max_tokens=64,
            api_key_env_var="OPENROUTER_API_KEY",
        )
    )

    def fake_get(url: str, _headers: dict[str, str]) -> dict[str, Any]:
        if "output_modalities=decisions" in url:
            return {
                "data": [
                    {"id": "google/gemini-decision-2", "name": "Google: Gemini Decision 2"},
                    {"id": "typesafe/jev-1.16", "name": "TypeSafe: Jev 1.16"},
                    {"id": "typesafe/jev-1.16:batch", "name": "TypeSafe: Jev 1.16 Batch"},
                ]
            }
        return {
            "data": [
                {
                    "id": "typesafe/jev-1.16",
                    "name": "TypeSafe: Jev 1.16",
                    "architecture": {"output_modalities": ["decisions"]},
                },
                {
                    "id": "anthropic/claude-sonnet-4.6",
                    "name": "Anthropic: Claude Sonnet 4.6",
                    "architecture": {"output_modalities": ["text"]},
                },
                {
                    "id": "google/gemini-3-flash-preview:batch",
                    "name": "Google: Gemini 3 Flash Batch",
                    "architecture": {"output_modalities": ["text"]},
                },
                {
                    "id": "google/gemini-3-flash-preview",
                    "name": "Google: Gemini 3 Flash",
                    "architecture": {"output_modalities": ["text"]},
                },
            ]
        }

    container.gateway._http_json_get = fake_get
    container.gateway._catalog_cache = None

    with TestClient(app) as client:
        resp = client.get("/api/providers/openrouter-models")
        assert resp.status_code == 200
        body = resp.json()

        assert body["source"] == "live_catalog"
        s1_ids = [m["model_id"] for m in body["system1_models"]]
        s2_ids = [m["model_id"] for m in body["system2_models"]]

        # Decisions-only models prioritized and :batch excluded
        assert s1_ids == ["typesafe/jev-1.16", "google/gemini-decision-2"]
        assert all(m["category"] == "system1_decision" for m in body["system1_models"])
        assert "typesafe/jev-1.16" not in s2_ids
        assert "google/gemini-3-flash-preview:batch" not in s2_ids
        assert s2_ids == ["anthropic/claude-sonnet-4.6", "google/gemini-3-flash-preview"]

        # Auto-healed route persisted in memory and SQLite
        assert container.gateway.get_route("triage").model_id == "typesafe/jev-1.16"
        with container.session_factory() as session:
            row = session.get(LLMRouteRow, "triage")
            assert row is not None
            persisted = LLMRouteConfig.model_validate_json(row.payload_json)
            assert persisted.model_id == "typesafe/jev-1.16"


def test_openrouter_probe_verifies_key_s1_decisions_and_s2_llm(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-secret-value-xyz")
    monkeypatch.delenv("FASTPATH_OFFLINE_CATALOG", raising=False)

    db_url = f"sqlite:///{tmp_path / 'slice8_probe.db'}"
    app = create_app(db_url=db_url)
    container = app.state.container

    called_urls: list[str] = []
    completion_models: list[str] = []

    def fake_get(url: str, _headers: dict[str, str]) -> dict[str, Any]:
        called_urls.append(url)
        if url.endswith("/key"):
            return {"data": {"label": "fastpath-prod"}}
        if "output_modalities=decisions" in url:
            return {"data": [{"id": "typesafe/jev-1.16", "name": "TypeSafe: Jev 1.16"}]}
        return {
            "data": [
                {
                    "id": "anthropic/claude-sonnet-4.6",
                    "name": "Anthropic: Claude Sonnet 4.6",
                    "architecture": {"output_modalities": ["text"]},
                }
            ]
        }

    def fake_post(
        url: str,
        payload: dict[str, Any],
        _headers: dict[str, str],
    ) -> dict[str, Any]:
        called_urls.append(url)
        assert payload["model"] == "typesafe/jev-1.16"
        assert payload["questions"]["rvol_ok"]["type"] == "noul"
        return {"answers": {"rvol_ok": {"type": "noul", "noul": 0.94}}}

    async def fake_completion(**kwargs: Any) -> dict[str, Any]:
        completion_models.append(str(kwargs["model"]))
        return {"choices": [{"message": {"content": "ok"}}]}

    container.gateway._http_json_get = fake_get
    container.gateway._http_json_post = fake_post
    container.gateway._completion_fn = fake_completion
    container.gateway._catalog_cache = None

    with TestClient(app) as client:
        ok_resp = client.post(
            "/api/providers/ai-test",
            json={"provider_id": "openrouter", "model_id": None},
        )
        assert ok_resp.status_code == 200
        ok_body = ok_resp.json()
        assert ok_body["ok"] is True
        assert ok_body["status"] == "verified"
        assert "S1 typesafe/jev-1.16" in ok_body["message"]
        assert "S2 anthropic/claude-sonnet-4.6" in ok_body["message"]
        assert any(u.endswith("/key") for u in called_urls)
        assert any(u.endswith("/decisions") for u in called_urls)
        assert completion_models == ["openrouter/anthropic/claude-sonnet-4.6"]

        # Key failure scrubs secret tokens and reports unreachable
        def failing_get(url: str, _headers: dict[str, str]) -> dict[str, Any]:
            raise RuntimeError("HTTP 401 Bearer sk-or-v1-secret-value-xyz unauthorized")

        container.gateway._http_json_get = failing_get
        err_resp = client.post(
            "/api/providers/ai-test",
            json={"provider_id": "openrouter", "model_id": None},
        )
        assert err_resp.status_code == 200
        err_body = err_resp.json()
        assert err_body["ok"] is False
        assert err_body["status"] == "unreachable"
        assert "sk-or-v1-secret-value-xyz" not in err_body["message"]
        assert "[REDACTED]" in err_body["message"]


def test_decision_engine_routes_triage_to_openrouter_decisions_api(
    monkeypatch: Any,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key-placeholder")
    gateway = LiteLLMGateway(
        routes={
            "triage": LLMRouteConfig(
                task_type="triage",
                provider="openrouter",
                model_id="typesafe/jev-1.16",
                temperature=0.0,
                max_tokens=64,
                api_key_env_var="OPENROUTER_API_KEY",
            )
        }
    )

    captured: dict[str, Any] = {}

    def fake_caller(
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
    ) -> dict[str, Any]:
        captured["url"] = url
        captured["payload"] = payload
        captured["headers"] = headers
        return {
            "usage": {"input_tokens": 88, "output_tokens": 0},
            "answers": {
                "q_wick_trap": {"type": "noul", "noul": 0.14},
                "q_trend_aligned": {"type": "noul", "noul": 0.86},
                "q_regime": {
                    "type": "choice",
                    "choice": "trend_expansion",
                    "probabilities": {
                        "trend_expansion": 0.78,
                        "range_chop": 0.10,
                        "high_volatility": 0.12,
                    },
                    "confidence": 0.78,
                },
            },
        }

    engine = DecisionEngine(gateway=gateway, http_caller=fake_caller)
    bars = _load_fixture_bars("mnq_5m_orb_clean")
    orb = detect_orb_15m(bars, symbol="MNQ")

    batch = engine.evaluate_setup_context(
        bars,
        orb,
        symbol="MNQ",
        pattern_id="orb_15m",
    )

    assert captured["url"] == "https://openrouter.ai/api/v1/decisions"
    assert captured["payload"]["model"] == "typesafe/jev-1.16"
    assert set(captured["payload"]["questions"].keys()) == {
        "q_wick_trap",
        "q_trend_aligned",
        "q_regime",
    }
    assert captured["headers"]["Authorization"].startswith("Bearer ")
    assert batch.provider_used == "openrouter:typesafe/jev-1.16"
    assert batch.input_tokens == 88
    by_id = {a.question_id: a for a in batch.answers}
    assert by_id["q_wick_trap"].probability_true == 0.14
    assert by_id["q_trend_aligned"].probability_true == 0.86
    assert by_id["q_regime"].selected_option == "trend_expansion"


def test_startup_migrates_legacy_openrouter_slugs(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'slice8_migration.db'}"
    seed_app = create_app(db_url=db_url)
    with seed_app.state.container.session_factory() as session:
        session.merge(
            LLMRouteRow(
                task_type="triage",
                payload_json=LLMRouteConfig(
                    task_type="triage",
                    provider="openrouter",
                    model_id="google/gemini-2.0-flash-lite-001",
                    temperature=0.0,
                    max_tokens=64,
                    api_key_env_var="OPENROUTER_API_KEY",
                ).model_dump_json(),
            )
        )
        session.merge(
            LLMRouteRow(
                task_type="chart_vision",
                payload_json=LLMRouteConfig(
                    task_type="chart_vision",
                    provider="openrouter",
                    model_id="anthropic/claude-3.5-sonnet",
                    temperature=0.1,
                    max_tokens=1024,
                    api_key_env_var="OPENROUTER_API_KEY",
                ).model_dump_json(),
            )
        )
        session.commit()

    migrated_app = create_app(db_url=db_url)
    triage = migrated_app.state.container.gateway.get_route("triage")
    vision = migrated_app.state.container.gateway.get_route("chart_vision")
    assert triage.model_id == "typesafe/jev-1.16"
    assert vision.model_id == "anthropic/claude-sonnet-4.6"

    with migrated_app.state.container.session_factory() as session:
        t_row = session.get(LLMRouteRow, "triage")
        v_row = session.get(LLMRouteRow, "chart_vision")
        assert t_row is not None
        assert v_row is not None
        assert LLMRouteConfig.model_validate_json(t_row.payload_json).model_id == (
            "typesafe/jev-1.16"
        )
        assert LLMRouteConfig.model_validate_json(v_row.payload_json).model_id == (
            "anthropic/claude-sonnet-4.6"
        )
