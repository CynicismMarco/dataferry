from __future__ import annotations

import pytest
from sqlalchemy.exc import SQLAlchemyError

from dataferry.config import DataFerryConfig
from dataferry.db.registry import DatabaseRegistry
from dataferry.errors import SourceNotFound, TableNotAllowed, TableNotFound


def test_ping_and_dialect(registry: DatabaseRegistry) -> None:
    registry.ping("demo")
    assert registry.dialect("demo") == "sqlite"


def test_unknown_source(registry: DatabaseRegistry) -> None:
    with pytest.raises(SourceNotFound):
        registry.ping("missing")


def test_reflects_table(registry: DatabaseRegistry) -> None:
    table = registry.table("demo", "customers")

    assert {column.name for column in table.columns} == {"id", "name", "city", "active"}


def test_respects_table_allow_list(config: DataFerryConfig) -> None:
    config.sources["demo"].allowed_tables = ["orders"]
    registry = DatabaseRegistry(config)
    try:
        with pytest.raises(TableNotAllowed):
            registry.table("demo", "customers")
    finally:
        registry.dispose()


def test_missing_table(registry: DatabaseRegistry) -> None:
    registry.config.sources["demo"].allowed_tables = None
    with pytest.raises(TableNotFound):
        registry.table("demo", "missing_table")


def test_read_only_connection_blocks_writes(registry: DatabaseRegistry) -> None:
    with pytest.raises(SQLAlchemyError):
        with registry.read_only_connection("demo") as connection:
            connection.exec_driver_sql("CREATE TABLE blocked (id INTEGER)")
