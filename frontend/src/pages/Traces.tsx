import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertOctagon,
  Clock,
  Coins,
  FileSearch,
  Filter,
  Gauge,
  ListTree,
  RefreshCw,
  ScrollText,
  ShieldAlert,
  Workflow,
} from "lucide-react";
import { api } from "../lib/api";
import type {
  AgentSpanDto,
  AgentTraceDetail,
  AgentTraceRow,
  AuditLogRow,
  TracesMetricsSummary,
} from "../lib/types";
import { datetime, duration, num, relativeTime, shortId } from "../lib/format";
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardHeader,
  EmptyState,
  ErrorBanner,
  PageHeader,
  Select,
  Spinner,
  StatCard,
  cn,
} from "../components/ui";

/* ------------------------------------------------------------------ helpers */

function errText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

function pretty(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2) ?? String(value);
  } catch {
    return String(value);
  }
}

function usd(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `$${value.toFixed(6)}`;
}

const INTENT_LABEL: Record<string, string> = {
  product_listing: "商品上架",
  customer_service: "客服应答",
  daily_report: "经营日报",
  order_lookup: "订单查询",
  inventory_check: "库存检查",
  profit_calc: "利润核算",
  general_ops: "通用问答",
};

const RISK_TONE: Record<string, string> = {
  high: "bg-rose-50 text-rose-700 border-rose-200",
  medium: "bg-amber-50 text-amber-700 border-amber-200",
  low: "bg-slate-100 text-slate-600 border-slate-200",
  normal: "bg-emerald-50 text-emerald-700 border-emerald-200",
};

function riskTone(flag: string | null | undefined): string {
  return RISK_TONE[(flag ?? "").toLowerCase()] ?? "bg-slate-100 text-slate-600 border-slate-200";
}

function SpanTimeline({ spans }: { spans: AgentSpanDto[] }) {
  if (spans.length === 0) {
    return <EmptyState title="该追踪没有 span 记录" hint="后端未写入 planner / skill / llm 类型的 span。" />;
  }
  return (
    <ol className="space-y-2">
      {spans.map((span) => (
        <li key={span.id}>
          <details className="rounded-lg border border-slate-200 px-3 py-2">
            <summary className="flex cursor-pointer flex-wrap items-center gap-2 text-sm">
              <ListTree className="h-3.5 w-3.5 text-slate-400" />
              <span className="font-medium text-slate-800">{span.name}</span>
              <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">{span.span_type}</span>
              <Badge value={span.status} />
              <span className="ml-auto flex items-center gap-1 text-xs text-slate-400">
                <Clock className="h-3 w-3" />
                {duration(span.duration_ms)}
              </span>
            </summary>
            <div className="mt-2 grid grid-cols-1 gap-2 lg:grid-cols-2">
              <div>
                <p className="mb-1 text-[11px] font-medium text-slate-500">input_json</p>
                <pre className="max-h-56 overflow-auto rounded-lg bg-slate-50 p-3 text-xs leading-relaxed text-slate-700">
                  {pretty(span.input ?? {})}
                </pre>
              </div>
              <div>
                <p className="mb-1 text-[11px] font-medium text-slate-500">output_json</p>
                <pre className="max-h-56 overflow-auto rounded-lg bg-slate-50 p-3 text-xs leading-relaxed text-slate-700">
                  {pretty(span.output ?? {})}
                </pre>
              </div>
            </div>
          </details>
        </li>
      ))}
    </ol>
  );
}

/* --------------------------------------------------------------------- page */

type TabKey = "traces" | "audit";

