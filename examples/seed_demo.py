"""Create a small SQLite database for the DataFerry demo."""

from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).with_name("demo.db")

SCHEMA = """
CREATE TABLE customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL,
    amount NUMERIC NOT NULL,
    created_at TEXT NOT NULL
);
"""

DATA = """
INSERT INTO customers (id, name, city, active) VALUES
    (1, 'Alice', 'HK', 1),
    (2, 'Bob', 'SG', 1),
    (3, 'Cara', 'HK', 0);

INSERT INTO orders (id, customer_id, amount, created_at) VALUES
    (1, 1, 10.5, '2026-01-01'),
    (2, 1, 20.0, '2026-01-02'),
    (3, 2, 5.0, '2026-01-03');
"""


def main() -> None:
    if DB_PATH.exists():
        DB_PATH.unlink()
    with sqlite3.connect(DB_PATH) as connection:
        connection.executescript(SCHEMA)
        connection.executescript(DATA)
    print(f"Created {DB_PATH}")


if __name__ == "__main__":
    main()
