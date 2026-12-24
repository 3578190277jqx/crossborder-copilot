# 后端真实 API 契约（代码核对版）

> 依据：`backend/app/api/v1/*.py` 源码逐行核对（FastAPI 路由 + `return` 字面量）。
> 全局前缀：`/api/v1`（`backend/app/main.py:61 API_PREFIX`），下文路径均为**完整路径**。
> 鉴权：`Authorization: Bearer <access_token>`；`get_current_user` = 任意登录角色；`require_roles(...)` 原样抄录。
> 约定：字段名 100% 与 `return` dict 的 key 一致；未标注必填的请求体字段即为带默认值。
> 只列字段名与类型，不含样例 JSON。


## 1. auth（`prefix="/auth"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 1 | `POST /api/v1/auth/login` | 公开 |
| 2 | `GET /api/v1/auth/me` | 登录用户 |
| 3 | `GET /api/v1/auth/users` | `require_roles("admin", "reviewer")` |
| 4 | `POST /api/v1/auth/users` | `require_roles("admin")` |
### 1.1 `POST /api/v1/auth/login`
- 请求体：`email: str(EmailStr)`、`password: str`
- 响应：`access_token: string`、`token_type: "bearer"`、`user: object`
- `user`：`id: string`、`email: string`、`full_name: string`、`role: string`、`tenant_id: string`、`tenant_name: string`、`data_mode: string`、`base_currency: string`、`shops: Shop[]`
- `Shop`（登录/me 内嵌）：`id: string`、`name: string`、`platform: string`、`market_region: string`、`default_currency: string`、`adapter_status: string`
- 注意：**响应是嵌套的**，token 在顶层、用户信息全部在 `user` 对象内（`user.id`，不是顶层 `user_id`）。
### 1.2 `GET /api/v1/auth/me`
- 无参数。响应是**扁平的 user 对象**（不含 `access_token`/`token_type`），字段同上 `user`：`id`、`email`、`full_name`、`role`、`tenant_id`、`tenant_name`、`data_mode`、`base_currency`、`shops: Shop[]`
- 注意：`/login` 的 `user.id` 与 `/me` 的 `id` 是同一字段的不同嵌套层级。
### 1.3 `GET /api/v1/auth/users`
- 响应：`Array<{ id: string, email: string, full_name: string, role: string, is_active: boolean, created_at: string }>`
### 1.4 `POST /api/v1/auth/users`
- 请求体：`email: str`、`full_name: str`、`password: str`、`role: string = "operator"`
- 合法 role：`admin` / `reviewer` / `operator` / `cs_agent` / `viewer`
- 响应：`id: string`、`email: string`、`role: string`（仅 3 个字段）


## 2. dashboard（`prefix="/dashboard"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 5 | `GET /api/v1/dashboard/summary` | 登录用户 |
### 2.1 `GET /api/v1/dashboard/summary`
- 查询参数：`shop_id?: string`（可选，用于按店过滤 metrics/trend/inventory）
- 响应顶层：`data_mode: string`、`base_currency: string`、`today: TodayMetrics`、`trend_7d: TrendPoint[]`、`counts: Counts`、`llm_usage: LlmUsage`、`inventory_alerts: InventoryAlert[]`、`recent_traces: RecentTrace[]`
- `today`（= `compute_daily_metrics` 返回 + `calculate_order_profit` 展开）：
  `report_date: string`、`order_count: number`、`refunded_order_count: number`、`delayed_order_count: number`、`avg_order_value: number`、`prev_7d_avg_revenue: number`、`prev_7d_avg_orders: number`、`revenue_vs_7d_pct: number`、`top_skus: Array<{ sku: string, product_title: string, units: number, revenue: number, cogs: number }>`、`data_origins: string[]`、`currency: string`、`gross_revenue: number`、`refund_amount: number`、`net_revenue: number`、`cogs_amount: number`、`platform_fee: number`、`shipping_cost: number`、`gross_profit: number`、`gross_margin_pct: number`、`refund_rate_pct: number`、`anomalies: Array<{ code: string, severity: string, message: string }>`
- `trend_7d`（7 项，含今天，按时间升序）：`date: string`、`gross_revenue: number`、`gross_profit: number`、`order_count: number`、`gross_margin_pct: number`
- `counts`：`pending_approvals: number`、`total_products: number`、`total_orders: number`、`open_cs_sessions: number`、`inventory_alerts: number`、`workflow_runs_total: number`、`workflow_success_rate_pct: number`
- `llm_usage`：`total_tokens: number`、`total_cost_usd: number`
- `inventory_alerts`（最多 5 条）：`sku: string`、`title: string`、`stock_qty: number`、`safety_stock: number`、`severity: "critical" | "warning"`、`recommended_reorder_qty: number`、`data_origin: string`
- `recent_traces`（最多 5 条）：`id: string`、`user_query: string`、`detected_intent: string`、`routed_agent: string`、`status: string`、`duration_ms: number`、`created_at: string`
- 注意：告警里的 `title` 来自 `ProductDraft.source_title`，不是 `product_title`；`counts.inventory_alerts` 是数字总数，与顶层 `inventory_alerts` 数组同名但类型不同。


## 3. agent（`prefix="/agent"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 6 | `POST /api/v1/agent/run` | 登录用户（`role == "viewer"` 返回 403） |
| 7 | `POST /api/v1/agent/run-async` | 登录用户（`role == "viewer"` 返回 403） |
| 8 | `GET /api/v1/agent/runs/{trace_id}/stream` | 登录用户（同 tenant 校验） |
### 3.1 `POST /api/v1/agent/run`
- 请求体：`query: string`（**必填，字段名就是 `query`，没有 `task`**）、`shop_id: string | null = null`、`context_params: object = {}`
- 响应：`trace_id: string`、`status: string`、`detected_intent: string`、`routed_agent: string`、`plan: object`、`final_output: object`、`error_message: string | null`、`total_tokens: number`、`total_cost_usd: number`、`duration_ms: number`、`spans: Span[]`
- `Span`：`id: string`、`span_type: string`、`name: string`、`status: string`、`input: object`、`output: object`、`duration_ms: number`
- 注意：`plan` 对应 DB 字段 `plan_json`，`span.input/output` 对应 `input_json/output_json`——响应 key 已去掉 `_json` 后缀。
### 3.2 `POST /api/v1/agent/run-async`
- 请求体：同 3.1
- 响应：`trace_id: string`、`status: "queued"`（仅 2 字段，无 `spans`；用于先拿 trace_id 再订阅 SSE）
### 3.3 `GET /api/v1/agent/runs/{trace_id}/stream`（SSE）
- 无请求体。事件类型：`snapshot`（首帧，data：`trace_id`、`status`、`detected_intent`、`routed_agent`、`final_output`）、业务事件（`trace_completed` / `trace_failed` / `waiting_approval`）、`heartbeat`（25s 空闲，data `"{}"`）
- 若 trace 已是终态，仅发 `snapshot` 后关闭连接。


