from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dataferry.api.app import create_app
from dataferry.config import AuditConfig, DataFerryConfig, ServerConfig, SourceConfig
from dataferry.db.registry import DatabaseRegistry

SCHEMA = """
CREATE TABLE customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL,
    amount NUMERIC NOT NULL,
    created_at TEXT NOT NULL
);
"""

DATA = """
INSERT INTO customers (id, name, city, active) VALUES
    (1, 'Alice', 'HK', 1),
    (2, 'Bob', 'SG', 1),
    (3, 'Cara', 'HK', 0);
INSERT INTO orders (id, customer_id, amount, created_at) VALUES
    (1, 1, 10.5, '2026-01-01'),
    (2, 1, 20.0, '2026-01-02'),
    (3, 2, 5.0, '2026-01-03');
"""


@pytest.fixture
def demo_db(tmp_path: Path) -> Path:
    path = tmp_path / "demo.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(SCHEMA)
        connection.executescript(DATA)
    return path


@pytest.fixture
def config(demo_db: Path, tmp_path: Path) -> DataFerryConfig:
    return DataFerryConfig(
        default_source="demo",
        server=ServerConfig(api_key="test-key", read_only=False),
        audit=AuditConfig(path=tmp_path / "audit.jsonl"),
        sources={
            "demo": SourceConfig(
                url=f"sqlite:///{demo_db.as_posix()}",
                writable=True,
                allowed_tables=["customers", "orders"],
            )
        },
    )


@pytest.fixture
def registry(config: DataFerryConfig):
    instance = DatabaseRegistry(config)
    yield instance
    instance.dispose()


@pytest.fixture
def client(config: DataFerryConfig):
    with TestClient(create_app(config)) as test_client:
        yield test_client
