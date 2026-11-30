import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Loader2, ShieldCheck } from "lucide-react";
import { useAuth } from "../state/auth";
import { ErrorBanner, Field, Input } from "../components/ui";

const DEMO_ACCOUNTS = [
  { label: "管理员 admin", email: "admin@crossborder.demo", password: "DemoAdmin123!", hint: "全部权限 / 模型配置" },
  { label: "审核员 reviewer", email: "reviewer@crossborder.demo", password: "DemoReviewer123!", hint: "审批上架与客服建议" },
  { label: "运营 operator", email: "operator@crossborder.demo", password: "DemoOperator123!", hint: "导入商品 / 跑工作流" },
];

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("admin@crossborder.demo");
  const [password, setPassword] = useState("DemoAdmin123!");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(email.trim(), password);
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-10">
      <div className="w-full max-w-4xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm md:grid md:grid-cols-2">
        <div className="hidden flex-col justify-between bg-brand-600 p-8 text-white md:flex">
          <div>
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-white/15 text-base font-bold">CB</div>
            <h1 className="mt-6 text-2xl font-semibold leading-snug">CrossBorder Copilot</h1>
            <p className="mt-2 text-sm text-brand-100">跨境电商 AI Agent 智能运营与流程自动化平台</p>
          </div>
          <ul className="mt-10 space-y-3 text-sm text-brand-50">
            <li className="flex gap-2">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />
              利润、佣金、汇率由确定性代码计算，大模型只做理解与表达
            </li>
            <li className="flex gap-2">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />
              商品上架与退款建议强制人工审批，全链路可追溯
            </li>
            <li className="flex gap-2">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />
              模拟数据与真实数据严格区分，绝不伪造执行结果
            </li>
          </ul>
          <p className="mt-10 text-xs text-brand-200">Phase 1 MVP · Modular Monolith</p>
        </div>

        <div className="p-8">
          <h2 className="text-lg font-semibold text-slate-900">登录工作台</h2>
          <p className="mt-1 text-sm text-slate-500">使用演示租户账号，数据来源标注为 simulated。</p>

          <form onSubmit={submit} className="mt-5 space-y-3">
            <Field label="邮箱">
              <Input
                type="email"
                value={email}
                autoComplete="username"
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </Field>
            <Field label="密码">
              <Input
                type="password"
                value={password}
                autoComplete="current-password"
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </Field>
            {error ? <ErrorBanner message={error} /> : null}
            <button type="submit" className="btn-primary w-full" disabled={busy}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              登录
              {!busy ? <ArrowRight className="h-4 w-4" /> : null}
            </button>
          </form>

          <div className="mt-6 border-t border-slate-100 pt-4">
            <p className="mb-2 text-xs font-medium text-slate-500">演示账号（点击填充）</p>
            <div className="space-y-1.5">
              {DEMO_ACCOUNTS.map((acc) => (
                <button
                  key={acc.email}
                  type="button"
                  onClick={() => {
                    setEmail(acc.email);
                    setPassword(acc.password);
                  }}
                  className="flex w-full items-center justify-between rounded-lg border border-slate-200 px-3 py-1.5 text-left text-xs hover:border-brand-300 hover:bg-brand-50"
                >
                  <span className="font-medium text-slate-700">{acc.label}</span>
                  <span className="text-slate-400">{acc.hint}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
