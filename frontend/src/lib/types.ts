/** Shared API types. Field names mirror backend response dicts exactly (see docs/API_CONTRACT.md). */

export type Role = "admin" | "reviewer" | "operator" | "cs_agent" | "viewer";

export interface Shop {
  id: string;
  name: string;
  platform: string;
  market_region: string;
  default_currency: string;
  adapter_status: string;
}

export interface MeResponse {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  tenant_id: string;
  tenant_name: string;
  data_mode: string;
  base_currency: string;
  shops: Shop[];
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user: MeResponse;
}

/* ---------- Dashboard ---------- */

export interface TopSku {
  sku: string;
  product_title: string;
  units: number;
  revenue: number;
  cogs: number;
}

export interface TodayMetrics {
  report_date: string;
  order_count: number;
  refunded_order_count: number;
  delayed_order_count: number;
  avg_order_value: number;
  prev_7d_avg_revenue: number;
  prev_7d_avg_orders: number;
  revenue_vs_7d_pct: number;
  top_skus: TopSku[];
  data_origins: string[];
  currency: string;
  gross_revenue: number;
  refund_amount: number;
  net_revenue: number;
  cogs_amount: number;
  platform_fee: number;
  shipping_cost: number;
  gross_profit: number;
  gross_margin_pct: number;
  refund_rate_pct: number;
  anomalies: { code: string; severity: string; message: string }[];
}

export interface TrendPoint {
  date: string;
  gross_revenue: number;
  gross_profit: number;
  order_count: number;
  gross_margin_pct: number;
}

export interface DashboardCounts {
  pending_approvals: number;
  total_products: number;
  total_orders: number;
  open_cs_sessions: number;
  inventory_alerts: number;
  workflow_runs_total: number;
  workflow_success_rate_pct: number;
}

export interface InventoryAlertRow {
  sku: string;
  title: string;
  stock_qty: number;
  safety_stock: number;
  severity: string;
  recommended_reorder_qty: number;
  data_origin: string;
}

export interface DashboardSummary {
  data_mode: string;
  base_currency: string;
  today: TodayMetrics;
  trend_7d: TrendPoint[];
  counts: DashboardCounts;
  llm_usage: { total_tokens: number; total_cost_usd: number };
  inventory_alerts: InventoryAlertRow[];
  recent_traces: TraceRow[];
}

/* ---------- Products ---------- */

export interface Product {
  id: string;
  shop_id: string | null;
  sku: string;
  source_title: string;
  source_description?: string;
  category: string;
  brand: string;
  cost_amount: number;
  base_price: number;
  currency: string;
  stock_qty: number;
  safety_stock: number;
  target_platform: string;
  target_languages: string[];
  generated_languages: string[];
  status: string;
  compliance_status: string;
  compliance_issues: string[];
  data_origin: string;
  latest_workflow_run_id: string | null;
  updated_at: string;
  /* optional enrichment returned by detail endpoint */
  localizations?: ProductLocalization[];
  validation?: { is_valid: boolean; errors: string[]; warnings: string[] };
}

export interface ProductLocalization {
  language: string;
  title: string;
  description: string;
  bullet_points?: string[];
  seo_keywords?: string[];
}

export interface ImportResult {
  imported_count: number;
  rejected_count: number;
  created: { id?: string; sku?: string; status?: string }[];
  rejected: { sku?: string; reason?: string; errors?: string[] }[];
}

export interface WorkflowTriggerResponse {
  workflow_run_id: string;
  status: string;
  output: Record<string, unknown> | null;
}

/* ---------- Marketplace publish ---------- */

/** GET /products/publish/channels */
export interface PublishChannelStatus {
  channel: string;
  label: string;
  configured: boolean;
  missing: string[];
  note: string;
}

/** One row of GET /products/{id}/exports — the audit trail of every publish attempt. */
export interface ListingExportRow {
  id: string;
  product_id: string;
  channel: string;
  channel_label: string;
  export_format: string;
  target_platform: string;
  /** exported_file_only | not_configured | rejected | delivered | failed */
  delivery_status: string;
  reason?: string;
  external_id: string;
  http_status: number | null;
  error_message: string;
  attempts: number;
  request: Record<string, unknown>;
  response_excerpt: string;
  download_url: string | null;
  created_at: string;
}

/** POST /products/{id}/publish */
export interface PublishResult {
  publish: ListingExportRow | null;
  skipped: boolean;
  reason: string;
  preview?: Record<string, unknown>;
}

/**
 * POST /products/publish/channels/{channel}/test
 * verdict: ok | not_configured | unauthorized | forbidden | not_found | http_error | unreachable | unsupported
 */
