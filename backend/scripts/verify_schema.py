"""Verify that the actual database schema matches the SQLAlchemy models.

Why this exists: schema changes during Phase 1 were applied with small ad-hoc scripts, so the
Alembic baseline can drift from the models. A drifting baseline means "works on my machine,
crashes on a fresh clone" - the worst possible property for a handed-over project.

Usage:
    # check the configured database
    ./.venv/Scripts/python.exe scripts/verify_schema.py

    # build a brand-new database from the Alembic baseline and check THAT
    ./.venv/Scripts/python.exe scripts/verify_schema.py --from-scratch

    # machine-readable
    ./.venv/Scripts/python.exe scripts/verify_schema.py --json

Exit code 0 = schema matches models, 1 = drift detected.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from sqlalchemy import create_engine, inspect  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import Base  # noqa: E402
import app.models  # noqa: F401,E402  (registers every table on Base.metadata)


def _diff(url: str) -> dict:
    engine = create_engine(url)
    insp = inspect(engine)
    actual_tables = set(insp.get_table_names())

    missing_tables: list[str] = []
    missing_columns: dict[str, list[str]] = {}
    extra_columns: dict[str, list[str]] = {}

    for table in Base.metadata.sorted_tables:
        expected = {c.name for c in table.columns}
        if table.name not in actual_tables:
            missing_tables.append(table.name)
            continue
        actual = {c["name"] for c in insp.get_columns(table.name)}
        miss = sorted(expected - actual)
        extra = sorted(actual - expected)
        if miss:
            missing_columns[table.name] = miss
        if extra:
            extra_columns[table.name] = extra

    engine.dispose()
    return {
        "url": make_url(url).render_as_string(hide_password=True),
        "tables_checked": len(Base.metadata.sorted_tables),
        "missing_tables": missing_tables,
        "missing_columns": missing_columns,
        "extra_columns": extra_columns,
        "ok": not missing_tables and not missing_columns,
    }


def _alembic_upgrade(url: str) -> None:
    env = {**os.environ, "DATABASE_URL": url}
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:], file=sys.stderr)
        raise SystemExit(f"alembic upgrade head failed (exit {proc.returncode})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-scratch", action="store_true", help="在临时库上从 Alembic baseline 建库并校验")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--keep", action="store_true", help="保留临时库以便人工检查")
    args = ap.parse_args()

    if args.from_scratch:
        tmp = BACKEND / "data" / "_scratch_verify.db"
        if tmp.exists():
            tmp.unlink()
        url = f"sqlite:///{tmp.as_posix()}"
        print(f"[1/2] alembic upgrade head -> {url}")
        _alembic_upgrade(url)
        print("[2/2] 对比模型与实际 schema")
        result = _diff(url)
        if not args.keep and tmp.exists():
            tmp.unlink()
    else:
        result = _diff(get_settings().database_url)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("=" * 78)
        print(f"schema 校验：{result['url']}")
        print("=" * 78)
        print(f"模型表数：{result['tables_checked']}")
        if result["missing_tables"]:
            print(f"缺表（{len(result['missing_tables'])}）：{result['missing_tables']}")
        if result["missing_columns"]:
            print(f"缺列（{sum(len(v) for v in result['missing_columns'].values())}）：")
            for t, cols in sorted(result["missing_columns"].items()):
                print(f"  {t}: {', '.join(cols)}")
        if result["extra_columns"]:
            print("库中多出（模型未声明，通常无害）：")
            for t, cols in sorted(result["extra_columns"].items()):
                print(f"  {t}: {', '.join(cols)}")
        print()
        print("结论：schema 与模型一致" if result["ok"] else "结论：schema 与模型不一致，迁移基线需要补")

    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
