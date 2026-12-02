import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDown, Check, ClipboardCheck, RefreshCw, ShieldCheck, X } from "lucide-react";
import { api } from "../lib/api";
import type { ApprovalTask } from "../lib/types";
import { datetime, num, statusLabel } from "../lib/format";
import { canApprove, ROLE_LABEL } from "../lib/rbac";
import { useAuth } from "../state/auth";
import {
  Badge, Button, Card, CardBody, EmptyState, ErrorBanner, Field, PageHeader, Spinner, StatusFilter, Textarea,
  useAsyncAction, useToast,
} from "../components/ui";

const FILTERS = [
  { value: "pending", label: "待处理" },
  { value: "approved", label: "已批准" },
  { value: "rejected", label: "已驳回" },
  { value: "", label: "全部记录" },
];

const TASK_LABELS: Record<string, string> = {
  product_listing_publish: "商品上架",
  refund_suggestion: "退款建议",
  human_handoff: "人工接管",
  cs_escalation: "客服升级",
  complaint: "客户投诉",
  inventory_adjust: "库存调整",
};

const DECISIONS = [
  { value: "approved", label: "批准", icon: Check },
  { value: "rejected", label: "驳回", icon: X },
] as const;

type Decision = (typeof DECISIONS)[number]["value"];

type DecisionResponse = {
  post_approval_export: {
    status: "exported" | "export_failed";
    export_format?: string;
    delivery_status?: string;
    error?: string;
  } | null;
  post_approval_delivery: {
    delivery_status?: string;
    delivered_to_customer?: boolean;
    note?: string;
  } | null;
};

function approvalEffect(task: ApprovalTask): string {
  if (task.task_type === "product_listing_publish" && task.workflow_run_id) return "批准后，关联的上架工作流会生成本地上架包。";
  if (task.task_type === "refund_suggestion") return "此任务审核退款建议。";
  return "提交后，审批决定和意见会写入审计记录。";
}

