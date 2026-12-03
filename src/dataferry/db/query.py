"""Query, export and load operations built on SQLAlchemy Core."""

from __future__ import annotations

import math
from base64 import b64encode
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import Table, and_, delete, func, select, text
from sqlalchemy.exc import SQLAlchemyError

from ..errors import DatabaseError, QueryError, TableNotFound
from ..security import (
    ensure_read_only_sql,
    ensure_table_allowed,
    ensure_writable,
    validate_identifier,
)
from .registry import DatabaseRegistry

DEFAULT_LIMIT = 100
MAX_LIMIT = 1_000

_ALLOWED_OPERATORS = {
    "eq",
    "ne",
    "gt",
    "gte",
    "lt",
    "lte",
    "like",
    "in",
    "isnull",
    "notnull",
}


@dataclass(frozen=True)
class Filter:
    column: str
    operator: str = "eq"
    value: Any = None


def parse_filter(expression: str) -> Filter:
    parts = expression.split(":", 2)
    if len(parts) < 2:
        raise QueryError(
            "Filter must use column:operator:value, for example city:eq:HK."
        )
    column = parts[0].strip()
    operator = parts[1].strip().lower()
    if operator not in _ALLOWED_OPERATORS:
        raise QueryError(
            f"Unsupported filter operator '{operator}'. "
            f"Use one of: {', '.join(sorted(_ALLOWED_OPERATORS))}."
        )
    raw_value = parts[2] if len(parts) == 3 else None
    if operator == "in":
        if raw_value is None:
            raise QueryError("The 'in' filter requires a comma-separated value.")
        values = [item.strip() for item in raw_value.split(",") if item.strip()]
        if not values:
            raise QueryError("The 'in' filter requires at least one value.")
        return Filter(column, operator, values)
    if operator in {"isnull", "notnull"}:
        return Filter(column, operator, None)
    if raw_value is None:
        raise QueryError(f"The '{operator}' filter requires a value.")
    return Filter(column, operator, raw_value)


def _column_map(table: Table) -> tuple[dict[str, Any], dict[str, Any]]:
    exact = {column.name: column for column in table.columns}
    lower = {column.name.lower(): column for column in table.columns}
    return exact, lower


def _resolve_column(name: str, table: Table) -> Any:
    validate_identifier(name, "column")
    exact, lower = _column_map(table)
    column = exact.get(name)
    if column is None:
        column = lower.get(name.lower())
    if column is None:
        raise QueryError(f"Unknown column '{name}' for table '{table.name}'.")
    return column


def _coerce(value: Any, column: Any) -> Any:
    if value is None:
        return None
    try:
        python_type = column.type.python_type
    except (AttributeError, NotImplementedError):
        return value
    if python_type is str:
        return str(value)
    if python_type is bool:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}
    if python_type is int:
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise QueryError(
                f"Invalid integer value '{value}' for column '{column.name}'."
            ) from exc
    if python_type is float:
        try:
            return float(value)
        except (TypeError, ValueError) as exc:
            raise QueryError(f"Invalid number value '{value}' for column '{column.name}'.") from exc
    if python_type is Decimal:
        try:
            return Decimal(str(value))
        except Exception as exc:
            raise QueryError(
                f"Invalid decimal value '{value}' for column '{column.name}'."
            ) from exc
    if python_type is datetime:
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise QueryError(
                f"Invalid datetime value '{value}' for column '{column.name}'. "
                "Use ISO-8601."
            ) from exc
    if python_type is date:
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        raw = str(value).strip()
        for pattern in ("%Y-%m-%d", "%Y%m%d"):
            try:
                return datetime.strptime(raw, pattern).date()
            except ValueError:
                continue
        raise QueryError(f"Invalid date value '{value}' for column '{column.name}'.")
    return value


