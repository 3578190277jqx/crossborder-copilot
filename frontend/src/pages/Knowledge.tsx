import { useCallback, useEffect, useState } from "react";
import { Database, FileUp, Plus, RefreshCw, Search, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import type {
  CreateKnowledgeBaseResponse,
  KnowledgeBaseRow,
  KnowledgeChunkRow,
  KnowledgeDocumentRow,
  KnowledgeSearchResponse,
  ReindexResponse,
  UploadDocumentResponse,
} from "../lib/types";
import { datetime, num, shortId } from "../lib/format";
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

const DOC_CATEGORIES = ["faq", "policy", "logistics", "product", "after_sales", "general"];
const LANGUAGES = ["multi", "en", "zh", "de", "ja", "es", "fr"];

export function KnowledgePage() {
  const { me } = useAuth();
  // Backend: POST /knowledge/bases, /documents/upload, DELETE /documents/{id} → require_roles("admin", "operator")
  const canManage = me?.role === "admin" || me?.role === "operator";

  const { run, busy, error, clearError } = useAsyncAction();
  const toast = useToast();

  const [bases, setBases] = useState<KnowledgeBaseRow[]>([]);
  const [docs, setDocs] = useState<KnowledgeDocumentRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const [kbOpen, setKbOpen] = useState(false);
  const [kbName, setKbName] = useState("");
  const [kbCategory, setKbCategory] = useState("general");
  const [kbDescription, setKbDescription] = useState("");
  const [kbShopId, setKbShopId] = useState("");

  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadKbId, setUploadKbId] = useState("");
  const [uploadTitle, setUploadTitle] = useState("");
  const [uploadCategory, setUploadCategory] = useState("faq");
  const [uploadLanguage, setUploadLanguage] = useState("multi");
  const [uploadResult, setUploadResult] = useState<UploadDocumentResponse | null>(null);

  const [chunkDoc, setChunkDoc] = useState<KnowledgeDocumentRow | null>(null);
  const [chunks, setChunks] = useState<KnowledgeChunkRow[] | null>(null);
  const [chunkLoading, setChunkLoading] = useState(false);
  const [chunkError, setChunkError] = useState("");

  const [deleteDoc, setDeleteDoc] = useState<KnowledgeDocumentRow | null>(null);

  const [query, setQuery] = useState("What is the return policy for unopened items?");
  const [topK, setTopK] = useState(5);
  const [searchKbId, setSearchKbId] = useState("");
  const [searchResult, setSearchResult] = useState<KnowledgeSearchResponse | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const [basesRes, docsRes] = await Promise.all([
        api.get<KnowledgeBaseRow[]>("/knowledge/bases"),
        api.get<KnowledgeDocumentRow[]>("/knowledge/documents"),
      ]);
      setBases(basesRes);
      setDocs(docsRes);
      setUploadKbId((prev) => prev || basesRes[0]?.id || "");
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function createBase() {
    const res = await api.post<CreateKnowledgeBaseResponse>("/knowledge/bases", {
      name: kbName,
      category: kbCategory,
      description: kbDescription,
      shop_id: kbShopId || null,
    });
    setKbOpen(false);
    setKbName("");
    setKbDescription("");
    await loadAll();
    setUploadKbId(res.id);
  }

  async function uploadDocument() {
    if (!uploadFile) throw new Error("请选择要上传的文件");
    const form = new FormData();
    form.append("file", uploadFile);
    form.append("kb_id", uploadKbId);
    form.append("title", uploadTitle);
    form.append("doc_category", uploadCategory);
    form.append("language", uploadLanguage);
    const res = await api.upload<UploadDocumentResponse>("/knowledge/documents/upload", form);
    setUploadResult(res);
    await loadAll();
  }

  async function loadChunks(doc: KnowledgeDocumentRow) {
    setChunkDoc(doc);
    setChunks(null);
    setChunkError("");
    setChunkLoading(true);
    try {
      setChunks(await api.get<KnowledgeChunkRow[]>(`/knowledge/documents/${doc.id}/chunks`));
    } catch (err) {
      setChunkError(err instanceof Error ? err.message : String(err));
    } finally {
      setChunkLoading(false);
    }
  }

  async function removeDocument() {
    if (!deleteDoc) return;
    await api.del<{ deleted: boolean; id: string }>(`/knowledge/documents/${deleteDoc.id}`);
    setDeleteDoc(null);
    if (chunkDoc?.id === deleteDoc.id) {
      setChunkDoc(null);
      setChunks(null);
    }
    await loadAll();
  }

  async function runSearch() {
    setSearchLoading(true);
    setSearchError("");
    try {
      setSearchResult(
        await api.post<KnowledgeSearchResponse>("/knowledge/search", {
          query,
          kb_id: searchKbId || null,
          top_k: topK,
        }),
      );
    } catch (err) {
      setSearchResult(null);
      setSearchError(err instanceof Error ? err.message : String(err));
    } finally {
      setSearchLoading(false);
    }
  }

  async function reindexDoc(doc: KnowledgeDocumentRow) {
    const res = await api.post<ReindexResponse>(`/knowledge/documents/${doc.id}/reindex`, {});
    toast.push(
      "success",
      `${res.doc_title}：${res.chunks_reindexed} 个分块已重建（${res.previous_dim} → ${res.vector_dim} 维，${res.embedding_model}）`,
    );
    await loadAll();
  }

  const kbNameById = (id: string) => bases.find((b) => b.id === id)?.name ?? shortId(id, 8);

  return (
    <div>
      <PageHeader
        title="企业知识库"
        description="RAG 知识库管理：文档入库 → 分块与向量化 → 混合检索（向量 + 词法）测试。检索结果必须带可追溯引用，页面不生成任何内容"
        actions={
          <>
            <Button variant="secondary" onClick={() => void loadAll()} loading={loading}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新
            </Button>
            <Button variant="secondary" onClick={() => setUploadOpen(true)} disabled={!canManage || bases.length === 0}>
              <FileUp className="h-3.5 w-3.5" /> 上传文档
            </Button>
            <Button onClick={() => setKbOpen(true)} disabled={!canManage}>
              <Plus className="h-3.5 w-3.5" /> 新建知识库
            </Button>
          </>
        }
      />

      {!canManage ? (
        <div className="mb-4 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
          当前角色「{me?.role ?? "—"}」为只读：知识库创建、文档上传与删除的后端端点要求 admin / operator 角色。
        </div>
      ) : null}
      <ErrorBanner message={loadError} onClose={() => setLoadError("")} />
      <ErrorBanner message={error} onClose={clearError} />

      <div className="grid gap-4 lg:grid-cols-[18rem_1fr]">
        <Card className="lg:sticky lg:top-4 lg:self-start">
          <CardHeader title={`知识库（${bases.length}）`} />
          {loading ? (
            <Spinner />
          ) : bases.length === 0 ? (
            <CardBody>
              <EmptyState title="暂无知识库" hint="新建知识库后才能上传文档并运行检索测试。" />
            </CardBody>
          ) : (
            <ul className="divide-y divide-slate-100">
              {bases.map((b) => (
                <li key={b.id} className="px-4 py-3">
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-sm font-medium text-slate-800">{b.name}</span>
                    <Database className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-300" />
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    {b.category}
                    {b.shop_id ? ` · 店铺 ${shortId(b.shop_id, 6)}` : " · 全租户共享"}
                  </p>
                  <p className="mt-1 text-[11px] text-slate-400">embedding: {b.embedding_model || "—"}</p>
                  {b.description ? (
                    <p className="mt-1 line-clamp-2 text-[11px] text-slate-500">{b.description}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </Card>

        <div className="min-w-0 space-y-4">
          <Card>
            <CardHeader
              title={`文档（${docs.length}）`}
              extra={<span className="text-xs text-slate-400">GET /knowledge/documents</span>}
            />
            {loading ? (
              <Spinner />
            ) : docs.length === 0 ? (
              <CardBody>
                <EmptyState
                  title="暂无文档"
                  hint="上传 PDF / Markdown / CSV / TXT（或可解析的 Excel 内容）后，后端会切块、向量化并写入知识库。"
                />
              </CardBody>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full">
                  <thead className="bg-slate-50">
                    <tr>
                      <th className="th">标题</th>
                      <th className="th">知识库</th>
                      <th className="th">类型</th>
                      <th className="th text-right">分块数</th>
                      <th className="th">语言</th>
                      <th className="th">状态</th>
                      <th className="th">数据来源</th>
                      <th className="th">embedding</th>
                      <th className="th">入库时间</th>
                      <th className="th">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {docs.map((d) => (
                      <tr key={d.id} className="hover:bg-slate-50/60">
                        <td className="td">
                          <button className="text-left hover:text-brand-700 hover:underline" onClick={() => void loadChunks(d)}>
                            {d.title}
                          </button>
                          <div className="font-mono text-[11px] text-slate-400">{d.file_name}</div>
                        </td>
                        <td className="td text-xs text-slate-500">{kbNameById(d.kb_id)}</td>
                        <td className="td text-xs">
                          {d.doc_category}
                          <span className="ml-1 text-slate-400">/{d.file_type}</span>
                        </td>
                        <td className="td text-right tabular-nums">{num(d.chunk_count)}</td>
                        <td className="td text-xs">{d.language}</td>
                        <td className="td">
                          <Badge value={d.status} />
                        </td>
                        <td className="td">
                          <Badge value={d.data_origin} />
                        </td>
                        <td className="td text-xs text-slate-500">{d.embedding_model || "—"}</td>
                        <td className="td text-xs text-slate-500">{datetime(d.created_at)}</td>
                        <td className="td">
                          <div className="flex shrink-0 gap-1 whitespace-nowrap">
                            <Button
                              variant="secondary"
                              className="px-2 py-1 text-xs"
                              onClick={() => void loadChunks(d)}
                            >
                              查看分块
                            </Button>
                            <Button
                              variant="secondary"
                              className="px-2 py-1 text-xs"
                              disabled={!canManage}
                              loading={busy === `reindex-${d.id}`}
                              onClick={() => run(`reindex-${d.id}`, () => reindexDoc(d), "")}
                            >
                              重建索引
                            </Button>
                            <Button
                              variant="danger"
                              className="px-2 py-1 text-xs"
                              disabled={!canManage}
                              onClick={() => setDeleteDoc(d)}
                            >
                              <Trash2 className="h-3 w-3" /> 删除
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

          <Card>
            <CardHeader title="检索测试" extra={<span className="text-xs text-slate-400">POST /knowledge/search</span>} />
            <CardBody className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-[1fr_10rem_10rem]">
                <Field label="检索问题">
                  <Input value={query} onChange={(e) => setQuery(e.target.value)} />
                </Field>
                <Field label="知识库（可选）">
                  <Select value={searchKbId} onChange={(e) => setSearchKbId(e.target.value)}>
                    <option value="">全部知识库</option>
                    {bases.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.name}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="top_k">
                  <Input
                    type="number"
                    min={1}
                    max={20}
                    value={topK}
                    onChange={(e) => setTopK(Number(e.target.value))}
                  />
                </Field>
              </div>
              <Button loading={searchLoading} disabled={!query.trim()} onClick={() => void runSearch()}>
                <Search className="h-3.5 w-3.5" /> 运行检索
              </Button>

              <ErrorBanner message={searchError} onClose={() => setSearchError("")} />

              {searchResult ? (
                <div className="space-y-2">
                  <p className="text-xs text-slate-500">
                    命中 {searchResult.hit_count} 条（query: {searchResult.query}）
                    {searchResult.retrieval_meta ? (
                      <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                        {searchResult.retrieval_meta.retrieval_mode === "hybrid_vector"
                          ? `混合检索 · ${searchResult.retrieval_meta.embedding_model} (${searchResult.retrieval_meta.vector_dim}d) · 向量权重 ${searchResult.retrieval_meta.vector_weight}`
                          : "仅词法检索（BM25）"}
                      </span>
                    ) : null}
                  </p>
                  {searchResult.retrieval_meta?.degraded ? (
                    <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                      向量检索未生效：{searchResult.retrieval_meta.degraded_reason}
                      {searchResult.retrieval_meta.dim_mismatch_chunks > 0
                        ? `（${searchResult.retrieval_meta.dim_mismatch_chunks}/${searchResult.retrieval_meta.candidate_chunks} 个分块维度不匹配，请在上表点「重建索引」）`
                        : ""}
                    </div>
                  ) : null}
                  {searchResult.hits.length === 0 ? (
                    <EmptyState title="无命中" hint="后端返回空命中：可能知识库为空、问题与文档无关，或向量模型不可用退化为词法匹配。" />
                  ) : (
                    <ul className="space-y-2">
                      {searchResult.hits.map((h) => (
                        <li key={h.chunk_id} className="rounded-lg border border-slate-200 p-3">
                          <div className="flex flex-wrap items-center gap-2 text-xs">
                            <span className="font-mono text-brand-700">{h.citation_tag}</span>
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                              score {h.score}
                            </span>
                            <span className="text-slate-400">
                              vector {h.vector_score} · lexical {h.lexical_score}
                            </span>
                            <span className="text-slate-400">
                              {h.doc_title} #{h.chunk_index} · {h.doc_category}
                            </span>
                            <span className="text-slate-400">embedding {h.embedding_model}</span>
                          </div>
                          <p className="mt-1.5 whitespace-pre-wrap break-words text-xs text-slate-700">{h.content}</p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : null}
            </CardBody>
          </Card>
        </div>
      </div>

      {/* 新建知识库 */}
      <Modal
        open={kbOpen}
        title="新建知识库"
        onClose={() => setKbOpen(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setKbOpen(false)}>
              取消
            </Button>
            <Button
              loading={busy === "create-kb"}
              disabled={!kbName.trim()}
              onClick={() => run("create-kb", createBase, "知识库已创建")}
            >
              创建
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="名称">
            <Input value={kbName} onChange={(e) => setKbName(e.target.value)} placeholder="例如 AeroBrew 售后政策库" />
          </Field>
          <Field label="分类">
            <Select value={kbCategory} onChange={(e) => setKbCategory(e.target.value)}>
              {DOC_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="描述">
            <Textarea value={kbDescription} onChange={(e) => setKbDescription(e.target.value)} />
          </Field>
          <Field label="绑定店铺（可选）" hint="留空表示全租户共享知识库。">
            <Select value={kbShopId} onChange={(e) => setKbShopId(e.target.value)}>
              <option value="">全租户共享</option>
              {(me?.shops ?? []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} · {s.platform}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      </Modal>

      {/* 上传文档 */}
      <Modal
        open={uploadOpen}
        title="上传知识文档"
        onClose={() => {
          setUploadOpen(false);
          setUploadResult(null);
        }}
        footer={
          <>
            <Button
              variant="secondary"
              onClick={() => {
                setUploadOpen(false);
                setUploadResult(null);
              }}
            >
              关闭
            </Button>
            <Button loading={busy === "upload"} disabled={!uploadFile} onClick={() => run("upload", uploadDocument, "文档已入库")}>
              上传并入库
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="文件" hint="multipart 字段：file / kb_id / title / doc_category / language">
            <Input type="file" accept=".pdf,.md,.markdown,.csv,.txt,.xlsx,.xls" onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)} />
          </Field>
          <Field label="目标知识库">
            <Select value={uploadKbId} onChange={(e) => setUploadKbId(e.target.value)}>
              {bases.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="标题（可选）" hint="留空则使用文件名。">
            <Input value={uploadTitle} onChange={(e) => setUploadTitle(e.target.value)} />
          </Field>
          <Field label="文档分类">
            <Select value={uploadCategory} onChange={(e) => setUploadCategory(e.target.value)}>
              {DOC_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="语言">
            <Select value={uploadLanguage} onChange={(e) => setUploadLanguage(e.target.value)}>
              {LANGUAGES.map((l) => (
                <option key={l} value={l}>
                  {l}
                </option>
              ))}
            </Select>
          </Field>

          {uploadResult ? (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
              <p className="font-medium text-slate-800">后端返回入库结果（真实值）</p>
              <ul className="mt-1 space-y-0.5 text-slate-600">
                <li>title：{uploadResult.title}</li>
                <li>chunk_count：{num(uploadResult.chunk_count)}</li>
                <li>status：{uploadResult.status}</li>
                <li>embedding_model：{uploadResult.embedding_model || "—（后端未返回，可能退化为词法检索）"}</li>
              </ul>
            </div>
          ) : null}
        </div>
      </Modal>

      {/* 分块查看 */}
      <Modal
        open={chunkDoc !== null}
        title={chunkDoc ? `分块 · ${chunkDoc.title}` : "分块"}
        onClose={() => {
          setChunkDoc(null);
          setChunks(null);
          setChunkError("");
        }}
        wide
      >
        {chunkLoading ? (
          <Spinner label="加载分块…" />
        ) : chunkError ? (
          <ErrorBanner message={chunkError} />
        ) : !chunks || chunks.length === 0 ? (
          <EmptyState title="暂无分块" hint="该文档没有写入任何 chunk。" />
        ) : (
          <div className="space-y-2">
            <p className="text-xs text-slate-500">共 {chunks.length} 个分块（chunk_index 升序）</p>
            {chunks.map((c) => (
              <div key={c.id} className="rounded-lg border border-slate-200 p-3">
                <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  <span className="rounded bg-slate-100 px-1.5 py-0.5">#{c.chunk_index}</span>
                  <span>embedding {c.embedding_model || "—"}</span>
                  <span className="text-slate-400">vector_dim {c.vector_dim}</span>
                </div>
                <p className="mt-1.5 whitespace-pre-wrap break-words text-xs text-slate-700">{c.content}</p>
              </div>
            ))}
          </div>
        )}
      </Modal>

      {/* 删除确认 */}
      <Modal
        open={deleteDoc !== null}
        title="确认删除文档"
        onClose={() => setDeleteDoc(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setDeleteDoc(null)}>
              取消
            </Button>
            <Button
              variant="danger"
              loading={busy === "delete-doc"}
              onClick={() => run("delete-doc", removeDocument, "文档已删除")}
            >
              确认删除
            </Button>
          </>
        }
      >
        <p className="text-sm text-slate-700">
          将删除文档「{deleteDoc?.title}」（{deleteDoc?.file_name}）及其 {num(deleteDoc?.chunk_count ?? 0)} 个分块，
          该操作由后端 DELETE /knowledge/documents/{"{id}"} 执行且不可撤销。
        </p>
      </Modal>
    </div>
  );
}
