"""Workflow C: Automated Daily Operation Report using LangGraph StateGraph + Deterministic Finance."""

import time
from datetime import UTC, datetime
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.models.workflow import WorkflowRun
from app.services.report_consistency_service import audit_report_consistency
from app.services.report_service import build_deterministic_report_bundle, save_daily_report
from app.skills.executor import skill_executor
from app.workflows.base import create_or_get_workflow_run, event_broker, execute_workflow_node


class DailyReportState(TypedDict, total=False):
    tenant_id: str
    shop_id: str
    report_date: str
    base_currency: str
    actor_id: str
    workflow_run_id: str
    trace_id: str | None
    webhook_url: str
    bundle: dict[str, Any]
    ai_analysis: dict[str, Any]
    report_id: str


def _render_markdown_report(
    bundle: dict[str, Any],
    ai_analysis: dict[str, Any],
    consistency: dict[str, Any] | None = None,
) -> str:
    m = bundle["metrics"]
    origins = ", ".join(m.get("data_origins", ["simulated"]))
    banner = (
        "> **[模拟数据环境 / SIMULATED DATA]** 以下报表基于当前启用的模拟/沙盒订单与库存记录计算，仅用于业务流程验证。"
        if "simulated" in origins or origins == "none"
        else f"> **[数据源: {origins}]**"
    )

    lines = [
        f"# 跨境电商每日经营日报 ({bundle['report_date']})",
        "",
        banner,
        "",
        "## 1. 核心经营指标（确定性核算结果）",
        f"- **基准币种**: {bundle['base_currency']}",
        f"- **当日订单数**: {m['order_count']}（延迟/异常订单：{m['delayed_order_count']}，退款订单：{m['refunded_order_count']}）",
        f"- **总销售额 (GMV)**: ${m['gross_revenue']:,.2f}（较近7日日均 {m['revenue_vs_7d_pct']:+.2f}%）",
        f"- **退款金额**: ${m['refund_amount']:,.2f}（退款率 {m['refund_rate_pct']:.2f}%）",
        f"- **净销售额**: ${m['net_revenue']:,.2f}",
        f"- **采购成本 (COGS)**: ${m['cogs_amount']:,.2f}",
        f"- **平台佣金**: ${m['platform_fee']:,.2f} | **物流运费**: ${m['shipping_cost']:,.2f}",
        f"- **毛利 (Gross Profit)**: ${m['gross_profit']:,.2f}（**毛利率 {m['gross_margin_pct']:.2f}%**）",
        "",
        "## 2. AI 经营分析摘要",
        ai_analysis.get("executive_summary", ""),
        "",
        "### 关键发现",
    ]

    # Numeric consistency: the narrative is LLM-written, the numbers are not. When they
    # disagree, say so at the top of the report instead of quietly trusting the prose.
    if consistency and consistency.get("status") == "mismatch":
        warn = [
            "",
            "## 0. 数字一致性告警（自动校验）",
            "> 以下 AI 叙述中的数字与确定性财务核算结果不一致；**以第 1 节确定性指标为准**：",
        ]
        for mm in consistency.get("mismatches", [])[:6]:
            warn.append(
                f"- `{mm['field']}`：叙述为 **{mm['claimed']}**，核算值为 **{mm['expected']}** — {mm['sentence']}"
            )
        lines[4:4] = warn
    elif consistency and consistency.get("status") == "consistent":
        lines[4:4] = [
            "",
            f"> 数字一致性校验通过：{consistency.get('checked_claims', 0)} 处指标陈述与确定性核算一致。",
        ]

    for item in ai_analysis.get("key_findings", []):
        lines.append(f"- {item}")

    lines.append("")
    lines.append("### 可执行优化建议")
    for item in ai_analysis.get("action_recommendations", []):
        lines.append(f"- {item}")

    if m.get("top_skus"):
        lines.extend(["", "## 3. 热销 SKU 排行", "| SKU | 商品名 | 销量 | 销售额 |", "| --- | --- | ---: | ---: |"])
        for s in m["top_skus"]:
            lines.append(f"| {s['sku']} | {s['product_title']} | {s['units']} | ${s['revenue']:,.2f} |")

    if bundle.get("inventory_alerts"):
        lines.extend(["", "## 4. 库存安全水位预警"])
        for a in bundle["inventory_alerts"]:
            lines.append(
                f"- **[{a['severity'].upper()}] {a['sku']}** ({a['title']}): 当前库存 `{a['stock_qty']}` <= 安全水位 `{a['safety_stock']}`，建议补货 `{a['recommended_reorder_qty']}` 件。"
            )

    if m.get("anomalies") or bundle.get("order_anomalies"):
        lines.extend(["", "## 5. 异常检测告警"])
        for anom in m.get("anomalies", []):
            lines.append(f"- **[{anom['severity'].upper()}] {anom['code']}**: {anom['message']}")
        for oa in bundle.get("order_anomalies", [])[:10]:
            lines.append(f"- **订单 {oa['order_no']}** ({oa['status']}): {oa['reason']}")

    return "\n".join(lines)


