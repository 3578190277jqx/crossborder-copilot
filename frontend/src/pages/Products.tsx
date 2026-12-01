import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Download, FileUp, Play, PlugZap, RefreshCw, Search, Send, UploadCloud } from "lucide-react";
import { api, download } from "../lib/api";
import type {
  ChannelProbeResult,
  ImportResult,
  ListingExportRow,
  Product,
  PublishChannelStatus,
  PublishResult,
  WorkflowTriggerResponse,
} from "../lib/types";
import { datetime, money, num, statusLabel } from "../lib/format";
import { canWrite } from "../lib/rbac";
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
  Textarea,
  useAsyncAction,
  useToast,
} from "../components/ui";

const PUBLISH_LABEL: Record<string, string> = {
  delivered: "平台已确认接收",
  not_configured: "未配置（未发送任何请求）",
  rejected: "平台校验未通过（未发送）",
  failed: "未确认执行结果",
  exported_file_only: "仅本地文件产物",
};

// The backend records a platform's explicit business rejection under `failed` as well, and the
// two need different operator actions: a rejection means fix the listing, an unconfirmed
// response means check the seller console. Tell them apart by the reason the backend stored.
function publishLabel(status: string, errorMessage?: string): string | undefined {
  if (status === "failed" && (errorMessage ?? "").includes("业务状态为拒绝")) {
    return "平台已拒绝（未上架）";
  }
  return PUBLISH_LABEL[status];
}

const VERDICT_LABEL: Record<string, string> = {
  ok: "凭据可用",
  not_configured: "未配置",
  unauthorized: "401 token 无效/过期",
  forbidden: "403 权限不足",
  not_found: "404 域名或版本不对",
  http_error: "平台返回异常状态",
  unreachable: "网络不可达",
  unsupported: "无法探测",
};

function verdictTone(verdict: string): string {
  if (verdict === "ok") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (verdict === "not_configured" || verdict === "unsupported") return "border-slate-200 bg-slate-50 text-slate-600";
  return "border-rose-200 bg-rose-50 text-rose-800";
}

const SAMPLE_IMPORT = JSON.stringify(
  [
    {
      sku: "CB-NEW-010",
      source_title: "不锈钢真空保温杯 500ml 商务办公",
      source_description: "24 小时保温，304 不锈钢内胆，防漏盖。",
      category: "Kitchen",
      brand: "AeroBrew",
      cost_amount: 6.8,
      base_price: 24.99,
      currency: "USD",
      weight_kg: 0.42,
      stock_qty: 120,
      target_platform: "shopify",
      target_languages: ["en", "de", "ja"],
    },
  ],
  null,
  2,
);

