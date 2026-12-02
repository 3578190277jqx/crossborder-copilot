import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, BarChart3, Box, Globe2, Loader2, ShieldCheck } from "lucide-react";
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
    <div className="login-workspace">
      <div className="login-sheet">
        <aside className="login-intro" aria-label="关于工作台">
          <div className="login-wordmark"><Globe2 size={23} aria-hidden="true" /> CrossBorder Copilot</div>
          <div className="login-intro-main">
            <p className="login-intro-title">跨境运营<br />工作台</p>
            <p>查看经营数据、处理商品上架与客服待办</p>
            <ol className="login-flow" aria-label="商品上架流程">
              <li><Box size={18} aria-hidden="true" />商品草稿</li>
              <li><ShieldCheck size={18} aria-hidden="true" />人工审批</li>
              <li><Globe2 size={18} aria-hidden="true" />渠道提交</li>
            </ol>
          </div>
          <p className="login-intro-footer"><BarChart3 size={16} aria-hidden="true" /> 经营指标由后台统一计算，审批记录可追溯</p>
        </aside>

        <main className="login-form-area">
          <div className="login-mobile-brand login-wordmark"><Globe2 size={21} aria-hidden="true" /> CrossBorder Copilot</div>
          <h1>登录工作台</h1>
          <p className="login-form-help">使用团队账号登录，或选择下方演示账号</p>

          <form onSubmit={submit} className="login-form">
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

          <div className="login-demo">
            <p>演示账号 <span>使用模拟数据</span></p>
            <div>
              {DEMO_ACCOUNTS.map((acc) => (
                <button
                  key={acc.email}
                  type="button"
                  onClick={() => {
                    setEmail(acc.email);
                    setPassword(acc.password);
                  }}
                  className="login-demo-account"
                >
                  <strong>{acc.label}</strong>
                  <span>{acc.hint}</span>
                </button>
              ))}
            </div>
          </div>
        </main>
      </div>
    </div>
  );
}
