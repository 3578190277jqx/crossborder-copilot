import { useCallback, useEffect, useState } from "react";
import { Check, RefreshCw, X } from "lucide-react";
import { api } from "../lib/api";
import type { ApprovalTask } from "../lib/types";
import { datetime, statusLabel } from "../lib/format";
import { canApprove } from "../lib/rbac";
import { useAuth } from "../state/auth";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  Field,
  Modal,
  PageHeader,
  Select,
  Spinner,
  Textarea,
  useAsyncAction,
  useToast,
} from "../components/ui";

/** Response shape of POST /approvals/{id}/decision (see docs/API_CONTRACT.md). */
type DecisionResponse = {
  id: string;
  status: string;
  decision_comment: string | null;
  workflow_run_id: string | null;
  post_approval_export:
    | {
        status: "exported" | "export_failed";
        export_id?: string;
        export_format?: string;
        delivery_status?: string;
        file_path?: string;
        error?: string;
      }
    | null;
  post_approval_delivery:
    | {
        delivery_status?: string;
        delivered_to_customer?: boolean;
        note?: string;
      }
    | null;
};

export function ApprovalsPage() {
  const { me } = useAuth();
  const allowDecision = canApprove(me);
  const { run, busy, error, clearError } = useAsyncAction();
  const toast = useToast();

  const [rows, setRows] = useState<ApprovalTask[]>([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState("pending");
  const [target, setTarget] = useState<ApprovalTask | null>(null);
  const [decision, setDecision] = useState<"approved" | "rejected">("approved");
  const [comment, setComment] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : "";
      setRows(await api.get<ApprovalTask[]>(`/approvals${qs}`));
    } catch (err) {
      toast.push("error", err instanceof Error ? err.message : "加载审批列表失败");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, toast]);

  useEffect(() => {
    void load();
  }, [load]);

  async function submitDecision() {
    if (!target) return;
    const res = await api.post<DecisionResponse>(`/approvals/${target.id}/decision`, { decision, comment });
    // 审批通过后后端会立刻执行导出节点（HITL 闭环）。必须如实提示结果，不能只说"已批准"。
    const exp = res.post_approval_export;
    if (exp) {
      if (exp.status === "exported") {
        toast.push(
          "success",
          `已批准，上架包已生成（${exp.delivery_status}）。去「商品管理」下载 ${exp.export_format?.toUpperCase() ?? ""} 文件。`,
        );
      } else {
        toast.push("error", `已批准，但导出失败：${exp.error ?? "未知错误"}`);
      }
    }
    const deliv = res.post_approval_delivery;
    if (deliv) {
      if (deliv.delivered_to_customer || deliv.delivery_status === "sent") {
        toast.push("success", "客服回复已批准并投递到客户。");
      } else {
        toast.push(
          "info",
          `已批准客服工单；回复状态：${statusLabel(deliv.delivery_status ?? "")}${deliv.note ? `（${deliv.note.slice(0, 80)}）` : ""}`,
        );
      }
    }
    setTarget(null);
    setComment("");
    await load();
  }

  return (
    <div>
      <PageHeader
        title="人工审批中心"
        description="商品上架导出、高风险客服/退款建议必须经 reviewer 或 admin 放行，审批动作写入审计日志。批准后系统自动产出上架包文件。"
        actions={
          <>
            <Select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="w-36">
              <option value="pending">待处理</option>
              <option value="approved">已批准</option>
              <option value="rejected">已驳回</option>
              <option value="">全部</option>
            </Select>
            <Button variant="secondary" onClick={() => load()} loading={loading}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新
            </Button>
          </>
        }
      />

      {!allowDecision ? (
        <div className="mb-4 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
          当前角色「{statusLabel(me?.role)}」无审批权限，仅可查看审批队列。审批需 reviewer / admin 角色。
        </div>
      ) : null}
      <ErrorBanner message={error} onClose={clearError} />

      <Card>
        <CardHeader
          title={`审批任务（${rows.length}）`}
          extra={<span className="text-xs text-slate-400">状态机：pending → approved / rejected</span>}
        />
        {loading ? (
          <Spinner />
        ) : rows.length === 0 ? (
          <div className="p-5">
            <EmptyState
              title={statusFilter === "pending" ? "当前没有待审批任务" : "没有符合条件的审批记录"}
              hint="触发一次商品智能上架工作流（工作流 A），运行到审批门禁时会在此生成待办。"
            />
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {rows.map((task) => (
              <div key={task.id} className="px-5 py-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Badge value={task.risk_level} />
                    <span className="text-sm font-medium text-slate-800">{task.title}</span>
                    <Badge value={task.status} />
                  </div>
                  <div className="flex items-center gap-2 text-xs text-slate-400">
                    <span>{task.task_type}</span>
                    <span>·</span>
                    <span>{datetime(task.created_at)}</span>
                    {task.status === "pending" ? (
                      <Button
                        className="ml-2 px-2 py-1 text-xs"
                        disabled={!allowDecision}
                        onClick={() => {
                          setTarget(task);
                          setDecision("approved");
                          setComment("");
                        }}
                      >
                        处理
                      </Button>
                    ) : null}
                  </div>
                </div>
                <p className="mt-1 text-xs text-slate-600">{task.summary}</p>
                <div className="mt-1 flex flex-wrap gap-3 text-[11px] text-slate-400">
                  <span>实体：{task.entity_type}</span>
                  {task.workflow_run_id ? <span>工作流：{task.workflow_run_id.slice(0, 8)}…</span> : null}
                  <span>申请人：{task.requested_by}</span>
                  {task.decided_by ? <span>决定人：{task.decided_by}</span> : null}
                </div>
                {task.decision_comment ? (
                  <p className="mt-1 rounded bg-slate-50 px-2 py-1 text-xs text-slate-600">审批意见：{task.decision_comment}</p>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Modal
        open={target !== null}
        title={`审批：${target?.title ?? ""}`}
        onClose={() => setTarget(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setTarget(null)}>
              取消
            </Button>
            <Button
              variant={decision === "approved" ? "primary" : "danger"}
              loading={busy === "decision"}
              onClick={() => run("decision", submitDecision, decision === "approved" ? "已批准" : "已驳回")}
            >
              {decision === "approved" ? <Check className="h-3.5 w-3.5" /> : <X className="h-3.5 w-3.5" />}
              提交决定
            </Button>
          </>
        }
      >
        {target ? (
          <div className="space-y-4">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
              <p className="font-medium">风险等级：{statusLabel(target.risk_level)}</p>
              <p className="mt-1">{target.summary}</p>
              <p className="mt-2 text-slate-500">
                实体 {target.entity_type} / {target.entity_id.slice(0, 8)}… · 类型 {target.task_type}
              </p>
            </div>

            <Field label="决定" hint="批准后立即执行导出节点并产出文件上架包（未接平台时不伪造已发布）。">
              <div className="flex gap-2">
                <Button
                  variant={decision === "approved" ? "primary" : "secondary"}
                  className="flex-1"
                  onClick={() => setDecision("approved")}
                >
                  批准
                </Button>
                <Button
                  variant={decision === "rejected" ? "danger" : "secondary"}
                  className="flex-1"
                  onClick={() => setDecision("rejected")}
                >
                  驳回
                </Button>
              </div>
            </Field>

            <Field label="审批意见" hint="会写入 approval_tasks.decision_comment 与 audit_logs。">
              <Textarea
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="例如：标题合规，价格与成本核算无误，放行导出。"
              />
            </Field>

            {Object.keys(target.payload ?? {}).length > 0 ? (
              <div>
                <p className="label">审批载荷（后端真实记录）</p>
                <pre className="max-h-56 overflow-auto rounded-lg bg-slate-900 p-3 text-[11px] leading-relaxed text-slate-100">
                  {JSON.stringify(target.payload, null, 2)}
                </pre>
              </div>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
