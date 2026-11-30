"""Deterministic grounding audit: are the reply's hard facts really in the cited chunks?

`_verify_citations` answers "does this source exist?". This module answers the harder and
more damaging question: "does the cited text actually support what the reply claims?".

A model can cite a real document and still say "returns accepted within 14 days" when the
policy says 30. That is the failure mode that reaches customers and creates refund
liability, so it is checked mechanically: every sentence carrying a number/identifier
(duration, percentage, money, SKU, date) must have each of those facts present in the
concatenated cited chunks.

Deliberately no model, no network: the output must be reproducible and auditable.
Known limitation: facts written as words ("thirty days") are not extracted — only digits.
"""

from __future__ import annotations

import re
from typing import Any

_NUM = r"(\d+(?:\.\d+)?)"

_FACT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("duration_day", re.compile(rf"{_NUM}\s*(?:business\s+)?(?:days?|天|日)", re.I)),
    ("duration_hour", re.compile(rf"{_NUM}\s*(?:hours?|小时)", re.I)),
    ("duration_week", re.compile(rf"{_NUM}\s*(?:weeks?|周|星期)", re.I)),
    ("duration_month", re.compile(rf"{_NUM}\s*(?:months?|个月)", re.I)),
    ("percent", re.compile(rf"{_NUM}\s*%")),
    ("money", re.compile(rf"[€$£¥]\s?{_NUM}")),
    ("money_code", re.compile(rf"{_NUM}\s*(?:USD|EUR|GBP|JPY|CNY|AUD)", re.I)),
    ("sku", re.compile(r"\b[A-Z]{2,}-[A-Z0-9]{2,}-\d{2,}\b")),
    ("date", re.compile(r"\b\d{4}-\d{2}-\d{2}\b")),
]

# Split on sentence terminators. ASCII punctuation must be followed by whitespace, so a
# decimal like "2.5 hours" is not mistaken for a sentence boundary.
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？])\s*|(?<=[.!?])\s+")


def _norm(value: str) -> str:
    v = (value or "").strip().lower()
    try:
        f = float(v)
    except ValueError:
        return v
    return str(int(f)) if f == int(f) else f"{f:g}"


def extract_facts(text: str) -> list[tuple[str, str]]:
    """(kind, normalised value) pairs, e.g. ('duration_day', '30')."""
    facts: list[tuple[str, str]] = []
    for kind, pattern in _FACT_PATTERNS:
        for match in pattern.finditer(text or ""):
            value = match.group(1) if match.groups() else match.group(0)
            facts.append((kind, _norm(value)))
    # Deduplicate while keeping determinism.
    return list(dict.fromkeys(facts))


def assess_grounding(
    reply_text: str,
    cited_chunk_contents: list[str],
    evidence_texts: list[str] | None = None,
) -> dict[str, Any]:
    """Compare the reply's fact-bearing sentences against the evidence it could have used.

    `evidence_texts` carries non-KB evidence (deterministic order/logistics tool output).
    Without it, a correct order number or delivery ETA sourced from the tool would be
    reported as an unsupported fact - a false positive that erodes trust in the gate.

    `grounding_score` is None when the reply asserts no hard facts (nothing to verify) -
    that is different from 0.0, which means every fact-bearing sentence is unsupported.
    """
    haystack = "\n".join(list(cited_chunk_contents or []) + list(evidence_texts or []))
    hay_facts = set(extract_facts(haystack))

    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(reply_text or "") if s.strip()]
    checked = 0
    supported = 0
    unsupported: list[dict[str, Any]] = []

    for sentence in sentences:
        facts = extract_facts(sentence)
        if not facts:
            continue
        checked += 1
        missing = [f for f in facts if f not in hay_facts]
        if missing:
            unsupported.append(
                {
                    "sentence": sentence[:240],
                    "facts": [f"{kind}:{value}" for kind, value in missing],
                }
            )
        else:
            supported += 1

    score = round(supported / checked, 4) if checked else None
    return {
        "grounding_score": score,
        "checked_sentences": checked,
        "supported_sentences": supported,
        "unsupported_sentences": unsupported,
        "unsupported_fact_count": sum(len(u["facts"]) for u in unsupported),
        "cited_chunk_count": len(cited_chunk_contents or []),
    }
