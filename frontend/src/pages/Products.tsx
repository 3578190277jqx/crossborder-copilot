import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight, Download, FileUp, Play, PlugZap, RefreshCw, Search, Send, UploadCloud } from "lucide-react";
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
  EmptyState,
  ErrorBanner,
  Field,
  Input,
  Modal,
  PageHeader,
  Select,
  Spinner,
  StatusFilter,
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

const PUBLISH_FAILURE_LABEL: Record<string, string> = {
  platform_rejected: "平台已拒绝本次提交",
  network_error: "网络异常，结果未确认",
  http_error: "平台返回 HTTP 错误",
  accepted_without_identifier: "平台已响应，缺少受理编号",
};

function publishLabel(status: string, reason?: string): string | undefined {
  if (status === "failed" && reason && PUBLISH_FAILURE_LABEL[reason]) return PUBLISH_FAILURE_LABEL[reason];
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

const PRODUCT_FILTERS = [
  { value: "", label: "全部" },
  { value: "imported", label: "已导入" },
  { value: "waiting_approval", label: "待审批" },
  { value: "approved", label: "已批准" },
  { value: "rejected", label: "已驳回" },
  { value: "exported", label: "已导出" },
];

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
  const canProbe = me?.role === "admin" || me?.role === "operator";
  const { run, busy, error, clearError } = useAsyncAction();

  const [rows, setRows] = useState<Product[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const requestSequence = useRef(0);
  const [keyword, setKeyword] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const activeStatus = useRef("");

  const [importOpen, setImportOpen] = useState(false);
  const [importText, setImportText] = useState(SAMPLE_IMPORT);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importResult, setImportResult] = useState<ImportResult | null>(null);

  const [detail, setDetail] = useState<Record<string, unknown> | null>(null);
  const [detailTitle, setDetailTitle] = useState("");

  // ---- marketplace publish ----
  const toast = useToast();
  const [channels, setChannels] = useState<PublishChannelStatus[]>([]);
  const [channelsLoading, setChannelsLoading] = useState(true);
  const [channelError, setChannelError] = useState("");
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
    const request = ++requestSequence.current;
    setLoading(true);
    setLoadError("");
    try {
      const data = await api.get<Product[]>("/products", {
        status: activeStatus.current || undefined,
      });
      if (request === requestSequence.current) setRows(data);
    } catch (err) {
      if (request === requestSequence.current) setLoadError(err instanceof Error ? err.message : String(err));
    } finally {
      if (request === requestSequence.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    return () => { requestSequence.current += 1; };
  }, [load, statusFilter]);

  function filterByStatus(value: string) {
    if (value === activeStatus.current) return;
    activeStatus.current = value;
    requestSequence.current += 1;
    setLoading(true);
    setStatusFilter(value);
  }

  const loadChannels = useCallback(async () => {
    setChannelsLoading(true);
    setChannelError("");
    try {
      setChannels(await api.get<PublishChannelStatus[]>("/products/publish/channels"));
    } catch (err) {
      setChannelError(err instanceof Error ? err.message : String(err));
    } finally {
      setChannelsLoading(false);
    }
  }, []);

  useEffect(() => { void loadChannels(); }, [loadChannels]);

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
      const label = publishLabel(status, res.publish?.reason || res.reason) ?? status;
      if (res.skipped) {
        toast.push(status === "delivered" ? "success" : "error", res.reason);
      } else if (status === "delivered") {
        toast.push("success", `已推送到 ${publishChannel}：${label}`);
      } else if (status === "exported_file_only") {
        toast.push("success", `已生成上架文件：${label}`);
      } else {
        toast.push("error", `${publishChannel}：${label}${res.publish?.error_message ? ` — ${res.publish.error_message.slice(0, 80)}` : ""}`);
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
    <div className="operations-page">
      <PageHeader
        title="商品管理"
        description="管理商品草稿、合规状态和渠道上架。"
        actions={
          <>
            <Button variant="secondary" onClick={() => void Promise.all([load(), loadChannels()])} loading={loading || channelsLoading}>
              <RefreshCw size={15} aria-hidden="true" /> 刷新
            </Button>
            <Button onClick={() => setImportOpen(true)} disabled={!editable}>
              <FileUp size={15} aria-hidden="true" /> 导入商品
            </Button>
          </>
        }
      />
      {!editable ? <p className="operations-notice">当前角色仅可查看商品。导入和上架操作需要运营权限。</p> : null}
      <ErrorBanner message={error} onClose={clearError} />

      <Card className="product-catalogue">
        <div className="operations-panel-heading">
          <div>
            <h2>商品草稿</h2>
            {!loading && !loadError ? <p aria-live="polite">显示 {num(filtered.length)} 件商品</p> : null}
          </div>
          <label className="operations-search">
            <Search size={16} aria-hidden="true" />
            <Input value={keyword} onChange={(e) => setKeyword(e.target.value)} aria-label="搜索商品" placeholder="搜索 SKU、标题或品牌" />
          </label>
        </div>
        <div className="operations-toolbar">
          <StatusFilter label="商品状态" options={PRODUCT_FILTERS} value={statusFilter} onChange={filterByStatus} />
          <Link to="/approvals" className="overview-link">人工审批 <ArrowUpRight size={14} aria-hidden="true" /></Link>
        </div>
        {loading ? <Spinner label="正在加载商品…" /> : loadError ? (
          <CardBody><ErrorBanner message={loadError} /><Button variant="secondary" onClick={() => void load()}>重试加载商品</Button></CardBody>
        ) : !filtered.length ? (
          <CardBody>
            <EmptyState
              title={keyword || statusFilter ? "没有匹配的商品" : "暂无商品"}
              hint={keyword || statusFilter ? "可尝试修改关键词或切换状态。" : "通过 JSON、CSV 或 Excel 导入商品草稿。"}
              action={keyword || statusFilter ? (
                <Button variant="secondary" onClick={() => { setKeyword(""); filterByStatus(""); }}>清除筛选</Button>
              ) : undefined}
            />
          </CardBody>
        ) : (
          <div className="product-table-wrap">
            <table className="product-table" aria-label="商品草稿列表" role="table">
              <thead role="rowgroup"><tr role="row">
                <th className="th" scope="col" role="columnheader">商品 / SKU</th>
                <th className="th product-number" scope="col" role="columnheader">售价 / 成本</th>
                <th className="th product-number" scope="col" role="columnheader">库存</th>
                <th className="th" scope="col" role="columnheader">本地化</th>
                <th className="th" scope="col" role="columnheader">审批与合规</th>
                <th className="th" scope="col" role="columnheader">操作</th>
              </tr></thead>
              <tbody role="rowgroup">
                {filtered.map((product) => {
                  const approved = product.status === "approved" || product.status === "exported";
                  return (
                    <tr key={product.id} data-sku={product.sku} role="row">
                      <td className="td product-identity" role="cell">
                        <button type="button" className="product-name" onClick={() => void openDetail(product).catch((err) => toast.push("error", String(err)))}>{product.source_title}</button>
                        <span className="product-sku">{product.sku}</span>
                        <span className="product-meta">{[product.category, product.brand].filter(Boolean).join(" · ")}</span>
                      </td>
                      <td className="td product-price product-number" role="cell">
                        <span className="product-mobile-label" aria-hidden="true">售价</span>
                        <strong>{money(product.base_price, product.currency)}</strong>
                        <span className="product-meta">成本 {money(product.cost_amount, product.currency)}</span>
                      </td>
                      <td className="td product-stock product-number" role="cell">
                        <span className="product-mobile-label" aria-hidden="true">库存</span>
                        <strong>{num(product.stock_qty)}</strong>
                      </td>
                      <td className="td product-language" role="cell">
                        <span className="product-mobile-label" aria-hidden="true">本地化</span>
                        {(product.target_languages ?? []).join(" / ") || "—"}
                        {product.generated_languages?.length ? <span className="product-meta">已生成 {num(product.generated_languages.length)} 种</span> : null}
                      </td>
                      <td className="td product-readiness" role="cell">
                        <div className="product-badges">
                          <Badge value={product.status} />
                          <Badge value={product.compliance_status} label={"合规 · " + statusLabel(product.compliance_status)} />
                          <Badge value={product.data_origin} />
                        </div>
                        {product.compliance_issues?.length ? <span className="product-meta">{num(product.compliance_issues.length)} 项合规问题</span> : null}
                      </td>
                      <td className="td product-actions-cell" role="cell">
                        <div className="product-actions">
                          <Button variant="secondary" disabled={!editable} loading={busy === "wf-" + product.id} onClick={() => run("wf-" + product.id, () => runListingWorkflow(product))}>
                            <Play size={13} aria-hidden="true" /> 运行工作流
                          </Button>
                          <Button variant={approved ? "primary" : "secondary"} disabled={!editable || !approved} title={approved ? "选择上架渠道" : "通过审批后可上架"} onClick={() => void openPublish(product)}>
                            <UploadCloud size={14} aria-hidden="true" /> 上架
                          </Button>
                          <Button variant="secondary" disabled={!editable || !approved} title={approved ? "导出 CSV 上架包" : "通过审批后可导出"} loading={busy === "ex-" + product.id} onClick={() => run("ex-" + product.id, () => exportProduct(product), "上架包已导出")}>
                            <Download size={14} aria-hidden="true" /> 导出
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
      </Card>

      <Card className="channel-directory">
        <div className="operations-panel-heading">
          <div><h2>上架渠道</h2><p>渠道配置与最近一次连接测试</p></div>
        </div>
        {channelsLoading ? <Spinner label="正在加载渠道…" /> : channelError ? (
          <CardBody><ErrorBanner message={channelError} /><Button variant="secondary" onClick={() => void loadChannels()}>重试加载渠道</Button></CardBody>
        ) : (
          <ul aria-label="上架渠道列表" className="channel-list">
            {channels.map((channel) => {
              const local = channel.channel === "csv_file";
              const probe = probeResults[channel.channel];
              const status = local ? "本地文件" : (probe ? VERDICT_LABEL[probe.verdict] ?? probe.verdict : channel.configured ? "已配置" : "未配置");
              const tone = probe
                ? probe.verdict === "ok" ? "configured" : ["not_configured", "unsupported"].includes(probe.verdict) ? "muted" : "error"
                : !local && channel.configured ? "configured" : "muted";
              return (
                <li key={channel.channel} className="channel-row">
                  <div className="channel-description">
                    <h3>{channel.label}</h3>
                    <p>{probe ? probe.detail : local ? "导出 CSV/JSON 文件" : channel.configured ? channel.note : "缺少 " + channel.missing.join("、")}</p>
                    {probe?.probe_url ? <p className="channel-endpoint">{probe.sent ? "已请求 " : "未请求 "}{probe.probe_url}</p> : null}
                  </div>
                  <span className="channel-state" data-tone={tone}>{status}{probe?.http_status ? " · HTTP " + probe.http_status : ""}</span>
                  {!local ? (
                    <Button
                      variant="secondary"
                      loading={probeBusy === channel.channel}
                      disabled={!!probeBusy || !canProbe}
                      title={canProbe ? "执行只读连接测试" : "当前角色无法测试渠道连接"}
                      onClick={() => void testChannel(channel.channel)}
                    >
                      <PlugZap size={14} aria-hidden="true" /> 测试连接
                    </Button>
                  ) : null}
                </li>
              );
            })}
            {!channels.length ? <li className="operations-empty-note">暂无渠道配置</li> : null}
          </ul>
        )}
      </Card>

      <details className="operations-help">
        <summary>商品上架流程</summary>
        <p>导入后可运行工作流生成多语言文案并检查合规。审核员通过后可导出上架包，再选择渠道提交。</p>
        <Link to="/approvals" className="overview-link">前往人工审批 <ArrowUpRight size={14} aria-hidden="true" /></Link>
      </details>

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
                        publishLabel(publishResult.publish.delivery_status, publishResult.publish.reason || publishResult.reason) ??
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
                        label={publishLabel(e.delivery_status, e.reason) ?? statusLabel(e.delivery_status)}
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
