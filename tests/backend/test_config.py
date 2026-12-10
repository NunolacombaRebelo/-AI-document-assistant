"""Tests for environment-based configuration (Agent 1-owned core).

Verifies that ``Settings`` loads with safe defaults (so the app starts on a clean machine with no
``.env`` and no credentials) and that environment variables override defaults. No network, no
credentials.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from enterprise_ai_document_assistant.core.config import Settings
from enterprise_ai_document_assistant.providers.factory import ProviderFactory
from enterprise_ai_document_assistant.providers.reranker import NoOpReranker


def test_settings_defaults_start_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("API_PORT", raising=False)
    monkeypatch.delenv("FRONTEND_PORT", raising=False)
    monkeypatch.delenv("API_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    settings = Settings(_env_file=None)

    assert settings.app_env == "development"
    assert settings.log_level == "INFO"
    assert settings.api_port == 8000
    assert settings.frontend_port == 8501
    assert settings.api_base_url == "http://localhost:8000"
    # Phase 0 must start without an OpenAI API key.
    assert settings.openai_api_key is None


def test_settings_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_PORT", "9999")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-a-real-secret")

    settings = Settings(_env_file=None)

    assert settings.api_port == 9999
    assert settings.log_level == "DEBUG"
    assert settings.openai_api_key == "test-key-not-a-real-secret"


def test_settings_ignores_unknown_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    # extra="ignore" means unknown variables do not raise.
    monkeypatch.setenv("SOME_UNRELATED_VAR", "value")
    settings = Settings(_env_file=None)
    assert settings.app_env == "development"


def test_settings_model_config_values() -> None:
    # Sanity check that the model is configured for env-based, case-insensitive settings that
    # ignore unknown variables (so stray env vars do not break startup).
    config = Settings.model_config
    assert config["extra"] == "ignore"
    assert config["case_sensitive"] is False
    assert config["env_file"] == ".env"


def test_public_environment_example_loads_without_model_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    example = Path(__file__).resolve().parents[2] / ".env.example"
    assignments = dict(
        line.split("=", 1)
        for line in example.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    )
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)

    assert assignments.keys() <= {name.upper() for name in Settings.model_fields}
    assert all(not value for name, value in assignments.items() if name.endswith("_API_KEY"))

    settings = Settings(_env_file=example)
    providers = ProviderFactory(settings).create()
    assert settings.api_host == "127.0.0.1"
    assert settings.api_port == 8000
    assert settings.retrieval_mode == "lexical"
    assert providers.llm is None
    assert providers.embedding is None
    assert isinstance(providers.reranker, NoOpReranker)
