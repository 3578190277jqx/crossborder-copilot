"""Deterministic answerability audit for Workflow B (smart customer service).

Retrieval always returns top-k candidates, even when the knowledge base does not cover the
customer's question (measured across 52/52 unanswerable queries in rag_benchmark_v1.json).
Relying on a single cosine/fused threshold was empirically disproved.

This module enforces a zero-network, auditable gate right after reply generation:
  1. Propagate explicit model `answerability` (`partial` / `insufficient`) into handoff.
  2. Detect abstention phrasing in EN/ZH replies so the system never auto-delivers "I don't
     know" or "please contact support" as a resolved answer.
  3. Require direct evidence: without a matching tool hit (`found=True`) or at least one
     verified citation tag (`llm_cited` / `partially_unverified`), the reply cannot be
     treated as supported — candidate chunks are surfaced only as reference context.
  4. Verify explicit identifiers in the customer question (SKU, order number, policy code)
     actually appear in the cited chunks or deterministic tool outputs.
"""

from __future__ import annotations

import json
import re
from typing import Any

_VALID_STATUSES = frozenset({"supported", "partial", "insufficient"})

_ABSTENTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(don'?t|do not)\s+have\s+(enough\s+)?(information|details|record|data|policy)\b", re.I),
    re.compile(r"\bnot\s+(covered|specified|mentioned|available|stated)\s+(in|by)\s+(our|the)\b", re.I),
    re.compile(r"\b(cannot|can'?t|unable\s+to)\s+(confirm|verify|determine|find|answer)\b", re.I),
    re.compile(r"\bno\s+(matching\s+)?(record|information|policy|details)\s+(found|available)\b", re.I),
    re.compile(r"(未找到|没有|缺乏|缺少).{0,8}(直接依据|相关(信息|政策|规则|记录)|足够信息)"),
    re.compile(r"(知识库|政策|资料).{0,6}(未覆盖|未提及|未说明|没有记载|未收录)"),
    re.compile(r"(无法确认|无法核实|无法确定|无法回答|请联系人工|转交人工)"),
]

_SKU_RE = re.compile(r"\bCB-[A-Z0-9]{2,}-\d{2,}\b", re.I)
ORDER_NO_RE = re.compile(r"\b(?:CB-)?ORD-\d{3,10}\b", re.I | re.ASCII)
_POLICY_CODE_RE = re.compile(r"\b[A-Z]{2,5}-\d{2,4}\b")
_STATUS_TOOLS = {"order_status": "order-status-query", "logistics_tracking": "logistics-tracking"}
_STATUS_FIELDS = {"order-status-query": "status", "logistics-tracking": "current_status"}


