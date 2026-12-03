"""YAML configuration with environment-variable interpolation."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .errors import ConfigError

_PLACEHOLDER = re.compile(r"\$\{([^}:]+)(?::([^}]*))?\}")
_SQLITE_URL = re.compile(r"^sqlite(?:\+\w+)?:///(.+)$")


def _resolve_string(value: str) -> str:
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        default = match.group(2)
        env_value = os.environ.get(name)
        if env_value is not None:
            return env_value
        if default is not None:
            return default
        raise ConfigError(f"Environment variable '{name}' is not set and has no default.")

    return _PLACEHOLDER.sub(replace, value)


def _walk(value: Any) -> Any:
    if isinstance(value, str):
        return _resolve_string(value)
    if isinstance(value, dict):
        return {key: _walk(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_walk(item) for item in value]
    return value


class ServerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = Field(default=8080, ge=1, le=65535)
    api_key: str | None = None
    read_only: bool = True
    cors_origins: list[str] = Field(default_factory=list)


class AuditConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    path: Path = Path("logs/audit.jsonl")


class SourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1)
    writable: bool = False
    allowed_tables: list[str] | None = None
    default_schema: str | None = None
    pool_size: int = Field(default=5, ge=1)
    max_overflow: int = Field(default=10, ge=0)
    pool_recycle: int = Field(default=600, ge=0)
    pool_pre_ping: bool = True
    connect_args: dict[str, Any] = Field(default_factory=dict)


class DataFerryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_source: str | None = None
    server: ServerConfig = Field(default_factory=ServerConfig)
    audit: AuditConfig = Field(default_factory=AuditConfig)
    sources: dict[str, SourceConfig]

    @model_validator(mode="after")
    def _validate_default_source(self) -> DataFerryConfig:
        if not self.sources:
            raise ValueError("At least one data source must be configured.")
        if self.default_source is None:
            self.default_source = next(iter(self.sources))
        if self.default_source not in self.sources:
            raise ValueError(
                f"default_source '{self.default_source}' is not present in sources."
            )
        return self

    def source(self, name: str | None = None) -> SourceConfig:
        source_name = name or self.default_source
        if source_name is None or source_name not in self.sources:
            raise ConfigError(f"Unknown data source: {source_name}")
        return self.sources[source_name]

    def source_names(self) -> list[str]:
        return sorted(self.sources)


def _resolve_path(base_dir: Path, value: Path) -> Path:
    return value if value.is_absolute() else (base_dir / value).resolve()


def _resolve_sqlite_url(base_dir: Path, url: str) -> str:
    match = _SQLITE_URL.match(url)
    if not match:
        return url
    raw_path = match.group(1)
    if raw_path in {":memory:", ""} or raw_path.startswith("file:"):
        return url
    path = Path(raw_path)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    return "sqlite:///" + path.as_posix()


def load_config(path: str | Path = "dataferry.yml") -> DataFerryConfig:
    config_path = Path(path).expanduser().resolve()
    if not config_path.is_file():
        raise ConfigError(f"Configuration file not found: {config_path}")

    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Unable to read configuration file: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError("The configuration root must be a mapping.")

    try:
        data = _walk(raw)
    except ConfigError:
        raise
    except Exception as exc:  # pragma: no cover - defensive
        raise ConfigError(f"Unable to resolve configuration values: {exc}") from exc

    try:
        config = DataFerryConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"Invalid configuration:\n{exc}") from exc

    base_dir = config_path.parent
    for source in config.sources.values():
        source.url = _resolve_sqlite_url(base_dir, source.url)
    config.audit.path = _resolve_path(base_dir, config.audit.path)
    return config
