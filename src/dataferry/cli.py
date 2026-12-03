"""DataFerry command line interface."""

from __future__ import annotations

from pathlib import Path

import typer

from . import __version__
from .api.app import create_app
from .audit import AuditLogger
from .config import load_config
from .db.introspect import describe_table, list_schemas, list_tables
from .db.query import (
    export_dataframe,
    load_file,
    query_dataframe,
)
from .db.registry import DatabaseRegistry
from .errors import DataFerryError

app = typer.Typer(
    no_args_is_help=True,
    help="A configuration-driven multi-database data gateway.",
)

_CONFIG = typer.Option(
    Path("dataferry.yml"),
    "--config",
    "-c",
    envvar="DATAFERRY_CONFIG",
    help="Path to the YAML configuration file.",
)

_TEMPLATE = """\
default_source: demo

server:
  host: 127.0.0.1
  port: 8080
  # api_key: ${DATAFERRY_API_KEY}
  read_only: false

audit:
  enabled: true
  path: ./logs/audit.jsonl

sources:
  demo:
    url: sqlite:///./demo.db
    writable: true
    allowed_tables: [customers, orders]
"""


class CliContext:
    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path
        self.config = load_config(config_path)
        self.registry = DatabaseRegistry(self.config)
        self.audit = AuditLogger(self.config.audit.path, self.config.audit.enabled)

    def source(self, name: str | None) -> str:
        resolved = name or self.config.default_source
        if resolved is None:
            raise DataFerryError("No source specified and no default_source configured.")
        return resolved


def _context(ctx: typer.Context) -> CliContext:
    context = ctx.obj
    if not isinstance(context, CliContext):
        context = CliContext(Path(context["config_path"]))
        ctx.obj = context
    return context


def _execute(action):
    try:
        return action()
    except DataFerryError as exc:
        typer.echo(f"Error: {exc.message}", err=True)
        raise typer.Exit(code=1) from exc


@app.callback()
def main(
    ctx: typer.Context,
    config: Path = _CONFIG,
) -> None:
    """Load configuration for all subcommands."""
    ctx.obj = {"config_path": config}


@app.command()
def version() -> None:
    """Print the DataFerry version."""
    typer.echo(__version__)


@app.command()
def init(
    path: Path = typer.Option(Path("dataferry.yml"), "--path", help="Where to write the config."),
) -> None:
    """Write a small SQLite-based starter configuration."""
    if path.exists() and not typer.confirm(f"{path} exists. Overwrite?", default=False):
        raise typer.Exit(code=1)
    path.write_text(_TEMPLATE, encoding="utf-8")
    typer.echo(f"Wrote starter configuration to {path}")


@app.command()
def sources(ctx: typer.Context) -> None:
    """List configured data sources."""
    context = _execute(lambda: _context(ctx))
    typer.echo(f"{'NAME':<20} {'DIALECT':<16} WRITABLE")
    for name in context.registry.source_names():
        source = context.config.sources[name]
        typer.echo(f"{name:<20} {context.registry.dialect(name):<16} {source.writable}")


@app.command()
def ping(
    ctx: typer.Context,
    source: str = typer.Argument(None, help="Source name; omit to ping all."),
) -> None:
    """Check database connectivity."""
    context = _execute(lambda: _context(ctx))
    names = [source] if source else context.registry.source_names()
    failures = 0
    for name in names:
        try:
            context.registry.ping(name)
            typer.echo(f"{name}: OK")
        except DataFerryError as exc:
            failures += 1
            typer.echo(f"{name}: FAIL ({exc.message})", err=True)
    if failures:
        raise typer.Exit(code=1)


@app.command("schemas")
def schemas(ctx: typer.Context, source: str = typer.Argument(None)) -> None:
    """List schemas in a source."""
    context = _execute(lambda: _context(ctx))
    name = context.source(source)
    for schema in _execute(lambda: list_schemas(context.registry, name)):
        typer.echo(schema)


@app.command("tables")
def tables(
    ctx: typer.Context,
    source: str = typer.Argument(None),
    schema: str = typer.Option(None, "--schema"),
) -> None:
    """List tables and views in a source."""
    context = _execute(lambda: _context(ctx))
    name = context.source(source)
    for table in _execute(
        lambda: list_tables(context.registry, name, schema=schema, include_views=True)
    ):
        typer.echo(table)