def _conditions(table: Table, filters: list[Filter]) -> list[Any]:
    conditions = []
    for item in filters:
        column = _resolve_column(item.column, table)
        operator = item.operator
        if operator == "isnull":
            conditions.append(column.is_(None))
        elif operator == "notnull":
            conditions.append(column.is_not(None))
        elif operator == "in":
            values = [_coerce(value, column) for value in item.value]
            conditions.append(column.in_(values))
        elif operator == "like":
            conditions.append(column.like(item.value))
        else:
            value = _coerce(item.value, column)
            conditions.append(
                {
                    "eq": column == value,
                    "ne": column != value,
                    "gt": column > value,
                    "gte": column >= value,
                    "lt": column < value,
                    "lte": column <= value,
                }[operator]
            )
    return conditions


def _selected_columns(table: Table, columns: list[str] | None) -> list[Any]:
    if not columns:
        return list(table.columns)
    return [_resolve_column(name, table) for name in columns]


def _order_clauses(table: Table, order_by: str | None) -> list[Any]:
    if not order_by:
        return []
    clauses = []
    for item in order_by.split(","):
        part = item.strip()
        if not part:
            continue
        pieces = part.split(":", 1)
        column = _resolve_column(pieces[0].strip(), table)
        direction = pieces[1].strip().lower() if len(pieces) == 2 else "asc"
        if direction not in {"asc", "desc"}:
            raise QueryError(f"Unsupported order direction '{direction}'.")
        clauses.append(column.asc() if direction == "asc" else column.desc())
    return clauses


