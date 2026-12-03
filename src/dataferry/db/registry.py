"""Engine registry and safe table reflection."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from threading import RLock

from sqlalchemy import Connection, Engine, MetaData, Table, create_engine, text
from sqlalchemy.exc import NoSuchTableError, SQLAlchemyError

from ..config import DataFerryConfig, SourceConfig
from ..errors import DatabaseError, SourceNotFound, TableNotFound
from ..security import ensure_table_allowed, validate_identifier


class DatabaseRegistry:
    """Owns one SQLAlchemy engine per configured source and reflects tables lazily."""

    def __init__(self, config: DataFerryConfig) -> None:
        self._config = config
        self._engines: dict[str, Engine] = {}
        self._tables: dict[tuple[str, str | None, str], Table] = {}
        self._lock = RLock()

    @property
    def config(self) -> DataFerryConfig:
        return self._config

    def source_names(self) -> list[str]:
        return self._config.source_names()

    def source_config(self, name: str) -> SourceConfig:
        source = self._config.sources.get(name)
        if source is None:
            raise SourceNotFound(f"Unknown data source: {name}")
        return source

    def engine(self, name: str) -> Engine:
        source = self.source_config(name)
        with self._lock:
            existing = self._engines.get(name)
            if existing is not None:
                return existing
            connect_args = dict(source.connect_args)
            kwargs: dict[str, object] = {
                "pool_pre_ping": source.pool_pre_ping,
                "connect_args": connect_args,
            }
            if not source.url.startswith("sqlite"):
                kwargs.update(
                    pool_size=source.pool_size,
                    max_overflow=source.max_overflow,
                    pool_recycle=source.pool_recycle,
                )
            else:
                connect_args.setdefault("check_same_thread", False)
            try:
                engine = create_engine(source.url, **kwargs)
            except Exception as exc:
                raise DatabaseError(
                    f"Unable to create engine for source '{name}': {exc}"
                ) from exc
            self._engines[name] = engine
            return engine

    def dialect(self, name: str) -> str:
        return self.engine(name).dialect.name

    def ping(self, name: str) -> None:
        engine = self.engine(name)
        sql = _health_sql(engine.dialect.name)
        try:
            with engine.connect() as connection:
                connection.execute(text(sql))
        except SQLAlchemyError as exc:
            raise DatabaseError(f"Source '{name}' is unavailable: {exc}") from exc

    def table(self, source: str, table_name: str, schema: str | None = None) -> Table:
        source_config = self.source_config(source)
        validate_identifier(table_name, "table")
        if schema is not None:
            validate_identifier(schema, "schema")
        ensure_table_allowed(source_config, table_name)
        key = (source, schema, table_name)
        with self._lock:
            cached = self._tables.get(key)
            if cached is not None:
                return cached
            try:
                table = Table(
                    table_name,
                    MetaData(),
                    schema=schema,
                    autoload_with=self.engine(source),
                )
            except NoSuchTableError as exc:
                raise TableNotFound(
                    f"Table '{table_name}' was not found in source '{source}'."
                ) from exc
            except SQLAlchemyError as exc:
                raise DatabaseError(
                    f"Unable to reflect table '{table_name}' in source '{source}': {exc}"
                ) from exc
            self._tables[key] = table
            return table

    def clear_table_cache(
        self, source: str, table_name: str | None = None, schema: str | None = None
    ) -> None:
        with self._lock:
            keys = [
                key
                for key in self._tables
                if key[0] == source
                and (table_name is None or key[2] == table_name)
                and (schema is None or key[1] == schema)
            ]
            for key in keys:
                self._tables.pop(key, None)

    @contextmanager
    def read_only_connection(self, name: str) -> Iterator[Connection]:
        engine = self.engine(name)
        dialect = engine.dialect.name
        with engine.connect() as connection:
            sqlite_guard = False
            try:
                if dialect == "sqlite":
                    connection.exec_driver_sql("PRAGMA query_only = ON")
                    sqlite_guard = True
                elif dialect in {"postgresql", "mysql", "oracle", "gaussdb"}:
                    try:
                        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                    except SQLAlchemyError:
                        # Some drivers do not support this statement; the SQL guard still applies.
                        pass
                yield connection
            finally:
                if sqlite_guard:
                    try:
                        connection.exec_driver_sql("PRAGMA query_only = OFF")
                    except SQLAlchemyError:
                        pass

    def dispose(self) -> None:
        with self._lock:
            for engine in self._engines.values():
                engine.dispose()
            self._engines.clear()
            self._tables.clear()


def _health_sql(dialect: str) -> str:
    if dialect == "oracle":
        return "SELECT 1 FROM dual"
    if dialect == "db2":
        return "SELECT 1 FROM SYSIBM.SYSDUMMY1"
    return "SELECT 1"