async def run_daily_report_workflow(
    db: Session,
    *,
    tenant_id: str,
    shop_id: str,
    report_date_str: str | None = None,
    base_currency: str = "USD",
    actor_id: str = "system",
    trigger_source: str = "manual",
    idempotency_key: str | None = None,
    trace_id: str | None = None,
    webhook_url: str = "",
) -> WorkflowRun:
    rep_date_str = report_date_str or datetime.now(UTC).date().isoformat()
    run, is_hit = create_or_get_workflow_run(
        db,
        tenant_id=tenant_id,
        shop_id=shop_id,
        workflow_type="daily_operation_report",
        input_payload={"report_date": rep_date_str, "base_currency": base_currency, "shop_id": shop_id},
        trigger_source=trigger_source,
        created_by=actor_id,
        idempotency_key=idempotency_key,
        trace_id=trace_id,
    )
    if is_hit:
        return run

    t_start = time.perf_counter()
    graph_builder = StateGraph(DailyReportState)

    async def node_collect_and_calc(state: DailyReportState) -> dict[str, Any]:
        from datetime import date

        async def _op():
            return build_deterministic_report_bundle(
                db,
                tenant_id=tenant_id,
                shop_id=shop_id,
                target_date=date.fromisoformat(rep_date_str),
                base_currency=base_currency,
            )

        res = await execute_workflow_node(
            db,
            run,
            step_order=1,
            node_name="collect_and_compute_deterministic_kpis",
            input_json={"report_date": rep_date_str, "base_currency": base_currency},
            coro_fn=_op,
        )
        return {"bundle": res}

    async def node_ai_analyze(state: DailyReportState) -> dict[str, Any]:
        payload = {"report_date": rep_date_str, "base_currency": base_currency, "shop_id": shop_id}

        async def _op():
            return await skill_executor.execute(
                db=db,
                tenant_id=tenant_id,
                skill_id="daily-operation-report",
                input_payload=payload,
                agent_name="operation_agent",
                actor_id=actor_id,
                actor_permission="read",
                trace_id=trace_id,
                shop_id=shop_id,
            )

        res = await execute_workflow_node(
            db, run, step_order=2, node_name="ai_operation_insight", input_json=payload, coro_fn=_op, timeout_s=60.0
        )
        return {"ai_analysis": res}

    async def node_save_dispatch(state: DailyReportState) -> dict[str, Any]:
        async def _op():
            bundle = state["bundle"]
            ai_analysis = state["ai_analysis"]
            consistency = audit_report_consistency(ai_analysis, bundle["metrics"])
            md = _render_markdown_report(bundle, ai_analysis, consistency)
            all_anomalies = bundle["metrics"].get("anomalies", []) + [
                {"code": "order_anomaly", "severity": oa["severity"], "message": f"{oa['order_no']}: {oa['reason']}"}
                for oa in bundle.get("order_anomalies", [])
            ]
            rep = save_daily_report(
                db,
                tenant_id=tenant_id,
                shop_id=shop_id,
                report_date_str=bundle["report_date"],
                base_currency=bundle["base_currency"],
                metrics=bundle["metrics"],
                anomalies=all_anomalies,
                inventory_alerts=bundle["inventory_alerts"],
                ai_summary_markdown=md,
                consistency=consistency,
                workflow_run_id=run.id,
                webhook_url=webhook_url,
            )
            return {
                "report_id": rep.id,
                "report_date": rep.report_date.isoformat(),
                "delivery_channels": rep.delivery_channels,
                "data_origin": rep.data_origin,
                "consistency": {
                    "status": consistency["status"],
                    "checked_claims": consistency["checked_claims"],
                    "mismatch_count": consistency["mismatch_count"],
                },
            }

        res = await execute_workflow_node(
            db, run, step_order=3, node_name="save_and_dispatch_report", input_json={"report_date": rep_date_str}, coro_fn=_op
        )
        run.status = "completed"
        run.current_node = "completed"
        run.duration_ms = int((time.perf_counter() - t_start) * 1000)
        run.output_payload = res
        db.commit()
        for sk in (run.id, trace_id):
            event_broker.publish(sk, "workflow_completed", {"workflow_run_id": run.id, **res})
        return {"report_id": res["report_id"]}

    graph_builder.add_node("collect_calc", node_collect_and_calc)
    graph_builder.add_node("ai_analyze", node_ai_analyze)
    graph_builder.add_node("save_dispatch", node_save_dispatch)

    graph_builder.add_edge(START, "collect_calc")
    graph_builder.add_edge("collect_calc", "ai_analyze")
    graph_builder.add_edge("ai_analyze", "save_dispatch")
    graph_builder.add_edge("save_dispatch", END)

    compiled = graph_builder.compile()
    try:
        await compiled.ainvoke(
            {
                "tenant_id": tenant_id,
                "shop_id": shop_id,
                "report_date": rep_date_str,
                "base_currency": base_currency,
                "actor_id": actor_id,
                "workflow_run_id": run.id,
                "trace_id": trace_id,
                "webhook_url": webhook_url,
            }
        )
    except Exception as exc:
        # Same defence as the listing workflow: never leave a run stuck in "running"
        # when the exception escapes outside execute_workflow_node.
        run.status = "failed"
        run.error_message = run.error_message or f"Daily report workflow aborted: {exc}"
        db.commit()
        raise
    db.refresh(run)
    return run
