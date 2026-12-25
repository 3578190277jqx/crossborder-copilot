"""Compare base RAG and opt-in reranking on a simulated, isolated knowledge base."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.database import Base  # noqa: E402
from app.models.knowledge import KnowledgeBase  # noqa: E402
from app.models.observability import LlmCallLog  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services.rag_service import (  # noqa: E402
    RERANK_CANDIDATE_K,
    ingest_document,
    rerank_retrieved_candidates,
    retrieve_knowledge,
)


DATASET = Path(__file__).with_name("data") / "rag_benchmark_v1.json"
GROUPS = ("exact", "paraphrase", "cross_language", "unanswerable")
TOP_K = 5


def load_dataset() -> tuple[dict, str]:
    raw = DATASET.read_bytes()
    spec = json.loads(raw)
    if spec.get("data_origin") != "simulated":
        raise ValueError("The corpus must explicitly identify its simulated origin")
    ids = set()
    queries_seen = set()
    for document in spec["documents"]:
        doc_key = document["id"]
        if doc_key in ids or not doc_key.strip() or not document["text"].strip():
            raise ValueError(f"Duplicate or incomplete evidence document: {doc_key}")
        ids.add(doc_key)
        if set(document["queries"]) != set(GROUPS):
            raise ValueError(f"Incomplete query strata for {doc_key}")
        for group in GROUPS:
            group_queries = document["queries"][group]
            if len(group_queries) != 2:
                raise ValueError(f"Expected two {group} cases for {doc_key}")
            for query in group_queries:
                normalized = " ".join(query.casefold().split())
                if not normalized or normalized in queries_seen:
                    raise ValueError(f"Empty or duplicate query for {doc_key}: {query}")
                queries_seen.add(normalized)
    if len(queries_seen) < 200:
        raise ValueError("The expanded benchmark requires at least 200 unique queries")
    canonical = json.dumps(spec, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return spec, hashlib.sha256(canonical).hexdigest()


def first_rank(hits: list[dict], expected_document: str) -> int | None:
    return next((rank for rank, hit in enumerate(hits, 1) if hit["file_name"] == expected_document), None)


def summarize(rows: list[dict], method: str) -> dict:
    if not rows:
        raise ValueError("Cannot score an empty group")
    if rows[0]["group"] == "unanswerable":
        with_results = sum(row["result_count"][method] > 0 for row in rows)
        return {"cases": len(rows), "with_results": with_results, "empty_result_rate": 1 - with_results / len(rows)}
    ranks = [row["rank"][method] for row in rows]
    return {
        "cases": len(rows),
        **{f"recall_at_{k}": sum(rank is not None and rank <= k for rank in ranks) / len(ranks) for k in (1, 3, 5)},
        "mrr": sum(1.0 / rank for rank in ranks if rank is not None) / len(ranks),
    }


def latency(values: list[float]) -> dict[str, float]:
    p95 = sorted(values)[math.ceil(0.95 * len(values)) - 1]
    return {"p50_ms": round(median(values), 3), "p95_ms": round(p95, 3)}


async def evaluate(spec: dict, dataset_hash: str, *, provider: str = "ollama") -> dict:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    rows = []
    index_started = perf_counter()
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            tenant = Tenant(name="Simulated merchant SOP benchmark", slug="rag-benchmark", data_mode="simulated")
            db.add(tenant)
            db.flush()
            kb = KnowledgeBase(tenant_id=tenant.id, name="Merchant SOP benchmark (simulated)")
            db.add(kb)
            db.commit()
            models = set()
            chunk_count = 0
            for document in spec["documents"]:
                stored = await ingest_document(
                    db, tenant_id=tenant.id, kb_id=kb.id, title=document["title"],
                    filename=f"{document['id']}.md", file_bytes=document["text"].encode("utf-8"),
                    language="en", data_origin=spec["data_origin"], override_embed_provider=provider,
                )
                models.add(stored.metadata_json["embedding_model"])
                chunk_count += stored.chunk_count
            if len(models) != 1:
                raise RuntimeError(f"Benchmark indexed inconsistent embedding models: {models}")
            model = models.pop()
            indexing_ms = round((perf_counter() - index_started) * 1000, 3)
            for document in spec["documents"]:
                for group in GROUPS:
                    for index, query in enumerate(document["queries"][group], 1):
                        case_id = f"{document['id']}:{group}:{index}"
                        started = perf_counter()
                        candidates, meta = await retrieve_knowledge(
                            db, tenant_id=tenant.id, kb_id=kb.id, query=query, top_k=RERANK_CANDIDATE_K,
                            override_embed_provider=provider, with_meta=True,
                        )
                        base_ms = (perf_counter() - started) * 1000
                        if meta["degraded"] or meta["embedding_model"] != model or meta["dim_mismatch_chunks"]:
                            raise RuntimeError(f"Invalid embedding run for {case_id}: {meta}")
                        rerank_started = perf_counter()
                        reranked = rerank_retrieved_candidates(query, candidates)[:TOP_K]
                        rerank_ms = (perf_counter() - rerank_started) * 1000
                        expected = None if group == "unanswerable" else f"{document['id']}.md"
                        top = {"base": candidates[:TOP_K], "reranked": reranked}
                        rows.append({
                            "id": case_id, "group": group, "query": query, "expected_file": expected,
                            "rank": {method: first_rank(hits, expected) if expected else None for method, hits in top.items()},
                            "result_count": {method: len(hits) for method, hits in top.items()},
                            "top1": {method: hits[0]["file_name"] if hits else None for method, hits in top.items()},
                            "base_ms": base_ms, "rerank_ms": rerank_ms,
                        })
            calls, prompt_tokens = db.execute(select(
                func.count(LlmCallLog.id), func.sum(LlmCallLog.prompt_tokens),
            ).where(
                LlmCallLog.tenant_id == tenant.id,
                LlmCallLog.call_type == "embedding",
                LlmCallLog.status == "success",
            )).one()
    finally:
        engine.dispose()

    answerable = [row for row in rows if row["expected_file"]]
    changes = Counter()
    diffs = []
    for row in answerable:
        before = row["rank"]["base"] or (TOP_K + 1)
        after = row["rank"]["reranked"] or (TOP_K + 1)
        direction = "up" if after < before else "down" if after > before else "unchanged"
        changes[direction] += 1
        if direction != "unchanged":
            diffs.append({"id": row["id"], "query": row["query"], "direction": direction, **row["rank"]})

    return {
        "dataset": spec["version"], "dataset_sha256": dataset_hash, "data_origin": spec["data_origin"],
        "documents": len(spec["documents"]), "chunks": chunk_count, "cases": len(rows), "embedding_model": model,
        "top_k": TOP_K, "candidate_k": RERANK_CANDIDATE_K, "indexing_ms": indexing_ms,
        "embedding_usage": {"calls": calls, "estimated_prompt_tokens": prompt_tokens, "reranker_model_calls": 0},
        "latency": {
            "base": latency([row["base_ms"] for row in rows]),
            "reranked": latency([row["base_ms"] + row["rerank_ms"] for row in rows]),
            "reranker_only": latency([row["rerank_ms"] for row in rows]),
        },
        "metrics": {
            method: {
                "answerable": summarize(answerable, method),
                **{group: summarize([row for row in rows if row["group"] == group], method) for group in GROUPS},
            }
            for method in ("base", "reranked")
        },
        "rank_changes": {name: changes[name] for name in ("up", "down", "unchanged")},
        "changed_cases": diffs,
        "per_case": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Write the full machine-readable comparison to stdout")
    parser.add_argument(
        "--offline", action="store_true",
        help="Use deterministic 256-dimensional character n-grams instead of Ollama (pipeline check only)",
    )
    parser.add_argument("--output", type=Path, help="Save full UTF-8 JSON to this path")
    args = parser.parse_args()
    provider = "local_ngram" if args.offline else "ollama"
    report = asyncio.run(evaluate(*load_dataset(), provider=provider))
    report["embedding_provider"] = provider
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    if args.offline:
        print("OFFLINE pipeline check: local character n-grams + BM25. Not a BGE-M3 measurement.")
    print(f"{report['dataset']}: {report['cases']} cases, {report['documents']} docs, {report['chunks']} chunks, "
          f"origin={report['data_origin']}, embedding={report['embedding_model']}")
    for method, metrics in report["metrics"].items():
        print(f"{method}: {report['latency'][method]}")
        for group in ("answerable", *GROUPS):
            row = metrics[group]
            if group == "unanswerable":
                print(f"  {group}: returned candidates for {row['with_results']}/{row['cases']}")
            else:
                print(f"  {group}: n={row['cases']}, R@1={row['recall_at_1']:.2%}, R@3={row['recall_at_3']:.2%}, "
                      f"R@5={row['recall_at_5']:.2%}, MRR={row['mrr']:.4f}")
    print(f"Reranker overhead: {report['latency']['reranker_only']}")
    print(f"Embedding usage: {report['embedding_usage']}")
    print(f"Correct-document rank changes: {report['rank_changes']}")
    for case in report["changed_cases"]:
        print(f"  {case['direction']} {case['id']}: {case['base']} -> {case['reranked']} | {case['query']}")


if __name__ == "__main__":
    main()
