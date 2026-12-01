"""Unified Agent Orchestrator: intent recognition, dynamic Skill discovery, single-agent vs workflow routing, trace recording."""

import re
import time
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser, detect_prompt_injection
from app.llm.gateway import llm_gateway
from app.models.observability import AgentSpan, AgentTrace, AuditLog, LlmCallLog
from app.models.product import ProductDraft
from app.models.support import CustomerSession
from app.models.tenant import Shop
from app.skills.executor import skill_executor
from app.skills.registry import skills_registry
from app.workflows.base import event_broker
from app.workflows.cs_workflow import run_customer_service_workflow
from app.workflows.daily_report_workflow import run_daily_report_workflow
from app.workflows.listing_workflow import run_product_listing_workflow


class RoutePlan(BaseModel):
    intent: str = Field(description="One of: product_listing, customer_service, daily_report, order_lookup, inventory_check, profit_calc, general_ops")
    routed_agent: str = Field(description="One of: product_agent, cs_agent, order_agent, operation_agent")
    execution_strategy: str = Field(description="workflow or single_skill or direct_qa")
    selected_skills: list[str] = Field(default_factory=list)
    extracted_sku: str | None = None
    extracted_order_no: str | None = None
    reasoning: str = ""


_SKU_RE = re.compile(r"\b(CB-[A-Z]+-\d+)\b", re.I)
_ORD_RE = re.compile(r"\b(CB-ORD-\d+|ORD-\d+)\b", re.I)


