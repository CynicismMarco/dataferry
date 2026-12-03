from __future__ import annotations

import json
from pathlib import Path

from dataferry.audit import AuditLogger


def test_writes_json_lines(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    logger = AuditLogger(path)
    logger.record({"event": "test", "value": 1})

    line = path.read_text(encoding="utf-8").strip()
    payload = json.loads(line)
    assert payload["event"] == "test"
    assert payload["value"] == 1
    assert "timestamp" in payload


def test_disabled_logger_writes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    logger = AuditLogger(path, enabled=False)
    logger.record({"event": "test"})

    assert not path.exists()