export function ProductsPage() {
  const { me } = useAuth();
  const editable = canWrite(me);
  const { run, busy, error, clearError } = useAsyncAction();

  const [rows, setRows] = useState<Product[]>([]);
  const [loading, setLoading] = useState(true);
  const [keyword, setKeyword] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  const [importOpen, setImportOpen] = useState(false);
  const [importText, setImportText] = useState(SAMPLE_IMPORT);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importResult, setImportResult] = useState<ImportResult | null>(null);

  const [detail, setDetail] = useState<Record<string, unknown> | null>(null);
  const [detailTitle, setDetailTitle] = useState("");

  // ---- marketplace publish ----
  const toast = useToast();
  const [channels, setChannels] = useState<PublishChannelStatus[]>([]);
  const [publishFor, setPublishFor] = useState<Product | null>(null);
  const [publishChannel, setPublishChannel] = useState("csv_file");
  const [publishResult, setPublishResult] = useState<PublishResult | null>(null);
  const [publishExports, setPublishExports] = useState<ListingExportRow[]>([]);
  const [publishBusy, setPublishBusy] = useState(false);
  const [publishError, setPublishError] = useState("");

  // ---- channel connectivity probes ----
  const [probeBusy, setProbeBusy] = useState("");
  const [probeResults, setProbeResults] = useState<Record<string, ChannelProbeResult>>({});

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.get<Product[]>("/products", {
        status: statusFilter || undefined,
      });
      setRows(data);
    } catch (err) {
      setKeyword("");
      throw err;
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    load().catch(() => setLoading(false));
    api
      .get<PublishChannelStatus[]>("/products/publish/channels")
      .then(setChannels)
      .catch(() => setChannels([]));
  }, [load]);

  const filtered = rows.filter((p) => {
    if (!keyword.trim()) return true;
    const k = keyword.trim().toLowerCase();
    return (
      p.sku.toLowerCase().includes(k) ||
      (p.source_title ?? "").toLowerCase().includes(k) ||
      (p.brand ?? "").toLowerCase().includes(k)
    );
  });

  async function submitImportFromJson() {
    let products: unknown;
    try {
      products = JSON.parse(importText);
    } catch (err) {
      throw new Error(`JSON 解析失败：${(err as Error).message}`);
    }
    if (!Array.isArray(products)) throw new Error("导入内容必须是商品数组（JSON array）");
    const res = await api.post<ImportResult>("/products/import", {
      shop_id: me?.shops?.[0]?.id ?? null,
      data_origin: "manual_import",
      items: products,
    });
    setImportResult(res);
    await load();
  }

  async function submitImportFromFile() {
    if (!importFile) throw new Error("请选择 CSV / Excel 文件");
    const form = new FormData();
    form.append("file", importFile);
    if (me?.shops?.[0]?.id) form.append("shop_id", me.shops[0].id);
    const res = await api.upload<ImportResult>("/products/import-file", form);
    setImportResult(res);
    await load();
  }

  async function runListingWorkflow(product: Product) {
    const res = await api.post<WorkflowTriggerResponse>(`/products/${product.id}/listing-workflow`);
    const approvalId = (res.output?.approval_id as string | undefined) ?? "";
    await load();
    if (res.status === "waiting_approval") {
      toast.push(
        "info",
        `工作流已生成文案并进入人工审批（run ${res.workflow_run_id.slice(0, 8)}…，approval ${approvalId.slice(0, 8)}…），请前往「人工审批」放行。`,
      );
    } else {
      toast.push("success", `工作流 A 已完成（status=${res.status}）`);
    }
  }

  async function exportProduct(product: Product) {
    const res = await api.post<{ export_id: string; export_format: string; delivery_status: string }>(
      `/products/${product.id}/export`,
      { export_format: "csv" },
    );
    await download(`/products/exports/${res.export_id}/download`, `${product.sku}.${res.export_format}`);
    await load();
  }

  async function openDetail(product: Product) {
    const res = await api.get<Record<string, unknown>>(`/products/${product.id}`);
    setDetail(res);
    setDetailTitle(`${product.sku} · ${product.source_title}`);
  }

  async function loadPublishExports(productId: string) {
    try {
      setPublishExports(await api.get<ListingExportRow[]>(`/products/${productId}/exports`));
    } catch {
      setPublishExports([]);
    }
  }

  async function testChannel(channel: string) {
    setProbeBusy(channel);
    try {
      const res = await api.post<ChannelProbeResult>(`/products/publish/channels/${channel}/test`);
      setProbeResults((prev) => ({ ...prev, [channel]: res }));
      if (res.verdict === "ok") {
        toast.push("success", `${channel} 探测成功：HTTP ${res.http_status ?? "2xx"}`);
      } else if (res.verdict !== "not_configured" && res.verdict !== "unsupported") {
        toast.push("error", `${channel} 探测失败：${res.detail.slice(0, 90)}`);
      }
    } catch (err) {
      toast.push("error", err instanceof Error ? err.message : String(err));
    } finally {
      setProbeBusy("");
    }
  }

  async function openPublish(product: Product) {
    setPublishFor(product);
    setPublishChannel("csv_file");
    setPublishResult(null);
    setPublishError("");
    await loadPublishExports(product.id);
  }

  async function doPublish(dryRun: boolean) {
    if (!publishFor) return;
    setPublishBusy(true);
    setPublishError("");
    try {
      const res = await api.post<PublishResult>(`/products/${publishFor.id}/publish`, {
        channel: publishChannel,
        dry_run: dryRun,
        force: false,
      });
      setPublishResult(res);
      if (dryRun) return;
      const status = res.publish?.delivery_status ?? "";
      const label = publishLabel(status, res.publish?.error_message) ?? status;
      if (status === "delivered") {
        toast.push("success", `已推送到 ${publishChannel}：${label}`);
      } else if (status === "exported_file_only") {
        toast.push("success", `已生成上架文件：${label}`);
      } else {
        // A refused publish is a real outcome, not an error dialog to dismiss.
        toast.push("error", `${publishChannel} 未上架：${label}${res.publish?.error_message ? ` — ${res.publish.error_message.slice(0, 80)}` : ""}`);
      }
      await loadPublishExports(publishFor.id);
      await load();
    } catch (err) {
      setPublishError(err instanceof Error ? err.message : String(err));
    } finally {
      setPublishBusy(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="商品管理"
        description="商品导入 → 校验 → AI 文案 → 多语言 → 合规检查 → 人工审批 → 导出上架包（工作流 A）"
        actions={
          <>
            <Button variant="secondary" onClick={() => load()} loading={loading}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新
            </Button>
            <Button onClick={() => setImportOpen(true)} disabled={!editable}>
              <FileUp className="h-3.5 w-3.5" /> 导入商品
            </Button>
          </>
        }
      />

      {!editable ? (
        <div className="mb-4 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
          当前角色为「{me?.role}」，仅可查看商品；导入与工作流触发需要 write 权限。
        </div>
      ) : null}
      <ErrorBanner message={error} onClose={clearError} />

      <Card>
        <CardHeader
          title={`商品草稿（${filtered.length} / ${rows.length}）`}
          extra={
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                <input
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  placeholder="搜索 SKU / 标题 / 品牌"
                  className="input w-56 pl-7"
                />
              </div>
              <Select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="w-36">
                <option value="">全部状态</option>
                <option value="imported">已导入</option>
                <option value="waiting_approval">待审批</option>
                <option value="approved">已批准</option>
                <option value="rejected">已驳回</option>
                <option value="exported">已导出</option>
              </Select>
            </div>
          }
        />
        {loading ? (
          <Spinner />
        ) : filtered.length === 0 ? (
          <CardBody>
            <EmptyState
              title="暂无商品"
              hint="通过「导入商品」粘贴 JSON 数组，或上传 CSV/Excel 触发导入与确定性校验。"
            />
          </CardBody>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">SKU</th>
                  <th className="th">源标题</th>
                  <th className="th">类目 / 品牌</th>
                  <th className="th text-right">成本</th>
                  <th className="th text-right">售价</th>
                  <th className="th text-right">库存</th>
                  <th className="th">语言</th>
                  <th className="th">状态</th>
                  <th className="th">合规</th>
                  <th className="th">数据来源</th>
                  <th className="th">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtered.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50/60">
                    <td className="td whitespace-nowrap font-mono text-xs">{p.sku}</td>
                    <td className="td max-w-[18rem]">
                      <button className="text-left hover:text-brand-700 hover:underline" onClick={() => openDetail(p)}>
                        {p.source_title}
                      </button>
                    </td>
                    <td className="td text-xs text-slate-500">
                      {p.category}
                      {p.brand ? ` · ${p.brand}` : ""}
                    </td>
                    <td className="td text-right tabular-nums">{money(p.cost_amount, p.currency)}</td>
                    <td className="td text-right tabular-nums">{money(p.base_price, p.currency)}</td>
                    <td className="td text-right tabular-nums">{num(p.stock_qty)}</td>
                    <td className="td text-xs">
                      {(p.target_languages ?? []).join(" / ") || "—"}
                      {p.generated_languages?.length ? (
                        <span className="ml-1 text-emerald-600">✓{p.generated_languages.length}</span>
                      ) : null}
                    </td>
                    <td className="td">
                      <Badge value={p.status} />
                    </td>
                    <td className="td">
                      <Badge value={p.compliance_status} />
                      {p.compliance_issues?.length ? (
                        <span className="ml-1 text-xs text-rose-600">{p.compliance_issues.length} 项</span>
                      ) : null}
                    </td>
                    <td className="td">
                      <Badge value={p.data_origin} />
                    </td>
                    <td className="td">
                      <div className="flex flex-wrap gap-1">
                        <Button
                          variant="secondary"
                          className="px-2 py-1 text-xs"
                          disabled={!editable}
                          loading={busy === `wf-${p.id}`}
                          onClick={() => run(`wf-${p.id}`, () => runListingWorkflow(p))}
                        >
                          <Play className="h-3 w-3" /> 跑工作流 A
                        </Button>
                        <Button
                          variant="secondary"
                          className="px-2 py-1 text-xs"
                          disabled={!editable || !["approved", "exported"].includes(p.status)}
                          title={
                            !["approved", "exported"].includes(p.status)
                              ? "仅已批准商品可上架"
                              : "选择渠道推送到平台"
                          }
                          onClick={() => void openPublish(p)}
                        >
                          <UploadCloud className="h-3 w-3" /> 上架
                        </Button>
                        <Button
                          variant="secondary"
                          className="px-2 py-1 text-xs"
                          disabled={!editable || !["approved", "exported"].includes(p.status)}
                          title={
                            !["approved", "exported"].includes(p.status)
                              ? "仅已批准商品可导出上架包"
                              : "导出 CSV 上架包"
                          }
                          loading={busy === `ex-${p.id}`}
                          onClick={() => run(`ex-${p.id}`, () => exportProduct(p), "上架包已导出")}
                        >
                          <Download className="h-3 w-3" /> 导出
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card className="mt-4">
        <CardHeader
          title="上架渠道（后端真实凭据状态）"
          extra={<span className="text-xs text-slate-500">GET /products/publish/channels</span>}
        />
        <CardBody>
          <ul className="grid gap-2 sm:grid-cols-2">
            {channels.map((c) => {
              const probe = probeResults[c.channel];
              return (
                <li
                  key={c.channel}
                  className={
                    probe
                      ? `rounded-lg border px-3 py-2 text-xs ${verdictTone(probe.verdict)}`
                      : c.configured
                        ? "rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
                        : "rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800"
                  }
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">{c.label}</span>
                    <span className="font-mono text-[11px] text-slate-500">{c.channel}</span>
                  </div>
                  <p className="mt-1">{probe ? probe.detail : c.note}</p>
                  {probe?.probe_url ? (
                    <p className="mt-1 break-all font-mono text-[11px] opacity-80">
                      {probe.sent ? "已发送 " : "未发送 "}
                      {probe.probe_url}
                    </p>
                  ) : null}
                  {probe?.verdict && probe.verdict !== "not_configured" ? (
                    <p className="mt-1 font-medium">
                      {VERDICT_LABEL[probe.verdict] ?? probe.verdict}
                      {probe.http_status ? ` · HTTP ${probe.http_status}` : ""}
                    </p>
                  ) : null}
                  <Button
                    variant="secondary"
                    className="mt-2 px-2 py-1 text-xs"
                    loading={probeBusy === c.channel}
                    disabled={c.channel === "csv_file" || !["admin", "operator"].includes(me?.role ?? "")}
                    title={
                      c.channel === "csv_file"
                        ? "本地文件渠道不涉及网络连通性"
                        : !["admin", "operator"].includes(me?.role ?? "")
                          ? "仅 admin / operator 可执行连通性探测"
                          : "发一次只读请求验证凭据"
                    }
                    onClick={() => void testChannel(c.channel)}
                  >
                    <PlugZap className="h-3 w-3" /> 测试连接
                  </Button>
                </li>
              );
            })}
            {channels.length === 0 ? (
              <li className="text-xs text-slate-500">渠道状态接口未返回数据。</li>
            ) : null}
          </ul>
          <p className="mt-3 text-xs text-slate-500">
            探测只发一次只读 GET（shop.json / marketplaceParticipations / inventory_item），不会改动店铺数据；未配置渠道一个请求都不发。
          </p>
        </CardBody>
      </Card>

      <Card className="mt-4">
        <CardHeader
          title="工作流 A 说明"
          extra={
            <Link to="/approvals" className="text-xs text-brand-600 hover:underline">
              前往审批中心
            </Link>
          }
        />
        <CardBody className="grid gap-3 text-xs text-slate-600 sm:grid-cols-2">
          <p>
            <span className="font-medium text-slate-800">1. 校验：</span>SKU/成本/价格/币种由确定性代码校验，不通过会被拒绝并返回原因。
          </p>
          <p>
            <span className="font-medium text-slate-800">2. 生成：</span>标题、卖点、多语言本地化由 LLM 生成，受 Schema 约束。
          </p>
          <p>
            <span className="font-medium text-slate-800">3. 审批门禁：</span>工作流执行到审批节点会暂停，状态变为 waiting_approval。
          </p>
          <p>
            <span className="font-medium text-slate-800">4. 导出：</span>仅 approved 商品可导出；未接入真实平台 API 时只产出文件包，不伪造已发布。
          </p>
        </CardBody>
      </Card>

      <Modal
        open={importOpen}
        title="导入商品"
        onClose={() => {
          setImportOpen(false);
          setImportResult(null);
        }}
        footer={
          <>
            <Button variant="secondary" onClick={() => setImportOpen(false)}>
              关闭
            </Button>
            <Button
              loading={busy === "import-json"}
              onClick={() => run("import-json", submitImportFromJson)}
            >
              提交 JSON 导入
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <div>
            <Field label="粘贴 JSON 商品数组" hint="字段与后端 ImportProductItem 一致；非法行会被后端拒绝并返回原因。">
              <Textarea value={importText} onChange={(e) => setImportText(e.target.value)} className="min-h-[180px] font-mono text-xs" />
            </Field>
          </div>
          <div className="border-t border-slate-100 pt-3">
            <Field label="或上传 CSV / Excel 文件" hint="走 /products/import-file，解析与校验由后端确定性适配器完成。">
              <Input type="file" accept=".csv,.xlsx,.xls" onChange={(e) => setImportFile(e.target.files?.[0] ?? null)} />
            </Field>
            <Button
              variant="secondary"
              className="mt-2"
              loading={busy === "import-file"}
              onClick={() => run("import-file", submitImportFromFile)}
            >
              上传并导入
            </Button>
          </div>

          {importResult ? (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
              <p className="font-medium text-slate-800">
                导入成功 {importResult.imported_count} 条，拒绝 {importResult.rejected_count} 条
              </p>
              {importResult.rejected.length > 0 ? (
                <ul className="mt-2 space-y-1 text-rose-600">
                  {importResult.rejected.map((r, idx) => (
                    <li key={idx}>
                      {r.sku ?? `第 ${idx + 1} 行`}：{r.reason ?? (r.errors ?? []).join("；")}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}
        </div>
      </Modal>

      <Modal open={detail !== null} title={detailTitle} onClose={() => setDetail(null)} wide>
        {detail ? <ProductDetail detail={detail} /> : null}
      </Modal>

      <Modal
        open={publishFor !== null}
        title={publishFor ? `上架到渠道 · ${publishFor.sku}` : "上架"}
        onClose={() => {
          if (!publishBusy) setPublishFor(null);
        }}
        wide
        footer={
          <>
            <Button variant="secondary" disabled={publishBusy} onClick={() => setPublishFor(null)}>
              关闭
            </Button>
            <Button variant="secondary" loading={publishBusy} onClick={() => void doPublish(true)}>
              预览请求（dry run）
            </Button>
            <Button loading={publishBusy} onClick={() => void doPublish(false)}>
              <Send className="h-3.5 w-3.5" /> 执行上架
            </Button>
          </>
        }
      >
        <div className="space-y-4 text-sm">
          <Field
            label="目标渠道"
            hint="预览不会写入审计。执行时若缺少凭据，系统会记录未配置。"
          >
            <Select
              value={publishChannel}
              disabled={publishBusy}
              onChange={(e) => {
                setPublishChannel(e.target.value);
                setPublishResult(null);
                setPublishError("");
              }}
            >
              {channels.map((c) => (
                <option key={c.channel} value={c.channel}>
                  {c.label}
                  {c.configured ? "" : ` — 未配置（缺 ${c.missing.join(", ")}）`}
                </option>
              ))}
            </Select>
          </Field>

          {publishError ? <ErrorBanner message={publishError} onClose={() => setPublishError("")} /> : null}

          {publishResult ? (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
              {publishResult.publish ? (
                <>
                  <p className="flex items-center gap-2 font-medium text-slate-800">
                    <Badge
                      value={publishResult.publish.delivery_status}
                      label={
                        publishLabel(publishResult.publish.delivery_status, publishResult.publish.error_message) ??
                        statusLabel(publishResult.publish.delivery_status)
                      }
                    />
                    {publishResult.publish.http_status ? (
                      <span className="font-mono">HTTP {publishResult.publish.http_status}</span>
                    ) : (
                      <span className="text-slate-500">未发出 HTTP 请求</span>
                    )}
                    {publishResult.publish.external_id ? (
                      <span className="font-mono">id={publishResult.publish.external_id}</span>
                    ) : null}
                  </p>
                  {publishResult.publish.error_message ? (
                    <p className="mt-1 text-rose-700">{publishResult.publish.error_message}</p>
                  ) : null}
                  {publishResult.skipped ? <p className="mt-1 text-amber-700">{publishResult.reason}</p> : null}
                  {publishResult.publish.download_url ? (
                    <Button
                      variant="secondary"
                      className="mt-2 px-2 py-1 text-xs"
                      onClick={() =>
                        void download(publishResult.publish!.download_url!, `${publishFor?.sku ?? "listing"}.csv`)
                      }
                    >
                      <Download className="h-3 w-3" /> 下载上架文件
                    </Button>
                  ) : null}
                </>
              ) : (
                <p className="text-slate-600">预览未发送请求，也未写入审计记录。</p>
              )}
              {publishResult.preview ? (
                <pre className="mt-2 max-h-56 overflow-auto rounded bg-white p-2 text-[11px] text-slate-700">
                  {JSON.stringify(publishResult.preview, null, 2)}
                </pre>
              ) : null}
            </div>
          ) : null}

          <div>
            <p className="mb-2 text-xs font-semibold text-slate-700">上架审计（GET /products/{`{id}`}/exports）</p>
            {publishExports.length === 0 ? (
              <EmptyState title="还没有上架记录" hint="执行一次上架后会在这里留下真实的渠道与结果。" />
            ) : (
              <ul className="space-y-1.5">
                {publishExports.map((e) => (
                  <li
                    key={e.id}
                    className={
                      e.delivery_status === "delivered"
                        ? "rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
                        : e.delivery_status === "exported_file_only"
                          ? "rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-700"
                          : "rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
                    }
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{e.channel_label}</span>
                      <Badge
                        value={e.delivery_status}
                        label={publishLabel(e.delivery_status, e.error_message) ?? statusLabel(e.delivery_status)}
                      />
                      {e.http_status ? <span className="font-mono">HTTP {e.http_status}</span> : null}
                      {e.external_id ? <span className="font-mono">id={e.external_id}</span> : null}
                      <span className="text-slate-400">{datetime(e.created_at)}</span>
                    </div>
                    {e.error_message ? <p className="mt-1 break-words">{e.error_message}</p> : null}
                    {e.request?.url ? (
                      <p className="mt-1 break-all font-mono text-[11px] text-slate-500">
                        {String(e.request.method)} {String(e.request.url)}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </Modal>
    </div>
  );
}

function ProductDetail({ detail }: { detail: Record<string, unknown> }) {
  const localizations = (detail.localizations as Record<string, unknown>[] | undefined) ?? [];
  const validation = detail.validation as { is_valid?: boolean; errors?: string[]; warnings?: string[] } | undefined;
  const issues = (detail.compliance_issues as unknown[] | undefined) ?? [];
  const attributes = (detail.attributes as Record<string, unknown> | undefined) ?? {};
  const images = Array.isArray(attributes.images) ? (attributes.images as string[]) : [];
  const variants = Array.isArray(attributes.variants) ? (attributes.variants as Record<string, unknown>[]) : [];

  return (
    <div className="space-y-4 text-sm">
      <div className="grid grid-cols-2 gap-x-6 gap-y-1 text-xs">
        <p>
          <span className="text-slate-500">SKU：</span>
          <span className="font-mono">{String(detail.sku ?? "—")}</span>
        </p>
        <p>
          <span className="text-slate-500">状态：</span>
          <Badge value={String(detail.status ?? "")} />
        </p>
        <p>
          <span className="text-slate-500">数据来源：</span>
          <Badge value={String(detail.data_origin ?? "")} />
        </p>
        <p>
          <span className="text-slate-500">更新时间：</span>
          {datetime(String(detail.updated_at ?? ""))}
        </p>
      </div>

      {validation ? (
        <div className={`rounded-lg border px-3 py-2 text-xs ${validation.is_valid ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-rose-200 bg-rose-50 text-rose-800"}`}>
          <p className="font-medium">确定性校验：{validation.is_valid ? "通过" : "未通过"}</p>
          {(validation.errors ?? []).map((e) => (
            <p key={e}>· {e}</p>
          ))}
          {(validation.warnings ?? []).map((w) => (
            <p key={w} className="text-amber-700">
              · {w}
            </p>
          ))}
        </div>
      ) : null}

      {issues.length > 0 ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          <p className="font-medium">合规问题（{issues.length}）</p>
          {issues.map((issue, idx) => {
            if (typeof issue === "string") return <p key={idx}>· {issue}</p>;
            const obj = (issue ?? {}) as Record<string, unknown>;
            const label = [obj.severity, obj.rule, obj.message ?? obj.detail].filter(Boolean).join(" · ");
            return <p key={idx}>· {label || JSON.stringify(issue)}</p>;
          })}
        </div>
      ) : null}

      {images.length > 0 || variants.length > 0 ? (
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
          <p className="font-medium text-slate-800">
            多媒体与变体（图片 {images.length} · 变体 {variants.length}）
          </p>
          {images.length > 0 ? (
            <ul className="mt-1 space-y-0.5 break-all font-mono text-[11px] text-slate-500">
              {images.map((url, idx) => (
                <li key={idx}>img#{idx + 1}: {url}</li>
              ))}
            </ul>
          ) : null}
          {variants.length > 0 ? (
            <ul className="mt-1 space-y-0.5 text-[11px] text-slate-600">
              {variants.map((v, idx) => (
                <li key={idx}>
                  <span className="font-mono">{String(v.sku ?? `#${idx + 1}`)}</span> ·{" "}
                  {String(v.option_name ?? "Style")}={String(v.option_value ?? v.title ?? "—")} · 售价{" "}
                  {String(v.price ?? "—")} · 库存 {String(v.stock_qty ?? "—")}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      {localizations.length === 0 ? (
        <EmptyState title="尚无生成文案" hint="先执行工作流 A，再回到此处查看各语言标题与卖点。" />
      ) : (
        <div className="space-y-3">
          {localizations.map((loc, idx) => {
            const titleText = String(loc.generated_title ?? loc.title ?? "");
            const descText = String(loc.generated_description ?? loc.description ?? "");
            return (
              <div key={idx} className="rounded-lg border border-slate-200 p-3">
                <div className="mb-1 flex items-center justify-between gap-2">
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-medium uppercase text-slate-600">
                    {String(loc.language ?? "")}
                  </span>
                  {Array.isArray(loc.seo_keywords) && loc.seo_keywords.length > 0 ? (
                    <span className="truncate text-xs text-slate-400">{(loc.seo_keywords as string[]).join(", ")}</span>
                  ) : null}
                </div>
                <p className="text-sm font-medium text-slate-800">{titleText}</p>
                <p className="mt-1 whitespace-pre-wrap text-xs text-slate-600">{descText}</p>
                {(loc.bullet_points as string[] | undefined)?.length ? (
                  <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-600">
                    {(loc.bullet_points as string[]).map((b, i) => (
                      <li key={i}>{b}</li>
                    ))}
                  </ul>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
