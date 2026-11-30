"""Workflow A: Smart Product Listing using LangGraph StateGraph + Skills + HITL Approval."""

import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.product import ProductDraft, ProductLocalization
from app.models.workflow import WorkflowNodeLog, WorkflowRun
from app.services.approval_service import create_approval_task
from app.services.product_service import validate_product_record
from app.skills.executor import skill_executor
from app.workflows.base import create_or_get_workflow_run, event_broker, execute_workflow_node


class ListingWorkflowState(TypedDict, total=False):
    tenant_id: str
    shop_id: str
    product_id: str
    actor_id: str
    workflow_run_id: str
    trace_id: str | None
    product_data: dict[str, Any]
    title_result: dict[str, Any]
    desc_result: dict[str, Any]
    localizations: list[dict[str, Any]]
    compliance_result: dict[str, Any]
    approval_id: str
    status: str


async def run_product_listing_workflow(
    db: Session,
    *,
    tenant_id: str,
    product_id: str,
    actor_id: str,
    trigger_source: str = "manual",
    idempotency_key: str | None = None,
    trace_id: str | None = None,
) -> WorkflowRun:
    product = db.scalar(
        select(ProductDraft).where(ProductDraft.id == product_id, ProductDraft.tenant_id == tenant_id)
    )
    if product is None:
        raise ValueError("Product not found in tenant")

    run, is_hit = create_or_get_workflow_run(
        db,
        tenant_id=tenant_id,
        shop_id=product.shop_id,
        workflow_type="product_listing",
        input_payload={"product_id": product.id, "sku": product.sku, "target_languages": product.target_languages},
        trigger_source=trigger_source,
        created_by=actor_id,
        idempotency_key=idempotency_key,
        trace_id=trace_id,
    )
    if is_hit:
        return run

    # Capture the pre-run status so a failed rerun can never downgrade a product that
    # was already approved/exported. Hardcoding "imported" here silently destroyed
    # approval state whenever a rerun failed (found during Phase 1 takeover).
    previous_status = product.status

    product.status = "processing"
    product.latest_workflow_run_id = run.id
    run.input_payload = {**(run.input_payload or {}), "previous_status": previous_status}
    db.commit()

    t_start = time.perf_counter()

    # Build LangGraph StateGraph
    graph_builder = StateGraph(ListingWorkflowState)

    async def node_validate(state: ListingWorkflowState) -> dict[str, Any]:
        async def _op():
            p = db.get(ProductDraft, state["product_id"])
            ok, errs, normalized = validate_product_record(
                {
                    "sku": p.sku,
                    "source_title": p.source_title,
                    "source_description": p.source_description,
                    "category": p.category,
                    "brand": p.brand,
                    "cost_amount": p.cost_amount,
                    "base_price": p.base_price,
                    "currency": p.currency,
                    "weight_kg": p.weight_kg,
                    "stock_qty": p.stock_qty,
                    "target_platform": p.target_platform,
                    "target_languages": p.target_languages,
                    "attributes": p.attributes_json,
                }
            )
            if not ok:
                raise ValueError("; ".join(errs))
            return {"valid": True, "normalized": normalized}

        res = await execute_workflow_node(
            db, run, step_order=1, node_name="validate_product_data", input_json={"sku": product.sku}, coro_fn=_op
        )
        return {"product_data": res["normalized"]}

    async def node_generate_title(state: ListingWorkflowState) -> dict[str, Any]:
        p = state["product_data"]
        payload = {
            "sku": p["sku"],
            "source_title": p["source_title"],
            "source_description": p["source_description"],
            "category": p["category"],
            "brand": p["brand"],
            "target_platform": p["target_platform"],
            "target_language": "en",
        }

        async def _op():
            return await skill_executor.execute(
                db=db,
                tenant_id=tenant_id,
                skill_id="product-title-generator",
                input_payload=payload,
                agent_name="product_agent",
                actor_id=actor_id,
                actor_permission="write",
                trace_id=trace_id,
                shop_id=product.shop_id,
            )

        res = await execute_workflow_node(
            db, run, step_order=2, node_name="generate_title_seo", input_json=payload, coro_fn=_op, timeout_s=60.0
        )
        return {"title_result": res}

    async def node_generate_desc(state: ListingWorkflowState) -> dict[str, Any]:
        p = state["product_data"]
        payload = {
            "source_title": state["title_result"]["optimized_title"],
            "source_description": p["source_description"] or p["source_title"],
            "category": p["category"],
            "weight_kg": p["weight_kg"],
            "target_platform": p["target_platform"],
        }

        async def _op():
            return await skill_executor.execute(
                db=db,
                tenant_id=tenant_id,
                skill_id="product-description-generator",
                input_payload=payload,
                agent_name="product_agent",
                actor_id=actor_id,
                actor_permission="write",
                trace_id=trace_id,
                shop_id=product.shop_id,
            )

        res = await execute_workflow_node(
            db, run, step_order=3, node_name="generate_description", input_json=payload, coro_fn=_op, timeout_s=60.0
        )
        return {"desc_result": res}

    async def node_localize(state: ListingWorkflowState) -> dict[str, Any]:
        p = state["product_data"]
        langs = p.get("target_languages") or ["en"]
        base_title = state["title_result"]["optimized_title"]
        base_bullets = state["desc_result"]["bullet_points"]
        base_desc = state["desc_result"]["description"]
        base_kw = list(
            dict.fromkeys((state["title_result"].get("seo_keywords") or []) + (state["desc_result"].get("seo_keywords") or []))
        )

        async def _op():
            # Replace previous generated localizations for this draft
            db.execute(
                delete(ProductLocalization).where(
                    ProductLocalization.product_id == product.id,
                    ProductLocalization.tenant_id == tenant_id,
                )
            )
            saved_locs: list[dict[str, Any]] = []
            for lang in langs:
                if lang == "en":
                    loc_data = {
                        "language": "en",
                        "generated_title": base_title,
                        "bullet_points": base_bullets,
                        "generated_description": base_desc,
                        "seo_keywords": base_kw[:10],
                        "localization_notes": "Primary English master listing generated directly.",
                    }
                else:
                    loc_res = await skill_executor.execute(
                        db=db,
                        tenant_id=tenant_id,
                        skill_id="multilingual-localization",
                        input_payload={
                            "target_language": lang,
                            "base_title": base_title,
                            "base_bullets": base_bullets,
                            "base_description": base_desc,
                            "base_seo_keywords": base_kw[:10],
                        },
                        agent_name="product_agent",
                        actor_id=actor_id,
                        actor_permission="write",
                        trace_id=trace_id,
                        shop_id=product.shop_id,
                    )
                    loc_data = {
                        "language": lang,
                        "generated_title": loc_res["localized_title"],
                        "bullet_points": loc_res["localized_bullets"],
                        "generated_description": loc_res["localized_description"],
                        "seo_keywords": loc_res.get("localized_seo_keywords", []),
                        "localization_notes": loc_res.get("localization_notes", ""),
                    }
                db.add(
                    ProductLocalization(
                        tenant_id=tenant_id,
                        product_id=product.id,
                        **loc_data,
                    )
                )
                saved_locs.append(loc_data)
            db.commit()
            return {"count": len(saved_locs), "languages": [x["language"] for x in saved_locs], "localizations": saved_locs}

        res = await execute_workflow_node(
            db,
            run,
            step_order=4,
            node_name="multilingual_localization",
            input_json={"languages": langs},
            coro_fn=_op,
            timeout_s=120.0,
        )
        return {"localizations": res["localizations"]}

    async def node_compliance(state: ListingWorkflowState) -> dict[str, Any]:
        en_loc = next((x for x in state["localizations"] if x["language"] == "en"), state["localizations"][0])
        payload = {
            "title": en_loc["generated_title"],
            "description": en_loc["generated_description"] + "\n" + "\n".join(en_loc["bullet_points"]),
            "target_platform": state["product_data"]["target_platform"],
        }

        async def _op():
            comp = await skill_executor.execute(
                db=db,
                tenant_id=tenant_id,
                skill_id="listing-compliance-check",
                input_payload=payload,
                agent_name="product_agent",
                actor_id=actor_id,
                actor_permission="read",
                trace_id=trace_id,
                shop_id=product.shop_id,
            )
            p_row = db.get(ProductDraft, product.id)
            p_row.compliance_status = comp["compliance_status"]
            p_row.compliance_issues = comp.get("rule_issues", []) + [
                {"rule": "ai_advisory", "severity": "info", "message": msg}
                for msg in comp.get("ai_advisories", [])
            ]
            db.commit()
            return comp

        res = await execute_workflow_node(
            db, run, step_order=5, node_name="compliance_check", input_json=payload, coro_fn=_op, timeout_s=60.0
        )
        return {"compliance_result": res}

    async def node_approval_gate(state: ListingWorkflowState) -> dict[str, Any]:
        comp = state["compliance_result"]
        risk = "high" if comp["compliance_status"] == "blocked" else ("medium" if comp["compliance_status"] == "warning" else "low")
        task = create_approval_task(
            db,
            tenant_id=tenant_id,
            shop_id=product.shop_id,
            workflow_run_id=run.id,
            task_type="product_listing_publish",
            entity_type="product_draft",
            entity_id=product.id,
            title=f"Approve Listing: {product.sku} ({product.target_platform})",
            risk_level=risk,
            summary=(
                f"Generated {len(state['localizations'])} localization(s). "
                f"Compliance status: {comp['compliance_status']}. {comp.get('summary', '')}"
            ),
            payload_json={
                "sku": product.sku,
                "target_platform": product.target_platform,
                "compliance_status": comp["compliance_status"],
                "localizations": state["localizations"],
            },
            requested_by=actor_id,
        )
        p_row = db.get(ProductDraft, product.id)
        p_row.status = "waiting_approval"
        run.status = "waiting_approval"
        run.current_node = "human_approval_gate"
        run.duration_ms = int((time.perf_counter() - t_start) * 1000)
        run.output_payload = {
            "product_id": product.id,
            "sku": product.sku,
            "languages": [l["language"] for l in state["localizations"]],
            "compliance_status": comp["compliance_status"],
            "approval_id": task.id,
            "status": "waiting_approval",
        }
        db.add(
            WorkflowNodeLog(
                workflow_run_id=run.id,
                tenant_id=tenant_id,
                node_name="human_approval_gate",
                step_order=6,
                status="paused",
                input_json={"compliance_status": comp["compliance_status"]},
                output_json={"approval_id": task.id, "awaiting_role": "reviewer|admin"},
                error_message="",
                duration_ms=0,
            )
        )
        db.commit()
        for sk in (run.id, trace_id):
            event_broker.publish(sk, "waiting_approval", {"workflow_run_id": run.id, "approval_id": task.id, "sku": product.sku})
        return {"approval_id": task.id, "status": "waiting_approval"}

    graph_builder.add_node("validate", node_validate)
    graph_builder.add_node("title", node_generate_title)
    graph_builder.add_node("description", node_generate_desc)
    graph_builder.add_node("localize", node_localize)
    graph_builder.add_node("compliance", node_compliance)
    graph_builder.add_node("approval_gate", node_approval_gate)

    graph_builder.add_edge(START, "validate")
    graph_builder.add_edge("validate", "title")
    graph_builder.add_edge("title", "description")
    graph_builder.add_edge("description", "localize")
    graph_builder.add_edge("localize", "compliance")
    graph_builder.add_edge("compliance", "approval_gate")
    graph_builder.add_edge("approval_gate", END)

    compiled = graph_builder.compile()
    try:
        await compiled.ainvoke(
            {
                "tenant_id": tenant_id,
                "shop_id": product.shop_id,
                "product_id": product.id,
                "actor_id": actor_id,
                "workflow_run_id": run.id,
                "trace_id": trace_id,
            }
        )
    except Exception as exc:
        # Defence in depth: an exception may escape without passing through
        # execute_workflow_node (which is the only place that normally marks the run as
        # failed). Without this, the run stays "running" forever and the UI shows a
        # zombie execution that never finishes.
        p_row = db.get(ProductDraft, product.id)
        if p_row:
            p_row.status = previous_status
        run.status = "failed"
        run.error_message = run.error_message or f"Workflow aborted before completion: {exc}"
        db.commit()
        raise

    db.refresh(run)
    return run