def to_jsonable(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return b64encode(value).decode("ascii")
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return value.item()
        except Exception:
            pass
    return value


def fetch_rows(
    registry: DatabaseRegistry,
    source: str,
    table_name: str,
    *,
    schema: str | None = None,
    columns: list[str] | None = None,
    filters: list[Filter] | None = None,
    order_by: str | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> dict[str, Any]:
    if limit < 1 or limit > MAX_LIMIT:
        raise QueryError(f"limit must be between 1 and {MAX_LIMIT}.")
    if offset < 0:
        raise QueryError("offset must not be negative.")
    table = registry.table(source, table_name, schema)
    conditions = _conditions(table, filters or [])
    statement = select(*_selected_columns(table, columns))
    count_statement = select(func.count()).select_from(table)
    if conditions:
        predicate = and_(*conditions)
        statement = statement.where(predicate)
        count_statement = count_statement.where(predicate)
    order_clauses = _order_clauses(table, order_by)
    if not order_clauses:
        order_clauses = [column.asc() for column in table.primary_key.columns]
    if order_clauses:
        statement = statement.order_by(*order_clauses)
    statement = statement.limit(limit).offset(offset)
    try:
        with registry.engine(source).connect() as connection:
            total = connection.execute(count_statement).scalar_one()
            rows = connection.execute(statement).mappings().all()
    except SQLAlchemyError as exc:
        raise DatabaseError(f"Query failed: {exc}") from exc
    return {
        "items": [{key: to_jsonable(value) for key, value in row.items()} for row in rows],
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }


def insert_rows(
    registry: DatabaseRegistry,
    source: str,
    table_name: str,
    rows: list[dict[str, Any]],
    *,
    schema: str | None = None,
) -> int:
    source_config = registry.source_config(source)
    ensure_writable(source_config)
    ensure_table_allowed(source_config, table_name)
    if not rows:
        raise QueryError("At least one row is required.")
    table = registry.table(source, table_name, schema)
    exact, lower = _column_map(table)
    normalized = []
    for row in rows:
        if not isinstance(row, dict) or not row:
            raise QueryError("Every row must be a non-empty object.")
        item = {}
        for key, value in row.items():
            column = exact.get(key)
            if column is None:
                column = lower.get(str(key).lower())
            if column is None:
                raise QueryError(f"Unknown column '{key}' for table '{table_name}'.")
            item[column.name] = _coerce(value, column)
        normalized.append(item)
    try:
        with registry.engine(source).begin() as connection:
            connection.execute(table.insert(), normalized)
    except SQLAlchemyError as exc:
        raise DatabaseError(f"Insert failed: {exc}") from exc
    return len(normalized)


def delete_rows(
    registry: DatabaseRegistry,
    source: str,
    table_name: str,
    filters: dict[str, Any],
    *,
    schema: str | None = None,
) -> int:
    source_config = registry.source_config(source)
    ensure_writable(source_config)
    ensure_table_allowed(source_config, table_name)
    if not filters:
        raise QueryError("Refusing to delete without at least one filter.")
    table = registry.table(source, table_name, schema)
    conditions = []
    for key, value in filters.items():
        column = _resolve_column(key, table)
        conditions.append(column.is_(None) if value is None else column == _coerce(value, column))
    try:
        with registry.engine(source).begin() as connection:
            result = connection.execute(delete(table).where(and_(*conditions)))
            affected = result.rowcount
    except SQLAlchemyError as exc:
        raise DatabaseError(f"Delete failed: {exc}") from exc
    return int(affected)


def query_dataframe(
    registry: DatabaseRegistry,
    source: str,
    sql: str,
    params: dict[str, Any] | None = None,
) -> pd.DataFrame:
    normalized = ensure_read_only_sql(sql)
    try:
        with registry.read_only_connection(source) as connection:
            return pd.read_sql_query(text(normalized), connection, params=params)
    except SQLAlchemyError as exc:
        raise DatabaseError(f"Query failed: {exc}") from exc


def export_dataframe(dataframe: pd.DataFrame, output: str | Path, fmt: str = "csv") -> Path:
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "csv":
        dataframe.to_csv(path, index=False, encoding="utf-8-sig")
    elif fmt == "json":
        path.write_text(
            dataframe.to_json(
                orient="records", force_ascii=False, date_format="iso", indent=2
            ),
            encoding="utf-8",
        )
    else:
        raise QueryError(f"Unsupported export format '{fmt}'. Use csv or json.")
    return path


def read_dataframe(path: str | Path) -> pd.DataFrame:
    input_path = Path(path)
    suffix = input_path.suffix.lower()
    if suffix in {".csv", ".txt"}:
        return pd.read_csv(input_path, encoding="utf-8-sig")
    if suffix == ".json":
        try:
            return pd.read_json(input_path, orient="records")
        except ValueError:
            return pd.read_json(input_path)
    raise QueryError("Unsupported input format. Use CSV or JSON.")


def load_dataframe(
    registry: DatabaseRegistry,
    source: str,
    table_name: str,
    dataframe: pd.DataFrame,
    *,
    schema: str | None = None,
    if_exists: str = "append",
    batch_size: int = 1_000,
) -> int:
    if if_exists not in {"append", "replace", "fail"}:
        raise QueryError("if_exists must be append, replace or fail.")
    if batch_size < 1:
        raise QueryError("batch_size must be greater than zero.")
    source_config = registry.source_config(source)
    ensure_writable(source_config)
    ensure_table_allowed(source_config, table_name)

    existing = None
    try:
        existing = registry.table(source, table_name, schema)
    except TableNotFound:
        # The table will be created by to_sql; nothing to validate against.
        pass
    if existing is not None:
        known = {column.name.lower() for column in existing.columns}
        extra = [column for column in dataframe.columns if str(column).lower() not in known]
        if extra:
            raise QueryError(f"Unknown columns for table '{table_name}': {extra}")
    if dataframe.empty:
        return 0
    dialect = registry.dialect(source)
    method = "multi" if dialect in {"sqlite", "postgresql", "mysql", "gaussdb"} else None
    try:
        dataframe.to_sql(
            table_name,
            con=registry.engine(source),
            schema=schema,
            if_exists=if_exists,
            index=False,
            chunksize=batch_size,
            method=method,
        )
    except (SQLAlchemyError, ValueError) as exc:
        raise DatabaseError(f"Load failed: {exc}") from exc
    if if_exists == "replace":
        registry.clear_table_cache(source, table_name, schema)
    return len(dataframe)


def load_file(
    registry: DatabaseRegistry,
    source: str,
    table_name: str,
    input_path: str | Path,
    *,
    schema: str | None = None,
    if_exists: str = "append",
    batch_size: int = 1_000,
) -> int:
    return load_dataframe(
        registry,
        source,
        table_name,
        read_dataframe(input_path),
        schema=schema,
        if_exists=if_exists,
        batch_size=batch_size,
    )
