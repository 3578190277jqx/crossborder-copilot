"""Workflow B: Smart Customer Service using LangGraph StateGraph + RAG + Deterministic Order Tools."""

import json
import re
import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import detect_prompt_injection, mask_pii
from app.models.observability import AuditLog
from app.models.support import CustomerMessage, CustomerSession, SupportTicket
from app.models.workflow import WorkflowRun
from app.services.answerability_service import assess_answerability, compact_reference_candidates
from app.services.approval_service import create_approval_task
from app.services.grounding_service import assess_grounding
from app.services.support_delivery_service import deliver_reply
from app.skills.executor import skill_executor
from app.workflows.base import create_or_get_workflow_run, event_broker, execute_workflow_node

_ORDER_NO_RE = re.compile(r"\b(CB-ORD-\d{3,10}|ORD-\d{3,10})\b", re.I)
_HISTORY_LIMIT = 6


def _load_history(db: Session, *, session_id: str, exclude_run_id: str, limit: int = _HISTORY_LIMIT) -> list[dict[str, Any]]:
    """Recent turns for multi-turn grounding (PII-masked, current turn excluded)."""
    rows = db.scalars(
        select(CustomerMessage)
        .where(
            CustomerMessage.session_id == session_id,
            (CustomerMessage.workflow_run_id.is_(None)) | (CustomerMessage.workflow_run_id != exclude_run_id),
        )
        .order_by(CustomerMessage.created_at.desc())
        .limit(limit)
    ).all()
    return [
        {"sender": m.sender, "content": mask_pii(m.content)[:600]}
        for m in reversed(rows)
    ]


def _verify_citations(
    raw_cited: list[Any] | None,
    kb_hits: list[dict[str, Any]],
    *,
    answerability: str = "supported",
) -> tuple[list[dict[str, Any]], list[str], str, list[dict[str, Any]]]:
    """Keep only citation tags that correspond to a chunk retrieved in this turn.

    The model can emit `[source:Some Policy#chunk-9]` for a document it never saw, or return
    no citations at all on an unanswerable question. Neither invented tags nor un-cited
    top-k candidates may be promoted into authoritative `cited_hits`. Candidate chunks are
    returned separately as `reference_hits` so the UI can show them as non-authoritative context.
    """
    by_tag = {h["citation_tag"]: h for h in kb_hits}
    raw = [t for t in (raw_cited or []) if isinstance(t, str)]
    verified = [t for t in raw if t in by_tag]
    unverified = [t for t in raw if t not in by_tag]
    declared = (answerability or "supported").strip().lower()

    if declared == "insufficient":
        mode = "reference_only" if kb_hits else "none"
        return [], unverified, mode, kb_hits[:2]
    if verified:
        mode = "partially_unverified" if unverified else "llm_cited"
        return [by_tag[t] for t in verified], unverified, mode, []
    if unverified:
        return [], unverified, "unverified_only", kb_hits[:2]
    if kb_hits:
        return [], [], "reference_only", kb_hits[:2]
    return [], [], "none", []


class CSWorkflowState(TypedDict, total=False):
    tenant_id: str
    shop_id: str
    session_id: str
    customer_message: str
    known_order_no: str | None
    actor_id: str
    workflow_run_id: str
    trace_id: str | None
    injection_flagged: bool
    injection_rules: list[str]
    intent_result: dict[str, Any]
    knowledge_hits: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    reply_result: dict[str, Any]
    ai_message_id: str
    ticket_id: str | None
    approval_id: str | None
    requires_human_handoff: bool
    delivery: dict[str, Any]