class AgentOrchestrator:
    async def run_task(
        self,
        *,
        db: Session,
        user: CurrentUser,
        query: str,
        shop_id: str | None = None,
        context_params: dict[str, Any] | None = None,
        existing_trace_id: str | None = None,
    ) -> AgentTrace:
        t0 = time.perf_counter()
        ctx_params = context_params or {}

        if not shop_id:
            shop = db.scalar(select(Shop).where(Shop.tenant_id == user.tenant_id))
            shop_id = shop.id if shop else None

        trace = db.get(AgentTrace, existing_trace_id) if existing_trace_id else None
        if trace is None:
            trace = AgentTrace(
                tenant_id=user.tenant_id,
                shop_id=shop_id,
                user_id=user.user_id,
                user_query=query,
                status="running",
            )
            db.add(trace)
        else:
            trace.status = "running"
        db.commit()
        db.refresh(trace)

        event_broker.publish(trace.id, "trace_started", {"trace_id": trace.id, "query": query})

        try:
            suspicious, rules = detect_prompt_injection(query)
            if suspicious:
                db.add(
                    AuditLog(
                        tenant_id=user.tenant_id,
                        actor_id=user.user_id,
                        action="orchestrator_prompt_injection_flagged",
                        resource_type="agent_trace",
                        resource_id=trace.id,
                        risk_flag="high",
                        details_json={"rules": rules},
                    )
                )
                db.commit()

            # Step 1: Discover enabled skills dynamically
            available_skills = skills_registry.list_skills(db, enabled_only=True)
            skills_summary = [
                {"id": s.skill_id, "category": s.manifest["category"], "description": s.manifest["description"]}
                for s in available_skills
            ]

            plan_t0 = time.perf_counter()
            plan = await self._classify_and_plan(db, user.tenant_id, query, skills_summary, trace.id)
            plan_ms = int((time.perf_counter() - plan_t0) * 1000)

            trace.detected_intent = plan.intent
            trace.routed_agent = plan.routed_agent
            trace.plan_json = plan.selected_skills
            db.add(
                AgentSpan(
                    trace_id=trace.id,
                    tenant_id=user.tenant_id,
                    span_type="planner",
                    name="orchestrator_intent_router",
                    status="completed",
                    input_json={"query": query, "discovered_skills_count": len(skills_summary)},
                    output_json=plan.model_dump(),
                    duration_ms=plan_ms,
                )
            )
            db.commit()
            event_broker.publish(trace.id, "plan_ready", plan.model_dump())

            # Step 2: Route to Workflow or single Agent Skill (never force multi-agent for simple tasks)
            final_output = await self._dispatch_plan(
                db=db,
                user=user,
                shop_id=shop_id,
                trace=trace,
                query=query,
                plan=plan,
                ctx_params=ctx_params,
            )

            # Aggregate real token & cost usage from llm_call_logs
            llm_rows = db.scalars(
                select(LlmCallLog).where(LlmCallLog.trace_id == trace.id, LlmCallLog.tenant_id == user.tenant_id)
            ).all()
            trace.total_tokens = sum(r.total_tokens for r in llm_rows)
            trace.total_cost_usd = round(sum(r.cost_usd for r in llm_rows), 8)
            trace.final_output = final_output
            trace.status = "waiting_approval" if final_output.get("status") == "waiting_approval" else "completed"
            trace.duration_ms = int((time.perf_counter() - t0) * 1000)
            db.commit()
            db.refresh(trace)

            event_broker.publish(trace.id, "trace_completed", {"trace_id": trace.id, "output": final_output})
            return trace
        except PermissionError as exc:
            trace.status = "failed"
            trace.error_message = str(exc)
            trace.duration_ms = int((time.perf_counter() - t0) * 1000)
            db.commit()
            event_broker.publish(trace.id, "trace_failed", {"trace_id": trace.id, "error": str(exc)})
            raise
        except Exception as exc:
            trace.status = "failed"
            trace.error_message = str(exc)
            trace.duration_ms = int((time.perf_counter() - t0) * 1000)
            db.commit()
            event_broker.publish(trace.id, "trace_failed", {"trace_id": trace.id, "error": str(exc)})
            return trace

    async def _classify_and_plan(
        self,
        db: Session,
        tenant_id: str,
        query: str,
        skills_summary: list[dict[str, str]],
        trace_id: str,
    ) -> RoutePlan:
        sku_match = _SKU_RE.search(query)
        ord_match = _ORD_RE.search(query)
        q_lower = query.lower()

        # Deterministic fast-path for explicit unambiguous commands to save latency & cost
        if any(k in q_lower for k in ("上架", "listing", "多语言", "localize")) and sku_match:
            return RoutePlan(
                intent="product_listing",
                routed_agent="product_agent",
                execution_strategy="workflow",
                selected_skills=[
                    "product-title-generator",
                    "product-description-generator",
                    "multilingual-localization",
                    "listing-compliance-check",
                ],
                extracted_sku=sku_match.group(1).upper(),
                reasoning="Detected product listing workflow request with explicit SKU.",
            )
        if any(k in q_lower for k in ("日报", "daily report", "经营报告", "operation report")):
            return RoutePlan(
                intent="daily_report",
                routed_agent="operation_agent",
                execution_strategy="workflow",
                selected_skills=["profit-calculator", "inventory-alert", "daily-operation-report"],
                reasoning="Detected daily operation report workflow request.",
            )
        if ord_match and any(k in q_lower for k in ("物流", "快递", "track", "shipping", "order", "订单")):
            return RoutePlan(
                intent="order_lookup",
                routed_agent="order_agent",
                execution_strategy="single_skill",
                selected_skills=["order-status-query", "logistics-tracking"],
                extracted_order_no=ord_match.group(1).upper(),
                reasoning="Simple deterministic order & logistics query routed to single Order Agent.",
            )
        if any(k in q_lower for k in ("库存预警", "inventory alert", "低库存", "补货")):
            return RoutePlan(
                intent="inventory_check",
                routed_agent="operation_agent",
                execution_strategy="single_skill",
                selected_skills=["inventory-alert"],
                reasoning="Simple deterministic inventory alert query routed to Operation Agent.",
            )

        # Otherwise use Unified LLM Gateway planner
        sys_prompt = (
            "You are the Agent Orchestrator for a Cross-Border E-Commerce SaaS platform.\n"
            "Available enabled Skills:\n"
            f"{skills_summary}\n\n"
            "Classify the operator request and route to the simplest effective agent/workflow.\n"
            "Never force multi-agent collaboration if a single skill handles it."
        )
        plan, _ = await llm_gateway.structured_output(
            tenant_id=tenant_id,
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": query},
            ],
            schema_model=RoutePlan,
            trace_id=trace_id,
            db=db,
        )
        if sku_match and not plan.extracted_sku:
            plan.extracted_sku = sku_match.group(1).upper()
        if ord_match and not plan.extracted_order_no:
            plan.extracted_order_no = ord_match.group(1).upper()
        return plan

    async def _dispatch_plan(
        self,
        *,
        db: Session,
        user: CurrentUser,
        shop_id: str | None,
        trace: AgentTrace,
        query: str,
        plan: RoutePlan,
        ctx_params: dict[str, Any],
    ) -> dict[str, Any]:
        t0 = time.perf_counter()

        if plan.intent == "product_listing":
            if not user.has_permission("write"):
                db.add(
                    AuditLog(
                        tenant_id=user.tenant_id,
                        actor_id=user.user_id,
                        action="orchestrator_rbac_denied",
                        resource_type="workflow",
                        resource_id="product_listing",
                        risk_flag="high",
                        details_json={"role": user.role, "intent": plan.intent},
                    )
                )
                db.commit()
                raise PermissionError(f"Role '{user.role}' cannot execute product_listing workflow via Agent Workbench")
            sku = ctx_params.get("sku") or plan.extracted_sku
            product = None
            if ctx_params.get("product_id"):
                product = db.scalar(
                    select(ProductDraft).where(ProductDraft.id == ctx_params["product_id"], ProductDraft.tenant_id == user.tenant_id)
                )
            elif sku:
                product = db.scalar(
                    select(ProductDraft).where(ProductDraft.sku == sku, ProductDraft.tenant_id == user.tenant_id)
                )
            else:
                product = db.scalar(
                    select(ProductDraft).where(ProductDraft.tenant_id == user.tenant_id).order_by(ProductDraft.created_at.desc())
                )
            if product is None:
                return {"message": "No product draft found in tenant. Please import a product first."}

            wf = await run_product_listing_workflow(
                db,
                tenant_id=user.tenant_id,
                product_id=product.id,
                actor_id=user.user_id,
                trigger_source="agent",
                trace_id=trace.id,
            )
            db.add(
                AgentSpan(
                    trace_id=trace.id,
                    tenant_id=user.tenant_id,
                    span_type="workflow",
                    name="workflow_product_listing",
                    status="completed",
                    input_json={"sku": product.sku},
                    output_json=wf.output_payload,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            )
            db.commit()
            return {"workflow_run_id": wf.id, "workflow_type": "product_listing", **wf.output_payload}

        if plan.intent == "daily_report":
            if not user.has_permission("write"):
                db.add(
                    AuditLog(
                        tenant_id=user.tenant_id,
                        actor_id=user.user_id,
                        action="orchestrator_rbac_denied",
                        resource_type="workflow",
                        resource_id="daily_operation_report",
                        risk_flag="high",
                        details_json={"role": user.role, "intent": plan.intent},
                    )
                )
                db.commit()
                raise PermissionError(f"Role '{user.role}' cannot execute daily_operation_report workflow via Agent Workbench")
            target_shop = shop_id or ""
            wf = await run_daily_report_workflow(
                db,
                tenant_id=user.tenant_id,
                shop_id=target_shop,
                actor_id=user.user_id,
                trigger_source="agent",
                trace_id=trace.id,
            )
            db.add(
                AgentSpan(
                    trace_id=trace.id,
                    tenant_id=user.tenant_id,
                    span_type="workflow",
                    name="workflow_daily_operation_report",
                    status="completed",
                    input_json={"shop_id": target_shop},
                    output_json=wf.output_payload,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            )
            db.commit()
            return {"workflow_run_id": wf.id, "workflow_type": "daily_operation_report", **wf.output_payload}

        if plan.intent == "customer_service":
            sess_id = ctx_params.get("session_id")
            if not sess_id:
                sess = CustomerSession(
                    tenant_id=user.tenant_id,
                    shop_id=shop_id or "",
                    customer_name="Workbench Simulation Buyer",
                    channel="agent_workbench",
                    order_no=plan.extracted_order_no,
                    data_origin="simulated",
                )
                db.add(sess)
                db.commit()
                db.refresh(sess)
                sess_id = sess.id
            wf = await run_customer_service_workflow(
                db,
                tenant_id=user.tenant_id,
                session_id=sess_id,
                customer_message=query,
                actor_id=user.user_id,
                trigger_source="agent",
                trace_id=trace.id,
            )
            db.add(
                AgentSpan(
                    trace_id=trace.id,
                    tenant_id=user.tenant_id,
                    span_type="workflow",
                    name="workflow_customer_service",
                    status="completed",
                    input_json={"session_id": sess_id},
                    output_json=wf.output_payload,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            )
            db.commit()
            return {"workflow_run_id": wf.id, "workflow_type": "customer_service", "session_id": sess_id, **wf.output_payload}

        if plan.intent == "order_lookup" and plan.extracted_order_no:
            ord_res = await skill_executor.execute(
                db=db,
                tenant_id=user.tenant_id,
                skill_id="order-status-query",
                input_payload={"order_no": plan.extracted_order_no},
                agent_name="order_agent",
                actor_id=user.user_id,
                actor_permission="read",
                trace_id=trace.id,
            )
            trk_res = await skill_executor.execute(
                db=db,
                tenant_id=user.tenant_id,
                skill_id="logistics-tracking",
                input_payload={"order_no": plan.extracted_order_no},
                agent_name="order_agent",
                actor_id=user.user_id,
                actor_permission="read",
                trace_id=trace.id,
            )
            out = {"order": ord_res, "shipment": trk_res}
            db.add(
                AgentSpan(
                    trace_id=trace.id,
                    tenant_id=user.tenant_id,
                    span_type="skill",
                    name="order_and_logistics_lookup",
                    status="completed",
                    input_json={"order_no": plan.extracted_order_no},
                    output_json=out,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            )
            db.commit()
            return out

        if plan.intent == "inventory_check":
            inv_res = await skill_executor.execute(
                db=db,
                tenant_id=user.tenant_id,
                skill_id="inventory-alert",
                input_payload={"shop_id": shop_id or ""},
                agent_name="operation_agent",
                actor_id=user.user_id,
                actor_permission="read",
                trace_id=trace.id,
                shop_id=shop_id,
            )
            db.add(
                AgentSpan(
                    trace_id=trace.id,
                    tenant_id=user.tenant_id,
                    span_type="skill",
                    name="inventory-alert",
                    status="completed",
                    input_json={"shop_id": shop_id},
                    output_json=inv_res,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            )
            db.commit()
            return inv_res

        # General grounded ops Q&A via LLM Gateway + KB retrieval
        kb_res = await skill_executor.execute(
            db=db,
            tenant_id=user.tenant_id,
            skill_id="knowledge-retrieval",
            input_payload={"query": query, "top_k": 3},
            agent_name="orchestrator",
            actor_id=user.user_id,
            actor_permission="read",
            trace_id=trace.id,
            shop_id=shop_id,
        )
        llm_res = await llm_gateway.chat(
            tenant_id=user.tenant_id,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are CrossBorder Copilot Operations Assistant. Answer concisely based ONLY on provided knowledge context. "
                        "If metrics or orders are needed, direct the operator to trigger the corresponding workflow or provide an order/SKU ID."
                    ),
                },
                {"role": "user", "content": f"Query: {query}\nKnowledge Hits: {kb_res['hits']}"},
            ],
            trace_id=trace.id,
            db=db,
        )
        out = {"answer": llm_res.content, "knowledge_hits": kb_res["hits"]}
        db.add(
            AgentSpan(
                trace_id=trace.id,
                tenant_id=user.tenant_id,
                span_type="llm",
                name="general_ops_response",
                status="completed",
                input_json={"query": query},
                output_json={"answer_preview": llm_res.content[:200]},
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        )
        db.commit()
        return out


orchestrator = AgentOrchestrator()