## 4. skills（`prefix="/skills"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 9 | `GET /api/v1/skills` | 登录用户 |
| 10 | `PATCH /api/v1/skills/{skill_id}/toggle` | `require_roles("admin", "operator")` |
| 11 | `POST /api/v1/skills/{skill_id}/execute` | `require_roles("admin", "reviewer", "operator")` |
| 12 | `POST /api/v1/skills/{skill_id}/test` | `require_roles("admin", "reviewer", "operator")` |
| 13 | `GET /api/v1/skills/logs` | 登录用户 |
### 4.1 `GET /api/v1/skills`
- 无参数。响应：`Array<Skill>`（每次调用会先 `sync_to_db`）
- `Skill`：`skill_id: string`、`name: string`、`version: string`、`category: string`、`description: string`、`execution_mode: string`、`permission_level: string`、`risk_level: string`、`requires_human_approval: boolean`、`allowed_agents: string[]`、`is_enabled: boolean`、`input_schema: object`、`output_schema: object`、`skill_md: string`、`test_case_count: number`
### 4.2 `PATCH /api/v1/skills/{skill_id}/toggle`
- **方法是 PATCH，不是 POST**；路径参数 `skill_id`
- 请求体：`is_enabled: boolean`（**字段名是 `is_enabled`，不是 `enabled`**）
- 响应：`skill_id: string`、`is_enabled: boolean`
### 4.3 `POST /api/v1/skills/{skill_id}/execute`
- 请求体：`input: object`（**字段名是 `input`，不是 `params`/`input_payload`**；`input_payload` 只是后端内部参数名）
- 响应：`skill_id: string`、`status: "success"`、`output: object`（skill 输出结构由各 skill 的 `output_schema` 决定）
- 错误：`403` 权限不足 / `400` 执行异常（detail 为异常字符串）
### 4.4 `POST /api/v1/skills/{skill_id}/test`
- 查询参数：`include_live_llm?: boolean = false`
- 响应：`skill_id: string`、`results: TestResult[]`
- `TestResult` 三种形态：
  - 跳过：`name: string`、`status: "skipped"`、`reason: string`
  - 通过/失败：`name: string`、`status: "passed" | "failed"`、`missing_keys: string[]`、`output: object`
  - 异常：`name: string`、`status: "failed"`、`error: string`
### 4.5 `GET /api/v1/skills/logs`
- 无参数（固定最近 100 条）。响应：`Array<{ id: string, skill_id: string, skill_version: string, agent_name: string, status: string, duration_ms: number, error_message: string | null, created_at: string }>`


## 5. workflows（`prefix="/workflows"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 14 | `GET /api/v1/workflows` | 登录用户 |
| 15 | `GET /api/v1/workflows/runs` | 登录用户 |
| 16 | `GET /api/v1/workflows/runs/{run_id}` | 登录用户 |
| 17 | `POST /api/v1/workflows/{workflow_type}/trigger` | `require_roles("admin", "reviewer", "operator", "cs_agent")` |
| 18 | `GET /api/v1/workflows/schedules/status` | 登录用户 |
| 19 | `PUT /api/v1/workflows/schedules/daily-report` | `require_roles("admin", "operator")` |
### 5.1 `GET /api/v1/workflows`
- 响应：`Array<{ workflow_type: string, name: string, phase: string, nodes: string[] }>`（静态目录，4 项：`product_listing` / `customer_service` / `daily_operation_report` / `order_anomaly`）
### 5.2 `GET /api/v1/workflows/runs`
- 查询参数：`workflow_type?: string`
- 响应：`Array<{ id: string, workflow_type: string, trigger_source: string, status: string, current_node: string, input_payload: object, output_payload: object, error_message: string | null, retry_count: number, duration_ms: number, created_at: string }>`（最多 100 条，倒序）
### 5.3 `GET /api/v1/workflows/runs/{run_id}`
- 响应：`id`、`workflow_type`、`status`、`current_node`、`input_payload: object`、`state_snapshot: object`、`output_payload: object`、`error_message`、`duration_ms`、`created_at`、`node_logs: NodeLog[]`
- `NodeLog`：`id: string`、`node_name: string`、`step_order: number`、`status: string`、`input_json: object`、`output_json: object`、`error_message: string | null`、`duration_ms: number`、`created_at: string`
- 注意：列表接口无 `state_snapshot` 和 `node_logs`；节点日志里 key 带 `_json` 后缀（与 agent spans 的 `input/output` 不同）。
### 5.4 `POST /api/v1/workflows/{workflow_type}/trigger`
- 请求体：`payload: object = {}`、`idempotency_key: string | null = null`
- `payload` 按 workflow_type 不同：
  - `product_listing`：`payload.product_id`（必填，缺失 400）
  - `customer_service`：`payload.session_id`、`payload.message`（均必填）
  - `daily_operation_report`：`payload.shop_id?`、`payload.report_date?`、`payload.base_currency?`（默认 `"USD"`）
  - `order_anomaly`：不可运行，返回 400
- 权限补充：`product_listing` 与 `daily_operation_report` 仅允许 `admin` / `reviewer` / `operator` 触发；`cs_agent` 调用返回 `403`。
- 响应：`workflow_run_id: string`、`status: string`、`output: object`
### 5.5 `GET /api/v1/workflows/schedules/status`
- 响应：`job_id: "daily_operation_report_job"`、`cron_expression: string`、`enabled: boolean`、`next_run_time: string | null`
### 5.6 `PUT /api/v1/workflows/schedules/daily-report`
- 请求体：`cron_expression: string`（必须 5 段）、`enabled: boolean = true`
- 响应：同 5.5（`job_id` / `cron_expression` / `enabled` / `next_run_time`）


