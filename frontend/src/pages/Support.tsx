import { useCallback, useEffect, useMemo, useState } from "react";
import { MessageSquarePlus, RefreshCw, Send, ShieldAlert, UserRound } from "lucide-react";
import { api } from "../lib/api";
import type {
  CreateSupportSessionResponse,
  ManualReplyResponse,
  ReplyDeliveryInfo,
  SupportCitationEntry,
  SupportMessage,
  SupportSessionDetail,
  SupportSessionRow,
  SupportTicketRow,
  WorkflowTriggerResponse,
} from "../lib/types";
import { datetime, pct, relativeTime, shortId, statusLabel } from "../lib/format";
import { canWrite, hasPermission } from "../lib/rbac";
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
  cn,
  useAsyncAction,
  useToast,
} from "../components/ui";

const CHANNELS = [
  { value: "shopify_inbox", label: "Shopify 站内信" },
  { value: "amazon_messages", label: "Amazon Buyer-Seller 消息" },
  { value: "tiktok_im", label: "TikTok Shop IM" },
  { value: "email", label: "邮件" },
  { value: "web_widget", label: "网站客服组件" },
];

const SENDER_LABEL: Record<string, string> = {
  customer: "客户",
  ai_draft: "AI 建议回复",
  human_agent: "人工客服",
};

// Delivery truth is displayed verbatim: a reply that never reached the customer must not
// look like one that did.
const DELIVERY_LABEL: Record<string, string> = {
  draft: "草稿 · 未发送",
  approved: "已批准 · 待投递",
  sent: "已送达客户",
  not_configured: "未送达 · 渠道未接入",
  in_workbench_only: "未送达 · 仅存工作台",
  abandoned: "已放弃重试 · 需人工处理",
};

function deliveryTone(status: string): string {
  if (status === "sent") return "bg-emerald-100 text-emerald-700";
  if (status === "draft" || status === "approved") return "bg-slate-100 text-slate-600";
  return "bg-rose-100 text-rose-700";
}

function deliveryToast(info: ReplyDeliveryInfo | undefined): string {
  if (!info) return "";
  if (info.delivery_status === "sent") return "已通过渠道投递到客户";
  return `未投递到客户：${info.note ?? info.delivery_status}`;
}