export interface ChannelProbeResult {
  channel: string;
  label?: string;
  configured: boolean;
  missing?: string[];
  /** whether a real HTTP request was actually sent */
  sent: boolean;
  http_status?: number;
  verdict: string;
  detail: string;
  probe_url?: string;
  response_excerpt?: string;
}

/* ---------- Workflows ---------- */

export interface WorkflowDefinition {
  workflow_type: string;
  name: string;
  phase: string;
  nodes: string[];
  description?: string;
}

export interface WorkflowRunSummary {
  id: string;
  workflow_type: string;
  status: string;
  current_node: string;
  trigger_source?: string;
  input_payload?: Record<string, unknown>;
  output_payload?: Record<string, unknown> | null;
  error_message?: string | null;
  retry_count?: number;
  duration_ms?: number;
  created_at: string;
  created_by?: string;
}

export interface WorkflowNodeLog {
  id: string;
  node_name: string;
  step_order: number;
  status: string;
  input_json: Record<string, unknown>;
  output_json: Record<string, unknown>;
  error_message: string;
  duration_ms: number;
  created_at: string;
}

export interface WorkflowRunDetail extends WorkflowRunSummary {
  state_snapshot: Record<string, unknown>;
  node_logs: WorkflowNodeLog[];
}

export interface ScheduleStatus {
  running: boolean;
  cron_expression?: string;
  next_run_time?: string | null;
  enabled?: boolean;
  jobs?: string[];
}

/* ---------- Approvals ---------- */

export interface ApprovalTask {
  id: string;
  workflow_run_id: string | null;
  task_type: string;
  entity_type: string;
  entity_id: string;
  title: string;
  risk_level: string;
  summary: string;
  payload: Record<string, unknown>;
  status: string;
  requested_by: string;
  decided_by: string | null;
  decision_comment: string | null;
  decided_at: string | null;
  created_at: string;
}

/* ---------- Traces (used by dashboard + trace pages) ---------- */

export interface TraceRow {
  trace_id?: string;
  id?: string;
  task_type?: string;
  intent?: string;
  status?: string;
  total_duration_ms?: number;
  total_tokens?: number;
  total_cost_usd?: number;
  created_at?: string;
  [key: string]: unknown;
}

/* ---------- Agent workbench / Skills / Traces (see backend/app/api/v1) ---------- */

/** RoutePlan emitted by the orchestrator planner span (backend/app/agents/orchestrator.py). */
export interface AgentRoutePlan {
  intent?: string;
  routed_agent?: string;
  execution_strategy?: string;
  selected_skills?: string[];
  extracted_sku?: string | null;
  extracted_order_no?: string | null;
  reasoning?: string;
}

export interface AgentSpanDto {
  id: string;
  span_type: string;
  name: string;
  status: string;
  input: Record<string, unknown> | null;
  output: Record<string, unknown> | null;
  duration_ms: number;
}

export interface TraceLlmCall {
  id: string;
  provider: string;
  model: string;
  call_type: string;
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens: number;
  cost_usd: number;
  latency_ms: number;
  status: string;
}

/** POST /agent/run response. NOTE: `plan` is trace.plan_json, i.e. the selected skill id list. */
export interface AgentRunResponse {
  trace_id: string;
  status: string;
  detected_intent: string;
  routed_agent: string;
  plan: string[] | null;
  final_output: Record<string, unknown> | null;
  error_message: string;
  total_tokens: number;
  total_cost_usd: number;
  duration_ms: number;
  spans: AgentSpanDto[];
}

/** POST /agent/run-async response (pre-created trace so SSE can subscribe immediately). */
export interface AgentRunAsyncResponse {
  trace_id: string;
  status: string;
}

/** GET /traces list row. */
export interface AgentTraceRow {
  id: string;
  user_query: string;
  detected_intent: string;
  routed_agent: string;
  status: string;
  plan: string[] | null;
  total_tokens: number;
  total_cost_usd: number;
  duration_ms: number;
  error_message: string;
  created_at: string;
}

export interface AgentTraceRecord extends AgentTraceRow {
  final_output: Record<string, unknown> | null;
}

/** GET /traces/{trace_id} — nested envelope, not a flat trace object. */
export interface AgentTraceDetail {
  trace: AgentTraceRecord;
  spans: AgentSpanDto[];
  llm_calls: TraceLlmCall[];
}

export interface RecentLlmCall {
  id: string;
  provider: string;
  model: string;
  call_type: string;
  total_tokens: number;
  cost_usd: number;
  latency_ms: number;
  status: string;
  error_message: string;
  created_at: string;
}

