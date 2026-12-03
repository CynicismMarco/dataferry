from __future__ import annotations

from pathlib import Path

import pytest

from dataferry.config import load_config
from dataferry.errors import ConfigError


def test_resolves_environment_and_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_PASSWORD", "secret")
    monkeypatch.setenv("DATAFERRY_API_KEY", "api-key")
    config_path = tmp_path / "dataferry.yml"
    config_path.write_text(
        """
default_source: demo
server:
  api_key: ${DATAFERRY_API_KEY}
audit:
  path: ./logs/audit.jsonl
sources:
  demo:
    url: sqlite:///./demo.db
    writable: true
""",
        encoding="utf-8",
    )

    config = load_config(config_path)

    assert config.server.api_key == "api-key"
    assert config.sources["demo"].url == f"sqlite:///{(tmp_path / 'demo.db').as_posix()}"
    assert config.audit.path == (tmp_path / "logs" / "audit.jsonl").resolve()


def test_missing_environment_variable_fails(tmp_path: Path) -> None:
    config_path = tmp_path / "dataferry.yml"
    config_path.write_text(
        """
sources:
  demo:
    url: postgresql://user:${MISSING_PASSWORD}@localhost/db
""",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="MISSING_PASSWORD"):
        load_config(config_path)


def test_default_source_is_filled_for_single_source(tmp_path: Path) -> None:
    config_path = tmp_path / "dataferry.yml"
    config_path.write_text(
        """
sources:
  one:
    url: "sqlite:///:memory:"
""",
        encoding="utf-8",
    )

    config = load_config(config_path)

    assert config.default_source == "one"


def test_unknown_default_source_fails(tmp_path: Path) -> None:
    config_path = tmp_path / "dataferry.yml"
    config_path.write_text(
        """
default_source: missing
sources:
  demo:
    url: "sqlite:///:memory:"
""",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="default_source"):
        load_config(config_path)


def test_unknown_field_is_rejected(tmp_path: Path) -> None:
    config_path = tmp_path / "dataferry.yml"
    config_path.write_text(
        """
sources:
  demo:
    url: sqlite:///:memory:
    unexpected: true
""",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError):
        load_config(config_path)


def test_missing_file_fails(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "missing.yml")
