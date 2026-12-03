"""Schema and table metadata helpers."""

from __future__ import annotations

from sqlalchemy import inspect

from ..models import ColumnInfo, TableInfo
from ..security import validate_identifier
from .registry import DatabaseRegistry


def list_schemas(registry: DatabaseRegistry, source: str) -> list[str]:
    return sorted(inspect(registry.engine(source)).get_schema_names())


def list_tables(
    registry: DatabaseRegistry,
    source: str,
    schema: str | None = None,
    include_views: bool = True,
) -> list[str]:
    if schema is not None:
        validate_identifier(schema, "schema")
    inspector = inspect(registry.engine(source))
    names = set(inspector.get_table_names(schema=schema))
    if include_views:
        names.update(inspector.get_view_names(schema=schema))
    source_config = registry.source_config(source)
    if source_config.allowed_tables is not None:
        allowed = {item.lower() for item in source_config.allowed_tables}
        names = {name for name in names if name.lower() in allowed}
    return sorted(names)


def describe_table(
    registry: DatabaseRegistry,
    source: str,
    table: str,
    schema: str | None = None,
) -> TableInfo:
    reflected = registry.table(source, table, schema)
    columns = [
        ColumnInfo(
            name=column.name,
            type=str(column.type),
            nullable=bool(column.nullable),
            primary_key=bool(column.primary_key),
            default=None if column.default is None else str(column.default.arg),
        )
        for column in reflected.columns
    ]
    return TableInfo(schema_name=schema, name=table, columns=columns)