/** GET /traces/metrics/summary */
export interface TracesMetricsSummary {
  llm_total_calls: number;
  llm_total_tokens: number;
  llm_total_cost_usd: number;
  llm_avg_latency_ms: number;
  workflow_total_runs: number;
  workflow_success_rate_pct: number;
  workflow_avg_duration_ms: number;
  recent_llm_calls: RecentLlmCall[];
}

/** GET /audit-logs */
export interface AuditLogRow {
  id: string;
  actor_id: string;
  action: string;
  resource_type: string;
  resource_id: string;
  risk_flag: string;
  details: Record<string, unknown> | null;
  created_at: string;
}

/** GET /skills row — the identifier field is `skill_id`, not `id`. */
export interface SkillRecord {
  skill_id: string;
  name: string;
  version: string;
  category: string;
  description: string;
  execution_mode: string;
  permission_level: string;
  risk_level: string;
  requires_human_approval: boolean;
  allowed_agents: string[];
  is_enabled: boolean;
  input_schema: Record<string, unknown> | null;
  output_schema: Record<string, unknown> | null;
  skill_md: string;
  test_case_count: number;
}

/** POST /skills/{id}/toggle */
export interface SkillToggleResponse {
  skill_id: string;
  is_enabled: boolean;
}

/** POST /skills/{id}/test — case results use name/status plus one of reason|error|missing_keys|output. */
export interface SkillTestCaseResult {
  name: string;
  status: string;
  reason?: string;
  error?: string;
  missing_keys?: string[];
  output?: Record<string, unknown> | null;
}

export interface SkillTestResponse {
  skill_id: string;
  results: SkillTestCaseResult[];
}

/** POST /skills/{id}/execute */
export interface SkillExecuteResponse {
  skill_id: string;
  status: string;
  output: Record<string, unknown> | null;
}

/** GET /skills/logs row. */
export interface SkillExecutionLogRow {
  id: string;
  skill_id: string;
  skill_version: string;
  agent_name: string;
  status: string;
  duration_ms: number;
  error_message: string;
  created_at: string;
}

/* ==================================================================== */
/* Appended types — field names mirror backend response dicts exactly.   */
/* ==================================================================== */

/* ---------- Support / 智能客服工作台 ---------- */

export interface SupportSessionRow {
  id: string;
  customer_name: string;
  channel: string;
  detected_language: string;
  order_no: string | null;
  status: string;
  data_origin: string;
  updated_at: string;
}

export interface CreateSupportSessionResponse {
  id: string;
  customer_name: string;
  order_no: string | null;
  status: string;
}

/** Backend stores raw RAG hits in citations_json (rag_service.retrieve_knowledge). */
export interface SupportCitation {
  chunk_id?: string;
  document_id?: string;
  doc_title?: string;
  doc_category?: string;
  file_name?: string;
  chunk_index?: number;
  citation_tag?: string;
  score?: number;
  vector_score?: number;
  lexical_score?: number;
  embedding_model?: string;
  content?: string;
  [key: string]: unknown;
}

export type SupportCitationEntry = SupportCitation | string;

export interface SupportToolResult {
  tool?: string;
  found?: boolean;
  message?: string;
  [key: string]: unknown;
}

export interface SupportMessage {
  id: string;
  sender: string; // customer | ai_draft | human_agent
  content: string;
  language: string;
  intent: string;
  confidence: number | null;
  citations: SupportCitationEntry[] | null;
  tool_results: SupportToolResult[] | null;
  requires_human_handoff: boolean;
  handoff_reason: string;
  prompt_injection_flagged: boolean;
  workflow_run_id: string | null;
  // Delivery truth: only `sent` means the customer actually received this reply.
  delivery_status: string; // draft | approved | sent | not_configured | in_workbench_only | abandoned
  delivery_channel: string;
  delivery_note: string;
  delivered_at: string | null;
  delivery_attempts: number;
  next_retry_at: string | null;
  last_delivery_error: string;
  citation_mode: string; // llm_cited | reference_only | unverified_only | partially_unverified | none
  unverified_citations: string[] | null;
  answerability?: "supported" | "partial" | "insufficient" | null;
  evidence_gap?: string;
  reference_candidates?: {
    citation_tag: string;
    doc_title?: string;
    score?: number;
    snippet?: string;
    usage?: string;
  }[];
  // Deterministic grounding audit of fact-bearing sentences against cited chunks.
  grounding: {
    grounding_score?: number | null;
    checked_sentences?: number;
    supported_sentences?: number;
    unsupported_fact_count?: number;
    unsupported_sentences?: { sentence: string; facts: string[] }[];
    answerability?: string;
    evidence_gap?: string;
    reference_candidates?: {
      citation_tag: string;
      doc_title?: string;
      score?: number;
      snippet?: string;
      usage?: string;
    }[];
  };
  created_at: string;
}

