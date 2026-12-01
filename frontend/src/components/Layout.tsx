import { Suspense, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  Activity,
  BarChart3,
  BookOpen,
  Bot,
  Boxes,
  ClipboardCheck,
  Cpu,
  FileText,
  LayoutDashboard,
  Menu,
  MessagesSquare,
  Settings,
  Sparkles,
  Truck,
  Workflow,
  X,
} from "lucide-react";
import { useAuth } from "../state/auth";
import { ROLE_LABEL } from "../lib/rbac";
import { cn, Spinner } from "./ui";

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  hint?: string;
}

const NAV: { group: string; items: NavItem[] }[] = [
  {
    group: "运营",
    items: [
      { to: "/", label: "经营总览", icon: LayoutDashboard },
      { to: "/agent", label: "AI Agent 工作台", icon: Bot },
      { to: "/products", label: "商品管理", icon: Boxes },
      { to: "/support", label: "智能客服", icon: MessagesSquare },
      { to: "/orders", label: "订单及物流", icon: Truck },
      { to: "/reports", label: "经营报告", icon: FileText },
    ],
  },
  {
    group: "自动化",
    items: [
      { to: "/workflows", label: "工作流中心", icon: Workflow },
      { to: "/approvals", label: "人工审批", icon: ClipboardCheck },
      { to: "/skills", label: "Skills 管理", icon: Sparkles },
    ],
  },
  {
    group: "知识",
    items: [{ to: "/knowledge", label: "企业知识库", icon: BookOpen }],
  },
  {
    group: "可观测",
    items: [
      { to: "/traces", label: "执行追踪", icon: Activity },
      { to: "/models", label: "模型与 API", icon: Cpu },
      { to: "/settings", label: "系统设置", icon: Settings },
    ],
  },
];

const TITLES: Record<string, string> = {
  "/": "经营总览",
  "/agent": "AI Agent 工作台",
  "/products": "商品管理",
  "/support": "智能客服",
  "/orders": "订单及物流管理",
  "/reports": "经营报告中心",
  "/workflows": "自动化工作流中心",
  "/approvals": "人工审批中心",
  "/skills": "Skills 管理中心",
  "/knowledge": "企业知识库",
  "/traces": "Agent 执行追踪",
  "/models": "模型及 API 配置",
  "/settings": "系统设置",
};

export function Layout() {
  const { me, logout } = useAuth();
  const location = useLocation();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const currentTitle = TITLES[location.pathname] ?? "工作台";
  const simulated = (me?.data_mode ?? "").toLowerCase() === "simulated";

  const sidebarContent = (onNavigate?: () => void) => (
    <>
      <div className="flex items-center justify-between gap-2 border-b border-slate-100 px-4 py-4">
        <div className="flex min-w-0 items-center gap-2">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand-600 text-sm font-bold text-white">
            CB
          </div>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-slate-800">CrossBorder Copilot</p>
            <p className="truncate text-xs text-slate-400">跨境电商 AI Agent 运营台</p>
          </div>
        </div>
        {onNavigate ? (
          <button
            type="button"
            aria-label="关闭导航菜单"
            onClick={onNavigate}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        ) : null}
      </div>
      <nav className="flex-1 space-y-4 overflow-y-auto px-3 py-4">
        {NAV.map((group) => (
          <div key={group.group}>
            <p className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              {group.group}
            </p>
            <div className="space-y-0.5">
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === "/"}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cn(
                      "flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm transition-colors",
                      isActive
                        ? "bg-brand-50 font-medium text-brand-700"
                        : "text-slate-600 hover:bg-slate-50 hover:text-slate-900",
                    )
                  }
                >
                  <item.icon className="h-4 w-4 shrink-0" />
                  <span className="truncate">{item.label}</span>
                </NavLink>
              ))}
            </div>
          </div>
        ))}
      </nav>
      <div className="border-t border-slate-100 px-4 py-3 text-xs text-slate-400">
        Phase 1 MVP · 模块化单体
      </div>
    </>
  );

  return (
    <div className="flex min-h-screen bg-slate-50">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200 bg-white lg:flex">
        {sidebarContent()}
      </aside>

      {mobileNavOpen ? (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/40"
            onClick={() => setMobileNavOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative flex w-64 max-w-[80vw] flex-col bg-white shadow-xl">
            {sidebarContent(() => setMobileNavOpen(false))}
          </aside>
        </div>
      ) : null}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="打开导航菜单"
              onClick={() => setMobileNavOpen(true)}
              className="rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50 lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            <h2 className="text-sm font-semibold text-slate-800">{currentTitle}</h2>
            {simulated ? (
              <span className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-700">
                模拟数据源
              </span>
            ) : null}
          </div>
          <div className="flex items-center gap-3 text-xs">
            <div className="text-right">
              <p className="font-medium text-slate-700">{me?.full_name ?? "—"}</p>
              <p className="text-slate-400">
                {ROLE_LABEL[me?.role ?? ""] ?? me?.role} · {me?.tenant_name ?? ""}
              </p>
            </div>
            <button onClick={logout} className="btn-secondary">
              退出
            </button>
          </div>
        </header>

        {simulated ? (
          <div className="border-b border-amber-200 bg-amber-50 px-4 py-1.5 text-xs text-amber-800 sm:px-6">
            当前租户数据源为 <code className="rounded bg-amber-100 px-1">simulated</code>（模拟数据），未接入真实电商平台 API；界面所有业务数字均可在
            Traces 与数据来源标识中回溯，绝不代表真实经营结果。
          </div>
        ) : null}

        <main className="min-w-0 flex-1 px-4 py-5 sm:px-6">
          <Suspense fallback={<Spinner label="正在加载页面…" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  );
}
