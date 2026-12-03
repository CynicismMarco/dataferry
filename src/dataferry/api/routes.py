"""REST endpoints for metadata and table data."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from ..db.introspect import describe_table, list_schemas, list_tables
from ..db.query import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    delete_rows,
    fetch_rows,
    insert_rows,
    parse_filter,
)
from ..errors import ReadOnlySource
from ..models import (
    DeleteRequest,
    InsertRequest,
    OperationResponse,
    RowsResponse,
    SourceInfo,
    TableInfo,
)

router = APIRouter()


def require_api_key(request: Request) -> None:
    expected = request.app.state.config.server.api_key
    if not expected:
        return
    provided = request.headers.get("X-API-Key")
    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")


def _ensure_api_writable(request: Request) -> None:
    if request.app.state.config.server.read_only:
        raise ReadOnlySource("The HTTP API is configured as read-only.")


@router.get("/sources", response_model=list[SourceInfo])
def get_sources(request: Request) -> list[SourceInfo]:
    registry = request.app.state.registry
    result = []
    for name in registry.source_names():
        source = registry.source_config(name)
        result.append(
            SourceInfo(
                name=name,
                dialect=registry.dialect(name),
                writable=source.writable,
                allowed_tables=source.allowed_tables,
            )
        )
    return result


@router.get("/sources/{source}/schemas", response_model=list[str])
def get_schemas(source: str, request: Request) -> list[str]:
    return list_schemas(request.app.state.registry, source)


@router.get("/sources/{source}/tables", response_model=list[str])
def get_tables(
    source: str,
    request: Request,
    schema: str | None = None,
    include_views: bool = True,
) -> list[str]:
    return list_tables(
        request.app.state.registry, source, schema=schema, include_views=include_views
    )


@router.get("/sources/{source}/tables/{table}", response_model=TableInfo)
def get_table(
    source: str,
    table: str,
    request: Request,
    schema: str | None = None,
) -> TableInfo:
    return describe_table(request.app.state.registry, source, table, schema=schema)


@router.get("/sources/{source}/tables/{table}/rows", response_model=RowsResponse)
def get_rows(
    source: str,
    table: str,
    request: Request,
    schema: str | None = None,
    columns: str | None = None,
    filter: list[str] | None = Query(default=None),
    order: str | None = None,
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    selected_columns = (
        [item.strip() for item in columns.split(",") if item.strip()] if columns else None
    )
    filters = [parse_filter(item) for item in (filter or [])]
    return fetch_rows(
        request.app.state.registry,
        source,
        table,
        schema=schema,
        columns=selected_columns,
        filters=filters,
        order_by=order,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/sources/{source}/tables/{table}/rows",
    response_model=OperationResponse,
    status_code=201,
)
def post_rows(
    source: str,
    table: str,
    payload: InsertRequest,
    request: Request,
    schema: str | None = None,
) -> OperationResponse:
    _ensure_api_writable(request)
    affected = insert_rows(
        request.app.state.registry, source, table, payload.rows, schema=schema
    )
    request.app.state.audit.record(
        {
            "event": "rows_inserted",
            "source": source,
            "table": table,
            "affected": affected,
        }
    )
    return OperationResponse(affected=affected)


@router.delete(
    "/sources/{source}/tables/{table}/rows",
    response_model=OperationResponse,
)
def delete_table_rows(
    source: str,
    table: str,
    payload: DeleteRequest,
    request: Request,
    schema: str | None = None,
) -> OperationResponse:
    _ensure_api_writable(request)
    affected = delete_rows(
        request.app.state.registry, source, table, payload.filters, schema=schema
    )
    request.app.state.audit.record(
        {
            "event": "rows_deleted",
            "source": source,
            "table": table,
            "affected": affected,
        }
    )
    return OperationResponse(affected=affected)