def verified_lookups(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A miss echoes the supplied number, which is not evidence of an order."""
    hits = []
    for row in results:
        if not isinstance(row, dict) or row.get("found") is not True:
            continue
        field = _STATUS_FIELDS.get(row.get("tool"))
        if field and str(row.get("order_no") or "").strip() and str(row.get(field) or "").strip():
            hits.append(row)
    return hits


def _extract_query_entities(text: str) -> list[str]:
    """Extract explicit SKU / order / policy codes mentioned in the customer question."""
    raw = text or ""
    entities: list[str] = []
    for pattern in (_SKU_RE, ORDER_NO_RE, _POLICY_CODE_RE):
        for match in pattern.finditer(raw):
            entities.append(match.group(0).upper())
    return list(dict.fromkeys(entities))


def _has_abstention_language(reply_text: str) -> bool:
    text = reply_text or ""
    return any(pat.search(text) for pat in _ABSTENTION_PATTERNS)


def compact_reference_candidates(kb_hits: list[dict[str, Any]], *, limit: int = 2) -> list[dict[str, Any]]:
    """Build a compact, explicitly non-authoritative list of possibly related chunks."""
    out: list[dict[str, Any]] = []
    for hit in (kb_hits or [])[:limit]:
        content = str(hit.get("content") or "")
        out.append(
            {
                "citation_tag": str(hit.get("citation_tag") or ""),
                "doc_title": str(hit.get("doc_title") or ""),
                "score": hit.get("score"),
                "snippet": content[:240],
                "usage": "reference_only",
            }
        )
    return out


def assess_answerability(
    *,
    customer_message: str,
    intent: str,
    reply_text: str,
    declared_answerability: str | None,
    evidence_gap: str = "",
    cited_hits: list[dict[str, Any]],
    kb_hits: list[dict[str, Any]],
    tool_results: list[dict[str, Any]],
    citation_mode: str,
) -> dict[str, Any]:
    """Return a deterministic answerability verdict and handoff recommendation."""
    declared = (declared_answerability or "supported").strip().lower()
    if declared not in _VALID_STATUSES:
        declared = "partial"

    status = declared
    reasons: list[str] = []
    gap_parts: list[str] = [evidence_gap.strip()] if (evidence_gap or "").strip() else []

    if declared == "insufficient":
        reasons.append(f"Model marked answerability as 'insufficient' ({evidence_gap or 'no direct evidence'})")
    elif declared == "partial":
        reasons.append(f"Model marked answerability as 'partial' ({evidence_gap or 'incomplete evidence'})")

    abstention_detected = _has_abstention_language(reply_text)
    if abstention_detected:
        status = "insufficient"
        reasons.append("Reply contains abstention/uncertainty language and must be reviewed by a human")
        if not gap_parts:
            gap_parts.append("回复表达了信息不足或无法确认，需要人工核实。")

    hits = verified_lookups(tool_results)
    required_tool = _STATUS_TOOLS.get(intent)
    matching_orders = {
        str(hit["order_no"]).strip().upper()
        for hit in hits
        if not required_tool or hit["tool"] == required_tool
    }
    # Policy text cannot confirm an individual order, even if it quotes its number.
    mentioned_orders = set(ORDER_NO_RE.findall(f"{customer_message} {reply_text}".upper()))
    missing_orders = mentioned_orders - matching_orders
    if (required_tool and not matching_orders) or missing_orders:
        status = "insufficient"
        reasons.append("No matching order or shipment status from the required lookup")
        gap_parts.append("缺少对应订单或物流状态记录，通用政策无法证明具体订单状态。")
    elif not hits and (
        not cited_hits or citation_mode in ("none", "reference_only", "unverified_only")
    ):
        status = "insufficient"
        reasons.append(
            "No directly cited knowledge base evidence or matching order record; retrieved chunks are reference only"
        )
        if not gap_parts:
            gap_parts.append(
                "知识库未找到直接依据，以下候选仅作参考。"
                if kb_hits
                else "知识库与订单工具均未找到直接依据。"
            )

    query_entities = _extract_query_entities(customer_message)
    missing_entities: list[str] = []
    if query_entities:
        evidence_blob = "\n".join(
            [str(h.get("content") or "") + " " + str(h.get("citation_tag") or "") for h in (cited_hits or [])]
            + [json.dumps(t, ensure_ascii=False, default=str) for t in hits]
        ).upper()
        missing_entities = [ent for ent in query_entities if ent in missing_orders or ent not in evidence_blob]
        if missing_entities:
            status = "insufficient"
            reasons.append(
                f"Query references identifier(s) absent from verified evidence: {', '.join(missing_entities)}"
            )
            gap_parts.append(f"问题中的编号未在已验证依据中出现：{', '.join(missing_entities)}。")

    requires_handoff = status != "supported"
    return {
        "answerability": status,
        "requires_handoff": requires_handoff,
        "evidence_gap": " ".join(dict.fromkeys(gap_parts))[:400],
        "reasons": reasons,
        "missing_query_entities": missing_entities,
        "abstention_detected": abstention_detected,
        "intent": intent,
    }
