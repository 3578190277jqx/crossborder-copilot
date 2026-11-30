"""Deterministic compliance rule pre-check script."""

from typing import Any

from app.services.product_service import run_deterministic_compliance_rules


def run(payload: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    blob = f"{payload.get('title', '')}\n{payload.get('description', '')}"
    platform = payload.get("target_platform", "shopify")
    res = run_deterministic_compliance_rules(blob, platform)
    return {
        "compliance_status": res["compliance_status"],
        "rule_issues": res["rule_issues"],
        "ai_advisories": [],
        "summary": f"Deterministic rule scan found {len(res['rule_issues'])} issue(s).",
    }
