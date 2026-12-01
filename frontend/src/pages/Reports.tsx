import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CalendarClock, Download, FileText, Play, RefreshCw, Send, Save } from "lucide-react";
import { api, download } from "../lib/api";
import type {
  DailyReportScheduleStatus,
  GenerateReportRequest,
  ReportDispatchResponse,
  ReportRow,
  WorkflowTriggerResponse,
} from "../lib/types";
import { datetime, money, num, pct, relativeTime, shortId, statusLabel } from "../lib/format";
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
  KeyValue,
  Modal,
  PageHeader,
  Select,
  Spinner,
  cn,
  useAsyncAction,
  useToast,
} from "../components/ui";

const today = () => new Date().toISOString().slice(0, 10);

const CONSISTENCY_LABEL: Record<string, string> = {
  consistent: "数字一致",
  mismatch: "数字不一致",
  no_claims: "无数字陈述",
};

function consistencyTone(status: string): string {
  if (status === "consistent") return "bg-emerald-100 text-emerald-700";
  if (status === "mismatch") return "bg-rose-100 text-rose-700";
  return "bg-slate-100 text-slate-600";
}

export function ReportsPage() {
  const { me } = useAuth();
  // Backend: PUT /workflows/schedules/daily-report → require_roles("admin", "operator")
  const canSchedule = me?.role === "admin" || me?.role === "operator";
  // Backend: POST /reports/generate → require_roles("admin", "reviewer", "operator")
  const canGenerate = ["admin", "reviewer", "operator"].includes(me?.role ?? "");

  const { run, busy, error, clearError } = useAsyncAction();
  const toast = useToast();

  const [schedule, setSchedule] = useState<DailyReportScheduleStatus | null>(null);
  const [scheduleError, setScheduleError] = useState("");
  const [cronInput, setCronInput] = useState("0 8 * * *");
  const [enabledInput, setEnabledInput] = useState(true);

  const [reports, setReports] = useState<ReportRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const [genShopId, setGenShopId] = useState("");
  const [genDate, setGenDate] = useState(today());
  const [genCurrency, setGenCurrency] = useState(me?.base_currency ?? "USD");
  const [genWebhook, setGenWebhook] = useState("");
  const [genResult, setGenResult] = useState<WorkflowTriggerResponse | null>(null);

  const [detail, setDetail] = useState<ReportRow | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");

  const shopLabel = (shopId: string | null | undefined) => {
    if (!shopId) return "—";
    return me?.shops?.find((s) => s.id === shopId)?.name ?? shortId(shopId, 8);
  };

  const loadSchedule = useCallback(async () => {
    setScheduleError("");
    try {
      const res = await api.get<DailyReportScheduleStatus>("/workflows/schedules/status");
      setSchedule(res);
      setCronInput(res.cron_expression);
      setEnabledInput(res.enabled);
    } catch (err) {
      setScheduleError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  const loadReports = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      setReports(await api.get<ReportRow[]>("/reports"));
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSchedule();
    void loadReports();
  }, [loadSchedule, loadReports]);

  async function saveSchedule() {
    const res = await api.put<DailyReportScheduleStatus>("/workflows/schedules/daily-report", {
      cron_expression: cronInput,
      enabled: enabledInput,
    });
    setSchedule(res);
    setCronInput(res.cron_expression);
    setEnabledInput(res.enabled);
  }

  async function generateReport() {
    const body: GenerateReportRequest = {
      shop_id: genShopId || me?.shops?.[0]?.id || null,
      report_date: genDate || null,
      base_currency: genCurrency,
      webhook_url: genWebhook,
    };
    const res = await api.post<WorkflowTriggerResponse>("/reports/generate", body);
    setGenResult(res);
    await loadReports();
  }

  async function openDetail(row: ReportRow) {
    setDetail(row);
    setDetailError("");
    setDetailLoading(true);
    try {
      // GET /reports/{id} now exists; the list row stays as a fallback if it is unavailable.
      const fresh = await api.get<ReportRow>(`/reports/${row.id}`);
      setDetail(fresh);
    } catch (err) {
      setDetailError(
        `详情端点 GET /reports/{id} 未返回数据（${err instanceof Error ? err.message : String(err)}），下方展示列表端点返回的同一条真实报告记录。`,
      );
    } finally {
      setDetailLoading(false);
    }
  }

  async function redispatch(row: ReportRow) {
    const res = await api.post<ReportDispatchResponse>(`/reports/${row.id}/dispatch`, {});
    const ok = res.delivery?.status === "delivered";
    toast.push(
      ok ? "success" : "error",
      ok
        ? "已通过 webhook 投递到外部渠道"
        : `未投递：${res.delivery?.note ?? res.delivery?.status ?? "未知原因"}`,
    );
    await loadReports();
    if (detail?.id === row.id) setDetail({ ...detail, ...(await api.get<ReportRow>(`/reports/${row.id}`)) });
  }

  return (
    <div>
      <PageHeader
        title="经营报告中心"
        description="自动经营日报（工作流 C）：确定性 KPI 计算 → AI 经营洞察 → 站内保存与分发。未配置 webhook 时后端只会站内保存，不会假装外部推送成功"
        actions={
          <>
            <Button variant="secondary" onClick={() => void loadReports()} loading={loading}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新
            </Button>
            <Button variant="secondary" onClick={() => void loadSchedule()}>
              <CalendarClock className="h-3.5 w-3.5" /> 刷新定时任务
            </Button>
          </>
        }
      />

      <ErrorBanner message={loadError} onClose={() => setLoadError("")} />
      <ErrorBanner message={error} onClose={clearError} />

      {/* ---------- 定时任务 ---------- */}
      <Card className="mb-4">
        <CardHeader
          title="定时任务：每日经营日报"
          extra={<span className="text-xs text-slate-400">GET /workflows/schedules/status</span>}
        />
        <CardBody className="space-y-3">
          <ErrorBanner message={scheduleError} onClose={() => setScheduleError("")} />
          {!schedule ? (
            scheduleError ? null : (
              <Spinner label="读取定时任务状态…" />
            )
          ) : (
            <>
              <KeyValue
                items={[
                  { label: "job_id", value: <span className="font-mono text-xs">{schedule.job_id}</span> },
                  { label: "cron 表达式", value: <span className="font-mono text-xs">{schedule.cron_expression}</span> },
                  { label: "已启用", value: <Badge value={schedule.enabled ? "passed" : "cancelled"} label={schedule.enabled ? "启用中" : "已暂停"} /> },
                  {
                    label: "下次执行（next_run_time）",
                    value: schedule.next_run_time ? datetime(schedule.next_run_time) : "—（调度器未启动或任务未注册）",
                  },
                ]}
              />
              <div className="grid items-end gap-3 sm:grid-cols-[1fr_10rem_auto]">
                <Field label="cron 表达式" hint="必须为 5 段（分 时 日 月 周），例如 0 8 * * *；由后端 CronTrigger 校验，非法值会返回真实错误。">
                  <Input value={cronInput} onChange={(e) => setCronInput(e.target.value)} disabled={!canSchedule} />
                </Field>
                <Field label="启用状态">
                  <Select
                    value={enabledInput ? "on" : "off"}
                    onChange={(e) => setEnabledInput(e.target.value === "on")}
                    disabled={!canSchedule}
                  >
                    <option value="on">启用</option>
                    <option value="off">暂停</option>
                  </Select>
                </Field>
                <Button
                  loading={busy === "schedule"}
                  disabled={!canSchedule}
                  onClick={() => run("schedule", saveSchedule, "定时任务已更新")}
                >
                  <Save className="h-3.5 w-3.5" /> 保存设置
                </Button>
              </div>
              {!canSchedule ? (
                <p className="text-xs text-slate-500">
                  修改定时任务需要 admin / operator 角色，当前角色「{me?.role ?? "—"}」仅可查看。
                </p>
              ) : null}
            </>
          )}
        </CardBody>
      </Card>

      {/* ---------- 生成日报 ---------- */}
      <Card className="mb-4">
        <CardHeader title="手动生成日报" extra={<span className="text-xs text-slate-400">POST /reports/generate</span>} />
        <CardBody className="space-y-3">
          {!canGenerate ? (
            <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
              生成日报要求 admin / reviewer / operator 角色；当前角色「{me?.role ?? "—"}」仅可查看历史报告。
            </p>
          ) : null}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="店铺">
              <Select value={genShopId} onChange={(e) => setGenShopId(e.target.value)} disabled={!canGenerate}>
                <option value="">默认（第一个店铺）</option>
                {(me?.shops ?? []).map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} · {s.platform}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="报告日期">
              <Input type="date" value={genDate} onChange={(e) => setGenDate(e.target.value)} disabled={!canGenerate} />
            </Field>
            <Field label="Base 币种">
              <Input value={genCurrency} onChange={(e) => setGenCurrency(e.target.value)} disabled={!canGenerate} />
            </Field>
            <Field label="Webhook URL（可选）" hint="留空时后端只做站内保存，并在 delivery_channels 中明确标记 external_webhook=not_configured。">
              <Input
                value={genWebhook}
                onChange={(e) => setGenWebhook(e.target.value)}
                placeholder="https://oapi.dingtalk.com/robot/send?access_token=..."
                disabled={!canGenerate}
              />
            </Field>
          </div>
          <Button
            loading={busy === "generate"}
            disabled={!canGenerate}
            onClick={() => run("generate", generateReport, "日报工作流已执行")}
          >
            <Play className="h-3.5 w-3.5" /> 生成日报
          </Button>

          {genResult ? (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-slate-800">工作流返回</span>
                <Badge value={genResult.status} />
                <span className="font-mono text-slate-500">{genResult.workflow_run_id}</span>
              </div>
              <WorkflowOutput output={genResult.output} />
            </div>
          ) : null}
        </CardBody>
      </Card>

      {/* ---------- 报告列表 ---------- */}
      <Card>
        <CardHeader title={`历史报告（${reports.length}）`} extra={<span className="text-xs text-slate-400">GET /reports</span>} />
        {loading ? (
          <Spinner />
        ) : reports.length === 0 ? (
          <CardBody>
            <EmptyState title="暂无报告" hint="点击「生成日报」执行工作流 C；报告会写入 daily_reports 并在此列出。" />
          </CardBody>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">报告日期</th>
                  <th className="th">店铺</th>
                  <th className="th text-right">净销售额</th>
                  <th className="th text-right">毛利</th>
                  <th className="th text-right">毛利率</th>
                  <th className="th text-right">订单数</th>
                  <th className="th">数据来源</th>
                  <th className="th">数字一致性</th>
                  <th className="th">分发渠道</th>
                  <th className="th">生成时间</th>
                  <th className="th">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {reports.map((r) => {
                  const m = r.metrics ?? {};
                  const webhook = (r.delivery_channels ?? []).find((c) => c.channel === "external_webhook");
                  return (
                    <tr key={r.id} className="hover:bg-slate-50/60">
                      <td className="td text-xs">
                        <button className="font-medium text-brand-700 hover:underline" onClick={() => void openDetail(r)}>
                          {r.report_date}
                        </button>
                      </td>
                      <td className="td text-xs text-slate-600" title={r.shop_id}>
                        {shopLabel(r.shop_id)}
                      </td>
                      <td className="td text-right tabular-nums">
                        {money(asNumber(m.net_revenue), r.base_currency)}
                      </td>
                      <td className="td text-right tabular-nums">{money(asNumber(m.gross_profit), r.base_currency)}</td>
                      <td className="td text-right tabular-nums">{pct(asNumber(m.gross_margin_pct))}</td>
                      <td className="td text-right tabular-nums">{num(asNumber(m.order_count))}</td>
                      <td className="td text-xs">
                        <Badge value={r.data_origin} />
                      </td>
                      <td className="td text-xs">
                        <span
                          className={cn(
                            "rounded px-1.5 py-0.5 font-medium",
                            consistencyTone(r.consistency?.status ?? ""),
                          )}
                          title={
                            (r.consistency?.mismatch_count ?? 0) > 0
                              ? `${r.consistency?.mismatch_count} 处 AI 叙述数字与核算不一致`
                              : `已校验 ${r.consistency?.checked_claims ?? 0} 处指标陈述`
                          }
                        >
                          {CONSISTENCY_LABEL[r.consistency?.status ?? ""] ?? "—"}
                        </span>
                      </td>
                      <td className="td text-xs">
                        {webhook ? (
                          <Badge
                            value={webhook.status}
                            label={webhook.status === "not_configured" ? "仅站内保存" : statusLabel(webhook.status)}
                          />
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                        {r.dispatch_attempts > 0 ? (
                          <div className="mt-0.5 text-[11px] text-rose-600">已重试 {r.dispatch_attempts} 次</div>
                        ) : null}
                      </td>
                      <td className="td text-xs text-slate-500">{relativeTime(r.created_at)}</td>
                      <td className="td">
                        <div className="flex gap-1">
                          <Button variant="secondary" className="px-2 py-1 text-xs" onClick={() => void openDetail(r)}>
                            <FileText className="h-3 w-3" /> 详情
                          </Button>
                          <Button
                            variant="secondary"
                            className="px-2 py-1 text-xs"
                            loading={busy === `dl-${r.id}`}
                            onClick={() =>
                              run(
                                `dl-${r.id}`,
                                () => download(`/reports/${r.id}/download`, `daily-report-${r.report_date}.md`),
                                "报告已下载",
                              )
                            }
                          >
                            <Download className="h-3 w-3" /> 下载
                          </Button>
                          <Button
                            variant="secondary"
                            className="px-2 py-1 text-xs"
                            disabled={!canGenerate || !r.webhook_url}
                            loading={busy === `rd-${r.id}`}
                            title={r.webhook_url ? "重新投递到已配置的 webhook" : "该日报未配置 webhook"}
                            onClick={() => run(`rd-${r.id}`, () => redispatch(r), "")}
                          >
                            <Send className="h-3 w-3" /> 重发
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {/* ---------- 报告详情 ---------- */}
      <Modal open={detail !== null} title={detail ? `经营日报 ${detail.report_date}` : "经营日报"} onClose={() => setDetail(null)} wide>
        {detailLoading ? (
          <Spinner label="加载报告详情…" />
        ) : detail ? (
          <div className="space-y-4 text-sm">
            {detailError ? (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">{detailError}</div>
            ) : null}

            <KeyValue
              items={[
                { label: "报告日期", value: detail.report_date },
                { label: "店铺", value: <span title={detail.shop_id}>{shopLabel(detail.shop_id)}</span> },
                { label: "数据来源", value: <Badge value={detail.data_origin} /> },
                { label: "base 币种", value: detail.base_currency },
                { label: "生成时间", value: datetime(detail.created_at) },
                {
                  label: "关联工作流运行",
                  value: detail.workflow_run_id ? (
                    <span className="font-mono text-xs">{shortId(detail.workflow_run_id, 12)}</span>
                  ) : (
                    "—"
                  ),
                },
              ]}
            />

            <div>
              <p className="mb-2 text-xs font-semibold text-slate-700">分发渠道（后端真实记录）</p>
              {(detail.delivery_channels ?? []).length === 0 ? (
                <EmptyState title="无分发记录" hint="delivery_channels 为空。" />
              ) : (
                <ul className="space-y-1.5">
                  {(detail.delivery_channels ?? []).map((c, idx) => (
                    <li
                      key={idx}
                      className={
                        c.status === "delivered"
                          ? "rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
                          : "rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800"
                      }
                    >
                      <span className="font-medium">{c.channel}</span>
                      <Badge value={c.status} label={c.status === "not_configured" ? "未配置（仅站内保存）" : statusLabel(c.status)} />
                      {c.timestamp ? <span className="ml-2 text-slate-400">{datetime(c.timestamp)}</span> : null}
                      {c.note ? <p className="mt-1 text-slate-600">{c.note}</p> : null}
                    </li>
                  ))}
                </ul>
              )}
              {detail.next_retry_at ? (
                <p className="mt-1 text-xs text-rose-600">
                  投递失败，将于 {datetime(detail.next_retry_at)} 自动重试（已重试 {detail.dispatch_attempts} 次）
                </p>
              ) : null}
            </div>

            {(detail.consistency?.mismatch_count ?? 0) > 0 ? (
              <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                <p className="mb-1 flex items-center gap-1 font-medium">
                  <AlertTriangle className="h-3.5 w-3.5" /> 数字一致性告警：{detail.consistency.mismatch_count} 处 AI 叙述与核算不一致
                </p>
                <ul className="space-y-0.5">
                  {(detail.consistency.mismatches ?? []).slice(0, 5).map((mm, i) => (
                    <li key={i} className="break-words">
                      <span className="font-mono">{mm.field}</span>：叙述 {mm.claimed}，核算 {mm.expected}
                    </li>
                  ))}
                </ul>
                <p className="mt-1 text-rose-700">以「确定性指标」区为准，报告正文数字来自确定性财务引擎。</p>
              </div>
            ) : (
              <p className="text-xs text-emerald-700">
                数字一致性：{CONSISTENCY_LABEL[detail.consistency?.status ?? ""] ?? "—"}
                （已校验 {detail.consistency?.checked_claims ?? 0} 处指标陈述）
              </p>
            )}

            {(detail.anomalies ?? []).length > 0 ? (
              <div>
                <p className="mb-2 text-xs font-semibold text-slate-700">异常（{detail.anomalies.length}）</p>
                <ul className="space-y-1 text-xs">
                  {(detail.anomalies ?? []).map((a, idx) => (
                    <li key={idx} className="flex items-start gap-2 rounded border border-slate-200 px-2 py-1">
                      <Badge value={a.severity ?? ""} />
                      <span className="text-slate-700">
                        {a.code ? <span className="font-mono text-[11px] text-slate-500">{a.code} · </span> : null}
                        {a.message ?? JSON.stringify(a)}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            <div>
              <p className="mb-2 text-xs font-semibold text-slate-700">AI 经营总结（Markdown 原文）</p>
              {detail.ai_summary_markdown ? (
                <pre className="max-h-[26rem] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
                  {detail.ai_summary_markdown}
                </pre>
              ) : (
                <EmptyState title="无 Markdown 内容" hint="ai_summary_markdown 为空。" />
              )}
            </div>

            <details className="rounded-lg border border-slate-200 p-3">
              <summary className="cursor-pointer text-xs text-slate-500">确定性指标 metrics 原文</summary>
              <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words text-[11px] text-slate-600">
                {JSON.stringify(detail.metrics, null, 2)}
              </pre>
            </details>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}

/* ------------------------------------------------------------------ */

function WorkflowOutput({ output }: { output: Record<string, unknown> | null }) {
  const channels = Array.isArray(output?.delivery_channels)
    ? (output?.delivery_channels as { channel?: string; status?: string; note?: string }[])
    : [];

  return (
    <div className="mt-2 space-y-2">
      {channels.length > 0 ? (
        <ul className="space-y-1">
          {channels.map((c, idx) => (
            <li
              key={idx}
              className={
                c.status === "not_configured"
                  ? "rounded border border-amber-200 bg-amber-50 px-2 py-1 text-amber-800"
                  : "rounded border border-slate-200 bg-white px-2 py-1 text-slate-600"
              }
            >
              {c.channel} · {c.status}
              {c.note ? ` — ${c.note}` : ""}
            </li>
          ))}
        </ul>
      ) : null}
      <details className="rounded border border-slate-200 bg-white px-2 py-1.5">
        <summary className="cursor-pointer text-[11px] text-slate-500">后端 output 原文</summary>
        <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words text-[11px] text-slate-600">
          {output ? JSON.stringify(output, null, 2) : "null"}
        </pre>
      </details>
    </div>
  );
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}
