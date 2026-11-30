"""Numeric consistency audit for AI-written report narrative.

The daily report narrative (executive summary, key findings, recommendations) is written by
an LLM, while every number in the report body comes from `finance_service`. The gap between
those two facts is where "the model quietly recalculated the margin" lives.

This module extracts metric claims from the narrative text ("gross margin 62%", "revenue
$1,234.00", "12 orders") and compares them against the deterministic metrics that were
produced by finance_service. Mismatches do not silently rewrite the model's prose - the
report is stored with an explicit `consistency` block so the reader sees which sentences do
not reconcile with the ledger numbers.

Deterministic, offline, reproducible. English + Chinese keywords are both handled.
"""

from __future__ import annotations

import re
from typing import Any

# (keywords, metric field, absolute tolerance)
# Longer/more specific keywords must come first so "毛利率" is not matched as "毛利".
_METRIC_CLAIMS: list[tuple[tuple[str, ...], str, float]] = [
    (("毛利率", "gross margin", "margin rate"), "gross_margin_pct", 0.5),
    (("净销售额", "net revenue", "net sales"), "net_revenue", 1.0),
    (("退款率", "refund rate"), "refund_rate_pct", 0.5),
    (("退款金额", "refund amount"), "refund_amount", 1.0),
    (("销售额", "gmv", "gross revenue", "total revenue"), "gross_revenue", 1.0),
    (("毛利", "gross profit"), "gross_profit", 1.0),
    (("采购成本", "cogs"), "cogs_amount", 1.0),
    (("平台佣金", "platform fee", "commission"), "platform_fee", 1.0),
    (("物流运费", "shipping cost", "freight"), "shipping_cost", 1.0),
    (("订单数", "order count", "number of orders"), "order_count", 0.5),
    (("客单价", "average order value", "aov"), "avg_order_value", 1.0),
]

_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")

# A claim only counts when the number sits in the *same sentence* as the metric keyword.
# A ±N-character window would drag numbers across sentence boundaries: "退款率略高，需加强…
# …较前7天增长显著" would read 7 as a refund-rate claim and report a false mismatch.
_SENTENCE_BREAKS = "。！？\n"


def _sentence_span(text: str, start: int, end: int) -> tuple[int, int]:
    """Return the sentence boundaries enclosing text[start:end]."""
    left = 0
    for i in range(start - 1, -1, -1):
        if text[i] in _SENTENCE_BREAKS:
            left = i + 1
            break
    right = len(text)
    for i in range(end, len(text)):
        if text[i] in _SENTENCE_BREAKS:
            right = i
            break
    return left, right


def _to_float(raw: str) -> float | None:
    cleaned = raw.replace(",", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _narrative_text(ai_analysis: dict[str, Any]) -> str:
    parts = [str(ai_analysis.get("executive_summary", "") or "")]
    for key in ("key_findings", "action_recommendations"):
        value = ai_analysis.get(key) or []
        if isinstance(value, list):
            parts.extend(str(v) for v in value)
        else:
            parts.append(str(value))
    return "\n".join(parts)


def audit_report_consistency(ai_analysis: dict[str, Any], metrics: dict[str, Any]) -> dict[str, Any]:
    """Return which numeric claims in the narrative do NOT reconcile with `metrics`.

    `status` is:
      - "no_claims"      narrative asserts no metric numbers (nothing to verify)
      - "consistent"     every claim matches the deterministic value
      - "mismatch"       at least one claim contradicts it
    """
    text = _narrative_text(ai_analysis)
    claims: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    consumed: list[tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in consumed)

    for keywords, field, tolerance in _METRIC_CLAIMS:
        expected = metrics.get(field)
        if expected is None or isinstance(expected, bool):
            continue
        try:
            expected_f = float(expected)
        except (TypeError, ValueError):
            continue

        for keyword in keywords:
            for match in re.finditer(re.escape(keyword), text, re.IGNORECASE):
                # "毛利" must not match inside "毛利率": a longer, more specific keyword that
                # already consumed this span wins, otherwise the margin percentage would be
                # compared against the gross-profit amount and reported as a mismatch.
                if _overlaps(match.start(), match.end()):
                    continue
                s_start, s_end = _sentence_span(text, match.start(), match.end())
                window = text[s_start:s_end]
                numbers = [n for n in (_to_float(m.group(0)) for m in _NUMBER.finditer(window)) if n is not None]
                if not numbers:
                    # The keyword is mentioned without any number in the same sentence:
                    # nothing was asserted, so there is nothing to reconcile.
                    continue
                consumed.append((match.start(), match.end()))

                best = min(numbers, key=lambda n: abs(n - expected_f))
                ok = abs(best - expected_f) <= tolerance
                claim = {
                    "field": field,
                    "keyword": keyword,
                    "claimed": best,
                    "expected": round(expected_f, 4),
                    "matched": ok,
                    "sentence": window.strip()[:200],
                }
                claims.append(claim)
                if not ok:
                    mismatches.append(claim)

    if not claims:
        status = "no_claims"
    elif mismatches:
        status = "mismatch"
    else:
        status = "consistent"

    return {
        "status": status,
        "checked_claims": len(claims),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "claims": claims,
    }
