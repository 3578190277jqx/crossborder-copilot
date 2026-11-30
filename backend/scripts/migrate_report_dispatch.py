"""Idempotent column migration for daily-report dispatch + consistency tracking.

SQLite cannot add several columns in one statement and Alembic is not executed in this dev
environment, so the dev database is patched directly. Safe to run repeatedly.

Usage:
    ./.venv/Scripts/python.exe scripts/migrate_report_dispatch.py
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402

TABLE = "daily_reports"

COLUMNS: list[tuple[str, str]] = [
    ("consistency_json", "JSON NOT NULL DEFAULT '{}'"),
    ("webhook_url", "VARCHAR(500) NOT NULL DEFAULT ''"),
    ("dispatch_attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("next_retry_at", "DATETIME"),
    ("last_dispatch_error", "VARCHAR(500) NOT NULL DEFAULT ''"),
]


def main() -> None:
    settings = get_settings()
    url = settings.database_url
    if not url.startswith("sqlite"):
        print(f"skip: {url} is not sqlite; apply these columns with a real migration")
        return
    path = Path(url.split("///", 1)[-1])
    if not path.exists():
        print(f"skip: database {path} does not exist yet (create_all will build the full schema)")
        return

    con = sqlite3.connect(path)
    try:
        existing = {row[1] for row in con.execute(f"PRAGMA table_info({TABLE})")}
        if not existing:
            print(f"skip: {path} has no {TABLE} table")
            return
        added = []
        for name, ddl in COLUMNS:
            if name in existing:
                continue
            con.execute(f"ALTER TABLE {TABLE} ADD COLUMN {name} {ddl}")
            added.append(name)
        con.commit()
        print(f"db={path}")
        print(f"added: {added if added else 'nothing (already up to date)'}")
        print(f"columns now: {sorted({row[1] for row in con.execute(f'PRAGMA table_info({TABLE})')})}")
    finally:
        con.close()


if __name__ == "__main__":
    main()