## 6. products（`prefix="/products"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 20 | `GET /api/v1/products` | 登录用户 |
| 21 | `GET /api/v1/products/{product_id}` | 登录用户 |
| 22 | `POST /api/v1/products/import` | `require_roles("admin", "reviewer", "operator")` |
| 23 | `POST /api/v1/products/import-file` | `require_roles("admin", "reviewer", "operator")` |
| 24 | `POST /api/v1/products/{product_id}/listing-workflow` | `require_roles("admin", "reviewer", "operator")` |
| 25 | `POST /api/v1/products/{product_id}/export` | `require_roles("admin", "reviewer", "operator")` |
| 26 | `GET /api/v1/products/exports/{export_id}/download` | 登录用户 |
| 26b | `GET /api/v1/products/publish/channels` | 登录用户 |
| 26c | `POST /api/v1/products/{product_id}/publish` | `require_roles("admin", "reviewer", "operator")` |
| 26d | `GET /api/v1/products/{product_id}/exports` | 登录用户 |
### 6.1 `GET /api/v1/products`
- 无参数。响应：`Array<ProductListItem>`（按 `updated_at` 倒序）
- `ProductListItem`：`id: string`、`shop_id: string`、`sku: string`、`source_title: string`、`category: string`、`brand: string`、`cost_amount: number`、`base_price: number`、`currency: string`、`stock_qty: number`、`safety_stock: number`、`target_platform: string`、`target_languages: string[]`、`generated_languages: string[]`、`status: string`、`compliance_status: string`、`compliance_issues: any[]`、`data_origin: string`、`latest_workflow_run_id: string | null`、`updated_at: string`
- 注意：列表里是 `generated_languages`（语言代码数组，由 `ProductLocalization` 派生），详情里没有这个 key。
### 6.2 `GET /api/v1/products/{product_id}`
- 响应：`id`、`sku`、`source_title`、`source_description`、`category`、`brand`、`cost_amount`、`base_price`、`currency`、`weight_kg: number`、`stock_qty`、`safety_stock`、`target_platform`、`target_languages: string[]`、`status`、`compliance_status`、`compliance_issues: any[]`、`data_origin`、`localizations: Localization[]`、`exports: ExportBrief[]`
- `Localization`：`id: string`、`language: string`、`generated_title: string`、`bullet_points: any[]`、`generated_description: string`、`seo_keywords: any[]`、`localization_notes: string`
- `ExportBrief`：`id: string`、`export_format: string`、`target_platform: string`、`delivery_status: string`、`created_at: string`
- 注意：详情比列表多 `source_description` / `weight_kg` / `localizations` / `exports`，但**没有** `generated_languages`、`shop_id`、`updated_at`、`latest_workflow_run_id`。
### 6.3 `POST /api/v1/products/import`
- 请求体：`items: ImportProductItem[]`（必填）、`shop_id: string | null = null`、`data_origin: string = "manual_import"`
- `ImportProductItem`：`sku: string`★、`source_title: string`★、`base_price: number`★、`source_description: string = ""`、`category: string = "General"`、`brand: string = ""`、`cost_amount: number = 0.0`、`currency: string = "USD"`、`weight_kg: number = 0.5`、`stock_qty: number = 50`、`target_platform: string = "shopify"`、`target_languages: string[] = ["en","de","ja"]`
- 还可提供 `images: string[]`（首项为主图）、`variants: object[]` 和 `attributes: object`。变体字段为 `sku`、`option_name`、`option_value`，可带 `price`、`stock_qty` 和 `weight_kg`。同名 `attributes.images` / `attributes.variants` 优先。导入数据可在商品详情的 `attributes` 中读取。
- 响应：`imported_count: number`、`rejected_count: number`、`created: Array<{ id: string, sku: string }>`、`rejected: Array<{ sku: string, errors: string[] }>`
### 6.4 `POST /api/v1/products/import-file`（multipart/form-data）
- 表单字段：`file: UploadFile`（必填）、`shop_id: string = ""`
- 响应：`imported_count: number`、`rejected_count: number`、`created: Array<{ id, sku }>`、`rejected: Array<{ row: object, errors: string[] }>`（注意 rejected 项是 `row` 而非 `sku`）
### 6.5 `POST /api/v1/products/{product_id}/listing-workflow`
- 无请求体。触发工作流 A。
- 响应：`workflow_run_id: string`、`status: string`、`output: object`
### 6.6 `POST /api/v1/products/{product_id}/export`
- 请求体：`export_format: string = "csv"`
- 响应：`export_id: string`、`export_format: string`、`delivery_status: string`、`download_url: string`（值为 `/api/v1/products/exports/{export_id}/download`）
- 注意：`delivery_status` 不会假装成功；未配置真实平台适配器时为 `NOT_CONFIGURED` 类状态、真实文件为本地导出。
### 6.7 `GET /api/v1/products/exports/{export_id}/download`
- 无参数，返回 `FileResponse` 二进制流（`Content-Disposition` 带真实文件名），不走 JSON。
- 注意：下载路径在 **`/products/exports/{export_id}/download`**，不是 `/products/{product_id}/export/download`。
### 6.8 `GET /api/v1/products/publish/channels`
- 登录用户。返回各上架渠道的真实凭据状态：`Array<PublishChannelStatus>`
- `PublishChannelStatus`：`channel: string`、`label: string`、`configured: boolean`、`missing: string[]`、`note: string`
- `channel` ∈ `csv_file` | `shopify` | `amazon_sp_api` | `tiktok_shop` | `ebay`；`csv_file` 恒为 `configured: true`。
- 未配置时 `missing` 一定非空（列出缺哪些环境变量语义的键），**绝不出现“未配置但没有缺失项”**。
### 6.9 `POST /api/v1/products/{product_id}/publish`
- 鉴权 `require_roles("admin", "reviewer", "operator")`。请求体：`channel: string = "csv_file"`、`dry_run: boolean = false`、`force: boolean = false`
- 响应：`publish: ListingExport | null`、`skipped: boolean`、`reason: string`、`preview?: object`
- `ListingExport`：`id`、`channel`、`channel_label`、`export_format`、`target_platform`、`delivery_status`、`external_id`、`http_status: number | null`、`error_message`、`attempts`、`request: object`（**凭据已脱敏为 `***`**）、`response_excerpt`、`download_url: string | null`、`created_at`
- `delivery_status` 取值与含义：
  - `exported_file_only` — 写出本地 CSV/JSON，未接触任何外部系统
  - `not_configured` — 缺凭据，**未发送任何请求**（`http_status` 为 `null`）
  - `rejected` — 字段校验未通过或渠道当前缺少此商品类型需要的映射流程，**未发送**。
  - `delivered` — 2xx 响应按渠道规则确认已受理，并附可核对编号。Shopify 的编号指向草稿，Amazon 的编号指向提交回执。
  - `failed` — `network_error`、`http_error`、`platform_rejected`、`unconfirmed_response` 或 `accepted_without_identifier`。有 HTTP 响应时保留 `http_status`，网络异常时为 `null`。即时结果的 `publish.reason` 与历史记录的 `reason` 都提供结构化原因。
