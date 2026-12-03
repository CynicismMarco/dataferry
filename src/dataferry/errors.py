"""Domain exceptions with HTTP-friendly status codes."""

from __future__ import annotations


class DataFerryError(Exception):
    """Base error for configuration, query and access failures."""

    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ConfigError(DataFerryError):
    status_code = 400


class SourceNotFound(DataFerryError):
    status_code = 404


class TableNotFound(DataFerryError):
    status_code = 404


class TableNotAllowed(DataFerryError):
    status_code = 403


class ReadOnlySource(DataFerryError):
    status_code = 403


class InvalidIdentifier(DataFerryError):
    status_code = 400


class QueryError(DataFerryError):
    status_code = 400


class DatabaseError(DataFerryError):
    status_code = 500
