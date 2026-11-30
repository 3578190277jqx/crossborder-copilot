"""Repeatable RAG retrieval benchmark.

Runs a fixed query set against the live tenant knowledge base and reports
Recall@k / MRR / top-1 accuracy, plus the retrieval mode actually used.

Usage:
    ./.venv/Scripts/python.exe scripts/rag_eval.py            # human readable
    ./.venv/Scripts/python.exe scripts/rag_eval.py --json      # machine readable

The golden set is doc-category based on purpose: a support answer is grounded only if
the right *document* is retrieved, not necessarily the same chunk index.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services.rag_service import retrieve_knowledge  # noqa: E402

# (query, expected doc_category) — paraphrased/semantic questions: dense retrieval should win.
SEMANTIC_GOLDEN: list[tuple[str, str]] = [
    ("How long is the return window for unopened items?", "after_sales"),
    ("退货窗口期是多少天", "after_sales"),
    ("收到损坏商品怎么办", "after_sales"),
    ("Orders over 50 USD refund requires specialist approval?", "after_sales"),
    ("How many business days to ship to Germany?", "logistics"),
    ("美国发货几天能到", "logistics"),
    ("customs clearance delays what should support do", "logistics"),
    ("日本配送时效", "logistics"),
    ("Does the espresso maker charge via USB-C?", "product_info"),
    ("露营灯电池是什么规格", "product_info"),
    ("red blinking light on espresso maker", "product_info"),
    ("咖啡机能连续做多少杯", "product_info"),
    ("客户情绪激动要求退款该怎么处理", "sop"),
    ("when must I hand off to a human agent?", "sop"),
    ("物流单号能不能凭记忆回答", "sop"),
    ("索赔超过阈值怎么办", "sop"),
]

# Verbatim identifiers/numbers: BM25 (exact token match) should be competitive here,
# and this is the regime where pure-dense retrieval usually degrades.
EXACT_GOLDEN: list[tuple[str, str]] = [
    ("CB-ELEC-001", "product_info"),
    ("7500mAh battery", "product_info"),
    ("UN38.3 certified", "product_info"),
    ("IOSS VAT pre-cleared", "logistics"),
    ("EUR 150 threshold", "logistics"),
    ("5V/2A adapter", "product_info"),
]

GOLDEN: list[tuple[str, str, str]] = (
    [("semantic", q, c) for q, c in SEMANTIC_GOLDEN] + [("exact", q, c) for q, c in EXACT_GOLDEN]
)


async def evaluate(tenant_id: str, top_k: int = 5, vector_weight: float | None = None) -> dict:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    Session = sessionmaker(bind=engine)

    per_case = []
    subsets: dict[str, dict[str, float]] = {}

    with Session() as db:
        for subset, query, expected in GOLDEN:
            results = await retrieve_knowledge(
                db,
                tenant_id=tenant_id,
                query=query,
                top_k=top_k,
                vector_weight=vector_weight,
            )
            ranks = [i + 1 for i, r in enumerate(results) if r["doc_category"] == expected]
            first = ranks[0] if ranks else None
            rr = (1.0 / first) if first else 0.0

            agg = subsets.setdefault(subset, {"n": 0, "h1": 0, "h3": 0, "h5": 0, "rr": 0.0})
            agg["n"] += 1
            agg["rr"] += rr
            for k in (1, 3, 5):
                if first is not None and first <= k:
                    agg[f"h{k}"] += 1

            mode = results[0]["embedding_model"] if results else "no_result"
            per_case.append(
                {
                    "subset": subset,
                    "query": query,
                    "expected": expected,
                    "first_correct_rank": first,
                    "retrieval_mode": mode,
                    "top3": [
                        {"cat": r["doc_category"], "score": r["score"],
                         "vec": r["vector_score"], "lex": r["lexical_score"]}
                        for r in results[:3]
                    ],
                }
            )

    def pct(hit: int, n: int) -> float:
        return round(hit / n, 4) if n else 0.0

    n = len(GOLDEN)
    by_subset = {
        name: {
            "cases": a["n"],
            "recall_at_1": pct(a["h1"], a["n"]),
            "recall_at_3": pct(a["h3"], a["n"]),
            "recall_at_5": pct(a["h5"], a["n"]),
            "mrr": round(a["rr"] / a["n"], 4) if a["n"] else 0.0,
        }
        for name, a in subsets.items()
    }

    return {
        "cases": n,
        "top_k": top_k,
        "recall_at_1": pct(sum(a["h1"] for a in subsets.values()), n),
        "recall_at_3": pct(sum(a["h3"] for a in subsets.values()), n),
        "recall_at_5": pct(sum(a["h5"] for a in subsets.values()), n),
        "mrr": round(sum(a["rr"] for a in subsets.values()) / n, 4),
        "by_subset": by_subset,
        "per_case": per_case,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument(
        "--vector-weight",
        type=float,
        default=None,
        help="ablation: 0 = pure BM25, 1 = pure dense; default 0.55 hybrid",
    )
    args = ap.parse_args()

    settings = get_settings()
    engine = create_engine(settings.database_url)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        tenant = db.scalar(select(Tenant))
        tenant_id = tenant.id

    report = asyncio.run(evaluate(tenant_id, top_k=args.top_k, vector_weight=args.vector_weight))

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    print(f"tenant={tenant_id}  cases={report['cases']}  top_k={report['top_k']}  "
          f"vector_weight={args.vector_weight if args.vector_weight is not None else '0.55 (default)'}")
    print(f"Recall@1 = {report['recall_at_1']:.2%}")
    print(f"Recall@3 = {report['recall_at_3']:.2%}")
    print(f"Recall@5 = {report['recall_at_5']:.2%}")
    print(f"MRR      = {report['mrr']:.4f}")
    print()
    for name, m in report["by_subset"].items():
        print(f"  [{name:8}] n={m['cases']:2}  R@1={m['recall_at_1']:.2%}  "
              f"R@3={m['recall_at_3']:.2%}  MRR={m['mrr']:.4f}")
    print()
    fails = [c for c in report["per_case"] if c["first_correct_rank"] is None]
    print(f"完全未命中: {len(fails)}/{report['cases']}")
    for c in fails:
        top = c["top3"][0] if c["top3"] else {}
        print(f"  x [{c['expected']:12}] {c['query'][:46]:46} top1={top.get('cat')} "
              f"score={top.get('score')} vec={top.get('vec')} lex={top.get('lex')}")


if __name__ == "__main__":
    main()