@app.command("schema")
def table_schema(
    ctx: typer.Context,
    source: str = typer.Argument(None),
    table: str = typer.Argument(..., help="Table or view name."),
    schema: str = typer.Option(None, "--schema"),
) -> None:
    """Describe columns of a table or view."""
    context = _execute(lambda: _context(ctx))
    name = context.source(source)
    info = _execute(lambda: describe_table(context.registry, name, table, schema=schema))
    typer.echo(f"{info.name} ({len(info.columns)} columns)")
    for column in info.columns:
        flags = []
        if column.primary_key:
            flags.append("PK")
        if not column.nullable:
            flags.append("NOT NULL")
        typer.echo(f"  {column.name:<24} {column.type:<20} {' '.join(flags)}")


@app.command()
def query(
    ctx: typer.Context,
    source: str = typer.Argument(None),
    sql: str = typer.Option(..., "--sql", help="Read-only SELECT/WITH statement."),
    limit: int = typer.Option(100, "--limit", min=1, help="Rows to display."),
    output: Path = typer.Option(None, "--output", "-o"),
    fmt: str = typer.Option("table", "--format", "-f", help="table, json or csv."),
) -> None:
    """Run a read-only SQL query."""
    context = _execute(lambda: _context(ctx))
    name = context.source(source)
    dataframe = _execute(lambda: query_dataframe(context.registry, name, sql))
    if output:
        if fmt not in {"csv", "json"}:
            fmt = "json" if output.suffix.lower() == ".json" else "csv"
        path = _execute(lambda: export_dataframe(dataframe, output, fmt))
        typer.echo(f"Wrote {len(dataframe)} rows to {path}")
        return
    shown = dataframe.head(limit)
    if fmt == "json":
        typer.echo(shown.to_json(orient="records", force_ascii=False, date_format="iso", indent=2))
    elif fmt == "csv":
        typer.echo(shown.to_csv(index=False).rstrip())
    elif fmt == "table":
        typer.echo(shown.to_string(index=False))
    else:
        typer.echo(f"Error: unsupported format '{fmt}'", err=True)
        raise typer.Exit(code=1)


@app.command()
def export(
    ctx: typer.Context,
    source: str = typer.Argument(None),
    sql: str = typer.Option(..., "--sql"),
    output: Path = typer.Option(..., "--output", "-o"),
    fmt: str = typer.Option("csv", "--format", "-f", help="csv or json."),
) -> None:
    """Export a read-only query to CSV or JSON."""
    context = _execute(lambda: _context(ctx))
    name = context.source(source)
    dataframe = _execute(lambda: query_dataframe(context.registry, name, sql))
    path = _execute(lambda: export_dataframe(dataframe, output, fmt))
    context.audit.record(
        {"event": "cli_export", "source": name, "rows": len(dataframe), "output": str(path)}
    )
    typer.echo(f"Wrote {len(dataframe)} rows to {path}")


@app.command()
def load(
    ctx: typer.Context,
    source: str = typer.Argument(None),
    table: str = typer.Argument(..., help="Target table."),
    input_path: Path = typer.Option(..., "--input", "-i", exists=True, dir_okay=False),
    schema: str = typer.Option(None, "--schema"),
    if_exists: str = typer.Option("append", "--if-exists", help="append, replace or fail."),
    batch_size: int = typer.Option(1_000, "--batch-size", min=1),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
) -> None:
    """Load CSV or JSON rows into a writable table."""
    context = _execute(lambda: _context(ctx))
    name = context.source(source)
    if not context.config.sources[name].writable:
        typer.echo(f"Error: source '{name}' is read-only.", err=True)
        raise typer.Exit(code=1)
    if not yes and not typer.confirm(
        f"Load {input_path} into {name}.{table} ({if_exists})?", default=False
    ):
        raise typer.Exit(code=1)
    affected = _execute(
        lambda: load_file(
            context.registry,
            name,
            table,
            input_path,
            schema=schema,
            if_exists=if_exists,
            batch_size=batch_size,
        )
    )
    context.audit.record(
        {
            "event": "cli_load",
            "source": name,
            "table": table,
            "affected": affected,
            "input": str(input_path),
        }
    )
    typer.echo(f"Loaded {affected} rows into {name}.{table}")


@app.command()
def serve(
    ctx: typer.Context,
    host: str = typer.Option(None, "--host"),
    port: int = typer.Option(None, "--port", min=1, max=65535),
) -> None:
    """Start the REST API server."""
    context = _execute(lambda: _context(ctx))
    import uvicorn

    application = create_app(config=context.config)
    uvicorn.run(
        application,
        host=host or context.config.server.host,
        port=port or context.config.server.port,
    )
