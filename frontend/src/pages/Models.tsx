import { useCallback, useEffect, useState } from "react";
import { Cable, PlugZap, Plus, RefreshCw, ShieldCheck, Zap } from "lucide-react";
import { api } from "../lib/api";
import type {
  ActivateModelResponse,
  AdapterStatusRow,
  ModelConfigRow,
  ModelTestResult,
  UpsertModelConfigRequest,
  UpsertModelConfigResponse,
} from "../lib/types";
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
  Modal,
  PageHeader,
  Select,
  Spinner,
  cn,
  useAsyncAction,
} from "../components/ui";

const PROVIDERS = ["openai", "deepseek", "openai_compatible", "ollama", "gemini"];

const ACTIVE_MODES: { value: "chat" | "embedding" | "both"; label: string }[] = [
  { value: "chat", label: "设为对话模型" },
  { value: "embedding", label: "设为向量模型" },
  { value: "both", label: "对话 + 向量" },
];

/** GET /models → last_test_status 真实取值，不可把未测试误标成“失败”。 */
const TEST_STATUS_LABEL: Record<string, string> = {
  connected: "上次测试成功",
  failed: "上次测试失败",
  unconfigured: "未测试（缺少密钥）",
  configured_local: "本地运行时已配置",
};

/** GET /adapters → mode 真实取值。 */
const ADAPTER_MODE_LABEL: Record<string, string> = {
  simulated: "模拟数据源",
  file_adapter: "本地文件适配器",
  live_connected: "实时 API 已连接",
  unconfigured: "未配置 NOT_CONFIGURED",
};

