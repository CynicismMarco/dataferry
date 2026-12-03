from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from dataferry.config import DataFerryConfig
from dataferry.db.query import (
    delete_rows,
    export_dataframe,
    fetch_rows,
    insert_rows,
    load_dataframe,
    load_file,
    parse_filter,
    query_dataframe,
    read_dataframe,
)
from dataferry.db.registry import DatabaseRegistry
from dataferry.errors import QueryError, ReadOnlySource


def test_fetches_rows_with_total(registry: DatabaseRegistry) -> None:
    result = fetch_rows(registry, "demo", "customers")

    assert result["total"] == 3
    assert len(result["items"]) == 3
    assert result["limit"] == 100
    assert result["offset"] == 0


def test_filters_by_equality(registry: DatabaseRegistry) -> None:
    result = fetch_rows(
        registry, "demo", "customers", filters=[parse_filter("city:eq:HK")]
    )

    assert result["total"] == 2
    assert {item["name"] for item in result["items"]} == {"Alice", "Cara"}


def test_filters_by_in_and_like(registry: DatabaseRegistry) -> None:
    by_id = fetch_rows(
        registry, "demo", "customers", filters=[parse_filter("id:in:1,3")]
    )
    by_name = fetch_rows(
        registry, "demo", "customers", filters=[parse_filter("name:like:A%")]
    )

    assert by_id["total"] == 2
    assert [item["id"] for item in by_name["items"]] == [1]


def test_orders_and_paginates(registry: DatabaseRegistry) -> None:
    result = fetch_rows(
        registry, "demo", "customers", order_by="id:desc", limit=2, offset=1
    )

    assert result["total"] == 3
    assert [item["id"] for item in result["items"]] == [2, 1]


def test_selects_columns(registry: DatabaseRegistry) -> None:
    result = fetch_rows(registry, "demo", "customers", columns=["name"])

    assert result["items"][0].keys() == {"name"}


def test_rejects_unknown_column_and_invalid_limit(registry: DatabaseRegistry) -> None:
    with pytest.raises(QueryError):
        fetch_rows(registry, "demo", "customers", columns=["missing"])
    with pytest.raises(QueryError):
        fetch_rows(registry, "demo", "customers", limit=0)


def test_inserts_and_deletes_rows(registry: DatabaseRegistry) -> None:
    affected = insert_rows(
        registry,
        "demo",
        "customers",
        [{"id": 4, "name": "Dave", "city": "SG", "active": 1}],
    )
    assert affected == 1
    assert fetch_rows(registry, "demo", "customers")["total"] == 4

    deleted = delete_rows(registry, "demo", "customers", {"id": 4})
    assert deleted == 1
    assert fetch_rows(registry, "demo", "customers")["total"] == 3


def test_insert_coerces_string_values(registry: DatabaseRegistry) -> None:
    affected = insert_rows(
        registry,
        "demo",
        "customers",
        [{"id": "5", "name": "Eve", "city": "NY", "active": "1"}],
    )
    assert affected == 1
    result = fetch_rows(registry, "demo", "customers", filters=[parse_filter("id:eq:5")])
    assert result["items"][0]["active"] == 1


def test_rejects_write_to_read_only_source(config: DataFerryConfig) -> None:
    config.sources["demo"].writable = False
    registry = DatabaseRegistry(config)
    try:
        with pytest.raises(ReadOnlySource):
            insert_rows(registry, "demo", "customers", [{"id": 9, "name": "X"}])
    finally:
        registry.dispose()


def test_delete_requires_filters(registry: DatabaseRegistry) -> None:
    with pytest.raises(QueryError):
        delete_rows(registry, "demo", "customers", {})


def test_query_dataframe_and_read_only_guard(registry: DatabaseRegistry) -> None:
    dataframe = query_dataframe(
        registry, "demo", "select id, name from customers order by id"
    )
    assert len(dataframe) == 3

    with pytest.raises(QueryError):
        query_dataframe(registry, "demo", "delete from customers")
    with pytest.raises(QueryError):
        query_dataframe(
            registry,
            "demo",
            "with x as (select 1) delete from customers",
        )


def test_exports_csv_and_json(registry: DatabaseRegistry, tmp_path: Path) -> None:
    dataframe = query_dataframe(registry, "demo", "select id, name from customers")
    csv_path = export_dataframe(dataframe, tmp_path / "out.csv", "csv")
    json_path = export_dataframe(dataframe, tmp_path / "out.json", "json")

    assert csv_path.exists()
    assert json_path.exists()
    assert "Alice" in json_path.read_text(encoding="utf-8")
    assert len(read_dataframe(json_path)) == 3


def test_loads_dataframe_and_file(registry: DatabaseRegistry, tmp_path: Path) -> None:
    dataframe = pd.DataFrame(
        [{"id": 10, "name": "Frank", "city": "NY", "active": 1}]
    )
    assert load_dataframe(registry, "demo", "customers", dataframe) == 1

    csv_path = tmp_path / "more.csv"
    csv_path.write_text(
        "id,name,city,active\n11,Grace,LD,1\n", encoding="utf-8"
    )
    assert load_file(registry, "demo", "customers", csv_path) == 1
    assert fetch_rows(registry, "demo", "customers")["total"] == 5


def test_load_rejects_unknown_columns(registry: DatabaseRegistry) -> None:
    dataframe = pd.DataFrame([{"id": 12, "unknown": "x"}])

    with pytest.raises(QueryError):
        load_dataframe(registry, "demo", "customers", dataframe)
