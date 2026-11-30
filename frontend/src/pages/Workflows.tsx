import { useCallback, useEffect, useState } from "react";
import { CalendarClock, Play, RefreshCw, Workflow as WorkflowIcon } from "lucide-react";
import { api } from "../lib/api";
import type { ScheduleStatus, WorkflowDefinition, WorkflowRunDetail, WorkflowRunSummary, WorkflowTriggerResponse } from "../lib/types";
import { datetime, duration, relativeTime, shortId, statusLabel } from "../lib/format";
import { canWrite } from "../lib/rbac";
import { useAuth } from "../state/auth";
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
  Modal,
  PageHeader,
  Select,
  Spinner,
  Textarea,
  useAsyncAction,
} from "../components/ui";

const RUNNABLE = ["product_listing", "customer_service", "daily_operation_report"];

export function WorkflowsPage() {
  const { me } = useAuth();
  const editable = canWrite(me) || me?.role === "cs_agent";
  const { run, busy, error, clearError } = useAsyncAction();

  const [defs, setDefs] = useState<WorkflowDefinition[]>([]);
  const [runs, setRuns] = useState<WorkflowRunSummary[]>([]);
  const [schedule, setSchedule] = useState<ScheduleStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [typeFilter, setTypeFilter] = useState("");

  const [triggerType, setTriggerType] = useState<string>("product_listing");
  const [payloadText, setPayloadText] = useState('{\n  "product_id": ""\n}');
  const [triggerOpen, setTriggerOpen] = useState(false);
  const [lastResult, setLastResult] = useState<WorkflowTriggerResponse | null>(null);

  const [detail, setDetail] = useState<WorkflowRunDetail | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [d, r, s] = await Promise.all([
        api.get<WorkflowDefinition[]>("/workflows"),
        api.get<WorkflowRunSummary[]>("/workflows/runs", { workflow_type: typeFilter || undefined }),
        api.get<ScheduleStatus>("/workflows/schedules/status"),
      ]);
      setDefs(d);
      setRuns(r);
      setSchedule(s);
    } finally {
      setLoading(false);
    }
  }, [typeFilter]);

  useEffect(() => {
    loadAll().catch(() => setLoading(false));
  }, [loadAll]);

  function openTrigger(type: string) {
    setTriggerType(type);
    setLastResult(null);
    if (type === "product_listing") setPayloadText('{\n  "product_id": ""\n}');
    else if (type === "customer_service") setPayloadText('{\n  "session_id": "",\n  "message": ""\n}');
    else setPayloadText('{\n  "report_date": "",\n  "base_currency": "USD"\n}');
    setTriggerOpen(true);
  }

  async function submitTrigger() {
    let payload: Record<string, unknown>;
    try {
      payload = JSON.parse(payloadText);
    } catch (err) {
      throw new Error(`payload JSON 解析失败：${(err as Error).message}`);
    }
    const res = await api.post<WorkflowTriggerResponse>(`/workflows/${triggerType}/trigger`, {
      payload,
      idempotency_key: null,
    });
    setLastResult(res);
    await loadAll();
  }

  async function openDetail(runId: string) {
    setDetail(await api.get<WorkflowRunDetail>(`/workflows/runs/${runId}`));
  }

  return (
    <div>
      <PageHeader
        title="自动化工作流中心"
        description="LangGraph 有状态编排：节点日志、失败原因、幂等与审批暂停；此处展示真实运行记录。"
        actions={
          <>
            <Button variant="secondary" onClick={() => loadAll()} loading={loading}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新
            </Button>
            <Button onClick={() => openTrigger("product_listing")} disabled={!editable}>
              <Play className="h-3.5 w-3.5" /> 手动触发
            </Button>
          </>
        }
      />
      <ErrorBanner message={error} onClose={clearError} />

      <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
        {defs.map((def) => (
          <Card key={def.workflow_type}>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5">
                  <WorkflowIcon className="h-3.5 w-3.5 text-brand-600" />
                  {def.name}
                </span>
              }
              extra={<Badge value={def.phase.includes("Active") ? "open" : "pending"} label={def.phase} />}
            />
            <CardBody className="pt-3">
              <p className="font-mono text-[11px] text-slate-400">{def.workflow_type}</p>
              <ol className="mt-2 space-y-1 text-xs text-slate-600">
                {def.nodes.map((n, i) => (
                  <li key={n} className="flex gap-2">
                    <span className="text-slate-300">{i + 1}.</span>
                    <span>{n}</span>
                  </li>
                ))}
              </ol>
              <Button
                variant="secondary"
                className="mt-3 w-full text-xs"
                disabled={!editable || !RUNNABLE.includes(def.workflow_type)}
                title={RUNNABLE.includes(def.workflow_type) ? "" : "该工作流在 Phase 1 尚未开放手动触发"}
                onClick={() => openTrigger(def.workflow_type)}
              >
                <Play className="h-3 w-3" /> 触发
              </Button>
            </CardBody>
          </Card>
        ))}
      </div>

      <Card className="mb-4">
        <CardHeader
          title={
            <span className="flex items-center gap-1.5">
              <CalendarClock className="h-3.5 w-3.5 text-brand-600" /> 定时任务
            </span>
          }
          extra={<span className="text-xs text-slate-400">GET /workflows/schedules/status</span>}
        />
        <CardBody className="text-xs text-slate-600">
          {schedule ? (
            <div className="grid gap-2 sm:grid-cols-3">
              <p>
                调度器：<span className={schedule.running ? "text-emerald-600" : "text-rose-600"}>{schedule.running ? "运行中" : "未运行"}</span>
              </p>
              <p>Cron：{schedule.cron_expression ?? "—"}</p>
              <p>下次执行：{schedule.next_run_time ? datetime(schedule.next_run_time) : "—"}</p>
            </div>
          ) : (
            <p className="text-slate-400">未取到调度状态</p>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title={`运行记录（${runs.length}）`}
          extra={
            <Select value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)} className="w-52">
              <option value="">全部工作流</option>
              {defs.map((d) => (
                <option key={d.workflow_type} value={d.workflow_type}>
                  {d.name}
                </option>
              ))}
            </Select>
          }
        />
        {loading ? (
          <Spinner />
        ) : runs.length === 0 ? (
          <div className="p-5">
            <EmptyState
              title="暂无工作流运行记录"
              hint="在上方卡片或商品页触发工作流后，这里会出现真实运行记录、节点日志与失败原因。"
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">Run</th>
                  <th className="th">类型</th>
                  <th className="th">状态</th>
                  <th className="th">当前节点</th>
                  <th className="th">触发</th>
                  <th className="th text-right">耗时</th>
                  <th className="th">时间</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {runs.map((r) => (
                  <tr key={r.id} className="cursor-pointer hover:bg-slate-50/60" onClick={() => openDetail(r.id)}>
                    <td className="td font-mono text-xs">{shortId(r.id)}</td>
                    <td className="td text-xs">{r.workflow_type}</td>
                    <td className="td">
                      <Badge value={r.status} />
                    </td>
                    <td className="td text-xs">{r.current_node}</td>
                    <td className="td text-xs text-slate-500">{r.trigger_source ?? "—"}</td>
                    <td className="td text-right tabular-nums text-xs">{duration(r.duration_ms)}</td>
                    <td className="td text-xs text-slate-400">{relativeTime(r.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Modal
        open={triggerOpen}
        title={`触发工作流：${triggerType}`}
        onClose={() => setTriggerOpen(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setTriggerOpen(false)}>
              取消
            </Button>
            <Button loading={busy === "trigger"} onClick={() => run("trigger", submitTrigger, "已提交执行")}>
              提交
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="payload（JSON）" hint="字段必须与后端 workflow 实现一致，否则后端会返回 400 并说明缺哪些字段。">
            <Textarea value={payloadText} onChange={(e) => setPayloadText(e.target.value)} className="min-h-[140px] font-mono text-xs" />
          </Field>
          {lastResult ? (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
              <p className="font-medium text-slate-800">
                状态：{statusLabel(lastResult.status)} · run {lastResult.workflow_run_id.slice(0, 8)}…
              </p>
              <pre className="mt-2 max-h-64 overflow-auto rounded bg-slate-900 p-2 text-[11px] text-slate-100">
                {JSON.stringify(lastResult.output, null, 2)}
              </pre>
            </div>
          ) : null}
        </div>
      </Modal>

      <Modal open={detail !== null} title={`运行详情 ${detail ? shortId(detail.id) : ""}`} onClose={() => setDetail(null)} wide>
        {detail ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-x-6 gap-y-1 text-xs sm:grid-cols-4">
              <p>
                类型：<span className="text-slate-800">{detail.workflow_type}</span>
              </p>
              <p>
                状态：<Badge value={detail.status} />
              </p>
              <p>
                节点：<span className="text-slate-800">{detail.current_node}</span>
              </p>
              <p>
                耗时：<span className="text-slate-800">{duration(detail.duration_ms)}</span>
              </p>
            </div>

            {detail.error_message ? (
              <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                失败原因：{detail.error_message}
              </div>
            ) : null}

            <div>
              <p className="label">节点日志</p>
              <div className="space-y-2">
                {detail.node_logs.length === 0 ? (
                  <p className="text-xs text-slate-400">该运行没有节点日志</p>
                ) : (
                  detail.node_logs.map((log) => (
                    <div key={log.id} className="rounded-lg border border-slate-200">
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3 py-1.5 text-xs">
                        <span className="font-medium text-slate-800">
                          {log.step_order}. {log.node_name}
                        </span>
                        <span className="flex items-center gap-2">
                          <Badge value={log.status} />
                          <span className="text-slate-400">{duration(log.duration_ms)}</span>
                        </span>
                      </div>
                      {log.error_message ? (
                        <p className="border-b border-slate-100 bg-rose-50 px-3 py-1 text-xs text-rose-700">{log.error_message}</p>
                      ) : null}
                      <details className="px-3 py-1.5">
                        <summary className="cursor-pointer text-xs text-slate-500 hover:text-slate-700">查看输入 / 输出</summary>
                        <pre className="mt-1 max-h-48 overflow-auto rounded bg-slate-900 p-2 text-[11px] text-slate-100">
                          {JSON.stringify({ input: log.input_json, output: log.output_json }, null, 2)}
                        </pre>
                      </details>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div>
              <p className="label">最终输出</p>
              <pre className="max-h-64 overflow-auto rounded-lg bg-slate-900 p-3 text-[11px] text-slate-100">
                {JSON.stringify(detail.output_payload ?? {}, null, 2)}
              </pre>
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