async def run_customer_service_workflow(
    db: Session,
    *,
    tenant_id: str,
    session_id: str,
    customer_message: str,
    actor_id: str,
    trigger_source: str = "manual",
    idempotency_key: str | None = None,
    trace_id: str | None = None,
    override_embed_provider: str | None = None,
) -> WorkflowRun:
    session = db.scalar(
        select(CustomerSession).where(CustomerSession.id == session_id, CustomerSession.tenant_id == tenant_id)
    )
    if session is None:
        raise ValueError("Customer session not found in tenant")

    run, is_hit = create_or_get_workflow_run(
        db,
        tenant_id=tenant_id,
        shop_id=session.shop_id,
        workflow_type="customer_service",
        input_payload={"session_id": session_id, "message_preview": mask_pii(customer_message[:200])},
        trigger_source=trigger_source,
        created_by=actor_id,
        idempotency_key=idempotency_key,
        trace_id=trace_id,
    )
    if is_hit:
        return run

    t_start = time.perf_counter()
    graph_builder = StateGraph(CSWorkflowState)

    async def node_security_and_ingest(state: CSWorkflowState) -> dict[str, Any]:
        async def _op():
            suspicious, rules = detect_prompt_injection(state["customer_message"])
            msg_row = CustomerMessage(
                tenant_id=tenant_id,
                session_id=session.id,
                sender="customer",
                content=state["customer_message"],
                language=session.detected_language,
                prompt_injection_flagged=suspicious,
                workflow_run_id=run.id,
            )
            db.add(msg_row)
            if suspicious:
                db.add(
                    AuditLog(
                        tenant_id=tenant_id,
                        actor_id=actor_id,
                        action="cs_prompt_injection_blocked",
                        resource_type="customer_session",
                        resource_id=session.id,
                        risk_flag="high",
                        details_json={"rules": rules, "preview": mask_pii(state["customer_message"][:160])},
                    )
                )
            db.commit()
            return {"injection_flagged": suspicious, "injection_rules": rules, "customer_message_id": msg_row.id}

        res = await execute_workflow_node(
            db,
            run,
            step_order=1,
            node_name="ingest_and_security_scan",
            input_json={"session_id": session.id},
            coro_fn=_op,
        )
        return {"injection_flagged": res["injection_flagged"], "injection_rules": res["injection_rules"]}

    async def node_classify_intent(state: CSWorkflowState) -> dict[str, Any]:
        payload = {"message": state["customer_message"], "known_order_no": state.get("known_order_no") or ""}

        async def _op():
            intent = await skill_executor.execute(
                db=db,
                tenant_id=tenant_id,
                skill_id="customer-intent-classifier",
                input_payload=payload,
                agent_name="cs_agent",
                actor_id=actor_id,
                actor_permission="read",
                trace_id=trace_id,
                shop_id=session.shop_id,
            )
            # Regex safety extract for order number if LLM missed it
            if not intent.get("extracted_order_no"):
                m = _ORDER_NO_RE.search(state["customer_message"])
                if m:
                    intent["extracted_order_no"] = m.group(1).upper()
                    intent["needs_order_lookup"] = True
            session.detected_language = intent.get("language", "en")
            if intent.get("extracted_order_no"):
                session.order_no = intent["extracted_order_no"]
            db.commit()
            return intent

        res = await execute_workflow_node(
            db,
            run,
            step_order=2,
            node_name="classify_language_and_intent",
            input_json={"known_order_no": state.get("known_order_no")},
            coro_fn=_op,
            timeout_s=40.0,
        )
        return {"intent_result": res}

    async def node_retrieve_kb(state: CSWorkflowState) -> dict[str, Any]:
        payload = {"query": state["customer_message"], "top_k": 4}

        async def _op():
            return await skill_executor.execute(
                db=db,
                tenant_id=tenant_id,
                skill_id="knowledge-retrieval",
                input_payload=payload,
                agent_name="cs_agent",
                actor_id=actor_id,
                actor_permission="read",
                trace_id=trace_id,
                shop_id=session.shop_id,
                extra_context={"override_embed_provider": override_embed_provider},
            )

        res = await execute_workflow_node(
            db, run, step_order=3, node_name="retrieve_knowledge_base", input_json=payload, coro_fn=_op, timeout_s=30.0
        )
        return {"knowledge_hits": res["hits"]}

    def route_tool_decision(state: CSWorkflowState) -> str:
        intent = state.get("intent_result", {})
        order_no = intent.get("extracted_order_no") or state.get("known_order_no") or session.order_no
        if order_no or intent.get("needs_order_lookup") or intent.get("intent") in (
            "logistics_tracking",
            "order_status",
            "after_sales_return",
            "refund_request",
        ):
            return "lookup_tools"
        return "generate_reply"

    async def node_lookup_tools(state: CSWorkflowState) -> dict[str, Any]:
        intent = state.get("intent_result", {})
        order_no = (intent.get("extracted_order_no") or state.get("known_order_no") or session.order_no or "").strip()

        async def _op():
            results: list[dict[str, Any]] = []
            if not order_no:
                results.append(
                    {
                        "tool": "order-status-query",
                        "found": False,
                        "message": "Customer asked about an order/shipment, but no order number (e.g. CB-ORD-1001) was provided.",
                    }
                )
                return {"tool_results": results}

            ord_res = await skill_executor.execute(
                db=db,
                tenant_id=tenant_id,
                skill_id="order-status-query",
                input_payload={"order_no": order_no},
                agent_name="cs_agent",
                actor_id=actor_id,
                actor_permission="read",
                trace_id=trace_id,
                shop_id=session.shop_id,
            )
            results.append({"tool": "order-status-query", **ord_res})

            trk_res = await skill_executor.execute(
                db=db,
                tenant_id=tenant_id,
                skill_id="logistics-tracking",
                input_payload={"order_no": order_no},
                agent_name="cs_agent",
                actor_id=actor_id,
                actor_permission="read",
                trace_id=trace_id,
                shop_id=session.shop_id,
            )
            results.append({"tool": "logistics-tracking", **trk_res})
            return {"tool_results": results}

        res = await execute_workflow_node(
            db,
            run,
            step_order=4,
            node_name="deterministic_order_logistics_tools",
            input_json={"order_no": order_no},
            coro_fn=_op,
        )
        return {"tool_results": res["tool_results"]}

    async def node_generate_reply(state: CSWorkflowState) -> dict[str, Any]:
        intent = state["intent_result"]
        kb_hits = state.get("knowledge_hits", [])
        tool_results = state.get("tool_results", [])
        history = _load_history(db, session_id=session.id, exclude_run_id=run.id)
        payload = {
            "customer_message": state["customer_message"],
            "target_language": intent.get("language", "en"),
            "intent": intent.get("intent", "general_faq"),
            "knowledge_hits": kb_hits,
            "tool_results": tool_results,
            # Multi-turn grounding: a bare follow-up ("and for Germany?") is unanswerable
            # without the previous turns.
            "history": history,
        }

        async def _op():
            return await skill_executor.execute(
                db=db,
                tenant_id=tenant_id,
                skill_id="customer-reply-generator",
                input_payload=payload,
                agent_name="cs_agent",
                actor_id=actor_id,
                actor_permission="read",
                trace_id=trace_id,
                shop_id=session.shop_id,
            )

        res = await execute_workflow_node(
            db,
            run,
            step_order=5,
            node_name="generate_grounded_reply",
            input_json={
                "intent": payload["intent"],
                "hit_count": len(kb_hits),
                "tool_count": len(tool_results),
                "history_turns": len(history),
            },
            coro_fn=_op,
            timeout_s=50.0,
        )
        return {"reply_result": res}

    async def node_confidence_and_guardrail(state: CSWorkflowState) -> dict[str, Any]:
        settings = get_settings()
        intent = state["intent_result"]
        reply = dict(state["reply_result"])
        kb_hits = state.get("knowledge_hits", [])
        tool_results = state.get("tool_results", [])

        async def _op():
            reasons: list[str] = []

            # --- Citation integrity first: tags the model invented must not become sources ---
            cited_hits, unverified, citation_mode, reference_hits = _verify_citations(
                reply.get("cited_sources"),
                kb_hits,
                answerability=str(reply.get("answerability") or "supported"),
            )
            cited = [h["citation_tag"] for h in cited_hits]
            reference_candidates = compact_reference_candidates(reference_hits)
            if unverified:
                reasons.append(
                    f"{len(unverified)} citation tag(s) not present in retrieved chunks were discarded"
                )

            # --- Grounding: a real citation does not prove the claim it is attached to ---
            # Order numbers / ETAs legitimately come from the deterministic tools, not from
            # the knowledge base, so tool output counts as evidence too.
            tool_evidence = [
                json.dumps(t, ensure_ascii=False, default=str) for t in tool_results
            ]
            grounding = assess_grounding(
                reply["reply_text"],
                [h.get("content", "") for h in cited_hits],
                evidence_texts=tool_evidence,
            )
            if grounding["unsupported_fact_count"] > 0:
                reasons.append(
                    f"Reply states {grounding['unsupported_fact_count']} fact(s) not found in the cited chunks "
                    f"(grounding {grounding['grounding_score']})"
                )
            elif (
                grounding["grounding_score"] is not None
                and grounding["grounding_score"] < settings.cs_grounding_threshold
            ):
                reasons.append(
                    f"Grounding {grounding['grounding_score']} below threshold {settings.cs_grounding_threshold}"
                )

            # --- Answerability: retrieved candidates alone do not prove the question is answerable ---
            answerability_audit = assess_answerability(
                customer_message=state["customer_message"],
                intent=str(intent.get("intent") or "general_faq"),
                reply_text=reply["reply_text"],
                declared_answerability=reply.get("answerability"),
                evidence_gap=str(reply.get("evidence_gap") or ""),
                cited_hits=cited_hits,
                kb_hits=kb_hits,
                tool_results=tool_results,
                citation_mode=citation_mode,
            )
            if answerability_audit["requires_handoff"]:
                reasons.extend(answerability_audit["reasons"])

            grounding_payload = {
                **grounding,
                "answerability": answerability_audit["answerability"],
                "evidence_gap": answerability_audit["evidence_gap"],
                "answerability_reasons": answerability_audit["reasons"],
                "missing_query_entities": answerability_audit["missing_query_entities"],
                "abstention_detected": answerability_audit["abstention_detected"],
                "reference_candidates": reference_candidates,
            }

            if state.get("injection_flagged"):
                reasons.append(f"Prompt injection flagged ({', '.join(state.get('injection_rules', []))})")
            if float(reply.get("confidence", 0.0)) < settings.cs_confidence_threshold:
                reasons.append(f"Confidence {reply.get('confidence')} below threshold {settings.cs_confidence_threshold}")
            if intent.get("intent") in ("refund_request", "complaint_escalation"):
                reasons.append(f"High-risk intent '{intent.get('intent')}' requires human review before financial commitment")
            if intent.get("sentiment") == "angry":
                reasons.append("Customer sentiment detected as angry")
            if not kb_hits and not any(t.get("found") for t in tool_results):
                reasons.append("No matching knowledge base sources or order records found")

            requires_handoff = bool(reply.get("requires_human_handoff")) or len(reasons) > 0
            handoff_reason = "; ".join(dict.fromkeys(reasons)) if reasons else reply.get("handoff_reason", "")

            ai_msg = CustomerMessage(
                tenant_id=tenant_id,
                session_id=session.id,
                sender="ai_draft",
                content=reply["reply_text"],
                language=intent.get("language", "en"),
                intent=intent.get("intent", "general_faq"),
                confidence=float(reply.get("confidence", 0.0)),
                citations_json=cited_hits,
                tool_results_json=tool_results,
                requires_human_handoff=requires_handoff,
                handoff_reason=handoff_reason[:255],
                prompt_injection_flagged=bool(state.get("injection_flagged")),
                workflow_run_id=run.id,
                delivery_status="draft",
                citation_mode=citation_mode,
                unverified_citations=unverified,
                grounding_json=grounding_payload,
            )
            db.add(ai_msg)
            db.flush()

            ticket_id = None
            approval_id = None
            if requires_handoff:
                session.status = "escalated"
                ticket_type = "refund_suggestion" if intent.get("intent") == "refund_request" else "human_handoff"
                ticket = SupportTicket(
                    tenant_id=tenant_id,
                    shop_id=session.shop_id,
                    session_id=session.id,
                    order_no=session.order_no,
                    ticket_type=ticket_type,
                    priority="high" if state.get("injection_flagged") or intent.get("sentiment") == "angry" else "normal",
                    summary=f"Intent={intent.get('intent')} | Reason: {handoff_reason}",
                    suggested_action=reply.get("suggested_internal_action") or reply["reply_text"],
                    status="open",
                )
                db.add(ticket)
                db.flush()
                ticket_id = ticket.id

                task = create_approval_task(
                    db,
                    tenant_id=tenant_id,
                    shop_id=session.shop_id,
                    workflow_run_id=run.id,
                    task_type=ticket_type,
                    entity_type="support_ticket",
                    entity_id=ticket.id,
                    title=f"CS Review ({ticket_type}): Session {session.id[:8]}",
                    risk_level="high" if ticket_type == "refund_suggestion" else "medium",
                    summary=handoff_reason or "Customer reply requires human approval before sending.",
                    payload_json={
                        "session_id": session.id,
                        "order_no": session.order_no,
                        "customer_message": mask_pii(state["customer_message"]),
                        "ai_draft_reply": reply["reply_text"],
                        "cited_sources": cited,
                        "unverified_citations": unverified,
                        "answerability": answerability_audit["answerability"],
                        "evidence_gap": answerability_audit["evidence_gap"],
                        "reference_candidates": reference_candidates,
                    },
                    requested_by=actor_id,
                )
                approval_id = task.id

            db.commit()
            return {
                "ai_message_id": ai_msg.id,
                "reply_text": reply["reply_text"],
                "cited_sources": cited,
                "citation_mode": citation_mode,
                "unverified_citations": unverified,
                "grounding": grounding_payload,
                "answerability": answerability_audit["answerability"],
                "evidence_gap": answerability_audit["evidence_gap"],
                "reference_candidates": reference_candidates,
                "confidence": ai_msg.confidence,
                "requires_human_handoff": requires_handoff,
                "handoff_reason": handoff_reason,
                "ticket_id": ticket_id,
                "approval_id": approval_id,
            }

        res = await execute_workflow_node(
            db, run, step_order=6, node_name="confidence_and_risk_gate", input_json={}, coro_fn=_op
        )
        run.output_payload = res
        if res["approval_id"]:
            run.status = "waiting_approval"
            run.current_node = "human_review_handoff"
            run.duration_ms = int((time.perf_counter() - t_start) * 1000)
            db.commit()
            for sk in (run.id, trace_id):
                event_broker.publish(
                    sk, "workflow_paused_for_approval", {"workflow_run_id": run.id, **res}
                )
            return {
                "ai_message_id": res["ai_message_id"],
                "ticket_id": res["ticket_id"],
                "approval_id": res["approval_id"],
                "requires_human_handoff": True,
            }

        # Low-risk, sufficient-confidence reply: nothing else will ever send it, so deliver
        # here. Completion is published by node_deliver, after the delivery outcome is known.
        db.commit()
        return {
            "ai_message_id": res["ai_message_id"],
            "ticket_id": None,
            "approval_id": None,
            "requires_human_handoff": False,
        }

    async def node_deliver(state: CSWorkflowState) -> dict[str, Any]:
        """Deliver the auto-approved reply and record the truthful delivery outcome."""

        async def _op():
            msg = db.get(CustomerMessage, state["ai_message_id"])
            if msg is None:
                raise ValueError("AI draft message disappeared before delivery")
            return deliver_reply(
                db,
                tenant_id=tenant_id,
                message=msg,
                session=session,
                actor_id=actor_id,
            )

        res = await execute_workflow_node(
            db, run, step_order=7, node_name="deliver_customer_reply", input_json={}, coro_fn=_op
        )
        run.status = "completed"
        run.current_node = "completed"
        run.duration_ms = int((time.perf_counter() - t_start) * 1000)
        run.output_payload = {**(run.output_payload or {}), "delivery": res}
        db.commit()
        for sk in (run.id, trace_id):
            event_broker.publish(sk, "workflow_completed", {"workflow_run_id": run.id, **res})
        return {"delivery": res}

    def route_after_risk_gate(state: CSWorkflowState) -> str:
        return "deliver" if not state.get("requires_human_handoff") else "await_approval"

    graph_builder.add_node("security_scan", node_security_and_ingest)
    graph_builder.add_node("classify", node_classify_intent)
    graph_builder.add_node("retrieve_kb", node_retrieve_kb)
    graph_builder.add_node("lookup_tools", node_lookup_tools)
    graph_builder.add_node("generate_reply", node_generate_reply)
    graph_builder.add_node("risk_gate", node_confidence_and_guardrail)
    graph_builder.add_node("deliver", node_deliver)

    graph_builder.add_edge(START, "security_scan")
    graph_builder.add_edge("security_scan", "classify")
    graph_builder.add_edge("classify", "retrieve_kb")
    graph_builder.add_conditional_edges(
        "retrieve_kb",
        route_tool_decision,
        {"lookup_tools": "lookup_tools", "generate_reply": "generate_reply"},
    )
    graph_builder.add_edge("lookup_tools", "generate_reply")
    graph_builder.add_edge("generate_reply", "risk_gate")
    # Handoff path stops here and waits for the approval endpoint; the low-risk path is
    # delivered immediately so a draft can never be silently stranded.
    graph_builder.add_conditional_edges(
        "risk_gate",
        route_after_risk_gate,
        {"deliver": "deliver", "await_approval": END},
    )
    graph_builder.add_edge("deliver", END)

    compiled = graph_builder.compile()
    try:
        await compiled.ainvoke(
            {
                "tenant_id": tenant_id,
                "shop_id": session.shop_id,
                "session_id": session.id,
                "customer_message": customer_message,
                "known_order_no": session.order_no,
                "actor_id": actor_id,
                "workflow_run_id": run.id,
                "trace_id": trace_id,
                "tool_results": [],
            }
        )
    except Exception as exc:
        # Same defence as the listing workflow: an exception escaping outside
        # execute_workflow_node would otherwise leave the run stuck in "running".
        run.status = "failed"
        run.error_message = run.error_message or f"Customer service workflow aborted: {exc}"
        db.commit()
        raise

    db.refresh(run)
    return run
