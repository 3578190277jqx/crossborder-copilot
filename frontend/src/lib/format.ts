/** Display helpers. All monetary/percent values originate from deterministic backend calculations. */

export function money(value: number | null | undefined, currency = "USD"): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    maximumFractionDigits: 2,
  }).format(value);
}

export function pct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value.toFixed(digits)}%`;
}

export function num(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat("en-US").format(value);
}

export function datetime(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value.endsWith("Z") || value.includes("+") ? value : `${value}Z`);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString("zh-CN", { hour12: false });
}

export function shortId(value: string | null | undefined, len = 8): string {
  if (!value) return "—";
  return value.length > len ? `${value.slice(0, len)}…` : value;
}

export function duration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  return `${(ms / 60_000).toFixed(1)} min`;
}

export function relativeTime(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value.endsWith("Z") || value.includes("+") ? value : `${value}Z`);
  const diff = Date.now() - d.getTime();
  if (Number.isNaN(diff)) return value;
  const min = Math.round(diff / 60_000);
  if (min < 1) return "刚刚";
  if (min < 60) return `${min} 分钟前`;
  const hours = Math.round(min / 60);
  if (hours < 24) return `${hours} 小时前`;
  return `${Math.round(hours / 24)} 天前`;
}

/** Uniform labels + colors for status enums that come from the backend. */
export const STATUS_LABEL: Record<string, string> = {
  imported: "已导入",
  validating: "校验中",
  generated: "文案已生成",
  pending_approval: "待审批",
  waiting_approval: "等待审批",
  approved: "已批准",
  rejected: "已驳回",
  exported: "已导出",
  published: "已发布",
  failed: "失败",
  running: "执行中",
  completed: "已完成",
  cancelled: "已取消",
  pending: "待处理",
  open: "进行中",
  closed: "已关闭",
  escalated: "已升级",
  pending_delivery: "待投递（渠道未接入）",
  awaiting_customer: "等待客户回复",
  resolved: "已解决",
  draft: "草稿",
  sent: "已送达",
  in_workbench_only: "仅存工作台",
  passed: "通过",
  warning: "预警",
  critical: "严重",
  low: "低",
  medium: "中",
  high: "高",
  not_configured: "未配置",
  simulated_ready: "模拟数据源",
  manual_import: "手工导入",
  csv_import: "CSV 导入",
  simulated: "模拟数据",
  enterprise_upload: "企业上传",
  live_api: "实时 API",
};

export function statusLabel(status: string | null | undefined): string {
  if (!status) return "—";
  return STATUS_LABEL[status] ?? status;
}

export function statusTone(status: string | null | undefined): string {
  const s = (status ?? "").toLowerCase();
  if (["approved", "completed", "passed", "published", "exported", "open"].includes(s))
    return "bg-emerald-50 text-emerald-700 border-emerald-200";
  if (["failed", "rejected", "critical", "cancelled", "escalated"].includes(s))
    return "bg-rose-50 text-rose-700 border-rose-200";
  if (["pending_approval", "waiting_approval", "pending", "warning", "generated", "medium"].includes(s))
    return "bg-amber-50 text-amber-700 border-amber-200";
  if (["running", "validating", "imported", "low"].includes(s))
    return "bg-brand-50 text-brand-700 border-brand-100";
  return "bg-slate-100 text-slate-600 border-slate-200";
}
