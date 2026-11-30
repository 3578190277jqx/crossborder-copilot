import { useCallback, useEffect, useMemo, useState } from "react";
import {
  FlaskConical,
  ListChecks,
  PlayCircle,
  RefreshCw,
  ShieldAlert,
  ToggleLeft,
  ToggleRight,
  Wrench,
} from "lucide-react";
import { api } from "../lib/api";
import { useAuth } from "../state/auth";
import { hasPermission } from "../lib/rbac";
import type {
  SkillExecuteResponse,
  SkillExecutionLogRow,
  SkillRecord,
  SkillTestCaseResult,
  SkillTestResponse,
  SkillToggleResponse,
} from "../lib/types";
import { datetime, duration, relativeTime } from "../lib/format";
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardHeader,
  EmptyState,
  ErrorBanner,
  Field,
  Modal,
  PageHeader,
  Spinner,
  cn,
  useToast,
} from "../components/ui";

/* ------------------------------------------------------------------ helpers */

function errText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

function pretty(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2) ?? String(value);
  } catch {
    return String(value);
  }
}

/**
 * Build a fillable input template from the real input_schema returned by GET /skills.
 * The backend exposes no `example` field, so only schema defaults and required keys are used.
 */
function templateFromSchema(schema: unknown): string {
  const rec = schema && typeof schema === "object" && !Array.isArray(schema) ? (schema as Record<string, unknown>) : {};
  const rawProps = rec.properties;
  const props =
    rawProps && typeof rawProps === "object" && !Array.isArray(rawProps)
      ? (rawProps as Record<string, Record<string, unknown>>)
      : {};
  const required = Array.isArray(rec.required) ? (rec.required as string[]) : [];

  const template: Record<string, unknown> = {};
  for (const [key, spec] of Object.entries(props)) {
    const safeSpec = spec && typeof spec === "object" ? spec : {};
    if (Object.prototype.hasOwnProperty.call(safeSpec, "default")) {
      template[key] = safeSpec.default;
      continue;
    }
    if (!required.includes(key)) continue;
    const type = String(safeSpec.type ?? "");
    if (type === "number" || type === "integer") template[key] = 0;
    else if (type === "boolean") template[key] = false;
    else if (type === "array") template[key] = [];
    else if (type === "object") template[key] = {};
    else template[key] = "";
  }
  return JSON.stringify(template, null, 2);
}

function caseDetail(result: SkillTestCaseResult): string {
  if (result.error) return result.error;
  if (result.reason) return result.reason;
  if (result.missing_keys && result.missing_keys.length > 0) return `缺少字段：${result.missing_keys.join(", ")}`;
  if (result.output) return "输出与 expected_keys 校验通过";
  return "—";
}

interface ExecuteState {
  skill: SkillRecord;
  text: string;
  running: boolean;
  output: Record<string, unknown> | null;
  error: string;
}

/* --------------------------------------------------------------------- page */

