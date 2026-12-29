"""Configuration validation: loopback only, local database only, trusted origins."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_defaults_are_loopback_and_local() -> None:
    settings = Settings(env="test")
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert settings.database_url.startswith("postgresql://")
    assert "127.0.0.1" in settings.database_url
    assert settings.allowed_origins == ["http://127.0.0.1:3000"]


def test_public_host_is_refused() -> None:
    with pytest.raises(ValidationError):
        Settings(env="test", host="0.0.0.0")


def test_remote_database_is_refused() -> None:
    with pytest.raises(ValidationError):
        Settings(env="test", database_url="postgresql://user:pass@db.example.com:5432/postgres")


def test_remote_origin_is_refused() -> None:
    with pytest.raises(ValidationError):
        Settings(env="test", allowed_origins=["https://app.example.com"])


def test_origin_with_credentials_or_path_is_refused() -> None:
    with pytest.raises(ValidationError):
        Settings(env="test", allowed_origins=["http://user:pass@127.0.0.1:3000"])
    with pytest.raises(ValidationError):
        Settings(env="test", allowed_origins=["http://127.0.0.1:3000/api"])


def test_unknown_setting_is_refused() -> None:
    with pytest.raises(ValidationError):
        Settings(env="test", unexpected_option="yes")


def test_bad_port_or_pool_timeout_is_refused() -> None:
    with pytest.raises(ValidationError):
        Settings(env="test", port=80)
    with pytest.raises(ValidationError):
        Settings(env="test", db_pool_timeout_seconds=0)


def test_environment_variables_use_the_server_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FF_API_PORT", "8123")
    monkeypatch.setenv("FF_API_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:54322/postgres")
    settings = Settings(env="test")
    assert settings.port == 8123
