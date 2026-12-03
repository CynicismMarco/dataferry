from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from dataferry.cli import app

runner = CliRunner()


@pytest.fixture
def cli_config(demo_db: Path, tmp_path: Path) -> Path:
    path = tmp_path / "dataferry.yml"
    path.write_text(
        f"""
default_source: demo
server:
  read_only: false
audit:
  path: ./audit.jsonl
sources:
  demo:
    url: sqlite:///{demo_db.as_posix()}
    writable: true
    allowed_tables: [customers, orders]
""",
        encoding="utf-8",
    )
    return path


def invoke(config: Path, *args: str):
    return runner.invoke(app, ["--config", str(config), *args])


def test_version() -> None:
    result = runner.invoke(app, ["version"])

    assert result.exit_code == 0
    assert "0.1.0" in result.output


def test_sources_ping_and_tables(cli_config: Path) -> None:
    sources = invoke(cli_config, "sources")
    assert sources.exit_code == 0
    assert "demo" in sources.output

    ping = invoke(cli_config, "ping", "demo")
    assert ping.exit_code == 0
    assert "OK" in ping.output

    tables = invoke(cli_config, "tables", "demo")
    assert tables.exit_code == 0
    assert "customers" in tables.output


def test_query_and_load(cli_config: Path, tmp_path: Path) -> None:
    query = invoke(
        cli_config,
        "query",
        "demo",
        "--sql",
        "select count(*) as total from customers",
    )
    assert query.exit_code == 0
    assert "3" in query.output

    csv_path = tmp_path / "new.csv"
    csv_path.write_text("id,name,city,active\n4,Dave,SG,1\n5,Eve,HK,1\n", encoding="utf-8")
    loaded = invoke(
        cli_config, "load", "demo", "customers", "--input", str(csv_path), "--yes"
    )
    assert loaded.exit_code == 0
    assert "Loaded 2 rows" in loaded.output

    after = invoke(
        cli_config,
        "query",
        "demo",
        "--sql",
        "select count(*) as total from customers",
    )
    assert "5" in after.output


def test_query_output_infers_format_from_extension(cli_config: Path, tmp_path: Path) -> None:
    csv_path = tmp_path / "out.csv"
    json_path = tmp_path / "out.json"

    csv_result = invoke(
        cli_config,
        "query",
        "demo",
        "--sql",
        "select id, name from customers where id = 1",
        "--output",
        str(csv_path),
    )
    assert csv_result.exit_code == 0
    assert "id,name" in csv_path.read_text(encoding="utf-8-sig")

    json_result = invoke(
        cli_config,
        "query",
        "demo",
        "--sql",
        "select id, name from customers where id = 1",
        "--output",
        str(json_path),
    )
    assert json_result.exit_code == 0
    assert "Alice" in json_path.read_text(encoding="utf-8")


def test_init_writes_config(tmp_path: Path) -> None:
    target = tmp_path / "new.yml"
    result = runner.invoke(app, ["init", "--path", str(target)])

    assert result.exit_code == 0
    assert target.exists()
    assert "default_source" in target.read_text(encoding="utf-8")