export interface SupportTicketRow {
  id: string;
  session_id?: string;
  order_no?: string | null;
  ticket_type: string;
  priority: string;
  summary: string;
  suggested_action: string;
  status: string;
  created_at: string;
}

export interface SupportSessionDetail {
  session: {
    id: string;
    customer_name: string;
    channel: string;
    detected_language: string;
    order_no: string | null;
    status: string;
    data_origin: string;
  };
  messages: SupportMessage[];
  tickets: SupportTicketRow[];
}

export interface ReplyDeliveryInfo {
  message_id?: string;
  session_id?: string;
  channel?: string;
  delivery_status: string;
  delivered_at?: string | null;
  note?: string;
  approval_id?: string | null;
  delivered_to_customer?: boolean;
  delivery_attempts?: number;
  next_retry_at?: string | null;
  abandoned?: boolean;
}

export interface ManualReplyResponse {
  id: string;
  session_status: string;
  delivery?: ReplyDeliveryInfo;
}

/* ---------- Orders / 订单与物流 ---------- */

export interface OrderAnomalyRow {
  order_no: string;
  status: string;
  reason: string;
  severity: string;
  gross_amount: number;
  currency: string;
}

export interface OrderAnomalySummary {
  total_scanned: number;
  anomaly_count: number;
  anomalies: OrderAnomalyRow[];
}

export interface OrderRow {
  id: string;
  order_no: string;
  platform: string;
  customer_name: string;
  customer_country: string;
  status: string;
  currency: string;
  gross_amount: number;
  refund_amount: number;
  anomaly_flag: string;
  data_origin: string;
  carrier: string;
  tracking_no: string;
  shipment_status: string;
  ordered_at: string;
}

export interface OrderListResponse {
  orders: OrderRow[];
  anomaly_summary: OrderAnomalySummary;
}

export interface OrderItemRow {
  sku: string;
  product_title: string;
  quantity: number;
  unit_price: number;
}

export interface ShipmentEvent {
  time?: string;
  location?: string;
  detail?: string;
  [key: string]: unknown;
}

export interface ShipmentDetail {
  carrier: string;
  tracking_no: string;
  current_status: string;
  estimated_delivery: string;
  events: ShipmentEvent[] | null;
}

export interface OrderDetailResponse {
  order: {
    id: string;
    order_no: string;
    platform: string;
    customer_name: string;
    customer_country: string;
    status: string;
    currency: string;
    gross_amount: number;
    platform_fee: number;
    shipping_cost: number;
    cogs_amount: number;
    refund_amount: number;
    anomaly_flag: string;
    data_origin: string;
    ordered_at: string;
  };
  items: OrderItemRow[];
  shipment: ShipmentDetail | null;
}

/* ---------- Knowledge / 企业知识库 ---------- */

export interface KnowledgeBaseRow {
  id: string;
  name: string;
  category: string;
  description: string;
  embedding_model: string;
  shop_id: string | null;
}

export interface CreateKnowledgeBaseResponse {
  id: string;
  name: string;
}

export interface KnowledgeDocumentRow {
  id: string;
  kb_id: string;
  title: string;
  file_name: string;
  file_type: string;
  doc_category: string;
  language: string;
  chunk_count: number;
  status: string;
  data_origin: string;
  embedding_model: string;
  created_at: string;
}

export interface UploadDocumentResponse {
  id: string;
  title: string;
  chunk_count: number;
  status: string;
  embedding_model: string;
}

export interface KnowledgeChunkRow {
  id: string;
  chunk_index: number;
  content: string;
  embedding_model: string;
  vector_dim: number;
}

export interface KnowledgeSearchHit {
  chunk_id: string;
  document_id: string;
  doc_title: string;
  doc_category: string;
  file_name: string;
  chunk_index: number;
  citation_tag: string;
  score: number;
  vector_score: number;
  lexical_score: number;
  embedding_model: string;
  content: string;
}

export interface RetrievalMeta {
  retrieval_mode: "hybrid_vector" | "lexical_only";
  embedding_model: string;
  vector_dim: number;
  degraded: boolean;
  degraded_reason: string | null;
  vector_weight: number;
  bm25_weight: number;
  candidate_chunks: number;
  dim_mismatch_chunks: number;
}

export interface KnowledgeSearchResponse {
  query: string;
  hit_count: number;
  hits: KnowledgeSearchHit[];
  retrieval_meta?: RetrievalMeta;
}

