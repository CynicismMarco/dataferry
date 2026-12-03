from __future__ import annotations

from dataferry.config import DataFerryConfig
from dataferry.db.introspect import describe_table, list_schemas, list_tables
from dataferry.db.registry import DatabaseRegistry


def test_lists_schemas_and_tables(registry: DatabaseRegistry) -> None:
    assert "main" in list_schemas(registry, "demo")
    tables = list_tables(registry, "demo")
    assert "customers" in tables
    assert "orders" in tables


def test_describes_columns(registry: DatabaseRegistry) -> None:
    info = describe_table(registry, "demo", "customers")

    assert info.name == "customers"
    by_name = {column.name: column for column in info.columns}
    assert by_name["id"].primary_key is True
    assert by_name["name"].nullable is False


def test_filters_tables_by_allow_list(config: DataFerryConfig) -> None:
    config.sources["demo"].allowed_tables = ["customers"]
    registry = DatabaseRegistry(config)
    try:
        assert list_tables(registry, "demo") == ["customers"]
    finally:
        registry.dispose()
