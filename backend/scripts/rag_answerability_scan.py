"""Measure whether a score threshold could separate answerable from unanswerable queries.

This is a measurement only: it does not change retrieval behaviour. The benchmark reports
that all 52 unanswerable queries still return candidates, so the question is whether the
fused score carries enough signal to refuse an answer at all, or whether refusal needs a
separate classifier.

Run from the backend directory with the venv python:
    ./.venv/Scripts/python.exe -X utf8 scripts/rag_answerability_scan.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.database import Base  # noqa: E402
from app.models.knowledge import KnowledgeBase  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services.rag_service import RERANK_CANDIDATE_K, ingest_document, retrieve_knowledge  # noqa: E402

DATASET = Path(__file__).with_name("data") / "rag_benchmark_v1.json"
GROUPS = ("exact", "paraphrase", "cross_language", "unanswerable")
FUSED_THRESHOLDS = [0.20, 0.30, 0.40, 0.50, 0.55, 0.60, 0.65, 0.70, 0.80, 0.90]
VECTOR_THRESHOLDS = [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80]


def percentile(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[idx]


async def collect() -> tuple[list[dict], list[dict], dict[str, int]]:
    spec = json.loads(DATASET.read_text(encoding="utf-8"))
    engine = create_engine("sqlite+pysqlite:///:memory:")
    answerable: list[dict] = []
    unanswerable: list[dict] = []
    # Anything that changes a denominator is counted, never skipped silently.
    stats = {
        "no_hits": 0, "degraded": 0, "dim_mismatch": 0, "missing_vector": 0, "total": 0,
        "excluded_answerable": 0, "excluded_unanswerable": 0,
    }
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            tenant = Tenant(name="Answerability scan", slug="rag-answerability", data_mode="simulated")
            db.add(tenant)
            db.flush()
            kb = KnowledgeBase(tenant_id=tenant.id, name="Answerability scan (simulated)")
            db.add(kb)
            db.commit()
            for document in spec["documents"]:
                await ingest_document(
                    db, tenant_id=tenant.id, kb_id=kb.id, title=document["title"],
                    filename=f"{document['id']}.md", file_bytes=document["text"].encode("utf-8"),
                    language="en", data_origin=spec["data_origin"], override_embed_provider="ollama",
                )
            for document in spec["documents"]:
                for group in GROUPS:
                    for index, query in enumerate(document["queries"][group], 1):
                        stats["total"] += 1
                        hits, meta = await retrieve_knowledge(
                            db, tenant_id=tenant.id, kb_id=kb.id, query=query, top_k=RERANK_CANDIDATE_K,
                            override_embed_provider="ollama", with_meta=True,
                        )
                        degraded = bool(meta.get("degraded"))
                        mismatched = bool(meta.get("dim_mismatch_chunks"))
                        if degraded:
                            stats["degraded"] += 1
                        if mismatched:
                            stats["dim_mismatch"] += 1
                        if not hits:
                            stats["no_hits"] += 1
                        # Lexical fallback and unmatched chunks can emit a numeric zero placeholder.
                        # Exclude these queries from both score tables to keep the cohort comparable.
                        if not hits or degraded or mismatched:
                            key = "excluded_unanswerable" if group == "unanswerable" else "excluded_answerable"
                            stats[key] += 1
                            continue
                        raw_vector = hits[0].get("vector_score")
                        if raw_vector is None:
                            stats["missing_vector"] += 1
                        row = {
                            "id": f"{document['id']}:{group}:{index}",
                            "group": group,
                            "score": float(hits[0]["score"]),
                            "vector_score": float(raw_vector) if raw_vector is not None else None,
                            "top1": hits[0]["file_name"],
                            "expected": f"{document['id']}.md",
                            "margin": round(float(hits[0]["score"]) - float(hits[1]["score"]), 4) if len(hits) > 1 else 0.0,
                        }
                        (unanswerable if group == "unanswerable" else answerable).append(row)
    finally:
        engine.dispose()
    return answerable, unanswerable, stats


def describe(name: str, values: list[float]) -> str:
    if not values:
        return f"{name}: no data"
    return (
        f"{name}: n={len(values)} min={min(values):.3f} p25={percentile(values, 0.25):.3f} "
        f"median={median(values):.3f} p75={percentile(values, 0.75):.3f} max={max(values):.3f}"
    )


def main() -> int:
    answerable, unanswerable, stats = asyncio.run(collect())
    print(f"answerable cases: {len(answerable)} | unanswerable cases: {len(unanswerable)}")
    print(f"scanned: {stats['total']} queries | no candidates: {stats['no_hits']} | "
          f"degraded runs: {stats['degraded']} | dim mismatch: {stats['dim_mismatch']} | "
          f"missing vector_score: {stats['missing_vector']}")
    excluded = stats["excluded_answerable"] + stats["excluded_unanswerable"]
    if excluded:
        print(f"WARNING: excluded {stats['excluded_answerable']} answerable and "
              f"{stats['excluded_unanswerable']} unanswerable queries from both score tables")
    print()
    ans_scores = [row["score"] for row in answerable]
    unans_scores = [row["score"] for row in unanswerable]
    ans_vec = [row["vector_score"] for row in answerable if row["vector_score"] is not None]
    unans_vec = [row["vector_score"] for row in unanswerable if row["vector_score"] is not None]
    if len(ans_vec) != len(answerable) or len(unans_vec) != len(unanswerable):
        print(f"WARNING: cosine scan uses {len(ans_vec)}/{len(answerable)} answerable and "
              f"{len(unans_vec)}/{len(unanswerable)} unanswerable rows (missing vector_score)\n")
    incomplete = excluded or stats["missing_vector"] or not ans_vec or not unans_vec

    print("-- fused score (`score`) --")
    print(describe("answerable  ", ans_scores))
    print(describe("unanswerable", unans_scores))
    print("\n-- raw cosine (`vector_score`, not normalised per query) --")
    print(describe("answerable  ", ans_vec))
    print(describe("unanswerable", unans_vec))
    if ans_vec and unans_vec:
        print(f"perfectly separable by raw cosine: {min(ans_vec) > max(unans_vec)}")

    print("\n-- threshold scan on fused score (refuse when top1 < thr) --")
    print(f"{'thr':>5} {'blocked':>10} {'wrong_kill':>11} {'kept_ans':>9}")
    for thr in FUSED_THRESHOLDS:
        blocked = sum(s < thr for s in unans_scores)
        killed = sum(s < thr for s in ans_scores)
        print(f"{thr:>5.2f} {blocked:>5}/{len(unans_scores):<4} {killed:>5}/{len(ans_scores):<5} {len(ans_scores) - killed:>9}")

    print("\n-- threshold scan on raw cosine (refuse when top1 cosine < thr) --")
    print(f"{'thr':>5} {'blocked':>10} {'wrong_kill':>11} {'kept_ans':>9} {'precision_of_refusal':>21}")
    best = None
    for thr in VECTOR_THRESHOLDS:
        blocked = sum(s < thr for s in unans_vec)
        killed = sum(s < thr for s in ans_vec)
        denom = blocked + killed
        precision = blocked / denom if denom else float("nan")
        flag = f"{precision:.1%}" if denom else "n/a"
        print(f"{thr:>5.2f} {blocked:>5}/{len(unans_vec):<4} {killed:>5}/{len(ans_vec):<5} {len(ans_vec) - killed:>9} {flag:>21}")
        blocked_rate = blocked / len(unans_vec) if unans_vec else 0.0
        kill_rate = killed / len(ans_vec) if ans_vec else 0.0
        utility = blocked_rate - 2.0 * kill_rate
        if best is None or utility > best[1]:
            best = (thr, utility, blocked_rate, kill_rate)
    if incomplete:
        print("WARNING: incomplete score coverage; no threshold recommendation")
        return 1
    if best:
        print(f"\nbest utility point: cosine>={best[0]:.2f} refuses {best[2]:.1%} of unanswerable, costs {best[3]:.1%} of answerable")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