- Amazon 正式提交只有 `status=ACCEPTED` 且带有效 `submissionId` 时才记 `delivered`，`external_id` 保存 `submissionId`。受理之后可在平台跟踪后续处理。
- Amazon 返回 `INVALID` 时记 `failed / platform_rejected`，保留 `issues` 中的代码、消息和 `attributeNames`，`external_id` 为空，商品状态不推进。`VALID` 仅表示预校验通过。`VALID`、缺少或未识别的状态记 `unconfirmed_response`，`ACCEPTED` 缺少有效编号时记 `accepted_without_identifier`。
- `dry_run: true` **不写审计行、不发请求**。可组装请求时预览脱敏请求。缺凭据或映射被拒时，`preview.listing` 显示商品 SKU、图片、变体和数据来源，`preview.limitations` 显示渠道缺少的步骤。
- 幂等：同一商品同一渠道已有可确认的送达记录时返回 `skipped: true`。旧 Amazon 审计按保留的响应复核，明确未受理或仅预校验通过的记录可重新提交，证据不足的历史记录会暂停重推并提示人工核对。`force: true` 可显式重推。
- 门禁：商品状态不是 `approved`/`exported` → **403** `商品 'X' 当前状态 'Y'，必须先通过人工审批才能上架`
- 未知渠道 → **400** `未知渠道 'temu'，可选：csv_file, shopify, amazon_sp_api, tiktok_shop, ebay`
### 6.10 `GET /api/v1/products/{product_id}/exports`
- 登录用户。返回该商品全部上架尝试的审计流水（`Array<ListingExport>`，按时间倒序），字段同 6.9。


## 7. support（`prefix="/support"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 27 | `GET /api/v1/support/sessions` | 登录用户 |
| 28 | `POST /api/v1/support/sessions` | `require_roles("admin", "reviewer", "operator", "cs_agent")` |
| 29 | `GET /api/v1/support/sessions/{session_id}` | 登录用户 |
| 30 | `POST /api/v1/support/sessions/{session_id}/messages` | `require_roles("admin", "reviewer", "operator", "cs_agent")` |
| 31 | `POST /api/v1/support/sessions/{session_id}/reply-manual` | `require_roles("admin", "reviewer", "cs_agent")` |
| 31b | `POST /api/v1/support/sessions/{session_id}/deliver` | `require_roles("admin", "reviewer", "operator", "cs_agent")` |
| 31c | `POST /api/v1/support/sessions/{session_id}/close` | `require_roles("admin", "reviewer", "operator", "cs_agent")` |
| 31d | `GET /api/v1/support/deliveries/queue` | 登录用户 |
| 31e | `POST /api/v1/support/deliveries/process-due` | `require_roles("admin", "operator")` |
| 32 | `GET /api/v1/support/tickets` | 登录用户 |
### 7.1 `GET /api/v1/support/sessions`
- 响应：`Array<{ id: string, customer_name: string, channel: string, detected_language: string, order_no: string | null, status: string, data_origin: string, updated_at: string }>`
### 7.2 `POST /api/v1/support/sessions`
- 请求体：`shop_id: string | null = null`、`customer_name: string = "Demo Buyer"`、`customer_email: string = ""`、`channel: string = "shopify_inbox"`、`order_no: string | null = null`
- 响应：`id: string`、`customer_name: string`、`order_no: string | null`、`status: string`（仅 4 字段）
### 7.3 `GET /api/v1/support/sessions/{session_id}`
- 响应顶层 3 块：`session: object`、`messages: Message[]`、`tickets: Ticket[]`
- `session`：`id`、`customer_name`、`channel`、`detected_language`、`order_no`、`status`、`data_origin`
- `Message`：`id: string`、`sender: string`、`content: string`、`language: string`、`intent: string`、`confidence: number`、`citations: any[]`、`tool_results: any[]`、`requires_human_handoff: boolean`、`handoff_reason: string | null`、`prompt_injection_flagged: boolean`、`workflow_run_id: string | null`、`delivery_status: string`、`delivery_channel: string`、`delivery_note: string`、`delivered_at: string | null`、`citation_mode: string`、`unverified_citations: string[]`、`grounding: object`、`answerability: "supported" | "partial" | "insufficient" | null`、`evidence_gap: string`、`reference_candidates: object[]`、`created_at: string`
- `Ticket`：`id`、`ticket_type`、`priority`、`summary`、`suggested_action`、`status`、`created_at`
- 注意（易错）：**引用字段叫 `citations`（数组），不叫 `sources`**；对应 DB `citations_json`。工具调用结果叫 `tool_results`（对应 `tool_results_json`）。消息正文叫 `content`，不叫 `text`/`message`。
- 注意（投递语义）：`delivery_status` ∈ `draft`（草稿未发送）/ `approved` / `sent`（**仅此值代表客户真的收到**）/ `not_configured`（渠道未接入）/ `in_workbench_only`（站内渠道无外部通道）/ `abandoned`（重试耗尽，需人工处理接入）。未接入平台时**不会**出现 `sent`，前端必须把非 `sent` 显示为未送达并展示 `delivery_note`。
- 重试字段：`delivery_attempts`（已尝试次数）、`next_retry_at`（下次自动重试时间，`null` 表示不再自动重试）、`last_delivery_error`（上次失败原因原文）。退避为 30s/60s/120s…封顶 3600s，最多 6 次后转 `abandoned`。
- 注意（引用语义）：`citation_mode` ∈ `llm_cited` / `partially_unverified` / `reference_only` / `unverified_only` / `none`；不再将未引用的 top-k 候选自动伪装为 `auto_top_k` 引用。`unverified_citations` 是被丢弃的、模型编造的引用标签；未直接引用的候选文档只放入 `reference_candidates`（`usage="reference_only"`）。
- 可回答性与事实校验：`answerability` ∈ `supported` / `partial` / `insufficient`；若模型自报非 `supported`、回复出现拒答/无法确认表述、无直接引用且无订单工具命中，或问题中提及的 SKU/订单号/政策编码未出现在已验证依据中，系统强制降级为 `insufficient` 并转人工审批。`grounding` 为确定性审计结果——`grounding_score`（支撑句/含事实句，无事实句时为 `null`）、`checked_sentences`、`supported_sentences`、`unsupported_fact_count`、`unsupported_sentences[]`（`{sentence, facts[]}`），并同步携带 `answerability`、`evidence_gap`、`answerability_reasons`、`missing_query_entities`、`abstention_detected`、`reference_candidates`。`unsupported_fact_count > 0` 或 `answerability != "supported"` 时该回复**不会**自动投递，必然进人工审批。
- 查询具体订单状态或物流进度时，必须有对应工具返回的同一单号、`found=true` 和有效状态字段。查询未命中时回显的单号不会作为证据，引用通用政策也无法代替订单记录。缺少对应记录时返回 `insufficient` 并转人工。
### 7.4 `POST /api/v1/support/sessions/{session_id}/messages`
- 请求体：`message: string`（字段名 `message`）
- 响应：`workflow_run_id: string`、`status: string`、`output: object`（RAG 回复在 `output` 内，结构由 `cs_workflow` 决定）
- `output` 关键字段：`ai_message_id`、`reply_text`、`cited_sources: string[]`、`citation_mode`、`unverified_citations: string[]`、`answerability`、`evidence_gap`、`reference_candidates`、`grounding`、`confidence`、`requires_human_handoff`、`handoff_reason`、`ticket_id`、`approval_id`、`delivery`（仅低风险自动投递路径）
- `status` 取值：`completed`（已完成，`delivery` 内含真实投递结果）/ `waiting_approval`（已升级，需人工审批后才会投递）
### 7.5 `POST /api/v1/support/sessions/{session_id}/reply-manual`
- 请求体：`reply_text: string`、`resolve_session: boolean = false`（**不是 `reply`/`content`**）
- 响应：`id: string`、`session_status: string`、`delivery: DeliveryInfo`
- `DeliveryInfo`：`message_id`、`session_id`、`channel`、`delivery_status`、`delivered_at`、`note`、`approval_id`、`delivered_to_customer: boolean`
### 7.5b `POST /api/v1/support/sessions/{session_id}/deliver`
- 请求体：无
- 响应：`DeliveryInfo`（同上）；`404` 表示会话不存在或该会话没有 AI 草稿；`403` 表示最新 AI 草稿触发了 `requires_human_handoff` 门禁但对应 `support_ticket` 审批任务未处于 `approved` 状态（返回中明确携带当前审批状态 `pending` / `rejected` / `missing`）。
- 用途：接入渠道后手动重投最新草稿，无需重跑工作流（高风险草稿仍强制要求人工审批通过）。
### 7.5c `POST /api/v1/support/sessions/{session_id}/close`
- 请求体：无
- 响应：`id: string`、`status: string`（`resolved`）
- 副作用：该会话所有 `open` 工单置为 `closed`
### 7.5d `GET /api/v1/support/deliveries/queue`
- 查询参数：`limit: int = 100`（上限 500）
- 响应：`Array<{ message_id, session_id, delivery_status, delivery_channel, delivery_attempts, next_retry_at, last_delivery_error, created_at }>`
- 只返回 `not_configured` / `abandoned` 的回复，即"客户还没收到"的那些
### 7.5e `POST /api/v1/support/deliveries/process-due`
- 查询参数：`limit: int = 50`（上限 200）
- 响应：`{ due, sent, still_blocked, abandoned, skipped }`
- 用途：立即排空重试队列（后台调度器每 60s 也会跑一次）
### 7.6 `GET /api/v1/support/tickets`
- 响应：`Array<{ id, session_id, order_no, ticket_type, priority, summary, suggested_action, status, created_at }>`