export function SkillsPage() {
  const { me } = useAuth();
  const { push } = useToast();

  const [skills, setSkills] = useState<SkillRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState("");

  const [testSkill, setTestSkill] = useState<SkillRecord | null>(null);
  const [testLoading, setTestLoading] = useState(false);
  const [testError, setTestError] = useState("");
  const [testResults, setTestResults] = useState<SkillTestCaseResult[] | null>(null);
  const [includeLive, setIncludeLive] = useState(false);

  const [exec, setExec] = useState<ExecuteState | null>(null);

  const [logs, setLogs] = useState<SkillExecutionLogRow[]>([]);
  const [logsLoading, setLogsLoading] = useState(true);
  const [logsError, setLogsError] = useState("");

  const canWrite = hasPermission(me, "write");

  const loadSkills = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setSkills(await api.get<SkillRecord[]>("/skills"));
    } catch (err) {
      setError(errText(err));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadLogs = useCallback(async () => {
    setLogsLoading(true);
    setLogsError("");
    try {
      setLogs(await api.get<SkillExecutionLogRow[]>("/skills/logs"));
    } catch (err) {
      setLogsError(errText(err));
    } finally {
      setLogsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSkills();
    void loadLogs();
  }, [loadSkills, loadLogs]);

  const stats = useMemo(() => {
    const enabled = skills.filter((s) => s.is_enabled).length;
    const approvals = skills.filter((s) => s.requires_human_approval).length;
    const categories = new Set(skills.map((s) => s.category)).size;
    return { total: skills.length, enabled, approvals, categories };
  }, [skills]);

  const toggleSkill = async (skill: SkillRecord) => {
    setBusyId(skill.skill_id);
    setError("");
    try {
      const res = await api.patch<SkillToggleResponse>(`/skills/${skill.skill_id}/toggle`, {
        is_enabled: !skill.is_enabled,
      });
      setSkills((prev) => prev.map((s) => (s.skill_id === res.skill_id ? { ...s, is_enabled: res.is_enabled } : s)));
      push("success", `${skill.name} 已${res.is_enabled ? "启用" : "停用"}`);
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusyId("");
    }
  };

  const openTest = (skill: SkillRecord) => {
    setTestSkill(skill);
    setTestResults(null);
    setTestError("");
    setIncludeLive(false);
  };

  const runTest = async () => {
    if (!testSkill) return;
    setTestLoading(true);
    setTestError("");
    try {
      const res = await api.post<SkillTestResponse>(`/skills/${testSkill.skill_id}/test`, undefined, {
        include_live_llm: includeLive,
      });
      setTestResults(res.results);
    } catch (err) {
      setTestError(errText(err));
    } finally {
      setTestLoading(false);
    }
  };

  const openExecute = (skill: SkillRecord) => {
    setExec({
      skill,
      text: templateFromSchema(skill.input_schema),
      running: false,
      output: null,
      error: "",
    });
  };

  const submitExecute = async () => {
    if (!exec) return;
    let payload: unknown;
    try {
      payload = JSON.parse(exec.text || "{}");
    } catch (err) {
      setExec({ ...exec, error: `输入不是合法 JSON：${errText(err)}` });
      return;
    }
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
      setExec({ ...exec, error: "input 必须是 JSON 对象" });
      return;
    }
    setExec({ ...exec, running: true, error: "", output: null });
    try {
      const res = await api.post<SkillExecuteResponse>(`/skills/${exec.skill.skill_id}/execute`, { input: payload });
      setExec((prev) => (prev ? { ...prev, running: false, output: res.output, error: "" } : prev));
      push("success", `${exec.skill.name} 执行成功`);
      void loadLogs();
    } catch (err) {
      setExec((prev) => (prev ? { ...prev, running: false, error: errText(err) } : prev));
    }
  };

  return (
    <div>
      <PageHeader
        title="Skills 管理中心"
        description="技能注册表来自后端 skills/*/manifest.json 自动发现，启停 / 单测 / 执行都会写入真实执行日志。"
        actions={
          <div className="flex items-center gap-2">
            <Button variant="secondary" onClick={() => void loadSkills()} loading={loading}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新
            </Button>
            <Badge value={me?.role ?? ""} label={me ? `当前角色：${me.role}` : "未登录"} />
          </div>
        }
      />

      {error ? <ErrorBanner message={error} onClose={() => setError("")} /> : null}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="card px-4 py-3">
          <p className="text-xs font-medium text-slate-500">技能总数</p>
          <p className="mt-1 text-xl font-semibold tabular-nums text-slate-900">{stats.total}</p>
        </div>
        <div className="card px-4 py-3">
          <p className="text-xs font-medium text-slate-500">已启用</p>
          <p className="mt-1 text-xl font-semibold tabular-nums text-emerald-600">{stats.enabled}</p>
        </div>
        <div className="card px-4 py-3">
          <p className="text-xs font-medium text-slate-500">需人工审批</p>
          <p className="mt-1 text-xl font-semibold tabular-nums text-amber-600">{stats.approvals}</p>
        </div>
        <div className="card px-4 py-3">
          <p className="text-xs font-medium text-slate-500">技能分类</p>
          <p className="mt-1 text-xl font-semibold tabular-nums text-slate-900">{stats.categories}</p>
        </div>
      </div>

      <Card className="mt-4">
        <CardHeader
          title="技能注册表"
          extra={
            <span className="flex items-center gap-1 text-xs text-slate-400">
              <Wrench className="h-3 w-3" /> GET /skills
            </span>
          }
        />
        {loading ? (
          <Spinner label="正在加载技能注册表…" />
        ) : skills.length === 0 ? (
          <div className="p-4">
            <EmptyState title="尚无可用技能" hint="后端未发现任何 skills/*/manifest.json，请先在后端注册技能。" />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">skill_id</th>
                  <th className="th">名称</th>
                  <th className="th">版本</th>
                  <th className="th">分类</th>
                  <th className="th">执行模式</th>
                  <th className="th">风险</th>
                  <th className="th">审批</th>
                  <th className="th">权限</th>
                  <th className="th">状态</th>
                  <th className="th text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {skills.map((skill) => {
                  const busy = busyId === skill.skill_id;
                  return (
                    <tr key={skill.skill_id} className="hover:bg-slate-50/60">
                      <td className="td font-mono text-xs">{skill.skill_id}</td>
                      <td className="td max-w-[16rem]">
                        <p className="truncate font-medium text-slate-800" title={skill.name}>
                          {skill.name}
                        </p>
                        <p className="mt-0.5 line-clamp-1 text-[11px] text-slate-400" title={skill.description}>
                          {skill.description}
                        </p>
                      </td>
                      <td className="td font-mono text-xs">{skill.version}</td>
                      <td className="td text-xs">{skill.category}</td>
                      <td className="td">
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">
                          {skill.execution_mode}
                        </span>
                      </td>
                      <td className="td">
                        <Badge value={skill.risk_level} />
                      </td>
                      <td className="td text-xs">
                        {skill.requires_human_approval ? (
                          <span className="flex items-center gap-1 text-amber-600">
                            <ShieldAlert className="h-3.5 w-3.5" /> 需审批
                          </span>
                        ) : (
                          <span className="text-slate-400">免审批</span>
                        )}
                      </td>
                      <td className="td font-mono text-xs">{skill.permission_level}</td>
                      <td className="td">
                        <button
                          onClick={() => void toggleSkill(skill)}
                          disabled={!canWrite || busy}
                          title={canWrite ? "启停该技能" : "仅企业管理员 / 运营可变更技能启停状态"}
                          className={cn(
                            "inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs font-medium",
                            skill.is_enabled
                              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                              : "border-slate-200 bg-slate-100 text-slate-500",
                            (!canWrite || busy) && "cursor-not-allowed opacity-60",
                          )}
                        >
                          {skill.is_enabled ? <ToggleRight className="h-3.5 w-3.5" /> : <ToggleLeft className="h-3.5 w-3.5" />}
                          {busy ? "提交中…" : skill.is_enabled ? "已启用" : "已停用"}
                        </button>
                      </td>
                      <td className="td text-right">
                        <div className="flex justify-end gap-1.5">
                          <Button
                            variant="secondary"
                            onClick={() => openTest(skill)}
                            disabled={!canWrite}
                            title={canWrite ? "运行该技能的单元测试用例" : "仅管理员 / 审核员 / 运营可运行单测"}
                            className="px-2 py-1 text-xs"
                          >
                            <FlaskConical className="h-3 w-3" /> 单测
                          </Button>
                          <Button
                            variant="secondary"
                            onClick={() => openExecute(skill)}
                            disabled={!canWrite || !skill.is_enabled}
                            title={
                              !canWrite
                                ? "仅管理员 / 审核员 / 运营可执行技能"
                                : skill.is_enabled
                                  ? "使用自定义 JSON 输入执行技能"
                                  : "技能已停用，执行会被后端拒绝"
                            }
                            className="px-2 py-1 text-xs"
                          >
                            <PlayCircle className="h-3 w-3" /> 执行
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {!canWrite ? (
          <div className="border-t border-slate-100 px-5 py-2 text-xs text-amber-600">
            当前角色为只读，技能启停 / 单测 / 执行按钮已禁用（后端同样会返回 403）。
          </div>
        ) : null}
      </Card>

      <Card className="mt-4">
        <CardHeader
          title="最近执行日志"
          extra={
            <div className="flex items-center gap-2">
              <span className="text-xs text-slate-400">GET /skills/logs · 最近 100 条</span>
              <button onClick={() => void loadLogs()} className="flex items-center gap-1 text-xs text-brand-600 hover:underline">
                <RefreshCw className="h-3 w-3" /> 刷新
              </button>
            </div>
          }
        />
        {logsLoading ? (
          <Spinner label="正在加载执行日志…" />
        ) : logsError ? (
          <div className="p-4">
            <ErrorBanner message={logsError} />
          </div>
        ) : logs.length === 0 ? (
          <div className="p-4">
            <EmptyState title="暂无执行日志" hint="执行任意技能或跑一次单测后，日志会出现在这里。" />
          </div>
        ) : (
          <div className="max-h-[26rem] overflow-auto">
            <table className="min-w-full">
              <thead className="sticky top-0 bg-slate-50">
                <tr>
                  <th className="th">时间</th>
                  <th className="th">skill_id</th>
                  <th className="th">版本</th>
                  <th className="th">调用方</th>
                  <th className="th">状态</th>
                  <th className="th text-right">耗时</th>
                  <th className="th">错误</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {logs.map((row) => (
                  <tr key={row.id}>
                    <td className="td whitespace-nowrap text-xs text-slate-500" title={datetime(row.created_at)}>
                      {relativeTime(row.created_at)}
                    </td>
                    <td className="td font-mono text-xs">{row.skill_id}</td>
                    <td className="td font-mono text-xs">{row.skill_version}</td>
                    <td className="td text-xs">{row.agent_name}</td>
                    <td className="td">
                      <Badge value={row.status} />
                    </td>
                    <td className="td text-right text-xs tabular-nums">{duration(row.duration_ms)}</td>
                    <td className="td max-w-[18rem] text-xs text-rose-600">
                      {row.error_message ? <span className="line-clamp-2 break-words">{row.error_message}</span> : <span className="text-slate-300">—</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {/* -------------------------------------------------- test modal */}
      <Modal
        open={testSkill !== null}
        title={`技能单测 · ${testSkill?.skill_id ?? ""}`}
        onClose={() => setTestSkill(null)}
        wide
        footer={
          <>
            <Button variant="secondary" onClick={() => setTestSkill(null)}>
              关闭
            </Button>
            <Button onClick={() => void runTest()} loading={testLoading}>
              <FlaskConical className="h-3.5 w-3.5" /> 开始单测
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-600">
            <span>
              {testSkill?.name} · {testSkill?.execution_mode} · 用例数 {testSkill?.test_case_count ?? 0}
            </span>
            <label className="flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={includeLive}
                onChange={(e) => setIncludeLive(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-slate-300"
              />
              包含 live_llm 用例
            </label>
          </div>

          {testError ? <ErrorBanner message={testError} /> : null}

          {testLoading ? (
            <Spinner label="正在执行单测…" />
          ) : testResults === null ? (
            <EmptyState title="尚未运行" hint="点击「开始单测」调用 POST /skills/{skill_id}/test，逐用例返回真实结果。" />
          ) : testResults.length === 0 ? (
            <EmptyState title="该技能未定义测试用例" hint="后端未找到 skills/<id>/tests/cases.json。" />
          ) : (
            <div className="space-y-2">
              <div className="flex items-center gap-2 text-xs text-slate-500">
                <ListChecks className="h-3.5 w-3.5" /> 共 {testResults.length} 个用例，
                通过 {testResults.filter((r) => r.status === "passed").length} 个
              </div>
              {testResults.map((result, index) => (
                <details key={`${result.name}-${index}`} className="rounded-lg border border-slate-200 px-3 py-2">
                  <summary className="flex cursor-pointer items-center gap-2 text-sm">
                    <span className="font-mono text-xs text-slate-500">#{index + 1}</span>
                    <span className="font-medium text-slate-800">{result.name}</span>
                    <Badge value={result.status} />
                    <span className="ml-auto max-w-[45%] truncate text-xs text-slate-500">{caseDetail(result)}</span>
                  </summary>
                  <div className="mt-2 space-y-2">
                    <p className="text-xs text-slate-600">{caseDetail(result)}</p>
                    {result.output ? (
                      <pre className="max-h-56 overflow-auto rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
                        {pretty(result.output)}
                      </pre>
                    ) : null}
                  </div>
                </details>
              ))}
            </div>
          )}
        </div>
      </Modal>

      {/* -------------------------------------------------- execute modal */}
      <Modal
        open={exec !== null}
        title={`执行技能 · ${exec?.skill.skill_id ?? ""}`}
        onClose={() => setExec(null)}
        wide
        footer={
          <>
            <Button variant="secondary" onClick={() => setExec(null)}>
              关闭
            </Button>
            <Button onClick={() => void submitExecute()} loading={exec?.running}>
              <PlayCircle className="h-3.5 w-3.5" /> 提交执行
            </Button>
          </>
        }
      >
        {exec ? (
          <div className="space-y-3">
            <div className="rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-600">
              {exec.skill.name} · {exec.skill.execution_mode} · 权限 {exec.skill.permission_level} · 风险{" "}
              {exec.skill.risk_level}
              {exec.skill.requires_human_approval ? " · 需人工审批" : ""}
            </div>

            <Field
              label="input（JSON 对象）"
              hint="模板由该技能的 input_schema 生成（含 defaults / required），可直接编辑后提交。"
            >
              <textarea
                value={exec.text}
                onChange={(e) => setExec({ ...exec, text: e.target.value })}
                spellCheck={false}
                className="input min-h-[180px] font-mono text-xs"
              />
            </Field>

            {exec.error ? <ErrorBanner message={exec.error} /> : null}

            {exec.running ? <Spinner label="正在执行技能…" /> : null}

            {exec.output ? (
              <div>
                <p className="mb-1 text-xs font-medium text-slate-500">真实 output</p>
                <pre className="max-h-72 overflow-auto rounded-lg bg-emerald-50 p-3 text-xs text-emerald-900">
                  {pretty(exec.output)}
                </pre>
              </div>
            ) : null}

            <details className="rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-600">
              <summary className="cursor-pointer text-slate-700">查看 input_schema</summary>
              <pre className="mt-2 max-h-56 overflow-auto rounded bg-slate-50 p-2 text-[11px]">
                {pretty(exec.skill.input_schema ?? {})}
              </pre>
            </details>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