export function ModelsPage() {
  const { me } = useAuth();
  // Backend: POST /models/configs + PUT /models/active → require_roles("admin")
  const isAdmin = me?.role === "admin";
  // Backend: POST /models/configs/{id}/test → require_roles("admin", "operator")
  const canTest = me?.role === "admin" || me?.role === "operator";

  const { run, busy, error, clearError } = useAsyncAction();

  const [configs, setConfigs] = useState<ModelConfigRow[]>([]);
  const [adapters, setAdapters] = useState<AdapterStatusRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const [modalOpen, setModalOpen] = useState(false);
  const [editTarget, setEditTarget] = useState<ModelConfigRow | null>(null);
  const [form, setForm] = useState<UpsertModelConfigRequest>({
    provider: "openai",
    display_name: "OpenAI",
    model_name: "gpt-4o-mini",
    embedding_model: "text-embedding-3-small",
    base_url: "",
    api_key: "",
  });

  const [testResults, setTestResults] = useState<Record<string, ModelTestResult>>({});

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const [cfgRes, adRes] = await Promise.all([
        api.get<ModelConfigRow[]>("/models"),
        api.get<AdapterStatusRow[]>("/adapters"),
      ]);
      setConfigs(cfgRes);
      setAdapters(adRes);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  function openCreate() {
    setEditTarget(null);
    setForm({
      provider: "openai",
      display_name: "OpenAI",
      model_name: "gpt-4o-mini",
      embedding_model: "text-embedding-3-small",
      base_url: "",
      api_key: "",
    });
    setModalOpen(true);
  }

  function openEdit(cfg: ModelConfigRow) {
    setEditTarget(cfg);
    setForm({
      provider: cfg.provider,
      display_name: cfg.display_name,
      model_name: cfg.model_name,
      embedding_model: cfg.embedding_model,
      base_url: cfg.base_url,
      api_key: "",
    });
    setModalOpen(true);
  }

  async function submitConfig() {
    await api.post<UpsertModelConfigResponse>("/models/configs", form);
    setModalOpen(false);
    await load();
  }

  async function testConfig(cfg: ModelConfigRow) {
    const res = await api.post<ModelTestResult>(`/models/configs/${cfg.id}/test`);
    setTestResults((prev) => ({ ...prev, [cfg.id]: res }));
    await load();
  }

  async function activate(cfg: ModelConfigRow, mode: "chat" | "embedding" | "both") {
    await api.put<ActivateModelResponse>("/models/active", { config_id: cfg.id, mode });
    await load();
  }

  const unconfiguredCount = adapters.filter((a) => !a.is_configured).length;

  return (
    <div>
      <PageHeader
        title="模型及 API 配置"
        description="统一 LLM 网关配置：密钥由后端加密存储且仅返回掩码；连通性测试为真实探测，失败即展示后端返回的原始错误，绝不伪装成功"
        actions={
          <>
            <Button variant="secondary" onClick={() => void load()} loading={loading}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新
            </Button>
            <Button onClick={openCreate} disabled={!isAdmin}>
              <Plus className="h-3.5 w-3.5" /> 新增 / 更新配置
            </Button>
          </>
        }
      />

      {!isAdmin ? (
        <div className="mb-4 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
          当前角色「{me?.role ?? "—"}」：新增/更新配置与切换激活模型需要 admin 权限；
          连通性测试需要 admin / operator。页面其余信息为只读。
        </div>
      ) : null}
      <ErrorBanner message={loadError} onClose={() => setLoadError("")} />
      <ErrorBanner message={error} onClose={clearError} />

      <Card className="mb-4">
        <CardHeader
          title={`模型提供商配置（${configs.length}）`}
          extra={<span className="text-xs text-slate-400">GET /models</span>}
        />
        {loading ? (
          <Spinner />
        ) : configs.length === 0 ? (
          <CardBody>
            <EmptyState
              title="尚未配置任何模型"
              hint="点击「新增 / 更新配置」写入 provider / model_name / base_url / api_key，密钥由后端加密存储并以掩码形式返回。"
            />
          </CardBody>
        ) : (
          <div className="divide-y divide-slate-100">
            {configs.map((c) => (
              <div key={c.id} className="px-5 py-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-slate-800">{c.display_name}</span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">{c.provider}</span>
                      {c.is_active_chat ? <Badge value="passed" label="对话模型（激活）" /> : null}
                      {c.is_active_embedding ? <Badge value="passed" label="向量模型（激活）" /> : null}
                      {c.last_test_status ? (
                        <Badge
                          value={c.last_test_status === "connected" ? "passed" : c.last_test_status === "failed" ? "failed" : c.last_test_status}
                          label={TEST_STATUS_LABEL[c.last_test_status] ?? c.last_test_status}
                        />
                      ) : null}
                    </div>
                    <div className="mt-1 grid gap-x-6 gap-y-0.5 text-xs text-slate-500 sm:grid-cols-2">
                      <p>
                        对话模型：<span className="font-mono text-slate-700">{c.model_name || "—"}</span>
                      </p>
                      <p>
                        向量模型：<span className="font-mono text-slate-700">{c.embedding_model || "—"}</span>
                      </p>
                      <p>
                        base_url：<span className="font-mono text-slate-700">{c.base_url || "（默认）"}</span>
                      </p>
                      <p>
                        API Key：
                        <span className="font-mono text-slate-700">{c.has_api_key ? c.api_key_masked || "已保存（掩码不可用）" : "未设置"}</span>
                      </p>
                    </div>
                    {c.last_test_message ? (
                      <p className="mt-1 max-w-3xl break-words text-xs text-slate-500">
                        上次测试返回：<span className="text-slate-700">{c.last_test_message}</span>
                      </p>
                    ) : null}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      variant="secondary"
                      className="px-2 py-1 text-xs"
                      loading={busy === `test-${c.id}`}
                      disabled={!canTest}
                      onClick={() => run(`test-${c.id}`, () => testConfig(c), "连通性测试已完成")}
                    >
                      <PlugZap className="h-3 w-3" /> 连通性测试
                    </Button>
                    <Button
                      variant="secondary"
                      className="px-2 py-1 text-xs"
                      disabled={!isAdmin}
                      onClick={() => openEdit(c)}
                    >
                      编辑
                    </Button>
                    {ACTIVE_MODES.map((m) => (
                      <Button
                        key={m.value}
                        variant="secondary"
                        className="px-2 py-1 text-xs"
                        loading={busy === `act-${c.id}-${m.value}`}
                        disabled={!isAdmin}
                        onClick={() => run(`act-${c.id}-${m.value}`, () => activate(c, m.value), `已切换：${m.label}`)}
                      >
                        <Zap className="h-3 w-3" /> {m.label}
                      </Button>
                    ))}
                  </div>
                </div>

                {testResults[c.id] ? <TestResultBlock result={testResults[c.id]} /> : null}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card>
        <CardHeader
          title={`电商平台适配器状态（${adapters.length}）`}
          extra={
            <span className={cn("text-xs", unconfiguredCount > 0 ? "text-amber-600" : "text-slate-400")}>
              {unconfiguredCount} 个未配置 · GET /adapters
            </span>
          }
        />
        {loading ? (
          <Spinner />
        ) : adapters.length === 0 ? (
          <CardBody>
            <EmptyState title="无适配器信息" hint="后端未返回任何 adapter status。" />
          </CardBody>
        ) : (
          <CardBody className="grid gap-3 sm:grid-cols-2">
            {adapters.map((a) => (
              <div
                key={a.provider_id}
                className={cn(
                  "rounded-lg border p-3",
                  a.is_configured ? "border-slate-200 bg-white" : "border-amber-200 bg-amber-50/60",
                )}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-medium text-slate-800">{a.display_name}</span>
                  <Badge
                    value={a.is_configured ? a.mode : "not_configured"}
                    label={a.is_configured ? (ADAPTER_MODE_LABEL[a.mode] ?? a.mode) : "未配置 NOT_CONFIGURED"}
                  />
                </div>
                <p className="mt-1 font-mono text-[11px] text-slate-400">{a.provider_id}</p>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                  <span className="inline-flex items-center gap-1">
                    <Cable className="h-3 w-3" /> mode: {a.mode}
                  </span>
                  <span>is_live_api: {String(a.is_live_api)}</span>
                  <span>is_configured: {String(a.is_configured)}</span>
                </div>
                {a.message ? <p className="mt-1 break-words text-xs text-slate-600">{a.message}</p> : null}
                {a.capabilities.length > 0 ? (
                  <p className="mt-1 text-[11px] text-slate-500">能力：{a.capabilities.join(" / ")}</p>
                ) : null}
                {a.required_credentials.length > 0 ? (
                  <p className="mt-1 text-[11px] text-slate-500">需要凭证：{a.required_credentials.join(" / ")}</p>
                ) : null}
              </div>
            ))}
          </CardBody>
        )}
      </Card>

      <p className="mt-3 px-1 text-xs text-slate-400">
        <ShieldCheck className="mr-1 inline h-3 w-3" />
        接口不返回明文密钥：列表只提供 has_api_key 与 api_key_masked；更新时 api_key 留空表示保留原密钥。
      </p>

      <Modal
        open={modalOpen}
        title={editTarget ? `更新配置 · ${editTarget.provider}` : "新增 / 更新模型配置"}
        onClose={() => setModalOpen(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setModalOpen(false)}>
              取消
            </Button>
            <Button
              loading={busy === "upsert"}
              disabled={!form.provider.trim() || !form.model_name.trim()}
              onClick={() => run("upsert", submitConfig, "模型配置已保存")}
            >
              保存配置
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="provider" hint="后端按 (tenant_id, provider) 做 upsert：同 provider 再次提交即为更新。">
            <Select value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value })}>
              {PROVIDERS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="display_name">
            <Input value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
          </Field>
          <Field label="model_name（对话模型）">
            <Input value={form.model_name} onChange={(e) => setForm({ ...form, model_name: e.target.value })} />
          </Field>
          <Field label="embedding_model（向量模型，可选）">
            <Input value={form.embedding_model} onChange={(e) => setForm({ ...form, embedding_model: e.target.value })} />
          </Field>
          <Field label="base_url" hint="ollama 或 OpenAI 兼容第三方网关需要填写，例如 http://localhost:11434 / https://api.deepseek.com/v1">
            <Input value={form.base_url} onChange={(e) => setForm({ ...form, base_url: e.target.value })} />
          </Field>
          <Field
            label="api_key（可选）"
            hint={editTarget ? "留空表示不修改已保存的密钥；填入新值才会覆盖。" : "留空则保存为未配置密钥，连通性测试会失败并返回真实错误。"}
          >
            <Input
              type="password"
              value={form.api_key}
              onChange={(e) => setForm({ ...form, api_key: e.target.value })}
              placeholder={editTarget?.has_api_key ? "已保存密钥，留空则不修改" : "sk-..."}
              autoComplete="new-password"
            />
          </Field>
        </div>
      </Modal>
    </div>
  );
}

function TestResultBlock({ result }: { result: ModelTestResult }) {
  const ok = result.ok === true;
  return (
    <div
      className={cn(
        "mt-2 rounded-lg border px-3 py-2 text-xs",
        ok ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-rose-200 bg-rose-50 text-rose-800",
      )}
    >
      <p className="font-medium">
        连通性测试：{ok ? "成功" : "失败"}
        {result.provider ? ` · ${result.provider}` : ""}
        {result.model ? ` / ${result.model}` : ""}
        {typeof result.latency_ms === "number" ? ` · ${result.latency_ms} ms` : ""}
        {typeof result.embedding_ok === "boolean" ? ` · embedding_ok=${String(result.embedding_ok)}` : ""}
      </p>
      {result.sample_reply ? <p className="mt-1 break-words">响应样本：{result.sample_reply}</p> : null}
      {result.error ? <p className="mt-1 break-words font-mono">error: {result.error}</p> : null}
    </div>
  );
}