## 8. orders（`prefix="/orders"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 33 | `GET /api/v1/orders` | 登录用户 |
| 34 | `GET /api/v1/orders/{order_no}` | 登录用户 |
### 8.1 `GET /api/v1/orders`
- 无查询参数（固定最近 100 条）。响应：`orders: OrderRow[]`、`anomaly_summary: AnomalySummary`
- `OrderRow`：`id: string`、`order_no: string`、`platform: string`、`customer_name: string`、`customer_country: string`、`status: string`、`currency: string`、`gross_amount: number`、`refund_amount: number`、`anomaly_flag: string | null`、`data_origin: string`、`carrier: string`、`tracking_no: string`、`shipment_status: string`、`ordered_at: string`
- `AnomalySummary`：`total_scanned: number`、`anomaly_count: number`、`anomalies: Array<{ order_no: string, status: string, reason: string, severity: "high" | "medium", gross_amount: number, currency: string }>`
- 注意：响应**不是裸数组**，是 `{orders, anomaly_summary}`；物流三字段在无 shipment 时为空字符串 `""`；`shipment_status` 对应 DB `Shipment.current_status`。
### 8.2 `GET /api/v1/orders/{order_no}`
- 路径参数是 **`order_no`（业务单号），不是数据库 id**
- 响应：`order: object`、`items: OrderItem[]`、`shipment: object | null`
- `order`：`id`、`order_no`、`platform`、`customer_name`、`customer_country`、`status`、`currency`、`gross_amount`、`platform_fee`、`shipping_cost`、`cogs_amount`、`refund_amount`、`anomaly_flag`、`data_origin`、`ordered_at`
- `OrderItem`：`sku: string`、`product_title: string`、`quantity: number`、`unit_price: number`
- `shipment`（可为 `null`）：`carrier: string`、`tracking_no: string`、`current_status: string`、`estimated_delivery: string | null`、`events: any[]`
- 注意：详情里物流状态叫 `current_status`（DB 原名），列表里叫 `shipment_status`——两处命名不一致。