export function ApprovalsPage() {
  const { me } = useAuth();
  const allowDecision = canApprove(me);
  const { run, busy, error, clearError } = useAsyncAction();
  const toast = useToast();
  const [rows, setRows] = useState<ApprovalTask[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [statusFilter, setStatusFilter] = useState("pending");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [drafting, setDrafting] = useState(false);
  const [decision, setDecision] = useState<Decision | null>(null);
  const [comment, setComment] = useState("");
  const listRequest = useRef(0);
  const detailHeading = useRef<HTMLHeadingElement>(null);
  const decisionStart = useRef<HTMLInputElement>(null);

  const selected = rows.find((task) => task.id === selectedId) ?? rows[0];
  const deciding = busy === "decision";

  const load = useCallback(async () => {
    const request = ++listRequest.current;
    setLoading(true);
    setLoadError("");
    try {
      const next = await api.get<ApprovalTask[]>("/approvals", { status: statusFilter || undefined });
      if (request === listRequest.current) setRows(next);
    } catch (err) {
      if (request === listRequest.current) setLoadError(err instanceof Error ? err.message : "加载审批列表失败");
    } finally {
      if (request === listRequest.current) setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    void load();
    return () => { listRequest.current += 1; };
  }, [load]);

  useEffect(() => {
    if (drafting) decisionStart.current?.focus();
  }, [drafting]);

  function resetDecision() {
    setDrafting(false);
    setDecision(null);
    setComment("");
    clearError();
  }

  function selectTask(task: ApprovalTask) {
    setSelectedId(task.id);
    resetDecision();
    if (window.matchMedia("(max-width: 760px)").matches) detailHeading.current?.focus();
  }

  async function submitDecision() {
    if (!selected || selected.status !== "pending" || !allowDecision || !decision) return;
    const res = await api.post<DecisionResponse>("/approvals/" + selected.id + "/decision", { decision, comment });
    const exported = res.post_approval_export;
    const delivery = res.post_approval_delivery;
    if (exported) {
      if (exported.status === "exported") {
        toast.push("success", "已批准，" + (exported.export_format?.toUpperCase() ?? "本地") + " 上架包已生成");
      } else {
        toast.push("error", "已批准，但上架包导出失败：" + (exported.error ?? "未知错误"));
      }
    } else if (delivery) {
      if (delivery.delivered_to_customer || delivery.delivery_status === "sent") {
        toast.push("success", "客服回复已批准并投递到客户");
      } else {
        toast.push("info", "客服回复已批准，投递状态：" + statusLabel(delivery.delivery_status ?? "") + (delivery.note ? " · " + delivery.note.slice(0, 80) : ""));
      }
    } else {
      toast.push("success", decision === "approved" ? "已批准" : "已驳回");
    }
    resetDecision();
    await load();
  }

  return (
    <div className="operations-page">
      <PageHeader
        title="人工审批中心"
        description="集中审核商品上架、高风险客服与退款建议。"
        actions={
          <Button variant="secondary" disabled={deciding} loading={loading} onClick={() => void load()}>
            <RefreshCw size={15} aria-hidden="true" /> 刷新队列
          </Button>
        }
      />
      {!allowDecision ? <p className="operations-notice"><ShieldCheck size={16} aria-hidden="true" /> {ROLE_LABEL[me?.role ?? ""] ?? "当前角色"}仅可查看审批记录</p> : null}

      <div className="approval-workspace">
        <Card className="approval-queue">
          <div className="operations-panel-heading">
            <div><h2>审批任务</h2>{!loading && !loadError ? <p aria-live="polite">显示 {num(rows.length)} 条任务</p> : null}</div>
            <ClipboardCheck size={20} aria-hidden="true" />
          </div>
          <div className="operations-toolbar">
            <StatusFilter label="审批状态" options={FILTERS} value={statusFilter} disabled={deciding} onChange={(value) => {
              if (value === statusFilter) return;
              listRequest.current += 1;
              resetDecision();
              setSelectedId(null);
              setLoading(true);
              setStatusFilter(value);
            }} />
          </div>
          {loading ? <Spinner label="正在加载审批任务…" /> : loadError ? (
            <CardBody><ErrorBanner message={loadError} /><Button variant="secondary" onClick={() => void load()}>重试加载审批</Button></CardBody>
          ) : !rows.length ? (
            <CardBody><EmptyState title={statusFilter === "pending" ? "当前没有待审批任务" : "没有符合条件的审批记录"} /></CardBody>
          ) : (
            <ul className="approval-queue-list">
              {rows.map((task) => (
                <li key={task.id}>
                  <button type="button" className="approval-queue-entry" aria-pressed={selected?.id === task.id} aria-controls="approval-details" disabled={deciding} onClick={() => selectTask(task)}>
                    <span className="approval-entry-title">{task.title}</span>
                    <Badge value={task.status} />
                    <span className="approval-entry-meta">{TASK_LABELS[task.task_type] ?? task.task_type} · {datetime(task.created_at)}</span>
                    <Badge value={task.risk_level} label={"风险 " + statusLabel(task.risk_level)} />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <section id="approval-details" className="card approval-details" aria-labelledby="approval-detail-heading">
          <div className="operations-panel-heading">
            <div><h2 id="approval-detail-heading" tabIndex={-1} ref={detailHeading}>任务详情</h2></div>
          </div>
          {loading || loadError || !selected ? (
            <p className="operations-empty-note">{loading ? "正在加载任务" : "暂无可查看的任务"}</p>
          ) : (
            <div className="approval-details-body">
              <div className="approval-detail-title">
                <h3>{selected.title}</h3>
                <div className="product-badges"><Badge value={selected.status} /><Badge value={selected.risk_level} label={"风险 " + statusLabel(selected.risk_level)} /></div>
              </div>
              <p className="approval-description">{selected.summary}</p>
              <dl className="approval-metadata">
                <div><dt>类型</dt><dd>{TASK_LABELS[selected.task_type] ?? selected.task_type}</dd></div>
                <div><dt>发起时间</dt><dd>{datetime(selected.created_at)}</dd></div>
                <div><dt>申请人</dt><dd>{selected.requested_by}</dd></div>
                <div><dt>业务对象</dt><dd>{selected.entity_type} <code>{selected.entity_id.slice(0, 8)}</code></dd></div>
                {selected.workflow_run_id ? <div><dt>关联工作流</dt><dd><code>{selected.workflow_run_id}</code></dd></div> : null}
                {selected.decided_by ? <div><dt>决定人</dt><dd>{selected.decided_by}</dd></div> : null}
                {selected.decided_at ? <div><dt>处理时间</dt><dd>{datetime(selected.decided_at)}</dd></div> : null}
              </dl>
              {selected.decision_comment ? <div className="operations-notice"><strong>审批意见</strong><p>{selected.decision_comment}</p></div> : null}
              {Object.keys(selected.payload ?? {}).length ? (
                <details className="approval-payload">
                  <summary>查看原始请求数据</summary>
                  <pre>{JSON.stringify(selected.payload, null, 2)}</pre>
                </details>
              ) : null}
              {allowDecision && selected.status === "pending" ? (
                <div className="approval-decision">
                  {!drafting ? (
                    <Button onClick={() => setDrafting(true)}><ClipboardCheck size={16} aria-hidden="true" /> 处理审批</Button>
                  ) : (
                    <form onSubmit={(event) => { event.preventDefault(); if (decision && !deciding) void run("decision", submitDecision); }}>
                      <fieldset disabled={deciding}>
                        <legend>审批决定</legend>
                        <p>{approvalEffect(selected)}</p>
                        <div className="approval-options">
                          {DECISIONS.map(({ value, icon: Icon, label }, index) => (
                            <label key={value} data-selected={decision === value} data-decision={value}>
                              <input ref={index === 0 ? decisionStart : undefined} type="radio" name="approval-decision" value={value} checked={decision === value} onChange={() => setDecision(value)} required />
                              <Icon size={15} aria-hidden="true" /> {label}
                            </label>
                          ))}
                        </div>
                        <Field label="审批意见"><Textarea value={comment} onChange={(event) => setComment(event.target.value)} placeholder="填写审批依据或驳回原因" /></Field>
                      </fieldset>
                      <ErrorBanner message={error} onClose={clearError} />
                      <div className="approval-decision-actions">
                        <Button type="button" variant="secondary" disabled={deciding} onClick={() => { resetDecision(); detailHeading.current?.focus(); }}>取消</Button>
                        <Button type="submit" variant={decision === "rejected" ? "danger" : "primary"} disabled={!decision} loading={deciding}>提交决定</Button>
                      </div>
                    </form>
                  )}
                </div>
              ) : null}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