export function SupportPage() {
  const { me } = useAuth();
  // Backend: POST /sessions + POST /messages → admin|reviewer|operator|cs_agent
  const canChat = canWrite(me) || hasPermission(me, "cs");
  // Backend: POST /reply-manual → admin|reviewer|cs_agent
  const canReplyManual = hasPermission(me, "cs");

  const { run, busy, error, clearError } = useAsyncAction();
  const toast = useToast();

  const [sessions, setSessions] = useState<SupportSessionRow[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const [detail, setDetail] = useState<SupportSessionDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");

  const [createOpen, setCreateOpen] = useState(false);
  const [formShopId, setFormShopId] = useState("");
  const [formName, setFormName] = useState("Demo Buyer");
  const [formEmail, setFormEmail] = useState("");
  const [formChannel, setFormChannel] = useState("shopify_inbox");
  const [formOrderNo, setFormOrderNo] = useState("");

  const [customerMessage, setCustomerMessage] = useState(
    "Hi, my order CB-ORD-1002 has been stuck in customs for 5 days. Can you tell me what is happening and when it will arrive?",
  );
  const [lastRun, setLastRun] = useState<WorkflowTriggerResponse | null>(null);
  const [replyText, setReplyText] = useState("");
  const [resolveSession, setResolveSession] = useState(false);

  const activeSession = useMemo(
    () => sessions.find((s) => s.id === selectedId) ?? null,
    [sessions, selectedId],
  );

  const loadSessions = useCallback(async () => {
    setListLoading(true);
    setListError("");
    try {
      const rows = await api.get<SupportSessionRow[]>("/support/sessions");
      setSessions(rows);
      setSelectedId((prev) => prev ?? rows[0]?.id ?? null);
    } catch (err) {
      setListError(err instanceof Error ? err.message : String(err));
    } finally {
      setListLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  const loadDetail = useCallback(async (sessionId: string) => {
    setDetailLoading(true);
    setDetailError("");
    try {
      setDetail(await api.get<SupportSessionDetail>(`/support/sessions/${sessionId}`));
    } catch (err) {
      setDetail(null);
      setDetailError(err instanceof Error ? err.message : String(err));
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    void loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  async function createSession() {
    const res = await api.post<CreateSupportSessionResponse>("/support/sessions", {
      shop_id: formShopId || me?.shops?.[0]?.id || null,
      customer_name: formName,
      customer_email: formEmail,
      channel: formChannel,
      order_no: formOrderNo || null,
    });
    setCreateOpen(false);
    setFormOrderNo("");
    await loadSessions();
    setSelectedId(res.id);
  }

  async function sendCustomerMessage() {
    if (!selectedId) throw new Error("请先在左侧选择一个会话");
    const res = await api.post<WorkflowTriggerResponse>(`/support/sessions/${selectedId}/messages`, {
      message: customerMessage,
    });
    setLastRun(res);
    await loadDetail(selectedId);
    await loadSessions();
  }

  async function sendManualReply() {
    if (!selectedId) throw new Error("请先在左侧选择一个会话");
    const res = await api.post<ManualReplyResponse>(`/support/sessions/${selectedId}/reply-manual`, {
      reply_text: replyText,
      resolve_session: resolveSession,
    });
    setReplyText("");
    setResolveSession(false);
    toast.push(
      res.delivery?.delivery_status === "sent" ? "success" : "error",
      res.delivery ? deliveryToast(res.delivery) : "人工回复已记录",
    );
    await loadDetail(selectedId);
    await loadSessions();
  }

  async function deliverLatestDraft() {
    if (!selectedId) throw new Error("请先在左侧选择一个会话");
    const info = await api.post<ReplyDeliveryInfo>(`/support/sessions/${selectedId}/deliver`, {});
    toast.push(info.delivery_status === "sent" ? "success" : "error", deliveryToast(info));
    await loadDetail(selectedId);
    await loadSessions();
  }

  return (
    <div>
      <PageHeader
        title="智能客服工作台"
        description="RAG 智能客服（工作流 B）：语言/意图识别 → 知识库检索 → 订单物流确定性工具 → 有依据的回复 → 置信度与人工升级门禁"
        actions={
          <>
            <Button variant="secondary" onClick={() => void loadSessions()} loading={listLoading}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新列表
            </Button>
            <Button onClick={() => setCreateOpen(true)} disabled={!canChat}>
              <MessageSquarePlus className="h-3.5 w-3.5" /> 新建会话
            </Button>
          </>
        }
      />

      {!canChat ? (
        <div className="mb-4 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
          当前角色「{me?.role ?? "—"}」无会话写权限：新建会话与发送客户消息需要 write 权限或客服角色，后端角色表为
          admin / reviewer / operator / cs_agent。
        </div>
      ) : null}
      <ErrorBanner message={listError} onClose={() => setListError("")} />
      <ErrorBanner message={detailError} onClose={() => setDetailError("")} />
      <ErrorBanner message={error} onClose={clearError} />

      <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
        {/* ---------------- 左：会话列表 ---------------- */}
        <Card className="lg:sticky lg:top-4 lg:self-start">
          <CardHeader title={`会话（${sessions.length}）`} />
          {listLoading ? (
            <Spinner />
          ) : sessions.length === 0 ? (
            <CardBody>
              <EmptyState
                title="暂无客服会话"
                hint="点击「新建会话」创建一条真实会话记录，再发送客户消息触发工作流 B。"
              />
            </CardBody>
          ) : (
            <ul className="max-h-[70vh] divide-y divide-slate-100 overflow-y-auto">
              {sessions.map((s) => (
                <li key={s.id}>
                  <button
                    onClick={() => setSelectedId(s.id)}
                    className={cn(
                      "w-full px-4 py-3 text-left transition-colors hover:bg-slate-50",
                      s.id === selectedId ? "bg-brand-50/70" : "",
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-medium text-slate-800">{s.customer_name}</span>
                      <Badge value={s.status} />
                    </div>
                    <div className="mt-1 flex items-center justify-between gap-2 text-xs text-slate-500">
                      <span className="truncate">
                        {s.channel}
                        {s.order_no ? ` · ${s.order_no}` : ""}
                      </span>
                      <span className="shrink-0">{relativeTime(s.updated_at)}</span>
                    </div>
                    <div className="mt-1 flex items-center gap-1">
                      <Badge value={s.data_origin} />
                      <span className="text-[11px] text-slate-400">{s.detected_language}</span>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>

        {/* ---------------- 右：会话详情 ---------------- */}
        <div className="min-w-0 space-y-4">
          {!selectedId ? (
            <Card>
              <CardBody>
                <EmptyState title="请选择左侧会话" hint="选中会话后可查看消息流、知识库引用与工单。" />
              </CardBody>
            </Card>
          ) : detailLoading ? (
            <Card>
              <Spinner label="加载会话详情…" />
            </Card>
          ) : detail ? (
            <>
              <Card>
                <CardHeader
                  title={
                    <span className="flex flex-wrap items-center gap-2">
                      {detail.session.customer_name}
                      <Badge value={detail.session.status} />
                      <Badge value={detail.session.data_origin} />
                    </span>
                  }
                  extra={<span className="font-mono text-xs text-slate-400">{shortId(detail.session.id, 10)}</span>}
                />
                <CardBody className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2 lg:grid-cols-3">
                  <p>
                    <span className="text-slate-500">渠道：</span>
                    {detail.session.channel}
                  </p>
                  <p>
                    <span className="text-slate-500">检测语言：</span>
                    {detail.session.detected_language}
                  </p>
                  <p>
                    <span className="text-slate-500">关联订单：</span>
                    {detail.session.order_no || "—"}
                  </p>
                </CardBody>
              </Card>

              <Card>
                <CardHeader title={`消息流（${detail.messages.length}）`} />
                {detail.messages.length === 0 ? (
                  <CardBody>
                    <EmptyState
                      title="暂无消息"
                      hint="在下方输入框粘贴客户消息并发送，将触发工作流 B（security_scan → classify → retrieve_kb → tools → reply → risk_gate）。"
                    />
                  </CardBody>
                ) : (
                  <CardBody className="space-y-3">
                    {detail.messages.map((m) => (
                      <MessageBubble key={m.id} message={m} />
                    ))}
                  </CardBody>
                )}
              </Card>

              <Card>
                <CardHeader title="客户消息 → 触发工作流 B" />
                <CardBody className="space-y-3">
                  <Field
                    label="客户消息原文"
                    hint="原文按不可信数据处理：后端会先做 Prompt Injection 检测与 PII 脱敏，再进入 RAG 检索与工具调用。"
                  >
                    <Textarea
                      value={customerMessage}
                      onChange={(e) => setCustomerMessage(e.target.value)}
                      className="min-h-[90px]"
                      disabled={!canChat}
                    />
                  </Field>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      loading={busy === "send-message"}
                      disabled={!canChat || !customerMessage.trim()}
                      onClick={() => run("send-message", sendCustomerMessage, "工作流 B 已执行")}
                    >
                      <Send className="h-3.5 w-3.5" /> 发送并运行工作流 B
                    </Button>
                    <span className="text-xs text-slate-400">POST /support/sessions/{"{id}"}/messages</span>
                  </div>

                  {lastRun ? (
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium text-slate-800">最近一次工作流返回</span>
                        <Badge value={lastRun.status} />
                        <span className="font-mono text-slate-500">{lastRun.workflow_run_id}</span>
                      </div>
                      <WorkflowOutput output={lastRun.output} />
                    </div>
                  ) : null}
                </CardBody>
              </Card>

              <Card>
                <CardHeader title="人工客服回复" />
                <CardBody className="space-y-3">
                  {!canReplyManual ? (
                    <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                      人工回复端点要求 admin / reviewer / cs_agent 角色；当前角色「{me?.role ?? "—"}」不可用。
                    </p>
                  ) : null}
                  <Field label="回复内容" hint="写入 customer_messages（sender=human_agent），不会伪造外部平台已送达。">
                    <Textarea
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      className="min-h-[80px]"
                      disabled={!canReplyManual}
                    />
                  </Field>
                  <label className="flex items-center gap-2 text-xs text-slate-600">
                    <input
                      type="checkbox"
                      checked={resolveSession}
                      onChange={(e) => setResolveSession(e.target.checked)}
                      disabled={!canReplyManual}
                    />
                    回复后将会话状态置为 resolved
                  </label>
                  <Button
                    variant="secondary"
                    loading={busy === "reply-manual"}
                    disabled={!canReplyManual || !replyText.trim()}
                    onClick={() => run("reply-manual", sendManualReply, "")}
                  >
                    <UserRound className="h-3.5 w-3.5" /> 提交人工回复
                  </Button>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                    未接入平台时，回复只会保存在工作台并标注「未送达」，不会显示为已送达客户。
                    <div className="mt-2">
                      <Button
                        variant="secondary"
                        loading={busy === "deliver-draft"}
                        disabled={!canReplyManual}
                        onClick={() => run("deliver-draft", deliverLatestDraft, "")}
                      >
                        <Send className="h-3.5 w-3.5" /> 发送最新 AI 草稿
                      </Button>
                    </div>
                  </div>
                </CardBody>
              </Card>

              <Card>
                <CardHeader title={`升级 / 售后工单（${detail.tickets.length}）`} />
                {detail.tickets.length === 0 ? (
                  <CardBody>
                    <EmptyState title="暂无工单" hint="置信度低于阈值、退款或投诉意图、需要人工接管时会自动生成工单。" />
                  </CardBody>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="min-w-full">
                      <thead className="bg-slate-50">
                        <tr>
                          <th className="th">类型</th>
                          <th className="th">优先级</th>
                          <th className="th">摘要</th>
                          <th className="th">建议动作</th>
                          <th className="th">状态</th>
                          <th className="th">创建时间</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {detail.tickets.map((t: SupportTicketRow) => (
                          <tr key={t.id}>
                            <td className="td text-xs">{t.ticket_type}</td>
                            <td className="td">
                              <Badge value={t.priority} />
                            </td>
                            <td className="td max-w-[18rem] text-xs">{t.summary}</td>
                            <td className="td max-w-[16rem] text-xs text-slate-500">{t.suggested_action || "—"}</td>
                            <td className="td">
                              <Badge value={t.status} />
                            </td>
                            <td className="td text-xs text-slate-500">{datetime(t.created_at)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>
            </>
          ) : (
            <Card>
              <CardBody>
                <EmptyState title="会话详情不可用" hint={detailError || "请刷新后重试。"} />
              </CardBody>
            </Card>
          )}

          {activeSession ? (
            <p className="px-1 text-xs text-slate-400">
              当前会话 {shortId(activeSession.id, 10)} · 状态 {statusLabel(activeSession.status)} · 数据来源{" "}
              {statusLabel(activeSession.data_origin)}；客服 Agent 仅可调用只读检索/查询工具。
            </p>
          ) : null}
        </div>
      </div>

      <Modal
        open={createOpen}
        title="新建客服会话"
        onClose={() => setCreateOpen(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              loading={busy === "create-session"}
              disabled={!formName.trim()}
              onClick={() => run("create-session", createSession, "会话已创建")}
            >
              创建会话
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="店铺">
            <Select value={formShopId} onChange={(e) => setFormShopId(e.target.value)}>
              <option value="">默认（第一个店铺）</option>
              {(me?.shops ?? []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} · {s.platform}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="客户名称" hint="写入 customer_sessions.customer_name">
            <Input value={formName} onChange={(e) => setFormName(e.target.value)} />
          </Field>
          <Field label="客户邮箱（可选）">
            <Input value={formEmail} onChange={(e) => setFormEmail(e.target.value)} placeholder="buyer@example.com" />
          </Field>
          <Field label="渠道">
            <Select value={formChannel} onChange={(e) => setFormChannel(e.target.value)}>
              {CHANNELS.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="关联订单号（可选）" hint="填写后工作流会直接走订单/物流确定性查询工具，例如 CB-ORD-1002。">
            <Input value={formOrderNo} onChange={(e) => setFormOrderNo(e.target.value)} placeholder="CB-ORD-1002" />
          </Field>
          <p className="text-xs text-slate-400">
            新建会话由后端写入 data_origin="simulated"（未接入真实平台 API 时不伪造真实工单来源）。
          </p>
        </div>
      </Modal>
    </div>
  );
}

/* ------------------------------------------------------------------ */

function MessageBubble({ message }: { message: SupportMessage }) {
  const isCustomer = message.sender === "customer";
  const isAi = message.sender === "ai_draft";
  const citations = message.citations ?? [];
  const tools = message.tool_results ?? [];
  const answerability = message.answerability ?? message.grounding?.answerability ?? null;
  const evidenceGap = message.evidence_gap || message.grounding?.evidence_gap || "";
  const referenceCandidates =
    message.reference_candidates && message.reference_candidates.length > 0
      ? message.reference_candidates
      : message.grounding?.reference_candidates ?? [];

  return (
    <div className={cn("flex", isCustomer ? "justify-start" : "justify-end")}>
      <div
        className={cn(
          "max-w-[46rem] rounded-xl border px-3 py-2 text-sm",
          isCustomer
            ? "border-slate-200 bg-white"
            : isAi
              ? "border-brand-100 bg-brand-50/60"
              : "border-emerald-200 bg-emerald-50/60",
        )}
      >
        <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
          <span className="font-medium text-slate-700">{SENDER_LABEL[message.sender] ?? message.sender}</span>
          <span>{datetime(message.created_at)}</span>
          {message.language ? <span className="text-slate-400">{message.language}</span> : null}
          {message.intent ? <span className="rounded bg-white px-1 text-slate-500">{message.intent}</span> : null}
          {message.confidence !== null && message.confidence !== undefined ? (
            <span className="text-slate-500">置信度 {pct(message.confidence * 100)}</span>
          ) : null}
          {!isCustomer ? (
            <span className={cn("rounded px-1.5 py-0.5 font-medium", deliveryTone(message.delivery_status))}>
              {DELIVERY_LABEL[message.delivery_status] ?? message.delivery_status}
            </span>
          ) : null}
        </div>

        <p className="whitespace-pre-wrap break-words text-slate-800">{message.content}</p>

        {!isCustomer && (answerability === "insufficient" || answerability === "partial") ? (
          <div className="mt-2 rounded-md border border-amber-300 bg-amber-50 px-2 py-1.5 text-xs text-amber-900">
            <p className="font-medium">
              {answerability === "insufficient"
                ? "知识库未找到直接依据（以下候选仅作参考，已转人工复核）"
                : "知识库仅覆盖部分问题（已转人工复核）"}
            </p>
            {evidenceGap ? <p className="mt-0.5 text-amber-800">{evidenceGap}</p> : null}
          </div>
        ) : null}

        {!isCustomer && message.delivery_status !== "sent" && message.delivery_note ? (
          <p className="mt-2 rounded-md border border-rose-200 bg-rose-50 px-2 py-1 text-xs text-rose-700">
            客户未收到此回复：{message.delivery_note}
            {message.delivery_attempts > 0 ? (
              <>
                <br />
                已尝试投递 {message.delivery_attempts} 次
                {message.next_retry_at ? `，下次自动重试 ${datetime(message.next_retry_at)}` : "（不再自动重试，需人工处理）"}
              </>
            ) : null}
          </p>
        ) : null}

        {message.unverified_citations && message.unverified_citations.length > 0 ? (
          <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-xs text-amber-800">
            已丢弃 {message.unverified_citations.length} 条不在本次检索结果中的伪造引用：
            {message.unverified_citations.join("，")}
          </p>
        ) : null}

        {!isCustomer && (message.grounding?.unsupported_fact_count ?? 0) > 0 ? (
          <div className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-xs text-amber-800">
            <p className="font-medium">
              事实校验未通过：{message.grounding.unsupported_fact_count} 条陈述不在引用内容中
            </p>
            <ul className="mt-1 space-y-0.5">
              {(message.grounding.unsupported_sentences ?? []).slice(0, 3).map((u, i) => (
                <li key={i} className="break-words">
                  <span className="font-mono">{u.facts.join("/")}</span> · {truncate(u.sentence, 120)}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {message.requires_human_handoff ? (
          <p className="mt-2 flex items-start gap-1 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-xs text-amber-800">
            <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            需人工接管{message.handoff_reason ? `：${message.handoff_reason}` : ""}
          </p>
        ) : null}

        {message.prompt_injection_flagged ? (
          <p className="mt-2 rounded-md border border-rose-200 bg-rose-50 px-2 py-1 text-xs text-rose-700">
            该消息被后端 Prompt Injection 检测标记，按不可信数据处理。
          </p>
        ) : null}

        {citations.length > 0 ? (
          <div className="mt-2 rounded-md border border-emerald-200 bg-white px-2 py-1.5">
            <p className="text-[11px] font-medium text-emerald-700">知识库引用（{citations.length}）</p>
            <ul className="mt-1 space-y-1 text-[11px] text-slate-600">
              {citations.map((c: SupportCitationEntry, idx) => (
                <li key={idx} className="break-words">
                  <span className="font-mono text-brand-700">{citationLabel(c)}</span>
                  {typeof c !== "string" && c.score !== undefined ? (
                    <span className="ml-1 text-slate-400">score {c.score}</span>
                  ) : null}
                  {typeof c !== "string" && c.content ? (
                    <span className="ml-1 text-slate-500">· {truncate(c.content, 160)}</span>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {referenceCandidates.length > 0 ? (
          <div className="mt-2 rounded-md border border-dashed border-amber-300 bg-amber-50/50 px-2 py-1.5">
            <p className="text-[11px] font-medium text-amber-800">
              可能相关的参考文档（非直接依据，{referenceCandidates.length}）
            </p>
            <ul className="mt-1 space-y-1 text-[11px] text-slate-600">
              {referenceCandidates.map((c, idx) => (
                <li key={idx} className="break-words">
                  <span className="font-mono text-amber-800">{c.citation_tag || c.doc_title || "—"}</span>
                  {c.score !== undefined ? <span className="ml-1 text-slate-400">score {c.score}</span> : null}
                  {c.snippet ? <span className="ml-1 text-slate-500">· {truncate(c.snippet, 160)}</span> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {tools.length > 0 ? (
          <div className="mt-2 rounded-md border border-slate-200 bg-white px-2 py-1.5">
            <p className="text-[11px] font-medium text-slate-500">确定性工具结果（{tools.length}）</p>
            <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-words text-[11px] text-slate-600">
              {JSON.stringify(tools, null, 2)}
            </pre>
          </div>
        ) : null}

        {message.workflow_run_id ? (
          <p className="mt-1 font-mono text-[11px] text-slate-400">run {shortId(message.workflow_run_id, 12)}</p>
        ) : null}
      </div>
    </div>
  );
}

function WorkflowOutput({ output }: { output: Record<string, unknown> | null }) {
  const replyText = typeof output?.reply_text === "string" ? output.reply_text : "";
  const confidence = typeof output?.confidence === "number" ? output.confidence : null;
  const requiresHandoff = output?.requires_human_handoff === true;
  const handoffReason = typeof output?.handoff_reason === "string" ? output.handoff_reason : "";
  const citedSources = Array.isArray(output?.cited_sources) ? (output?.cited_sources as unknown[]) : [];
  const ticketId = typeof output?.ticket_id === "string" ? output.ticket_id : "";
  const approvalId = typeof output?.approval_id === "string" ? output.approval_id : "";

  return (
    <div className="mt-2 space-y-2">
      {replyText ? (
        <div className="rounded-md border border-brand-100 bg-white px-2 py-1.5">
          <p className="text-[11px] font-medium text-slate-500">
            AI 建议回复{confidence !== null ? ` · 置信度 ${pct(confidence * 100)}` : ""}
          </p>
          <p className="mt-1 whitespace-pre-wrap text-xs text-slate-800">{replyText}</p>
          {citedSources.length > 0 ? (
            <p className="mt-1 text-[11px] text-slate-500">引用：{citedSources.map((s) => String(s)).join("；")}</p>
          ) : null}
        </div>
      ) : null}

      {requiresHandoff ? (
        <p className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
          需人工接管{handoffReason ? `：${handoffReason}` : ""}
        </p>
      ) : null}
      {ticketId ? <p className="text-[11px] text-slate-500">已生成工单：{ticketId}</p> : null}
      {approvalId ? (
        <p className="text-[11px] text-amber-700">已生成人工审批任务：{approvalId}（需 reviewer/admin 放行）</p>
      ) : null}

      <details className="rounded-md border border-slate-200 bg-white px-2 py-1.5">
        <summary className="cursor-pointer text-[11px] text-slate-500">后端 output 原文</summary>
        <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words text-[11px] text-slate-600">
          {output ? JSON.stringify(output, null, 2) : "null"}
        </pre>
      </details>
    </div>
  );
}

function citationLabel(c: SupportCitationEntry): string {
  if (typeof c === "string") return c;
  return c.citation_tag ?? c.doc_title ?? c.chunk_id ?? "—";
}

function truncate(text: string, len: number): string {
  return text.length > len ? `${text.slice(0, len)}…` : text;
}