## 9. knowledge（`prefix="/knowledge"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 35 | `GET /api/v1/knowledge/bases` | 登录用户 |
| 36 | `POST /api/v1/knowledge/bases` | `require_roles("admin", "operator")` |
| 37 | `GET /api/v1/knowledge/documents` | 登录用户 |
| 38 | `GET /api/v1/knowledge/documents/{doc_id}/chunks` | 登录用户 |
| 39 | `POST /api/v1/knowledge/documents/upload` | `require_roles("admin", "operator")` |
| 40 | `POST /api/v1/knowledge/search` | 登录用户 |
| 41 | `DELETE /api/v1/knowledge/documents/{doc_id}` | `require_roles("admin", "operator")` |
### 9.1 `GET /api/v1/knowledge/bases`
- 响应：`Array<{ id: string, name: string, category: string, description: string, embedding_model: string, shop_id: string | null }>`
### 9.2 `POST /api/v1/knowledge/bases`
- 请求体：`name: string`★、`category: string = "general"`、`description: string = ""`、`shop_id: string | null = null`
- 响应：`id: string`、`name: string`
### 9.3 `GET /api/v1/knowledge/documents`
- 响应：`Array<{ id, kb_id, title, file_name, file_type, doc_category, language, chunk_count: number, status, data_origin, embedding_model: string, created_at }>`
- 注意：`embedding_model` 来自 `metadata_json.get("embedding_model","")`，可能为空串。
### 9.4 `GET /api/v1/knowledge/documents/{doc_id}/chunks`
- 响应：`Array<{ id: string, chunk_index: number, content: string, embedding_model: string, vector_dim: number }>`（**不返回向量本体**，只给维度）
### 9.5 `POST /api/v1/knowledge/documents/upload`（multipart/form-data，**5 个 Form 字段**）
- Form 字段（全部为 `Form` 或 `File`，不能用 JSON body）：
  1. `file: UploadFile`（必填）
  2. `kb_id: string = ""`（空则取该 tenant 第一个 KB；无 KB 时 400）
  3. `title: string = ""`（空则用文件名）
  4. `doc_category: string = "faq"`
  5. `language: string = "multi"`
- 响应：`id: string`、`title: string`、`chunk_count: number`、`status: string`、`embedding_model: string`
### 9.6 `POST /api/v1/knowledge/search`
- 请求体：`query: string`★、`kb_id: string | null = null`、`doc_category: string | null = null`、`top_k: number = 5`、`rerank: boolean = false`。
- 显式传入 `rerank: true` 可对已过滤的前 `max(top_k, 12)` 个候选按短语与编码重排。命中保留原 `score` 和新增的 `rerank_score`，`retrieval_meta` 返回 `reranker` 与 `rerank_candidate_count`。
- 响应：`query: string`、`hit_count: number`、`hits: Hit[]`、`retrieval_meta: RetrievalMeta`
- `Hit`：`chunk_id: string`、`document_id: string`、`doc_title: string`、`doc_category: string`、`file_name: string`、`chunk_index: number`、`citation_tag: string`、`score: number`（0..1 融合分）、`vector_score: number`（原始余弦）、`lexical_score: number`（原始 BM25，非 0..1）、`embedding_model: string`、`content: string`
- `RetrievalMeta`：`retrieval_mode: "hybrid_vector" | "lexical_only"`、`embedding_model: string`、`vector_dim: number`、`degraded: boolean`、`degraded_reason: string | null`、`vector_weight: number`、`bm25_weight: number`、`candidate_chunks: number`、`dim_mismatch_chunks: number`
- 注意 1：引用标签字段叫 `citation_tag`（形如 `[source:标题#chunk-3]`），不是 `source`。
- 注意 2：`degraded=true` 表示本次检索**没有用上语义向量**（嵌入服务不可用或维度不匹配），答案质量会下降，前端必须提示；`dim_mismatch_chunks>0` 时应对该文档调用 reindex。
- 注意 3：`score` 是 min-max 归一化后的融合分（默认 0.55 向量 / 0.45 BM25），不能跨请求比较绝对值。
### 9.6b `POST /api/v1/knowledge/documents/{doc_id}/reindex`
- 鉴权：`require_roles("admin", "operator")`
- 请求体：无
- 响应：`document_id: string`、`doc_title: string`、`chunks_reindexed: number`、`embedding_model: string`、`vector_dim: number`、`previous_dim: number`
- 用途：嵌入服务恢复或维度升级后重建该文档全部 chunk 的向量；`400/404` 表示文档不存在或无分块，`502` 表示嵌入服务异常。
### 9.7 `DELETE /api/v1/knowledge/documents/{doc_id}`
- 响应：`deleted: true`、`id: string`


## 10. reports（`prefix="/reports"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 42 | `GET /api/v1/reports` | 登录用户 |
| 43 | `POST /api/v1/reports/generate` | `require_roles("admin", "reviewer", "operator")` |
| 44 | `GET /api/v1/reports/{report_id}/download` | 登录用户 |
| 45 | `GET /api/v1/reports/{report_id}` | 登录用户 |
| 46 | `POST /api/v1/reports/{report_id}/dispatch` | `require_roles("admin", "reviewer", "operator")` |
| 47 | `POST /api/v1/reports/dispatch/process-due` | `require_roles("admin", "operator")` |
### 10.1 `GET /api/v1/reports`
- 无参数（最近 30 条）。响应：`Array<Report>`
- `Report`：`id`、`shop_id`、`report_date`、`base_currency`、`metrics: object`、`anomalies: any[]`、`inventory_alerts: any[]`、`ai_summary_markdown`、`delivery_channels: object[]`、`consistency: object`、`webhook_url: string`、`dispatch_attempts: number`、`next_retry_at: string | null`、`last_dispatch_error: string`、`data_origin`、`workflow_run_id: string | null`、`created_at`
- 注意：`metrics`/`anomalies`/`inventory_alerts` 是从 `*_json` 列展开后的 key（无 `_json` 后缀）。
- `consistency`：`{ status: "consistent" | "mismatch" | "no_claims", checked_claims: number, mismatch_count: number, mismatches: [{field, claimed, expected, sentence}], claims: [...] }`。
  `status` 由 `report_consistency_service.audit_report_consistency()` 计算：把 AI 叙述里与指标关键词**同句**出现的数字，与确定性核算值比对（容差：百分比 0.5、金额 1.0、订单数 0.5）。`no_claims` 表示 AI 叙述没有断言任何数字。
- `delivery_channels` 元素：`{ channel, status, timestamp, http_status?, note? }`。
  `channel` ∈ `in_app_report_center` | `external_webhook`；`status` ∈ `delivered` | `not_configured` | `blocked` | `failed` | `abandoned`。
  **未配置 webhook 时 `external_webhook.status="not_configured"`，绝不写 `sent`。**
