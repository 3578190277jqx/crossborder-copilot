"""Reset demo data to a clean, honest demo state.

This removes noise created by repeated test/E2E runs - never business facts. Concretely:

  listing_exports    keep the newest row per (product_id, channel), drop earlier duplicates
  customer_messages  keep the newest row per (session_id, direction) for abandoned attempts only

It does NOT touch products, approvals, daily reports, workflow runs or knowledge bases: those are
the data the demo actually shows, and quietly rewriting them would be fabricating a nicer story.

`--fresh` rebuilds the database from the Alembic baseline and re-seeds it (backend must be
stopped first, Windows keeps the file locked otherwise).

Usage:
    ./.venv/Scripts/python.exe scripts/demo_reset.py --dry-run
    ./.venv/Scripts/python.exe scripts/demo_reset.py
    ./.venv/Scripts/python.exe scripts/demo_reset.py --fresh      # 先停掉后端
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def _db_path() -> Path:
    from app.core.config import get_settings

    url = get_settings().database_url
    if not url.startswith("sqlite"):
        raise SystemExit(f"该脚本只处理 sqlite 演示库，当前 DATABASE_URL={url}")
    raw = url.split("///", 1)[1]
    p = Path(raw)
    return p if p.is_absolute() else (BACKEND / p).resolve()


def _dedupe(conn: sqlite3.Connection, *, dry_run: bool) -> list[str]:
    notes: list[str] = []

    # listing_exports: identical attempts pile up when exactly the same publish is retried
    # during testing. Keep the newest per (product_id, channel).
    rows = conn.execute(
        """
        select product_id, channel, count(*) as n
        from listing_exports
        group by product_id, channel
        having count(*) > 1
        """
    ).fetchall()
    for product_id, channel, n in rows:
        keep = conn.execute(
            "select id from listing_exports where product_id=? and channel=? order by created_at desc, rowid desc limit 1",
            (product_id, channel),
        ).fetchone()
        if not keep:
            continue
        cur = conn.execute(
            "delete from listing_exports where product_id=? and channel=? and id<>?",
            (product_id, channel, keep[0]),
        )
        notes.append(f"listing_exports {channel:<12} product={str(product_id)[:8]} 删除重复 {cur.rowcount} 条（保留最新 1 条）")

    # customer_messages: abandoned delivery attempts are retried copies of the same reply.
    rows = conn.execute(
        """
        select session_id, sender, count(*) as n
        from customer_messages
        where delivery_status = 'abandoned'
        group by session_id, sender
        having count(*) > 1
        """
    ).fetchall()
    for session_id, sender, n in rows:
        keep = conn.execute(
            "select id from customer_messages where session_id=? and sender=? and delivery_status='abandoned' "
            "order by created_at desc, rowid desc limit 1",
            (session_id, sender),
        ).fetchone()
        if not keep:
            continue
        cur = conn.execute(
            "delete from customer_messages where session_id=? and sender=? and delivery_status='abandoned' and id<>?",
            (session_id, sender, keep[0]),
        )
        notes.append(f"customer_messages {sender:<9} session={str(session_id)[:8]} 删除重复 abandoned {cur.rowcount} 条")

    if dry_run:
        conn.rollback()
    else:
        conn.commit()
    return notes


def _snapshot(conn: sqlite3.Connection) -> dict[str, list]:
    q = lambda s: conn.execute(s).fetchall()  # noqa: E731
    return {
        "products": q("select status, count(*) from product_drafts group by 1"),
        "listing_exports": q("select channel, delivery_status, count(*) from listing_exports group by 1,2"),
        "daily_reports": q("select count(*) from daily_reports"),
        "approvals": q("select status, count(*) from approval_tasks group by 1"),
        "sessions": q("select status, count(*) from customer_sessions group by 1"),
        "workflow_runs": q("select count(*) from workflow_runs"),
    }


def _print_snapshot(title: str, snap: dict[str, list]) -> None:
    print(f"  {title}")
    for k, v in snap.items():
        print(f"    {k:<16} {v}")


def _fresh() -> int:
    db = _db_path()
    print(f"[fresh] 目标库：{db}")
    if db.exists():
        try:
            db.unlink()
        except PermissionError:
            print("  数据库文件被占用——请先停止后端进程（uvicorn），再运行 --fresh。", file=sys.stderr)
            return 2
        print("  已删除旧库")
    env = {**os.environ, "DATABASE_URL": get_settings_url(), "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
    )
    print(f"  alembic upgrade head: exit={proc.returncode}")
    if proc.returncode != 0:
        print(proc.stdout[-1500:])
        print(proc.stderr[-1500:], file=sys.stderr)
        return 1
    print("  全新空库已建好（schema 已与模型一致）。")
    print("  启动后端时会自动写入演示种子数据（app.seed.bootstrap.ensure_seed_data）。")
    return 0


def get_settings_url() -> str:
    from app.core.config import get_settings

    return get_settings().database_url


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fresh", action="store_true")
    args = ap.parse_args()

    if args.fresh:
        return _fresh()

    db = _db_path()
    if not db.exists():
        print(f"数据库不存在：{db}", file=sys.stderr)
        return 2

    print("=" * 78)
    print(f"演示数据整理（{'dry run，不写入' if args.dry_run else '实际写入'}）：{db}")
    print("=" * 78)
    conn = sqlite3.connect(db)
    _print_snapshot("整理前", _snapshot(conn))
    notes = _dedupe(conn, dry_run=args.dry_run)
    print()
    if notes:
        for n in notes:
            print(f"  - {n}")
    else:
        print("  没有发现重复审计行，无需整理。")
    print()
    _print_snapshot("整理后（dry run 已回滚，数值与整理前一致属正常）" if args.dry_run else "整理后", _snapshot(conn))
    print()
    print("说明：只删除同一实体同一渠道的重复审计行（测试重试产生的），商品/审批/日报/工作流一律不动。")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
