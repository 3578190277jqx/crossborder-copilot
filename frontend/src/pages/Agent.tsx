import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  CheckCircle2,
  Clock,
  Coins,
  ListTree,
  Play,
  RefreshCw,
  Route,
  Sparkles,
  Timer,
  Wrench,
} from "lucide-react";
import { api, getToken, openSse } from "../lib/api";
import { useAuth } from "../state/auth";
import type {
  AgentRoutePlan,
  AgentRunAsyncResponse,
  AgentRunResponse,
  AgentSpanDto,
  AgentTraceDetail,
  AgentTraceRow,
  TraceLlmCall,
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
  Field,
  Input,
  KeyValue,
  PageHeader,
  Select,
  Spinner,
  Textarea,
  cn,
} from "../components/ui";

/* ------------------------------------------------------------------ helpers */

function errText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === "object" && !Array.isArray(value)) return value as Record<string, unknown>;
  return null;
}

function pretty(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2) ?? String(value);
  } catch {
    return String(value);
  }
}

/** Cost values are tiny (fractions of a cent), so keep 6 decimals instead of format.money. */
function usd(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `$${value.toFixed(6)}`;
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/**
 * 订阅 /agent/runs/{trace_id}/stream 的实时事件。
 *
 * 与 lib/api.ts 的 openSse 语义一致（返回取消函数、事件名 + 已解析的 JSON data），
 * 区别仅在于切帧：后端 sse_starlette 用 CRLF（\r\n）分隔行与帧，而 openSse 只按 "\n\n" 切帧，
 * 对当前后端返回的流切不出任何事件（已用 curl 抓包确认：整个流只剩 1 帧）。
 * 这里做 LF / CRLF 双兼容，不改动共享的 api.ts；待 api.ts 的切帧改为 /\r?\n\r?\n/ 后可一键换回 openSse。
 */
function openTraceStream(path: string, onEvent: (event: string, data: unknown) => void): () => void {
  const token = getToken();
  const url = `/api/v1${path.startsWith("/") ? path : `/${path}`}`;
  const controller = new AbortController();

  void (async () => {
    try {
      const res = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        onEvent("error", { message: `SSE 连接失败：HTTP ${res.status} ${res.statusText}` });
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split(/\r?\n\r?\n/);
        buffer = frames.pop() ?? "";
        for (const frame of frames) {
          let eventName = "message";
          const dataLines: string[] = [];
          for (const rawLine of frame.split(/\r?\n/)) {
            const line = rawLine.trim();
            if (line.startsWith("event:")) eventName = line.slice(6).trim();
            else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
          }
          if (dataLines.length === 0) continue;
          const payload = dataLines.join("\n");
          try {
            onEvent(eventName, JSON.parse(payload));
          } catch {
            onEvent(eventName, payload);
          }
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") onEvent("error", { message: String(err) });
    }
  })();

  return () => controller.abort();
}

/** The planner RoutePlan only exists inside the planner span output — trace.plan is just skill ids. */
function planFromSpans(spans: AgentSpanDto[]): AgentRoutePlan | null {
  const planner = spans.find((s) => s.span_type === "planner");
  const out = planner?.output;
  if (!out) return null;
  return out as unknown as AgentRoutePlan;
}

/** Best-effort human answer extraction from the real final_output payload (no fabrication). */
function finalAnswer(finalOutput: Record<string, unknown> | null): string {
  if (!finalOutput) return "";
  const answer = str(finalOutput.answer);
  if (answer) return answer;
  return str(finalOutput.message);
}

const EXAMPLE_TASKS: { label: string; text: string }[] = [
  { label: "生成经营日报", text: "生成本周经营日报，汇总销售额、毛利与库存预警" },
  { label: "查询订单物流", text: "查询订单 CB-ORD-1001 的物流状态和订单详情" },
  { label: "库存低于安全线", text: "哪些 SKU 库存低于安全线，需要补货" },
  { label: "上架 + 多语言", text: "把 SKU CB-DRESS-001 上架 Amazon 并生成多语言标题与描述" },
  { label: "知识库问答", text: "我们的退款政策时效是多久？" },
];

interface TimelineItem {
  key: number;
  event: string;
  at: string;
  node?: string;
  step?: number;
  durationMs?: number;
  text?: string;
  skills?: string[];
}

const EVENT_LABEL: Record<string, string> = {
  snapshot: "初始快照",
  trace_started: "追踪开始",
  plan_ready: "路由计划就绪",
  node_started: "节点开始",
  node_completed: "节点完成",
  workflow_completed: "工作流完成",
  workflow_failed: "工作流失败",
  waiting_approval: "等待人工审批",
  trace_completed: "追踪完成",
  trace_failed: "追踪失败",
  error: "流错误",
};

const EVENT_TONE: Record<string, string> = {
  snapshot: "text-slate-500",
  trace_started: "text-brand-600",
  plan_ready: "text-brand-600",
  node_started: "text-slate-700",
  node_completed: "text-emerald-600",
  workflow_completed: "text-emerald-600",
  workflow_failed: "text-rose-600",
  waiting_approval: "text-amber-600",
  trace_completed: "text-emerald-600",
  trace_failed: "text-rose-600",
  error: "text-rose-600",
};

function toTimelineItem(event: string, data: unknown, key: number): TimelineItem | null {
  if (event === "heartbeat") return null;
  const rec = asRecord(data) ?? {};
  const item: TimelineItem = { key, event, at: new Date().toISOString() };

  if (typeof rec.node === "string") item.node = rec.node;
  if (typeof rec.step === "number") item.step = rec.step;
  if (typeof rec.duration_ms === "number") item.durationMs = rec.duration_ms;

  if (event === "snapshot") {
    const parts = [`status=${str(rec.status) || "—"}`];
    if (str(rec.detected_intent)) parts.push(`intent=${str(rec.detected_intent)}`);
    if (str(rec.routed_agent)) parts.push(`agent=${str(rec.routed_agent)}`);
    item.text = parts.join(" · ");
  } else if (event === "plan_ready") {
    const parts: string[] = [];
    if (str(rec.intent)) parts.push(`intent=${str(rec.intent)}`);
    if (str(rec.routed_agent)) parts.push(`agent=${str(rec.routed_agent)}`);
    if (str(rec.execution_strategy)) parts.push(`strategy=${str(rec.execution_strategy)}`);
    if (str(rec.reasoning)) parts.push(str(rec.reasoning));
    item.text = parts.join(" · ");
    if (Array.isArray(rec.selected_skills)) {
      item.skills = rec.selected_skills.filter((s): s is string => typeof s === "string");
    }
  } else if (event === "trace_failed" || event === "workflow_failed") {
    item.text = str(rec.error);
  } else if (event === "waiting_approval") {
    const parts: string[] = [];
    if (str(rec.approval_id)) parts.push(`approval_id=${str(rec.approval_id)}`);
    if (str(rec.sku)) parts.push(`sku=${str(rec.sku)}`);
    item.text = parts.join(" · ");
  } else if (event === "error") {
    item.text = str(rec.message);
  }

  return item;
}

function JsonBlock({ value, max = "max-h-72" }: { value: unknown; max?: string }) {
  return (
    <pre className={cn("overflow-auto rounded-lg bg-slate-50 p-3 text-xs leading-relaxed text-slate-700", max)}>
      {pretty(value)}
    </pre>
  );
}

/* --------------------------------------------------------------------- page */

interface RunView {
  traceId: string;
  status: string;
  intent: string;
  routedAgent: string;
  plan: AgentRoutePlan | null;
  selectedSkills: string[];
  finalOutput: Record<string, unknown> | null;
  errorMessage: string;
  totalTokens: number;
  totalCostUsd: number;
  durationMs: number;
  spans: AgentSpanDto[];
  llmCalls: TraceLlmCall[];
}

export function AgentPage() {
  const { me } = useAuth();

  const [query, setQuery] = useState("");
  const [shopId, setShopId] = useState("");
  const [contextText, setContextText] = useState("");
  const [showContext, setShowContext] = useState(false);

  const [submitting, setSubmitting] = useState<"" | "async" | "sync">("");
  const [error, setError] = useState("");
  const [traceId, setTraceId] = useState("");
  const [tracking, setTracking] = useState(false);
  const [timeline, setTimeline] = useState<TimelineItem[]>([]);

  const [syncResult, setSyncResult] = useState<AgentRunResponse | null>(null);
  const [detail, setDetail] = useState<AgentTraceDetail | null>(null);
  const [detailError, setDetailError] = useState("");
  const [detailLoading, setDetailLoading] = useState(false);

  const [recent, setRecent] = useState<AgentTraceRow[]>([]);
  const [recentLoading, setRecentLoading] = useState(true);
  const [recentError, setRecentError] = useState("");

  const cancelRef = useRef<(() => void) | null>(null);
  const eventKeyRef = useRef(0);
  const receivedRef = useRef(0);

  const shops = me?.shops ?? [];

  const loadRecent = useCallback(async () => {
    setRecentLoading(true);
    setRecentError("");
    try {
      const rows = await api.get<AgentTraceRow[]>("/traces");
      setRecent(rows.slice(0, 10));
    } catch (err) {
      setRecentError(errText(err));
    } finally {
      setRecentLoading(false);
    }
  }, []);

  const loadDetail = useCallback(async (id: string) => {
    setDetailLoading(true);
    setDetailError("");
    try {
      const res = await api.get<AgentTraceDetail>(`/traces/${id}`);
      setDetail(res);
      setSyncResult(null);
    } catch (err) {
      setDetailError(errText(err));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadRecent();
    return () => {
      cancelRef.current?.();
      cancelRef.current = null;
    };
  }, [loadRecent]);

  const closeStream = useCallback(() => {
    cancelRef.current?.();
    cancelRef.current = null;
    setTracking(false);
  }, []);

  const parseContext = (): Record<string, unknown> | null => {
    if (!contextText.trim()) return {};
    try {
      const parsed: unknown = JSON.parse(contextText);
      const rec = asRecord(parsed);
      if (!rec) {
        setError("context_params 必须是 JSON 对象");
        return null;
      }
      return rec;
    } catch (err) {
      setError(`context_params 解析失败：${errText(err)}`);
      return null;
    }
  };

  /** 实时路径：POST /agent/run-async 先拿 trace_id → 订阅 SSE → 结束时 GET /traces/{trace_id} 补全明细。 */
  const startTrackedRun = async () => {
    if (!query.trim()) {
      setError("请先输入任务描述");
      return;
    }
    const ctx = parseContext();
    if (ctx === null) return;

    closeStream();
    setSubmitting("async");
    setError("");
    setDetailError("");
    setSyncResult(null);
    setDetail(null);
    setTimeline([]);
    setTraceId("");
    eventKeyRef.current = 0;

    try {
      const res = await api.post<AgentRunAsyncResponse>("/agent/run-async", {
        query: query.trim(),
        shop_id: shopId || null,
        context_params: ctx,
      });
      setTraceId(res.trace_id);
      setTracking(true);

      const runId = res.trace_id;
      receivedRef.current = 0;

      const handleEvent = (event: string, data: unknown) => {
        receivedRef.current += 1;
        const item = toTimelineItem(event, data, (eventKeyRef.current += 1));
        if (item) setTimeline((prev) => [...prev, item]);

        const snapshotStatus = event === "snapshot" ? str((asRecord(data) ?? {}).status) : "";
        const finished =
          event === "trace_completed" ||
          event === "trace_failed" ||
          event === "waiting_approval" ||
          (event === "snapshot" && ["completed", "failed", "waiting_approval"].includes(snapshotStatus));

        if (finished) {
          closeStream();
          void loadDetail(runId);
          void loadRecent();
        }
        if (event === "error") {
          setError(str((asRecord(data) ?? {}).message) || "SSE 流异常中断");
          closeStream();
          void loadDetail(runId);
        }
      };

      const streamPath = `/agent/runs/${runId}/stream`;
      const primary = openSse(streamPath, handleEvent);
      cancelRef.current = primary;

      // 兼容垫片：api.ts 的 openSse 以 "\n\n" 切帧，而后端 sse_starlette 用 CRLF 分隔帧，
      // 若 3 秒内一个事件都没收到（说明切帧不匹配），自动切到 CRLF 兼容的本地读取器。
      window.setTimeout(() => {
        if (receivedRef.current > 0 || cancelRef.current !== primary) return;
        primary();
        cancelRef.current = openTraceStream(streamPath, handleEvent);
      }, 3000);
    } catch (err) {
      setError(errText(err));
    } finally {
      setSubmitting("");
    }
  };

  /** 阻塞路径：POST /agent/run 一次返回已完成 trace 与 spans。 */
  const runSync = async () => {
    if (!query.trim()) {
      setError("请先输入任务描述");
      return;
    }
    const ctx = parseContext();
    if (ctx === null) return;

    closeStream();
    setSubmitting("sync");
    setError("");
    setDetailError("");
    setDetail(null);
    setTimeline([]);
    try {
      const res = await api.post<AgentRunResponse>("/agent/run", {
        query: query.trim(),
        shop_id: shopId || null,
        context_params: ctx,
      });
      setSyncResult(res);
      setTraceId(res.trace_id);
      void loadRecent();
      // 同步响应不含 llm_call_logs，再拉一次追踪详情补全真实 token / 成本明细
      void loadDetail(res.trace_id);
    } catch (err) {
      setError(errText(err));
    } finally {
      setSubmitting("");
    }
  };

  const view = useMemo<RunView | null>(() => {
    if (syncResult) {
      return {
        traceId: syncResult.trace_id,
        status: syncResult.status,
        intent: syncResult.detected_intent,
        routedAgent: syncResult.routed_agent,
        plan: planFromSpans(syncResult.spans ?? []),
        selectedSkills: syncResult.plan ?? [],
        finalOutput: syncResult.final_output,
        errorMessage: syncResult.error_message ?? "",
        totalTokens: syncResult.total_tokens ?? 0,
        totalCostUsd: syncResult.total_cost_usd ?? 0,
        durationMs: syncResult.duration_ms ?? 0,
        spans: syncResult.spans ?? [],
        llmCalls: [],
      };
    }
    if (detail) {
      const t = detail.trace;
      const plan = planFromSpans(detail.spans ?? []);
      return {
        traceId: t.id,
        status: t.status,
        intent: t.detected_intent,
        routedAgent: t.routed_agent,
        plan,
        selectedSkills: t.plan ?? plan?.selected_skills ?? [],
        finalOutput: t.final_output,
        errorMessage: t.error_message ?? "",
        totalTokens: t.total_tokens ?? 0,
        totalCostUsd: t.total_cost_usd ?? 0,
        durationMs: t.duration_ms ?? 0,
        spans: detail.spans ?? [],
        llmCalls: detail.llm_calls ?? [],
      };
    }
    return null;
  }, [syncResult, detail]);

  const answer = view ? finalAnswer(view.finalOutput) : "";
  const skillSpans = view ? view.spans.filter((s) => s.span_type === "skill" || s.span_type === "tool") : [];
  const showTimeline = tracking || timeline.length > 0;

  return (
    <div>
      <PageHeader
        title="AI Agent 工作台"
        description="自然语言下发运营任务，由编排器完成意图识别、技能路由与执行追踪；所有结果来自真实后端运行。"
        actions={
          <span className="flex items-center gap-2 text-xs text-slate-500">
            <Sparkles className="h-3.5 w-3.5 text-brand-500" />
            {me ? `${me.tenant_name} · ${me.role}` : "未登录"}
          </span>
        }
      />

      {error ? <ErrorBanner message={error} onClose={() => setError("")} /> : null}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="任务下发" extra={<span className="text-xs text-slate-400">POST /agent/run · /agent/run-async</span>} />
          <CardBody className="space-y-3">
            <Field label="任务描述" hint="用自然语言描述运营诉求，可选择店铺与附加上下文参数。">
              <Textarea
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="例如：生成本周经营日报，汇总销售额、毛利与库存预警"
                className="min-h-[110px]"
              />
            </Field>

            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-slate-400">示例任务（仅填充输入框）：</span>
              {EXAMPLE_TASKS.map((ex) => (
                <button
                  key={ex.label}
                  type="button"
                  onClick={() => setQuery(ex.text)}
                  className="rounded-md border border-slate-200 px-2 py-1 text-xs text-slate-600 hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700"
                >
                  {ex.label}
                </button>
              ))}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="店铺（可选）" hint="不选则由后端取租户默认店铺。">
                <Select value={shopId} onChange={(e) => setShopId(e.target.value)}>
                  <option value="">默认店铺</option>
                  {shops.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} · {s.platform}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="上下文参数（可选）" hint="JSON 对象，会作为 context_params 透传给编排器。">
                <Button variant="secondary" onClick={() => setShowContext((v) => !v)}>
                  {showContext ? "收起 context_params" : "展开 context_params"}
                </Button>
              </Field>
            </div>

            {showContext ? (
              <Input
                value={contextText}
                onChange={(e) => setContextText(e.target.value)}
                placeholder='{"sku": "CB-DRESS-001"}'
                className="font-mono text-xs"
              />
            ) : null}

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Button onClick={() => void startTrackedRun()} loading={submitting === "async"} disabled={tracking}>
                <Play className="h-3.5 w-3.5" />
                {tracking ? "执行中…" : "执行任务（实时追踪）"}
              </Button>
              <Button variant="secondary" onClick={() => void runSync()} loading={submitting === "sync"}>
                <Activity className="h-3.5 w-3.5" />
                同步执行
              </Button>
              {tracking ? (
                <Button variant="ghost" onClick={closeStream}>
                  停止订阅
                </Button>
              ) : null}
              {traceId ? (
                <span className="ml-auto font-mono text-xs text-slate-400">trace_id {shortId(traceId, 12)}</span>
              ) : null}
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title="最近执行记录"
            extra={
              <button
                onClick={() => void loadRecent()}
                className="flex items-center gap-1 text-xs text-brand-600 hover:underline"
              >
                <RefreshCw className="h-3 w-3" /> 刷新
              </button>
            }
          />
          <CardBody className="p-0">
            {recentLoading ? (
              <Spinner label="正在加载执行记录…" />
            ) : recentError ? (
              <div className="p-4">
                <ErrorBanner message={recentError} />
              </div>
            ) : recent.length === 0 ? (
              <div className="p-4">
                <EmptyState title="暂无执行记录" hint="提交一个任务后，这里会显示最近 10 条 Agent 执行追踪。" />
              </div>
            ) : (
              <ul className="max-h-[22rem] divide-y divide-slate-100 overflow-y-auto">
                {recent.map((row) => (
                  <li key={row.id}>
                    <button
                      onClick={() => void loadDetail(row.id)}
                      className={cn(
                        "w-full px-4 py-2.5 text-left hover:bg-slate-50",
                        view?.traceId === row.id && "bg-brand-50/60",
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-xs text-slate-500">{shortId(row.id, 10)}</span>
                        <Badge value={row.status} />
                      </div>
                      <p className="mt-1 line-clamp-2 text-xs text-slate-700">{row.user_query}</p>
                      <p className="mt-1 text-[11px] text-slate-400">
                        {row.detected_intent || "—"} · {duration(row.duration_ms)} · {relativeTime(row.created_at)}
                      </p>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </CardBody>
        </Card>
      </div>

      {showTimeline ? (
        <Card className="mt-4">
          <CardHeader
            title="实时执行时间线"
            extra={
              <span className="flex items-center gap-1 text-xs text-slate-400">
                <Timer className="h-3 w-3" />
                SSE /agent/runs/{`{trace_id}`}/stream · {tracking ? "订阅中" : "已结束"}
              </span>
            }
          />
          <CardBody>
            {timeline.length === 0 ? (
              <Spinner label="已建立 SSE 连接，等待后端事件…" />
            ) : (
              <ol className="max-h-[26rem] space-y-2 overflow-y-auto pr-1">
                {timeline.map((item) => (
                  <li key={item.key} className="flex gap-2">
                    <div className="mt-1 flex flex-col items-center">
                      <span
                        className={cn(
                          "h-1.5 w-1.5 rounded-full",
                          item.event === "trace_completed"
                            ? "bg-emerald-500"
                            : item.event === "trace_failed" || item.event === "error"
                              ? "bg-rose-500"
                              : "bg-slate-300",
                        )}
                      />
                      <span className="mt-1 w-px flex-1 bg-slate-100" />
                    </div>
                    <div className="min-w-0 flex-1 pb-1">
                      <p className={cn("text-xs font-medium", EVENT_TONE[item.event] ?? "text-slate-600")}>
                        {EVENT_LABEL[item.event] ?? item.event}
                        {item.node ? <span className="ml-1 font-mono text-[11px] text-slate-500">{item.node}</span> : null}
                      </p>
                      <p className="text-[11px] text-slate-400">
                        {item.step !== undefined ? `step ${item.step} · ` : ""}
                        {item.durationMs !== undefined ? duration(item.durationMs) : datetime(item.at)}
                        {item.event === "node_started" ? " · 已开始" : ""}
                      </p>
                      {item.text ? <p className="break-words text-[11px] text-slate-600">{item.text}</p> : null}
                      {item.skills && item.skills.length > 0 ? (
                        <p className="font-mono text-[11px] text-brand-700">{item.skills.join(", ")}</p>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </CardBody>
        </Card>
      ) : null}

      {detailLoading ? <Spinner label="正在加载追踪详情…" /> : null}
      {detailError ? <ErrorBanner message={detailError} onClose={() => setDetailError("")} /> : null}

      {view ? (
        <>
          <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-3">
            <Card className="xl:col-span-2">
              <CardHeader title="执行结果" extra={<Badge value={view.status} />} />
              <CardBody className="space-y-4">
                <KeyValue
                  items={[
                    { label: "trace_id", value: <span className="font-mono text-xs">{view.traceId || "—"}</span> },
                    { label: "识别意图 detected_intent", value: view.intent || "—" },
                    { label: "路由 Agent", value: view.routedAgent || "—" },
                    { label: "执行策略", value: view.plan?.execution_strategy || "—" },
                    { label: "耗时", value: duration(view.durationMs) },
                    { label: "tokens", value: num(view.totalTokens) },
                    { label: "成本", value: usd(view.totalCostUsd) },
                    {
                      label: "提取 SKU / 订单号",
                      value: `${view.plan?.extracted_sku ?? "—"} / ${view.plan?.extracted_order_no ?? "—"}`,
                    },
                  ]}
                />

                {view.errorMessage ? <ErrorBanner message={`后端返回错误：${view.errorMessage}`} /> : null}

                <div>
                  <p className="mb-1 text-xs font-medium text-slate-500">选中技能（trace_plan / planner）</p>
                  {view.selectedSkills.length === 0 ? (
                    <p className="text-sm text-slate-400">本次执行未选中任何 Skill。</p>
                  ) : (
                    <div className="flex flex-wrap gap-1.5">
                      {view.selectedSkills.map((s) => (
                        <span
                          key={s}
                          className="rounded-md border border-brand-100 bg-brand-50 px-2 py-0.5 font-mono text-xs text-brand-700"
                        >
                          {s}
                        </span>
                      ))}
                    </div>
                  )}
                  {view.plan?.reasoning ? (
                    <p className="mt-2 text-xs text-slate-500">路由理由：{view.plan.reasoning}</p>
                  ) : null}
                </div>

                <div>
                  <p className="mb-1 text-xs font-medium text-slate-500">最终答复 final_output</p>
                  {answer ? (
                    <div className="whitespace-pre-wrap rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
                      {answer}
                    </div>
                  ) : null}
                  {view.finalOutput && Object.keys(view.finalOutput).length > 0 ? (
                    <div className="mt-2">
                      <JsonBlock value={view.finalOutput} />
                    </div>
                  ) : (
                    <p className="text-sm text-slate-400">后端未返回 final_output。</p>
                  )}
                </div>
              </CardBody>
            </Card>

            <div className="space-y-4">
              <Card>
                <CardHeader title="技能 / 工具调用" extra={<Wrench className="h-3.5 w-3.5 text-slate-300" />} />
                <CardBody className="space-y-2">
                  {skillSpans.length === 0 ? (
                    <p className="text-sm text-slate-400">本次执行未产生 skill / tool 类型的 span。</p>
                  ) : (
                    skillSpans.map((s) => (
                      <div
                        key={s.id}
                        className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 px-3 py-1.5"
                      >
                        <span className="truncate font-mono text-xs text-slate-700">{s.name}</span>
                        <span className="flex items-center gap-1.5 text-xs">
                          <Badge value={s.status} />
                          <span className="text-slate-400">{duration(s.duration_ms)}</span>
                        </span>
                      </div>
                    ))
                  )}
                </CardBody>
              </Card>

              <Card>
                <CardHeader title="LLM 调用" extra={<Coins className="h-3.5 w-3.5 text-slate-300" />} />
                <CardBody className="space-y-2">
                  {view.llmCalls.length === 0 ? (
                    <p className="text-sm text-slate-400">该追踪没有关联的 llm_call_logs。</p>
                  ) : (
                    view.llmCalls.map((call) => (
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
                        </p>
                        {call.prompt_tokens !== undefined ? (
                          <p className="text-[11px] text-slate-400">
                            prompt {num(call.prompt_tokens)} / completion {num(call.completion_tokens ?? 0)}
                          </p>
                        ) : null}
                      </div>
                    ))
                  )}
                  <button
                    onClick={() => void loadDetail(view.traceId)}
                    className="flex items-center gap-1 text-xs text-brand-600 hover:underline"
                  >
                    <CheckCircle2 className="h-3 w-3" /> 重新拉取追踪详情
                  </button>
                </CardBody>
              </Card>

              <Card>
                <CardHeader title="路由计划原文" extra={<Route className="h-3.5 w-3.5 text-slate-300" />} />
                <CardBody>
                  {view.plan ? (
                    <JsonBlock value={view.plan} max="max-h-56" />
                  ) : (
                    <p className="text-sm text-slate-400">未找到 planner span 输出。</p>
                  )}
                </CardBody>
              </Card>
            </div>
          </div>

          <Card className="mt-4">
            <CardHeader
              title="Span 详情"
              extra={
                <span className="flex items-center gap-1 text-xs text-slate-400">
                  <ListTree className="h-3 w-3" />
                  {view.spans.length} 个 span · GET /traces/{`{trace_id}`}
                </span>
              }
            />
            <CardBody className="space-y-2">
              {view.spans.length === 0 ? (
                <EmptyState title="暂无 span 记录" hint="该追踪尚未写入 planner / skill / llm 明细。" />
              ) : (
                view.spans.map((span) => (
                  <details key={span.id} className="rounded-lg border border-slate-200 px-3 py-2">
                    <summary className="flex cursor-pointer flex-wrap items-center gap-2 text-sm text-slate-700">
                      <ListTree className="h-3.5 w-3.5 text-slate-400" />
                      <span className="font-medium">{span.name}</span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-500">
                        {span.span_type}
                      </span>
                      <Badge value={span.status} />
                      <span className="ml-auto flex items-center gap-1 text-xs text-slate-400">
                        <Clock className="h-3 w-3" />
                        {duration(span.duration_ms)}
                      </span>
                    </summary>
                    <div className="mt-2 grid grid-cols-1 gap-2 lg:grid-cols-2">
                      <div>
                        <p className="mb-1 text-[11px] font-medium text-slate-500">input</p>
                        <JsonBlock value={span.input} max="max-h-48" />
                      </div>
                      <div>
                        <p className="mb-1 text-[11px] font-medium text-slate-500">output</p>
                        <JsonBlock value={span.output} max="max-h-48" />
                      </div>
                    </div>
                  </details>
                ))
              )}
            </CardBody>
          </Card>
        </>
      ) : null}
    </div>
  );
}
