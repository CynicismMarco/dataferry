"""API request and response models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SourceInfo(BaseModel):
    name: str
    dialect: str
    writable: bool
    allowed_tables: list[str] | None = None


class ColumnInfo(BaseModel):
    name: str
    type: str
    nullable: bool
    primary_key: bool
    default: str | None = None


class TableInfo(BaseModel):
    schema_name: str | None = None
    name: str
    columns: list[ColumnInfo]


class RowsResponse(BaseModel):
    items: list[dict[str, Any]]
    total: int
    limit: int
    offset: int


class InsertRequest(BaseModel):
    rows: list[dict[str, Any]] = Field(min_length=1)


class DeleteRequest(BaseModel):
    filters: dict[str, Any] = Field(min_length=1)


class OperationResponse(BaseModel):
    affected: int
