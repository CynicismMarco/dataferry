"""Identifier validation, allow-lists and read-only SQL guards."""

from __future__ import annotations

import re

import sqlparse
from sqlparse import tokens as sql_tokens

from .config import SourceConfig
from .errors import InvalidIdentifier, QueryError, ReadOnlySource, TableNotAllowed

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_WRITE_KEYWORDS = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "CREATE",
    "DROP",
    "ALTER",
    "TRUNCATE",
    "GRANT",
    "REVOKE",
    "CALL",
    "EXEC",
    "EXECUTE",
    "INTO",
}


def validate_identifier(value: str, label: str = "identifier") -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise InvalidIdentifier(
            f"Invalid {label} '{value}'. Use letters, digits, underscore or dollar sign."
        )
    return value


def ensure_table_allowed(source: SourceConfig, table: str) -> None:
    if source.allowed_tables is None:
        return
    allowed = {item.lower() for item in source.allowed_tables}
    if table.lower() not in allowed:
        raise TableNotAllowed(f"Table '{table}' is not in the allow-list for this source.")


def ensure_writable(source: SourceConfig) -> None:
    if not source.writable:
        raise ReadOnlySource("This data source is read-only.")


def ensure_read_only_sql(sql: str) -> str:
    statements = [statement for statement in sqlparse.parse(sql) if str(statement).strip()]
    if len(statements) != 1:
        raise QueryError("Only one SQL statement is allowed.")
    statement = statements[0]
    normalized = sqlparse.format(str(statement), strip_comments=True).strip()
    if not normalized.lower().startswith(("select", "with")):
        raise QueryError("Only SELECT or WITH queries are allowed.")
    if statement.get_type() not in {"SELECT", "UNKNOWN"}:
        raise QueryError("Only read-only SQL statements are allowed.")
    for token in statement.flatten():
        if token.ttype in sql_tokens.Keyword and token.normalized.upper() in _WRITE_KEYWORDS:
            raise QueryError(
                f"Write keyword '{token.normalized.upper()}' is not allowed in read-only queries."
            )
    return normalized