### 10.2 `POST /api/v1/reports/generate`
- 请求体：`shop_id: string | null = null`、`report_date: string | null = null`、`base_currency: string = "USD"`、`webhook_url: string = ""`
- 响应：`workflow_run_id: string`、`status: string`、`output: object`
- `output` 含 `report_id`、`report_date`、`delivery_channels`、`data_origin`、`consistency: {status, checked_claims, mismatch_count}`
- **幂等**：同一 `(tenant_id, shop_id, report_date)` 重复生成会就地更新原记录（`report_id` 不变），不会产生第二份日报。
- `webhook_url` 非空时先经 `webhook_service.validate_webhook_url()` 校验；被拒时返回 **400** 且 `detail` 为真实原因，例如：
  - `webhook 地址被拒绝：仅允许 ['https'] 协议，实际为 'http'`
  - `webhook 地址被拒绝：域名 '10.0.0.5' 解析到内网/保留地址 10.0.0.5，禁止外发`
- 投递失败（`failed`）会写入 `next_retry_at`（指数退避，base `report_dispatch_retry_base_seconds=60`、上限 `report_dispatch_retry_max_seconds=3600`、最多 `report_dispatch_max_attempts=5` 次）；`blocked`（URL 被策略拒绝）与 `not_configured` **不排重试**。
### 10.3 `GET /api/v1/reports/{report_id}/download`
- 返回 `text/markdown; charset=utf-8` 纯文本（`Content-Disposition: attachment; filename="daily-report-{date}.md"`），非 JSON。
### 10.4 `GET /api/v1/reports/{report_id}`
- 响应：单个 `Report`（字段同 10.1）。跨租户或不存在 → 404 `Report not found`。
### 10.5 `POST /api/v1/reports/{report_id}/dispatch`
- 无请求体（可传 `{}`）。真实重发一次到 `report.webhook_url`。
- 响应：`report_id`、`delivery: {channel, status, timestamp, http_status?, note?}`、`dispatch_attempts`、`next_retry_at`、`actor_id`
- `webhook_url` 为空 → **400** `该日报未配置 webhook，只能在站内查看；请重新生成并填写 webhook 地址`
### 10.6 `POST /api/v1/reports/dispatch/process-due?limit=50`
- 手动排空到期的 webhook 重投递队列（`ReportSchedulerManager` 的 `report_dispatch_retry_job` 每 60 秒也会跑）。
- 响应：`due`、`delivered`、`still_failed`、`abandoned`


## 11. approvals（`prefix="/approvals"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 45 | `GET /api/v1/approvals` | 登录用户 |
| 46 | `POST /api/v1/approvals/{approval_id}/decision` | `require_roles("admin", "reviewer")` |
### 11.1 `GET /api/v1/approvals`
- 查询参数：`status?: string`（如 `pending` / `approved` / `rejected`）
- 响应：`Array<ApprovalTask>`（最多 100 条）
- `ApprovalTask`：`id: string`、`workflow_run_id: string | null`、`task_type: string`、`entity_type: string`、`entity_id: string`、`title: string`、`risk_level: string`、`summary: string`、`payload: object`、`status: string`、`requested_by: string`、`decided_by: string | null`、`decision_comment: string | null`、`decided_at: string | null`、`created_at: string`
- 注意：业务数据在 `payload`（DB `payload_json`），审批意见字段是 `decision_comment`。
### 11.2 `POST /api/v1/approvals/{approval_id}/decision`
- 请求体：`decision: string`（仅 `"approved"` / `"rejected"`）、`comment: string = ""`
- 响应：`id: string`、`status: string`、`decision_comment: string | null`、`workflow_run_id: string | null`、`post_approval_export: object | null`、`post_approval_delivery: object | null`
- 注意：请求体字段是 `comment`，响应字段是 `decision_comment`——**入参出参不同名**。
- 注意（后半环）：`post_approval_export` 仅对 `product_listing_publish` + `product_draft` 出现；`post_approval_delivery` 仅对 `support_ticket`（`human_handoff`/`refund_suggestion`/`complaint`）出现，结构同 `DeliveryInfo`。为 `null` 表示该审批类型没有对应的后续动作。


## 12. traces（`router` 无 prefix，路径直接挂在 `/api/v1` 下）

| # | 端点 | 鉴权 |
|---|---|---|
| 47 | `GET /api/v1/traces` | 登录用户 |
| 48 | `GET /api/v1/traces/metrics/summary` | 登录用户 |
| 49 | `GET /api/v1/traces/{trace_id}` | 登录用户 |
| 50 | `GET /api/v1/audit-logs` | 登录用户 |
### 12.1 `GET /api/v1/traces`
- 响应：`Array<{ id, user_query, detected_intent, routed_agent, status, plan: object, total_tokens: number, total_cost_usd: number, duration_ms: number, error_message: string | null, created_at }>`（最多 100 条；列表**无** `final_output`）
### 12.2 `GET /api/v1/traces/metrics/summary`
- 响应：`llm_total_calls: number`、`llm_total_tokens: number`、`llm_total_cost_usd: number`、`llm_avg_latency_ms: number`、`workflow_total_runs: number`、`workflow_success_rate_pct: number`、`workflow_avg_duration_ms: number`、`recent_llm_calls: LlmCall[]`
- `LlmCall`（最近 50 条）：`id: string`、`provider: string`、`model: string`、`call_type: string`、`total_tokens: number`、`cost_usd: number`、`latency_ms: number`、`status: string`、`error_message: string | null`、`created_at: string`
### 12.3 `GET /api/v1/traces/{trace_id}`
- 响应：`trace: object`、`spans: Span[]`、`llm_calls: LlmCall[]`
- `trace`：`id`、`user_query`、`detected_intent`、`routed_agent`、`status`、`plan: object`、`final_output: object`、`total_tokens`、`total_cost_usd`、`duration_ms`、`error_message`、`created_at`
- `Span`：`id`、`span_type`、`name`、`status`、`input: object`、`output: object`、`duration_ms`
- 详情内的 `llm_calls` 项：`id`、`provider`、`model`、`call_type`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`cost_usd`、`latency_ms`、`status`（**无** `error_message`/`created_at`，与 12.2 不同）
### 12.4 `GET /api/v1/audit-logs`
- 响应：`Array<{ id, actor_id, action, resource_type, resource_id, risk_flag: boolean, details: object, created_at }>`（`details` 来自 `details_json`）


## 13. models_config（`prefix="/models"`）

