import { Suspense, useRef } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  Activity, BookOpen, Bot, Boxes, ClipboardCheck, Cpu, FileText, Globe2, LayoutDashboard,
  LogOut, Menu, MessagesSquare, Settings, Sparkles, Truck, Workflow, X,
} from "lucide-react";
import { useAuth } from "../state/auth";
import { ROLE_LABEL } from "../lib/rbac";
import { cn, Spinner } from "./ui";

const NAV = [
  { group: "运营", items: [
    { to: "/", label: "经营总览", icon: LayoutDashboard },
    { to: "/agent", label: "AI Agent 工作台", icon: Bot },
    { to: "/products", label: "商品管理", icon: Boxes },
    { to: "/support", label: "智能客服", icon: MessagesSquare },
    { to: "/orders", label: "订单及物流", icon: Truck },
    { to: "/reports", label: "经营报告", icon: FileText },
  ] },
  { group: "自动化", items: [
    { to: "/workflows", label: "工作流中心", icon: Workflow },
    { to: "/approvals", label: "人工审批", icon: ClipboardCheck },
    { to: "/skills", label: "Skills 管理", icon: Sparkles },
  ] },
  { group: "知识", items: [{ to: "/knowledge", label: "企业知识库", icon: BookOpen }] },
  { group: "可观测", items: [
    { to: "/traces", label: "执行追踪", icon: Activity },
    { to: "/models", label: "模型与 API", icon: Cpu },
    { to: "/settings", label: "系统设置", icon: Settings },
  ] },
];

export function Layout() {
  const { me, logout } = useAuth();
  const { pathname } = useLocation();
  const mobileNav = useRef<HTMLDialogElement>(null);
  const currentTitle = NAV.flatMap(({ items }) => items).find(({ to }) => to === pathname)?.label ?? "工作台";
  const simulated = me?.data_mode?.toLowerCase() === "simulated";
  const tenant = me?.tenant_name || "运营工作台";
  const account = me?.full_name || tenant;

  function closeMobileNav() {
    mobileNav.current?.close();
  }

  const sidebarContents = (mobile = false) => (
    <>
      <div className="workspace-brand-row">
        <NavLink to="/" className="workspace-brand" onClick={mobile ? closeMobileNav : undefined}>
          <span className="workspace-mark"><Globe2 aria-hidden="true" size={23} strokeWidth={1.65} /></span>
          <span><strong>CrossBorder</strong><small>Copilot</small></span>
        </NavLink>
        {mobile ? (
          <button type="button" aria-label="关闭导航菜单" className="workspace-icon-button" onClick={closeMobileNav}>
            <X size={18} aria-hidden="true" />
          </button>
        ) : null}
      </div>
      <nav className="workspace-nav" aria-label="工作台导航">
        {NAV.map(({ group, items }) => (
          <div className="workspace-nav-group" key={group}>
            <p>{group}</p>
            {items.map(({ to, label, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                end={to === "/"}
                onClick={mobile ? closeMobileNav : undefined}
                className={({ isActive }) => cn("workspace-nav-link", isActive && "is-active")}
              >
                <Icon size={17} strokeWidth={1.7} aria-hidden="true" />
                <span>{label}</span>
              </NavLink>
            ))}
          </div>
        ))}
      </nav>
      <div className="workspace-sidebar-footer">
        <span className="workspace-avatar" aria-hidden="true">{account.slice(0, 1).toUpperCase()}</span>
        <span className="min-w-0">
          <strong className="block truncate">{account}</strong>
          <small className="block truncate">{ROLE_LABEL[me?.role ?? ""] ?? me?.role}</small>
        </span>
        <button type="button" onClick={logout} className="workspace-icon-button ml-auto" aria-label="退出登录" title="退出登录">
          <LogOut aria-hidden="true" size={16} />
        </button>
      </div>
    </>
  );

  return (
    <div className="workspace">
      <aside className="workspace-sidebar">{sidebarContents()}</aside>
      <dialog
        ref={mobileNav}
        className="workspace-drawer"
        aria-label="工作台菜单"
        onClick={(event) => { if (event.target === event.currentTarget) closeMobileNav(); }}
      >
        <div className="workspace-drawer-panel">{sidebarContents(true)}</div>
      </dialog>

      <div className="workspace-content">
        <header className="workspace-topbar">
          <div className="workspace-breadcrumb">
            <button
              type="button"
              aria-label="打开导航菜单"
              aria-haspopup="dialog"
              onClick={() => mobileNav.current?.showModal()}
              className="workspace-icon-button workspace-menu-button"
            >
              <Menu size={19} aria-hidden="true" />
            </button>
            <span className="workspace-tenant" title={tenant}>{tenant}</span>
            <span className="workspace-separator" aria-hidden="true">/</span>
            <span className="workspace-location">{currentTitle}</span>
          </div>
          {simulated ? (
            <span className="workspace-environment" title="当前租户的经营数据来自模拟数据源">
              <span aria-hidden="true" />模拟数据
            </span>
          ) : null}
        </header>
        <main className="workspace-sheet">
          <Suspense fallback={<Spinner label="正在加载页面…" />}><Outlet /></Suspense>
        </main>
      </div>
    </div>
  );
}
