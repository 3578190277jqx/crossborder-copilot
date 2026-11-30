# API 与数据模型设计 (API_DESIGN)

## 1. 核心数据模型概览
所有业务实体均包含 `tenant_id` 与 `shop_id`（除平台全局配置表外），并且外部导入/业务数据包含 `data_origin`（`simulated` | `csv_import` | `live_api`）。

- **租户与权限**：`tenants`, `shops`, `users`, `api_key_configs`
- **商品上架**：`product_drafts`, `product_localizations`, `listing_exports`
- **知识库 RAG**：`knowledge_bases`, `knowledge_documents`, `knowledge_chunks`
- **客服与订单**：`customer_sessions`, `customer_messages`, `support_tickets`, `orders`, `order_items`, `shipments`
- **经营分析**：`daily_metric_snapshots`, `daily_reports`
- **工作流与审批**：`workflow_runs`, `workflow_node_logs`, `approval_tasks`
- **Skills 与可观测**：`skill_registry_records`, `skill_execution_logs`, `agent_traces`, `agent_spans`, `llm_call_logs`, `audit_logs`, `eval_runs`

## 2. REST & SSE 接口规范 (`/api/v1`)

> 说明：本节已按真实代码校正（2026-11-30）。逐端点字段级契约以 `docs/API_CONTRACT.md` 为准。

| 模块 | 关键端点 | 说明 |
| --- | --- | --- |
| 认证 | `POST /auth/login`, `GET /auth/me`, `GET /auth/users`, `POST /auth/users` | JWT 登录与当前角色/租户信息 |
| 总览 | `GET /dashboard/summary` | 核心经营指标、近 7 日趋势、工作流与审批待办数 |
| Agent 工作台 | `POST /agent/run`, `POST /agent/run-async`, `GET /agent/runs/{trace_id}/stream` | 统一 Orchestrator 任务执行 + SSE 实时节点/工具事件流 |
| Skills 中心 | `GET /skills`, `PATCH /skills/{id}/toggle`, `POST /skills/{id}/execute`, `POST /skills/{id}/test`, `GET /skills/logs` | 发现、启停、版本查看、独立执行与测试用例验证 |
| 工作流中心 | `GET /workflows`, `GET /workflows/runs`, `GET /workflows/runs/{run_id}`, `POST /workflows/{type}/trigger`, `GET /workflows/schedules/status`, `PUT /workflows/schedules/daily-report` | 流程定义、运行记录与节点日志、手动触发与定时配置 |
| 商品管理 | `GET /products`, `GET /products/{id}`, `POST /products/import`, `POST /products/import-file`, `POST /products/{id}/listing-workflow`, `POST /products/{id}/export`, `GET /products/exports/{export_id}/download` | CSV/Excel/JSON 导入、发起工作流 A、导出并下载上架包 |
| 智能客服 | `GET /support/sessions`, `POST /support/sessions`, `GET /support/sessions/{id}`, `POST /support/sessions/{id}/messages`, `POST /support/sessions/{id}/reply-manual`, `GET /support/tickets` | 会话管理、发送客户消息并触发工作流 B、查看引用与工具结果 |
| 订单物流 | `GET /orders`, `GET /orders/{order_no}` | 只读订单列表、明细及物流节点 |
| 知识库 | `GET /knowledge/bases`, `POST /knowledge/bases`, `GET /knowledge/documents`, `POST /knowledge/documents/upload`, `GET /knowledge/documents/{id}/chunks`, `POST /knowledge/search`, `DELETE /knowledge/documents/{id}` | 上传 PDF/MD/TXT/CSV、分块向量化、检索测试 |
| 经营报告 | `GET /reports`, `POST /reports/generate`, `GET /reports/{id}/download` | 生成/查看日报、导出 Markdown（定时配置见工作流中心） |
| 审批中心 | `GET /approvals`, `POST /approvals/{id}/decision` | 人工审核批准/驳回并更新关联工作流状态 |
| 执行追踪 | `GET /traces`, `GET /traces/{id}`, `GET /traces/metrics/summary`, `GET /audit-logs` | Trace 链路、Token 与费用、成功率、审计日志 |
| 模型配置 | `GET /models`, `POST /models/configs`, `POST /models/configs/{id}/test`, `PUT /models/active` | 网关提供商配置（Key 加密存储）、连通性测试、切换主模型 |
| 适配器与评测 | `GET /adapters`, `POST /eval/run`, `GET /eval/runs` | 查看适配器状态（Mock vs 未配置真实 API），运行可复现评测集 |
