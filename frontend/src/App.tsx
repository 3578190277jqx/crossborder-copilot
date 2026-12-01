import { lazy } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Spinner } from "./components/ui";
import { useAuth } from "./state/auth";
import { LoginPage } from "./pages/Login";

const DashboardPage = lazy(() => import("./pages/Dashboard").then(({ DashboardPage }) => ({ default: DashboardPage })));
const ProductsPage = lazy(() => import("./pages/Products").then(({ ProductsPage }) => ({ default: ProductsPage })));
const ApprovalsPage = lazy(() => import("./pages/Approvals").then(({ ApprovalsPage }) => ({ default: ApprovalsPage })));
const WorkflowsPage = lazy(() => import("./pages/Workflows").then(({ WorkflowsPage }) => ({ default: WorkflowsPage })));
const AgentPage = lazy(() => import("./pages/Agent").then(({ AgentPage }) => ({ default: AgentPage })));
const SupportPage = lazy(() => import("./pages/Support").then(({ SupportPage }) => ({ default: SupportPage })));
const OrdersPage = lazy(() => import("./pages/Orders").then(({ OrdersPage }) => ({ default: OrdersPage })));
const KnowledgePage = lazy(() => import("./pages/Knowledge").then(({ KnowledgePage }) => ({ default: KnowledgePage })));
const ReportsPage = lazy(() => import("./pages/Reports").then(({ ReportsPage }) => ({ default: ReportsPage })));
const SkillsPage = lazy(() => import("./pages/Skills").then(({ SkillsPage }) => ({ default: SkillsPage })));
const TracesPage = lazy(() => import("./pages/Traces").then(({ TracesPage }) => ({ default: TracesPage })));
const ModelsPage = lazy(() => import("./pages/Models").then(({ ModelsPage }) => ({ default: ModelsPage })));
const SettingsPage = lazy(() => import("./pages/Settings").then(({ SettingsPage }) => ({ default: SettingsPage })));

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { me, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner label="正在验证登录状态…" />
      </div>
    );
  }
  if (!me) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <>{children}</>;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route index element={<DashboardPage />} />
        <Route path="agent" element={<AgentPage />} />
        <Route path="products" element={<ProductsPage />} />
        <Route path="support" element={<SupportPage />} />
        <Route path="orders" element={<OrdersPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="workflows" element={<WorkflowsPage />} />
        <Route path="approvals" element={<ApprovalsPage />} />
        <Route path="skills" element={<SkillsPage />} />
        <Route path="knowledge" element={<KnowledgePage />} />
        <Route path="traces" element={<TracesPage />} />
        <Route path="models" element={<ModelsPage />} />
        <Route path="settings" element={<SettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