export function TracesPage() {
  const [tab, setTab] = useState<TabKey>("traces");

  const [metrics, setMetrics] = useState<TracesMetricsSummary | null>(null);
  const [metricsLoading, setMetricsLoading] = useState(true);
  const [metricsError, setMetricsError] = useState("");

  const [rows, setRows] = useState<AgentTraceRow[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState("");

  const [intentFilter, setIntentFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<AgentTraceDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");

  const [auditRows, setAuditRows] = useState<AuditLogRow[]>([]);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditError, setAuditError] = useState("");
  const [auditLoaded, setAuditLoaded] = useState(false);

  const loadMetrics = useCallback(async () => {
    setMetricsLoading(true);
    setMetricsError("");
    try {
      setMetrics(await api.get<TracesMetricsSummary>("/traces/metrics/summary"));
    } catch (err) {
      setMetricsError(errText(err));
    } finally {
      setMetricsLoading(false);
    }
  }, []);

  const loadTraces = useCallback(async () => {
    setListLoading(true);
    setListError("");
    try {
      setRows(await api.get<AgentTraceRow[]>("/traces"));
    } catch (err) {
      setListError(errText(err));
    } finally {
      setListLoading(false);
    }
  }, []);

  const loadDetail = useCallback(async (traceId: string) => {
    setSelectedId(traceId);
    setDetailLoading(true);
    setDetailError("");
    try {
      setDetail(await api.get<AgentTraceDetail>(`/traces/${traceId}`));
    } catch (err) {
      setDetailError(errText(err));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const loadAudit = useCallback(async () => {
    setAuditLoading(true);
    setAuditError("");
    try {
      setAuditRows(await api.get<AuditLogRow[]>("/audit-logs"));
      setAuditLoaded(true);
    } catch (err) {
      setAuditError(errText(err));
    } finally {
      setAuditLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadMetrics();
    void loadTraces();
  }, [loadMetrics, loadTraces]);

  useEffect(() => {
    if (tab === "audit" && !auditLoaded) void loadAudit();
  }, [tab, auditLoaded, loadAudit]);

  const intents = useMemo(() => {
    const set = new Set<string>();
    for (const row of rows) if (row.detected_intent) set.add(row.detected_intent);
    return Array.from(set).sort();
  }, [rows]);

  const statuses = useMemo(() => {
    const set = new Set<string>();
    for (const row of rows) if (row.status) set.add(row.status);
    return Array.from(set).sort();
  }, [rows]);

  const filtered = useMemo(
    () =>
      rows.filter(
        (row) =>
          (!intentFilter || row.detected_intent === intentFilter) && (!statusFilter || row.status === statusFilter),
      ),
    [rows, intentFilter, statusFilter],
  );

  const successTone = (value: number): "default" | "good" | "warn" | "bad" => {
    if (value >= 95) return "good";
    if (value >= 80) return "warn";
    return "bad";
  };

  return (
    <div>
      <PageHeader
        title="Agent 执行追踪"
        description="追踪来自后端 agent_traces / agent_spans / llm_call_logs / audit_logs，指标与耗时均为真实统计值。"
        actions={
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              onClick={() => {
                void loadMetrics();
                void loadTraces();
                if (auditLoaded) void loadAudit();
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" /> 刷新
            </Button>
          </div>
        }
      />

      {metricsError ? <ErrorBanner message={metricsError} onClose={() => setMetricsError("")} /> : null}

      {metricsLoading ? (
        <Spinner label="正在加载可观测性指标…" />
      ) : metrics ? (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-7">
          <StatCard
            label="工作流运行总数"
            value={num(metrics.workflow_total_runs)}
            sub="WorkflowRun 记录数"
            icon={<Workflow className="h-4 w-4" />}
          />
          <StatCard
            label="工作流成功率"
            value={`${metrics.workflow_success_rate_pct.toFixed(1)}%`}
            sub="completed + waiting_approval"
            tone={successTone(metrics.workflow_success_rate_pct)}
            icon={<Gauge className="h-4 w-4" />}
          />
          <StatCard
            label="工作流平均耗时"
            value={duration(metrics.workflow_avg_duration_ms)}
            sub="全部运行均值"
            icon={<Clock className="h-4 w-4" />}
          />
          <StatCard
            label="LLM 调用次数"
            value={num(metrics.llm_total_calls)}
            sub="llm_call_logs 计数"
            icon={<Activity className="h-4 w-4" />}
          />
          <StatCard
            label="LLM tokens"
            value={num(metrics.llm_total_tokens)}
            sub={`平均延迟 ${duration(metrics.llm_avg_latency_ms)}`}
            icon={<FileSearch className="h-4 w-4" />}
          />
          <StatCard
            label="LLM 成本"
            value={usd(metrics.llm_total_cost_usd)}
            sub="累计美元成本"
            icon={<Coins className="h-4 w-4" />}
          />
          <StatCard
            label="追踪条数（列表）"
            value={num(rows.length)}
            sub={rows.length >= 100 ? "后端上限 100 条" : "GET /traces"}
            icon={<ScrollText className="h-4 w-4" />}
          />
        </div>
      ) : (
        <EmptyState title="未获取到指标" hint="GET /traces/metrics/summary 未返回数据。" />
      )}

      <div className="mt-4 flex items-center gap-1 border-b border-slate-200">
        <button
          onClick={() => setTab("traces")}
          className={cn(
            "-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium",
            tab === "traces" ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-700",
          )}
        >
          <ListTree className="h-3.5 w-3.5" /> 执行追踪
        </button>
        <button
          onClick={() => setTab("audit")}
          className={cn(
            "-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium",
            tab === "audit" ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-700",
          )}
        >
          <ShieldAlert className="h-3.5 w-3.5" /> 审计日志
        </button>
      </div>

      {tab === "traces" ? (
        <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-5">
          <Card className="min-w-0 xl:col-span-3">
            <CardHeader
              title="追踪列表"
              extra={
                <div className="flex flex-wrap items-center gap-2">
                  <Filter className="h-3 w-3 text-slate-400" />
                  <Select
                    value={intentFilter}
                    onChange={(e) => setIntentFilter(e.target.value)}
                    className="w-auto py-1 text-xs"
                  >
                    <option value="">全部 task_type</option>
                    {intents.map((intent) => (
                      <option key={intent} value={intent}>
                        {INTENT_LABEL[intent] ?? intent}（{intent}）
                      </option>
                    ))}
                  </Select>
                  <Select
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value)}
                    className="w-auto py-1 text-xs"
                  >
                    <option value="">全部状态</option>
                    {statuses.map((status) => (
                      <option key={status} value={status}>
                        {status}
                      </option>
                    ))}
                  </Select>
                </div>
              }
            />
            {listLoading ? (
              <Spinner label="正在加载追踪列表…" />
            ) : listError ? (
              <div className="p-4">
                <ErrorBanner message={listError} />
              </div>
            ) : filtered.length === 0 ? (
              <div className="p-4">
                <EmptyState
                  title={rows.length === 0 ? "暂无 Agent 追踪" : "当前筛选条件下无记录"}
                  hint={
                    rows.length === 0
                      ? "在 AI Agent 工作台提交任务后，追踪记录会出现在这里。"
                      : "筛选器由已加载的追踪行去重生成，试切换 task_type / 状态。"
                  }
                />
              </div>
            ) : (
              <div className="max-h-[32rem] overflow-auto">
                <table className="min-w-full">
                  <thead className="sticky top-0 bg-slate-50">
                    <tr>
                      <th className="th">trace_id</th>
                      <th className="th">用户任务</th>
                      <th className="th">task_type</th>
                      <th className="th">routed_agent</th>
                      <th className="th">状态</th>
                      <th className="th text-right">耗时</th>
                      <th className="th text-right">tokens</th>
                      <th className="th text-right">成本</th>
                      <th className="th">时间</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filtered.map((row) => (
                      <tr
                        key={row.id}
                        onClick={() => void loadDetail(row.id)}
                        className={cn("cursor-pointer hover:bg-slate-50", selectedId === row.id && "bg-brand-50/60")}
                      >
                        <td className="td whitespace-nowrap font-mono text-xs text-slate-500">{shortId(row.id, 10)}</td>
                        <td className="td max-w-[16rem]">
                          <span className="line-clamp-2 text-xs text-slate-700">{row.user_query}</span>
                        </td>
                        <td className="td whitespace-nowrap text-xs">{row.detected_intent || "—"}</td>
                        <td className="td whitespace-nowrap text-xs">{row.routed_agent || "—"}</td>
                        <td className="td">
                          <Badge value={row.status} />
                        </td>
                        <td className="td whitespace-nowrap text-right text-xs tabular-nums">{duration(row.duration_ms)}</td>
                        <td className="td whitespace-nowrap text-right text-xs tabular-nums">{num(row.total_tokens)}</td>
                        <td className="td whitespace-nowrap text-right text-xs tabular-nums">{usd(row.total_cost_usd)}</td>
                        <td className="td whitespace-nowrap text-xs text-slate-400" title={datetime(row.created_at)}>
                          {relativeTime(row.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <div className="border-t border-slate-100 px-5 py-2 text-xs text-slate-400">
              共 {rows.length} 条（后端 limit 100）· 过滤后 {filtered.length} 条 · 过滤在前端完成
            </div>
          </Card>

          <Card className="min-w-0 xl:col-span-2">
            <CardHeader
              title="追踪详情"
              extra={
                detail ? (
                  <span className="font-mono text-xs text-slate-400">{shortId(detail.trace.id, 12)}</span>
                ) : (
                  <span className="text-xs text-slate-400">GET /traces/{`{trace_id}`}</span>
                )
              }
            />
            <CardBody className="space-y-3">
              {detailLoading ? <Spinner label="正在加载追踪详情…" /> : null}
              {detailError ? <ErrorBanner message={detailError} /> : null}
              {!detail && !detailLoading && !detailError ? (
                <EmptyState title="未选择追踪" hint="点击左侧任意一行，加载该 trace 的 span 时间线与 LLM 调用明细。" />
              ) : null}

              {detail ? (
                <>
                  <div className="rounded-lg border border-slate-200 px-3 py-2">
                    <p className="text-xs text-slate-500">用户任务</p>
                    <p className="mt-0.5 text-sm text-slate-800">{detail.trace.user_query}</p>
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      <Badge value={detail.trace.status} />
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">
                        {(INTENT_LABEL[detail.trace.detected_intent] ?? detail.trace.detected_intent) || "—"}
                      </span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">
                        {detail.trace.routed_agent || "—"}
                      </span>
                    </div>
                    <p className="mt-2 text-xs text-slate-400">
                      {datetime(detail.trace.created_at)} · 耗时 {duration(detail.trace.duration_ms)} ·{" "}
                      {num(detail.trace.total_tokens)} tokens · {usd(detail.trace.total_cost_usd)}
                    </p>
                    {detail.trace.plan && detail.trace.plan.length > 0 ? (
                      <p className="mt-1 font-mono text-[11px] text-brand-700">{detail.trace.plan.join(", ")}</p>
                    ) : null}
                    {detail.trace.error_message ? (
                      <p className="mt-2 flex items-start gap-1 text-xs text-rose-600">
                        <AlertOctagon className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                        {detail.trace.error_message}
                      </p>
                    ) : null}
                  </div>

                  <div>
                    <p className="mb-1 text-xs font-medium text-slate-500">final_output</p>
                    <pre className="max-h-48 overflow-auto rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
                      {pretty(detail.trace.final_output ?? {})}
                    </pre>
                  </div>

                  <div>
                    <p className="mb-1 text-xs font-medium text-slate-500">
                      span 时间线（{detail.spans.length}）
                    </p>
                    <div className="max-h-[26rem] overflow-auto pr-1">
                      <SpanTimeline spans={detail.spans} />
                    </div>
                  </div>

                  <div>
                    <p className="mb-1 text-xs font-medium text-slate-500">
                      LLM 调用（{detail.llm_calls.length}）
                    </p>
                    {detail.llm_calls.length === 0 ? (
                      <p className="text-xs text-slate-400">该追踪没有关联的 llm_call_logs。</p>
                    ) : (
                      <div className="space-y-1.5">
                        {detail.llm_calls.map((call) => (
                          <div key={call.id} className="rounded-lg border border-slate-100 px-3 py-1.5 text-xs text-slate-600">
                            <div className="flex items-center justify-between gap-2">
                              <span className="truncate font-mono">
                                {call.provider}/{call.model}
                              </span>
                              <Badge value={call.status} />
                            </div>
                            <p className="mt-0.5 text-[11px] text-slate-400">
                              {call.call_type} · {num(call.total_tokens)} tokens · {usd(call.cost_usd)} ·{" "}
                              {duration(call.latency_ms)}
                              {call.prompt_tokens !== undefined
                                ? ` · prompt ${num(call.prompt_tokens)} / completion ${num(call.completion_tokens ?? 0)}`
                                : ""}
                            </p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              ) : null}
            </CardBody>
          </Card>
        </div>
      ) : (
        <Card className="mt-4">
          <CardHeader
            title="审计日志"
            extra={
              <div className="flex items-center gap-2">
                <span className="text-xs text-slate-400">GET /audit-logs · 最近 100 条</span>
                <button onClick={() => void loadAudit()} className="flex items-center gap-1 text-xs text-brand-600 hover:underline">
                  <RefreshCw className="h-3 w-3" /> 刷新
                </button>
              </div>
            }
          />
          {auditLoading ? (
            <Spinner label="正在加载审计日志…" />
          ) : auditError ? (
            <div className="p-4">
              <ErrorBanner message={auditError} />
            </div>
          ) : auditRows.length === 0 ? (
            <div className="p-4">
              <EmptyState title="暂无审计记录" hint="高风险操作、Prompt 注入命中与人工审批都会写入 audit_logs。" />
            </div>
          ) : (
            <div className="max-h-[36rem] overflow-auto">
              <table className="min-w-full">
                <thead className="sticky top-0 bg-slate-50">
                  <tr>
                    <th className="th">时间</th>
                    <th className="th">动作</th>
                    <th className="th">资源</th>
                    <th className="th">actor_id</th>
                    <th className="th">风险</th>
                    <th className="th">details</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {auditRows.map((row) => (
                    <tr key={row.id} className="align-top">
                      <td className="td whitespace-nowrap text-xs text-slate-500" title={datetime(row.created_at)}>
                        {relativeTime(row.created_at)}
                      </td>
                      <td className="td font-mono text-xs">{row.action}</td>
                      <td className="td text-xs">
                        <span className="text-slate-600">{row.resource_type}</span>
                        {row.resource_id ? (
                          <span className="ml-1 font-mono text-[11px] text-slate-400">{shortId(row.resource_id, 10)}</span>
                        ) : null}
                      </td>
                      <td className="td font-mono text-xs text-slate-500">{shortId(row.actor_id, 10)}</td>
                      <td className="td">
                        <span
                          className={cn(
                            "inline-flex items-center rounded-md border px-1.5 py-0.5 text-xs font-medium",
                            riskTone(row.risk_flag),
                          )}
                        >
                          {row.risk_flag || "—"}
                        </span>
                      </td>
                      <td className="td max-w-[22rem]">
                        <details>
                          <summary className="cursor-pointer text-xs text-brand-600">展开 JSON</summary>
                          <pre className="mt-1 max-h-40 overflow-auto rounded bg-slate-50 p-2 text-[11px] text-slate-700">
                            {pretty(row.details ?? {})}
                          </pre>
                        </details>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
