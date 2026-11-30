import { useCallback, useEffect, useState } from "react";
import { Activity, Plus, RefreshCw, UserPlus, Users } from "lucide-react";
import { api } from "../lib/api";
import type { CreateUserRequest, CreateUserResponse, EvalRunRow, UserRow } from "../lib/types";
import { datetime, pct, relativeTime, shortId } from "../lib/format";
import { ROLE_LABEL } from "../lib/rbac";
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
  StatCard,
  cn,
  useAsyncAction,
} from "../components/ui";

const ASSIGNABLE_ROLES = ["admin", "reviewer", "operator", "cs_agent", "viewer"];

export function SettingsPage() {
  const { me, refresh } = useAuth();
  const isAdmin = me?.role === "admin";
  // Backend: GET /auth/users → require_roles("admin", "reviewer")
  const canListUsers = me?.role === "admin" || me?.role === "reviewer";
  // Backend: POST /eval/run → require_roles("admin", "reviewer", "operator")
  const canRunEval = ["admin", "reviewer", "operator"].includes(me?.role ?? "");

  const { run, busy, error, clearError } = useAsyncAction();

  const [users, setUsers] = useState<UserRow[]>([]);
  const [usersLoading, setUsersLoading] = useState(false);
  const [usersError, setUsersError] = useState("");

  const [userModalOpen, setUserModalOpen] = useState(false);
  const [form, setForm] = useState<CreateUserRequest>({
    email: "",
    full_name: "",
    password: "",
    role: "operator",
  });

  const [evalRuns, setEvalRuns] = useState<EvalRunRow[]>([]);
  const [evalLoading, setEvalLoading] = useState(true);
  const [evalError, setEvalError] = useState("");
  const [evalDetail, setEvalDetail] = useState<EvalRunRow | null>(null);

  const loadUsers = useCallback(async () => {
    if (!canListUsers) {
      setUsers([]);
      return;
    }
    setUsersLoading(true);
    setUsersError("");
    try {
      setUsers(await api.get<UserRow[]>("/auth/users"));
    } catch (err) {
      setUsersError(err instanceof Error ? err.message : String(err));
    } finally {
      setUsersLoading(false);
    }
  }, [canListUsers]);

  const loadEvalRuns = useCallback(async () => {
    setEvalLoading(true);
    setEvalError("");
    try {
      setEvalRuns(await api.get<EvalRunRow[]>("/eval/runs"));
    } catch (err) {
      setEvalError(err instanceof Error ? err.message : String(err));
    } finally {
      setEvalLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadUsers();
  }, [loadUsers]);

  useEffect(() => {
    void loadEvalRuns();
  }, [loadEvalRuns]);

  async function createUser() {
    await api.post<CreateUserResponse>("/auth/users", form);
    setUserModalOpen(false);
    setForm({ email: "", full_name: "", password: "", role: "operator" });
    await loadUsers();
  }

  async function runEval() {
    const res = await api.post<EvalRunRow>("/eval/run");
    await loadEvalRuns();
    setEvalDetail({ ...res, created_at: new Date().toISOString() });
  }

  const latestEval = evalRuns[0] ?? null;

  return (
    <div>
      <PageHeader
        title="系统设置"
        description="租户与店铺上下文、RBAC 用户管理、评测基准运行。所有写操作按角色控制，后端会二次校验并返回真实 403"
        actions={
          <>
            <Button variant="secondary" onClick={() => void refresh()} loading={false}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新当前用户
            </Button>
            <Button variant="secondary" onClick={() => void loadEvalRuns()} loading={evalLoading}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新评测
            </Button>
          </>
        }
      />

      <ErrorBanner message={error} onClose={clearError} />

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="当前用户 / 租户" extra={<span className="text-xs text-slate-400">GET /auth/me</span>} />
          <CardBody>
            {!me ? (
              <EmptyState title="未登录或会话已失效" hint="请重新登录以获得租户上下文。" />
            ) : (
              <KeyValue
                items={[
                  { label: "姓名", value: me.full_name },
                  { label: "邮箱", value: me.email },
                  {
                    label: "角色",
                    value: (
                      <span className="inline-flex items-center gap-1">
                        <Badge value={me.role} label={ROLE_LABEL[me.role] ?? me.role} />
                      </span>
                    ),
                  },
                  { label: "租户名称", value: me.tenant_name || "—" },
                  { label: "租户 ID", value: <span className="font-mono text-xs">{shortId(me.tenant_id, 12)}</span> },
                  { label: "用户 ID", value: <span className="font-mono text-xs">{shortId(me.id, 12)}</span> },
                  {
                    label: "数据模式",
                    value: <Badge value={me.data_mode} />,
                  },
                  { label: "Base 币种", value: me.base_currency },
                ]}
              />
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title={`店铺（${me?.shops?.length ?? 0}）`} extra={<span className="text-xs text-slate-400">/auth/me → shops</span>} />
          {!me || me.shops.length === 0 ? (
            <CardBody>
              <EmptyState title="无店铺" hint="当前租户下没有店铺记录。" />
            </CardBody>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full">
                <thead className="bg-slate-50">
                  <tr>
                    <th className="th">店铺</th>
                    <th className="th">平台</th>
                    <th className="th">市场</th>
                    <th className="th">币种</th>
                    <th className="th">适配器状态</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {me.shops.map((s) => (
                    <tr key={s.id}>
                      <td className="td text-xs">
                        {s.name}
                        <div className="font-mono text-[11px] text-slate-400">{shortId(s.id, 8)}</div>
                      </td>
                      <td className="td text-xs">{s.platform}</td>
                      <td className="td text-xs">{s.market_region}</td>
                      <td className="td text-xs">{s.default_currency}</td>
                      <td className="td">
                        <Badge
                          value={s.adapter_status}
                          label={s.adapter_status === "not_configured" ? "未配置 NOT_CONFIGURED" : undefined}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      {/* ---------------- 用户管理 ---------------- */}
      <Card className="mt-4">
        <CardHeader
          title={`用户列表（${users.length}）`}
          extra={
            <div className="flex items-center gap-2">
              <span className="text-xs text-slate-400">GET /auth/users</span>
              <Button
                variant="secondary"
                className="px-2 py-1 text-xs"
                onClick={() => void loadUsers()}
                disabled={!canListUsers}
                loading={usersLoading}
              >
                <RefreshCw className="h-3 w-3" /> 刷新
              </Button>
              <Button className="px-2 py-1 text-xs" onClick={() => setUserModalOpen(true)} disabled={!isAdmin}>
                <UserPlus className="h-3 w-3" /> 新建用户
              </Button>
            </div>
          }
        />
        {!canListUsers ? (
          <CardBody>
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
              <Users className="mr-1 inline h-3.5 w-3.5" />
              用户列表端点要求 admin / reviewer 角色，当前角色「{me?.role ?? "—"}」（{ROLE_LABEL[me?.role ?? ""] ?? "—"}）
              仅可查看自己的账号信息；新建用户需要 admin。此处不发起请求以避免无意义的 403。
            </div>
          </CardBody>
        ) : (
          <>
            <ErrorBanner message={usersError} onClose={() => setUsersError("")} />
            {usersLoading ? (
              <Spinner />
            ) : users.length === 0 ? (
              <CardBody>
                <EmptyState title="暂无用户" hint="新建用户由后端写入 users 表并哈希密码。" />
              </CardBody>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full">
                  <thead className="bg-slate-50">
                    <tr>
                      <th className="th">姓名</th>
                      <th className="th">邮箱</th>
                      <th className="th">角色</th>
                      <th className="th">状态</th>
                      <th className="th">创建时间</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {users.map((u) => (
                      <tr key={u.id} className="hover:bg-slate-50/60">
                        <td className="td text-xs">{u.full_name}</td>
                        <td className="td text-xs">{u.email}</td>
                        <td className="td">
                          <Badge value={u.role} label={ROLE_LABEL[u.role] ?? u.role} />
                        </td>
                        <td className="td">
                          <Badge value={u.is_active ? "passed" : "cancelled"} label={u.is_active ? "启用" : "停用"} />
                        </td>
                        <td className="td text-xs text-slate-500">{datetime(u.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </Card>

      {/* ---------------- 评测 ---------------- */}
      <Card className="mt-4">
        <CardHeader
          title={`评测运行（${evalRuns.length}）`}
          extra={
            <div className="flex items-center gap-2">
              <span className="text-xs text-slate-400">GET /eval/runs · POST /eval/run</span>
              <Button
                className="px-2 py-1 text-xs"
                loading={busy === "run-eval"}
                disabled={!canRunEval}
                onClick={() => run("run-eval", runEval, "评测已运行")}
              >
                <Activity className="h-3 w-3" /> 运行评测
              </Button>
            </div>
          }
        />

        <CardBody className="space-y-3">
          <ErrorBanner message={evalError} onClose={() => setEvalError("")} />
          {!canRunEval ? (
            <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
              运行评测要求 admin / reviewer / operator 角色；当前角色「{me?.role ?? "—"}」仅可查看历史评测记录。
            </p>
          ) : null}

          {latestEval ? (
            <div className="grid gap-3 sm:grid-cols-3">
              <StatCard
                label="最新评测环境"
                value={<Badge value={latestEval.environment} label={`${latestEval.environment}（模拟沙箱）`} />}
                sub={latestEval.suite_name}
              />
              <StatCard
                label="通过率"
                value={pct(asNumber(latestEval.metrics?.benchmark_pass_rate_pct))}
                tone={
                  (asNumber(latestEval.metrics?.benchmark_pass_rate_pct) ?? 0) >= 100
                    ? "good"
                    : (asNumber(latestEval.metrics?.benchmark_pass_rate_pct) ?? 0) >= 50
                      ? "warn"
                      : "bad"
                }
                sub={`${latestEval.passed_cases} / ${latestEval.total_cases} 用例通过`}
              />
              <StatCard
                label="模型"
                value={<span className="text-sm">{latestEval.model_used}</span>}
                sub={latestEval.created_at ? relativeTime(latestEval.created_at) : "—"}
              />
            </div>
          ) : null}

          {evalLoading ? (
            <Spinner />
          ) : evalRuns.length === 0 ? (
            <EmptyState title="暂无评测记录" hint="点击「运行评测」执行真实基准套件（财务确定性计算、Prompt Injection 防护、RAG 召回）。" />
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full">
                <thead className="bg-slate-50">
                  <tr>
                    <th className="th">套件</th>
                    <th className="th">环境</th>
                    <th className="th">模型</th>
                    <th className="th text-right">通过 / 总数</th>
                    <th className="th text-right">通过率</th>
                    <th className="th">时间</th>
                    <th className="th">用例</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {evalRuns.map((r) => (
                    <tr key={r.id} className="hover:bg-slate-50/60">
                      <td className="td text-xs">{r.suite_name}</td>
                      <td className="td">
                        <Badge value={r.environment} label={`${r.environment}`} />
                      </td>
                      <td className="td text-xs text-slate-500">{r.model_used}</td>
                      <td className="td text-right tabular-nums text-xs">
                        {r.passed_cases} / {r.total_cases}
                      </td>
                      <td className="td text-right tabular-nums text-xs">
                        {pct(asNumber(r.metrics?.benchmark_pass_rate_pct))}
                      </td>
                      <td className="td text-xs text-slate-500">{r.created_at ? datetime(r.created_at) : "—"}</td>
                      <td className="td">
                        <Button variant="secondary" className="px-2 py-1 text-xs" onClick={() => setEvalDetail(r)}>
                          查看
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardBody>
      </Card>

      {/* 新建用户 */}
      <Modal
        open={userModalOpen}
        title="新建用户"
        onClose={() => setUserModalOpen(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setUserModalOpen(false)}>
              取消
            </Button>
            <Button
              loading={busy === "create-user"}
              disabled={!form.email.trim() || !form.full_name.trim() || form.password.length < 6}
              onClick={() => run("create-user", createUser, "用户已创建")}
            >
              <Plus className="h-3.5 w-3.5" /> 创建
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="邮箱" hint="后端 EmailStr 校验，重复邮箱返回 409。">
            <Input value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="operator@example.com" />
          </Field>
          <Field label="姓名">
            <Input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          </Field>
          <Field label="初始密码" hint="至少 6 位；由后端哈希存储，接口不回显密码。">
            <Input
              type="password"
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
              autoComplete="new-password"
            />
          </Field>
          <Field label="角色">
            <Select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
              {ASSIGNABLE_ROLES.map((r) => (
                <option key={r} value={r}>
                  {ROLE_LABEL[r] ?? r}（{r}）
                </option>
              ))}
            </Select>
          </Field>
          <p className="text-xs text-slate-400">
            cs_agent 仅可调用只读检索/查询工具；高风险写操作仍需 review/approve 权限与人工审批门禁。
          </p>
        </div>
      </Modal>

      {/* 评测详情 */}
      <Modal open={evalDetail !== null} title={evalDetail ? `评测用例 · ${evalDetail.suite_name}` : "评测用例"} onClose={() => setEvalDetail(null)} wide>
        {evalDetail ? (
          <div className="space-y-3 text-sm">
            <KeyValue
              items={[
                { label: "environment", value: <Badge value={evalDetail.environment} label={`${evalDetail.environment}（模拟沙箱）`} /> },
                { label: "model_used", value: evalDetail.model_used },
                { label: "通过用例", value: `${evalDetail.passed_cases} / ${evalDetail.total_cases}` },
                { label: "通过率", value: pct(asNumber(evalDetail.metrics?.benchmark_pass_rate_pct)) },
              ]}
            />
            <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
              environment = {evalDetail.environment}：所有观测指标均来自 simulated 沙箱中真实执行的运行记录，不代表生产环境真实平台数据。
            </p>
            <ul className="space-y-2">
              {(evalDetail.cases ?? []).map((c, idx) => (
                <li
                  key={`${c.name}-${idx}`}
                  className={cn(
                    "rounded-lg border px-3 py-2 text-xs",
                    c.passed ? "border-emerald-200 bg-emerald-50/60" : "border-rose-200 bg-rose-50/60",
                  )}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-slate-800">{c.name}</span>
                    <Badge value={c.category} label={c.category} />
                    <Badge value={c.passed ? "passed" : "failed"} label={c.passed ? "通过" : "未通过"} />
                  </div>
                  {c.details ? (
                    <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-words text-[11px] text-slate-600">
                      {JSON.stringify(c.details, null, 2)}
                    </pre>
                  ) : null}
                </li>
              ))}
            </ul>
            {evalDetail.metrics && Object.keys(evalDetail.metrics).length > 0 ? (
              <details className="rounded-lg border border-slate-200 p-3">
                <summary className="cursor-pointer text-xs text-slate-500">metrics 原文</summary>
                <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words text-[11px] text-slate-600">
                  {JSON.stringify(evalDetail.metrics, null, 2)}
                </pre>
              </details>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </div>
  );
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}
