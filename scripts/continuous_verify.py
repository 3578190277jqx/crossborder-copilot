#!/usr/bin/env python3
"""Cross-platform continuous verification runner for CrossBorder Copilot.

Runs the full engineering verification matrix and fails loudly on any regression:
  1. secret-hygiene      Ensure `.env` is untracked and no hardcoded API keys exist in tracked files
  2. backend-schema      Alembic from-scratch SQLite schema matches SQLAlchemy models
  3. backend-offline     Offline marketplace integration probe (zero outbound calls)
  4. backend-sqlite      Full pytest suite against isolated SQLite
  5. backend-postgres    (Optional: --with-docker-pg or --postgres-url)
                         Enable pgvector, run migrate + verify_schema, create disposable empty DB,
                         run full pytest suite against real PostgreSQL 16 + pgvector
  6. frontend-build      `npx tsc --noEmit`, `npm run build`, and assert no Vite >500 kB chunk warning

Usage:
    python3 scripts/continuous_verify.py
    python3 scripts/continuous_verify.py --with-docker-pg
    python3 scripts/continuous_verify.py --postgres-url postgresql+psycopg://user:pass@127.0.0.1:5432/crossborder_db
    python3 scripts/continuous_verify.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

# Patterns matching real-looking secret tokens (excluding obvious test/doc placeholders).
_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("github_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
]
_SAFE_MARKERS = ("test", "example", "demo", "secret-deepseek", "placeholder", "fake", "dummy", "xxxx")
_SKIP_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".mp4", ".woff2", ".woff", ".ico", ".pdf", ".lock"}


@dataclass
class GateResult:
    name: str
    ok: bool
    duration_s: float
    summary: str
    detail: str = ""


def _run_cmd(cmd: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        env=merged_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _tail(text: str, lines: int = 12) -> str:
    items = [line for line in (text or "").strip().splitlines() if line.strip()]
    return "\n".join(items[-lines:])


def _uv_cmd() -> str:
    return shutil.which("uv") or "uv"


def gate_secret_hygiene() -> GateResult:
    t0 = time.perf_counter()
    ls = _run_cmd(["git", "ls-files"], cwd=ROOT)
    if ls.returncode != 0:
        return GateResult("secret-hygiene", False, time.perf_counter() - t0, "git ls-files failed", ls.stderr)

    files = [line.strip() for line in ls.stdout.splitlines() if line.strip()]
    findings: list[str] = []
    for rel in files:
        if rel == ".env" or rel.endswith("/.env"):
            findings.append(f"tracked .env file: {rel}")
            continue
        p = ROOT / rel
        if p.suffix.lower() in _SKIP_EXTS or not p.is_file() or p.stat().st_size > 1_000_000:
            continue
        if rel.startswith(("backend/tests/", "docs/")):
            continue
        try:
            content = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(content.splitlines(), start=1):
            lower = line.lower()
            for label, pat in _SECRET_PATTERNS:
                for match in pat.finditer(line):
                    token = match.group(0).lower()
                    if any(marker in token or marker in lower for marker in _SAFE_MARKERS):
                        continue
                    findings.append(f"{rel}:{lineno}: potential {label}")

    dur = round(time.perf_counter() - t0, 2)
    if findings:
        return GateResult("secret-hygiene", False, dur, f"{len(findings)} issue(s) found", "\n".join(findings[:20]))
    return GateResult("secret-hygiene", True, dur, f"scanned {len(files)} tracked files, 0 issues")


def gate_backend_schema() -> GateResult:
    t0 = time.perf_counter()
    proc = _run_cmd([_uv_cmd(), "run", "python", "-X", "utf8", "scripts/verify_schema.py", "--from-scratch"], cwd=BACKEND)
    dur = round(time.perf_counter() - t0, 2)
    ok = proc.returncode == 0
    return GateResult(
        "backend-schema",
        ok,
        dur,
        "Alembic SQLite from-scratch consistent" if ok else f"failed (exit {proc.returncode})",
        _tail(proc.stdout + "\n" + proc.stderr),
    )


def gate_backend_offline_integrations() -> GateResult:
    t0 = time.perf_counter()
    proc = _run_cmd([_uv_cmd(), "run", "python", "-X", "utf8", "scripts/check_integrations.py", "--offline"], cwd=BACKEND)
    dur = round(time.perf_counter() - t0, 2)
    ok = proc.returncode == 0
    return GateResult(
        "backend-offline",
        ok,
        dur,
        "offline channel matrix ok" if ok else f"failed (exit {proc.returncode})",
        _tail(proc.stdout + "\n" + proc.stderr),
    )


def gate_backend_sqlite_pytest() -> GateResult:
    t0 = time.perf_counter()
    proc = _run_cmd([_uv_cmd(), "run", "pytest", "-q", "-rs"], cwd=BACKEND)
    dur = round(time.perf_counter() - t0, 2)
    ok = proc.returncode == 0
    summary = _tail(proc.stdout, 1) if proc.stdout.strip() else f"exit {proc.returncode}"
    return GateResult("backend-sqlite", ok, dur, summary, _tail(proc.stdout + "\n" + proc.stderr))


def _wait_for_pg(admin_dsn: str, timeout_s: float = 45.0) -> None:
    deadline = time.monotonic() + timeout_s
    probe_code = (
        "import psycopg, sys; "
        "conn = psycopg.connect(sys.argv[1], connect_timeout=3); conn.close()"
    )
    last_err = ""
    while time.monotonic() < deadline:
        proc = _run_cmd([_uv_cmd(), "run", "python", "-c", probe_code, admin_dsn], cwd=BACKEND)
        if proc.returncode == 0:
            return
        last_err = (proc.stderr or proc.stdout).strip()
        time.sleep(1.0)
    raise RuntimeError(f"PostgreSQL did not become ready within {timeout_s}s: {last_err}")


def _run_postgres_checks(base_url: str) -> GateResult:
    t0 = time.perf_counter()
    uv = _uv_cmd()
    # Normalise base SQLAlchemy URL -> plain psycopg DSN for admin CREATE/DROP DATABASE.
    psycopg_admin = base_url.replace("postgresql+psycopg://", "postgresql://", 1)
    test_db_name = f"cb_verify_{uuid.uuid4().hex[:8]}"
    prefix, _sep, _db = base_url.rpartition("/")
    test_url = f"{prefix}/{test_db_name}"
    created_test_db = False
    try:
        _wait_for_pg(psycopg_admin)

        mig = _run_cmd([uv, "run", "python", "-X", "utf8", "-m", "app.core.migrate"], cwd=BACKEND, env={"DATABASE_URL": base_url})
        if mig.returncode != 0:
            return GateResult("backend-postgres", False, round(time.perf_counter() - t0, 2), "alembic migrate failed", _tail(mig.stdout + "\n" + mig.stderr))

        sch = _run_cmd([uv, "run", "python", "-X", "utf8", "scripts/verify_schema.py"], cwd=BACKEND, env={"DATABASE_URL": base_url})
        if sch.returncode != 0:
            return GateResult("backend-postgres", False, round(time.perf_counter() - t0, 2), "PG schema drift", _tail(sch.stdout + "\n" + sch.stderr))

        mk = _run_cmd(
            [
                uv,
                "run",
                "python",
                "-c",
                "import psycopg, sys; c = psycopg.connect(sys.argv[1], autocommit=True); "
                "c.execute(f'CREATE DATABASE \"{sys.argv[2]}\"'); c.close()",
                psycopg_admin,
                test_db_name,
            ],
            cwd=BACKEND,
        )
        if mk.returncode != 0:
            return GateResult("backend-postgres", False, round(time.perf_counter() - t0, 2), "failed to create test DB", _tail(mk.stdout + "\n" + mk.stderr))
        created_test_db = True

        pt = _run_cmd(
            [uv, "run", "pytest", "-q", "-rs"],
            cwd=BACKEND,
            env={"CROSSBORDER_TEST_POSTGRES_URL": test_url, "NO_PROXY": "127.0.0.1,localhost"},
        )
        dur = round(time.perf_counter() - t0, 2)
        ok = pt.returncode == 0
        summary = _tail(pt.stdout, 1) if pt.stdout.strip() else f"exit {pt.returncode}"
        return GateResult("backend-postgres", ok, dur, summary, _tail(pt.stdout + "\n" + pt.stderr))
    except Exception as exc:  # noqa: BLE001
        return GateResult("backend-postgres", False, round(time.perf_counter() - t0, 2), f"error: {exc}")
    finally:
        if created_test_db:
            _run_cmd(
                [
                    uv,
                    "run",
                    "python",
                    "-c",
                    "import psycopg, sys; c = psycopg.connect(sys.argv[1], autocommit=True); "
                    "c.execute('SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()', (sys.argv[2],)); "
                    "c.execute(f'DROP DATABASE IF EXISTS \"{sys.argv[2]}\"'); c.close()",
                    psycopg_admin,
                    test_db_name,
                ],
                cwd=BACKEND,
            )


def gate_backend_postgres(*, use_docker: bool, postgres_url: str) -> GateResult:
    if postgres_url:
        return _run_postgres_checks(postgres_url)
    if not use_docker:
        return GateResult("backend-postgres", True, 0.0, "skipped (pass --with-docker-pg or --postgres-url)")

    t0 = time.perf_counter()
    docker = shutil.which("docker")
    if not docker:
        return GateResult("backend-postgres", False, round(time.perf_counter() - t0, 2), "docker CLI not found")

    cname = f"cb-pg-verify-{uuid.uuid4().hex[:8]}"
    port = "15439"
    start = _run_cmd(
        [
            docker,
            "run",
            "-d",
            "--rm",
            "--name",
            cname,
            "-e",
            "POSTGRES_USER=cb_user",
            "-e",
            "POSTGRES_PASSWORD=cb_password",
            "-e",
            "POSTGRES_DB=crossborder_db",
            "-p",
            f"127.0.0.1:{port}:5432",
            "pgvector/pgvector:pg16",
        ],
        cwd=ROOT,
    )
    if start.returncode != 0:
        return GateResult("backend-postgres", False, round(time.perf_counter() - t0, 2), "failed to start pgvector container", _tail(start.stdout + "\n" + start.stderr))
    try:
        res = _run_postgres_checks(f"postgresql+psycopg://cb_user:cb_password@127.0.0.1:{port}/crossborder_db")
        res.duration_s = round(time.perf_counter() - t0, 2)
        return res
    finally:
        _run_cmd([docker, "rm", "-f", cname], cwd=ROOT)


def gate_frontend_build() -> GateResult:
    t0 = time.perf_counter()
    tsc = _run_cmd(["npx", "tsc", "--noEmit"], cwd=FRONTEND)
    if tsc.returncode != 0:
        return GateResult("frontend-build", False, round(time.perf_counter() - t0, 2), "tsc failed", _tail(tsc.stdout + "\n" + tsc.stderr))
    bld = _run_cmd(["npm", "run", "build"], cwd=FRONTEND)
    combined = (bld.stdout or "") + "\n" + (bld.stderr or "")
    dur = round(time.perf_counter() - t0, 2)
    if bld.returncode != 0:
        return GateResult("frontend-build", False, dur, f"vite build failed (exit {bld.returncode})", _tail(combined))
    if "Some chunks are larger than 500 kB" in combined:
        return GateResult("frontend-build", False, dur, "bundle exceeded 500 kB chunk warning", _tail(combined))
    return GateResult("frontend-build", True, dur, "tsc 0 errors, vite build ok, no >500 kB warning", _tail(bld.stdout, 6))


def main() -> int:
    ap = argparse.ArgumentParser(description="Run CrossBorder Copilot continuous verification gates.")
    ap.add_argument("--with-docker-pg", action="store_true", help="Start disposable pgvector/pgvector:pg16 container for PG tests.")
    ap.add_argument("--postgres-url", default="", help="Existing PostgreSQL base URL for migration + disposable pytest DB.")
    ap.add_argument("--skip-frontend", action="store_true", help="Skip frontend tsc/vite build gate.")
    ap.add_argument("--keep-going", action="store_true", help="Run all gates even after an earlier failure.")
    ap.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    args = ap.parse_args()

    gates = [
        ("secret-hygiene", gate_secret_hygiene),
        ("backend-schema", gate_backend_schema),
        ("backend-offline", gate_backend_offline_integrations),
        ("backend-sqlite", gate_backend_sqlite_pytest),
    ]
    if args.with_docker_pg or args.postgres_url:
        gates.append(("backend-postgres", lambda: gate_backend_postgres(use_docker=args.with_docker_pg, postgres_url=args.postgres_url)))
    if not args.skip_frontend:
        gates.append(("frontend-build", gate_frontend_build))

    results: list[GateResult] = []
    for name, fn in gates:
        if not args.json:
            print(f"[ .. ] {name:<18} running...", flush=True)
        res = fn()
        results.append(res)
        if not args.json:
            flag = "PASS" if res.ok else "FAIL"
            print(f"[{flag}] {res.name:<18} {res.duration_s:>6.2f}s  {res.summary}", flush=True)
        if not res.ok and not args.keep_going:
            break

    all_ok = all(r.ok for r in results)
    if args.json:
        print(json.dumps({"ok": all_ok, "gates": [asdict(r) for r in results]}, ensure_ascii=False, indent=2))
    else:
        print("=" * 80)
        print("CrossBorder Copilot — Continuous Verification Report")
        print("=" * 80)
        for r in results:
            flag = "PASS" if r.ok else "FAIL"
            print(f"[{flag}] {r.name:<18} {r.duration_s:>6.2f}s  {r.summary}")
            if not r.ok and r.detail:
                for line in r.detail.splitlines():
                    print(f"       {line}")
        print("=" * 80)
        print("RESULT:", "ALL GATES PASSED" if all_ok else "FAILED")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
