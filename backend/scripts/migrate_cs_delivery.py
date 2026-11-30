"""Idempotent column migration for customer reply delivery tracking.

SQLite cannot add several columns in one statement, and this project does not run Alembic
in the dev environment, so the dev database is patched directly. Safe to run repeatedly.

Usage:
    ./.venv/Scripts/python.exe scripts/migrate_cs_delivery.py
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402

COLUMNS: list[tuple[str, str]] = [
    ("delivery_status", "VARCHAR(32) NOT NULL DEFAULT 'draft'"),
    ("delivery_channel", "VARCHAR(40) NOT NULL DEFAULT ''"),
    ("delivery_note", "VARCHAR(500) NOT NULL DEFAULT ''"),
    ("delivered_at", "DATETIME"),
    ("citation_mode", "VARCHAR(24) NOT NULL DEFAULT ''"),
    ("unverified_citations", "JSON NOT NULL DEFAULT '[]'"),
    ("delivery_attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("next_retry_at", "DATETIME"),
    ("last_delivery_error", "VARCHAR(500) NOT NULL DEFAULT ''"),
    ("grounding_json", "JSON NOT NULL DEFAULT '{}'"),
]


def main() -> None:
    settings = get_settings()
    url = settings.database_url
    if not url.startswith("sqlite"):
        print(f"skip: {url} is not sqlite; apply these columns with a real migration")
        return
    db_path = url.split("///", 1)[-1]
    path = Path(db_path)
    if not path.exists():
        print(f"skip: database {path} does not exist yet (create_all will build the full schema)")
        return

    con = sqlite3.connect(path)
    try:
        existing = {row[1] for row in con.execute("PRAGMA table_info(customer_messages)")}
        if not existing:
            print(f"skip: {path} has no customer_messages table")
            return
        added = []
        for name, ddl in COLUMNS:
            if name in existing:
                continue
            con.execute(f"ALTER TABLE customer_messages ADD COLUMN {name} {ddl}")
            added.append(name)
        con.commit()
        print(f"db={path}")
        print(f"added: {added if added else 'nothing (already up to date)'}")
        print(f"columns now: {sorted({row[1] for row in con.execute('PRAGMA table_info(customer_messages)')})}")
    finally:
        con.close()


if __name__ == "__main__":
    main()