| # | 端点 | 鉴权 |
|---|---|---|
| 51 | `GET /api/v1/models` | 登录用户 |
| 52 | `POST /api/v1/models/configs` | `require_roles("admin")` |
| 53 | `POST /api/v1/models/configs/{config_id}/test` | `require_roles("admin", "operator")` |
| 54 | `PUT /api/v1/models/active` | `require_roles("admin")` |
### 13.1 `GET /api/v1/models`
- 响应：`Array<ModelConfig>`：`id: string`、`provider: string`、`display_name: string`、`model_name: string`、`embedding_model: string`、`base_url: string`、`has_api_key: boolean`、`api_key_masked: string`、`is_active_chat: boolean`、`is_active_embedding: boolean`、`last_test_status: string`、`last_test_message: string`
- 注意：**响应里永远不返回明文 api_key**，只有 `has_api_key` + `api_key_masked`。
### 13.2 `POST /api/v1/models/configs`（按 provider upsert）
- 请求体：`provider: string`★、`display_name: string`★、`model_name: string`★、`embedding_model: string = ""`、`base_url: string = ""`、`api_key: string = ""`（空串表示保留旧 Key）
- 响应：`id: string`、`provider: string`、`model_name: string`
### 13.3 `POST /api/v1/models/configs/{config_id}/test`
- 无请求体。返回 `llm_gateway.test_connection` 原始结果：
  - 成功：`ok: true`、`provider: string`、`model: string`、`latency_ms: number`、`sample_reply: string`、（ollama 另有 `embedding_ok: boolean`）
  - 失败：`ok: false`、`provider`、`model`、`error: string`
- 注意：判别字段是 `ok`（boolean），不是 `success`/`status`。副作用：写入 `last_test_status = "connected" | "failed"` 与 `last_test_message`。
### 13.4 `PUT /api/v1/models/active`
- 请求体：`config_id: string`★、`mode: string = "chat"`（`chat` / `embedding` / `both`）
- 响应：`id: string`、`provider: string`、`model_name: string`、`mode: string`


## 14. adapters_and_eval（`router` 无 prefix）

| # | 端点 | 鉴权 |
|---|---|---|
| 55 | `GET /api/v1/adapters` | 登录用户 |
| 56 | `GET /api/v1/eval/runs` | 登录用户 |
| 57 | `POST /api/v1/eval/run` | `require_roles("admin", "reviewer", "operator")` |
### 14.1 `GET /api/v1/adapters`
- 响应：`Array<AdapterStatus>`（dataclass → dict）：`provider_id: string`、`display_name: string`、`mode: "simulated" | "file_adapter" | "unconfigured" | "live_connected"`、`is_configured: boolean`、`is_live_api: boolean`、`capabilities: string[]`、`message: string`、`required_credentials: string[]`
- 注意：未配置真实平台的能力一律 `mode="unconfigured"` + `is_live_api=false`，前端不得渲染成"已连接"。
### 14.2 `GET /api/v1/eval/runs`
- 响应：`Array<{ id, suite_name, environment, model_used, total_cases: number, passed_cases: number, metrics: object, cases: any[], created_at }>`（最多 30 条）
### 14.3 `POST /api/v1/eval/run`
- 无请求体。响应：`id: string`、`suite_name: string`、`environment: string`、`total_cases: number`、`passed_cases: number`、`metrics: object`、`cases: any[]`（**无** `model_used`/`created_at`）


## 15. 文档 vs 代码差异（对比 `docs/API_DESIGN.md`）
### 15.1 文档写了、代码里不存在（前端不要按文档调用）
| 文档路径 | 实际情况 |
|---|---|
| `POST /workflows/runs/{id}/retry` | 未实现，无重跑端点 |
| `GET /workflows/schedules` | 实际为 `GET /workflows/schedules/status` |
| `GET /products/{id}/export` | 实际为 `POST /products/{id}/export`（导出需先审批，动作非查询） |
| `POST /support/tickets/{id}/escalate` | 未实现，无升级端点 |
| `GET /reports/{id}` | 未实现；只有 `GET /reports/{id}/download`（直接返回 markdown 文本） |
| `PUT /reports/schedule` | 未实现；Cron 配置在 `PUT /workflows/schedules/daily-report` |
### 15.2 代码有、文档没写（需补进前端类型）
| 实际路径 | 说明 |
|---|---|
| `GET /auth/users` / `POST /auth/users` | RBAC 用户管理（admin/reviewer） |
| `POST /agent/run-async` | 异步跑任务，先拿 `trace_id` 再订阅 SSE |
| `POST /skills/{id}/execute` | 单 skill 独立执行（`input` 字段） |
| `GET /skills/logs` | 最近 100 条 skill 执行日志 |
| `GET /workflows/runs/{run_id}` | 运行详情 + `node_logs` |
| `PUT /workflows/schedules/daily-report` | 日报 Cron 的实际配置入口 |
| `GET /products/{product_id}` | 商品详情（含 `localizations`/`exports`） |
| `POST /products/import-file` | CSV/Excel 文件导入（multipart） |
| `GET /products/exports/{export_id}/download` | 导出包真实下载地址 |
| `GET /support/sessions/{id}` | 会话详情（`session`/`messages`/`tickets`） |
| `POST /support/sessions/{id}/reply-manual` | 人工接管回复（同样受投递通道约束） |
| `POST /support/sessions/{id}/deliver` | 手动重投最新 AI 草稿（渠道修好后使用） |
| `POST /support/sessions/{id}/close` | 关闭会话并结清 open 工单 |
| `GET /support/tickets` | 工单列表 |
| `GET /knowledge/documents` | 文档列表 |
| `GET /knowledge/documents/{id}/chunks` | 分块预览 |
| `POST /knowledge/bases` | 新建知识库 |
| `GET /reports/{id}/download` | 日报 Markdown 下载 |
### 15.3 路径/字段级易错汇总
1. `POST /agent/run` 的入参是 **`query`**，不是 `task`。
2. `POST /skills/{id}/toggle` 是 **PATCH**，且字段为 **`is_enabled`**（不是 `enabled`）。
3. `POST /skills/{id}/execute` 的入参是 **`input`**（不是 `params`）。
4. 客服消息引用字段是 **`citations`**（不是 `sources`）。
5. 订单列表是 `{orders, anomaly_summary}` 包装对象；物流状态在列表叫 `shipment_status`、详情叫 `current_status`。