export interface ReindexResponse {
  document_id: string;
  doc_title: string;
  chunks_reindexed: number;
  embedding_model: string;
  vector_dim: number;
  previous_dim: number;
}

/* ---------- Reports / 经营报告中心 ---------- */

export interface ReportAnomalyRow {
  code?: string;
  severity?: string;
  message?: string;
  [key: string]: unknown;
}

export interface ReportDeliveryChannel {
  channel: string;
  status: string;
  timestamp?: string;
  note?: string;
  [key: string]: unknown;
}

export interface ReportInventoryAlert {
  sku?: string;
  title?: string;
  severity?: string;
  [key: string]: unknown;
}

export interface ReportConsistency {
  status: string; // consistent | mismatch | no_claims
  checked_claims?: number;
  mismatch_count?: number;
  mismatches?: { field: string; claimed: number; expected: number; sentence: string }[];
}

export interface ReportRow {
  id: string;
  shop_id: string;
  report_date: string;
  base_currency: string;
  metrics: Record<string, unknown>;
  anomalies: ReportAnomalyRow[];
  inventory_alerts: ReportInventoryAlert[];
  ai_summary_markdown: string;
  delivery_channels: ReportDeliveryChannel[];
  // Deterministic audit of the LLM narrative vs the ledger numbers.
  consistency: ReportConsistency;
  webhook_url: string;
  dispatch_attempts: number;
  next_retry_at: string | null;
  last_dispatch_error: string;
  data_origin: string;
  workflow_run_id: string | null;
  created_at: string;
}

export interface ReportDispatchResponse {
  report_id: string;
  delivery: ReportDeliveryChannel;
  dispatch_attempts: number;
  next_retry_at: string | null;
}

export interface GenerateReportRequest {
  shop_id: string | null;
  report_date: string | null;
  base_currency: string;
  webhook_url: string;
}

/** GET /workflows/schedules/status — report_scheduler.get_status() */
export interface DailyReportScheduleStatus {
  job_id: string;
  cron_expression: string;
  enabled: boolean;
  next_run_time: string | null;
}

/* ---------- Models / 模型与 API 配置 ---------- */

export interface ModelConfigRow {
  id: string;
  provider: string;
  display_name: string;
  model_name: string;
  embedding_model: string;
  base_url: string;
  has_api_key: boolean;
  api_key_masked: string;
  is_active_chat: boolean;
  is_active_embedding: boolean;
  last_test_status: string;
  last_test_message: string;
}

export interface UpsertModelConfigRequest {
  provider: string;
  display_name: string;
  model_name: string;
  embedding_model: string;
  base_url: string;
  /** 留空表示保留已保存的密钥（后端仅在非空时覆盖） */
  api_key: string;
}

export interface UpsertModelConfigResponse {
  id: string;
  provider: string;
  model_name: string;
}

/** POST /models/configs/{id}/test — llm_gateway.test_connection live probe result */
export interface ModelTestResult {
  ok: boolean;
  provider?: string;
  model?: string;
  latency_ms?: number;
  embedding_ok?: boolean;
  sample_reply?: string;
  error?: string;
}

/** PUT /models/active — the backend field is `config_id`, not `id`. */
export interface ActivateModelRequest {
  config_id: string;
  mode: "chat" | "embedding" | "both";
}

export interface ActivateModelResponse {
  id: string;
  provider: string;
  model_name: string;
  mode: string;
}

/** GET /adapters — adapters.base.AdapterStatus dataclass via asdict() */
export interface AdapterStatusRow {
  provider_id: string;
  display_name: string;
  mode: string; // simulated | file_adapter | unconfigured | live_connected
  is_configured: boolean;
  is_live_api: boolean;
  capabilities: string[];
  message: string;
  required_credentials: string[];
}

/* ---------- Settings / 系统设置 ---------- */

export interface UserRow {
  id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
}

export interface CreateUserRequest {
  email: string;
  full_name: string;
  password: string;
  role: string;
}

export interface CreateUserResponse {
  id: string;
  email: string;
  role: string;
}

export interface EvalCaseRow {
  name: string;
  category: string;
  passed: boolean;
  details: Record<string, unknown>;
}

export interface EvalRunRow {
  id: string;
  suite_name: string;
  environment: string;
  model_used: string;
  total_cases: number;
  passed_cases: number;
  metrics: Record<string, unknown>;
  cases: EvalCaseRow[];
  created_at?: string;
}

export interface TriggerEvalRunResponse {
  id: string;
  suite_name: string;
  environment: string;
  total_cases: number;
  passed_cases: number;
  metrics: Record<string, unknown>;
  cases: EvalCaseRow[];
}
