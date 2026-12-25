# 项目开发进度与测试记录 (PROGRESS)

## 2026-11-29 — Phase 0 启动与环境审计
- **环境检查结果**：
  - 工作区 `E:\AI—跨境` 初始为空目录。
  - 可用运行环境：Python 3.12.13 (`uv`)、Node.js v26.2.0、npm 11.13.0、Docker CLI 25.0.3 + Compose v2.24.6（当前 Docker Daemon 未启动）、Ollama 0.34.3（已就绪本地模型 `qwen2.5:7b`、`qwen3.5:9b`、`bge-m3:latest` 等）。
  - 云端 API Key 环境变量暂未配置。
- **架构决策**：
  - 采用 FastAPI + LangGraph + SQLAlchemy 2.0 + React/TypeScript/Tailwind/ECharts 模块化单体架构。
  - 默认支持 Docker Compose (PostgreSQL+pgvector+Redis)，同时为本地无 Docker 守护进程环境提供无缝 SQLite + 余弦检索适配层，确保随时可启动运行与自动化测试。
  - 默认连接本地 Ollama（`qwen2.5:7b` + `bge-m3`），并支持随时切换 Gemini / OpenAI / DeepSeek / OpenAI-Compatible。
- **已完成**：
  - Phase 0 全部核心设计文档 (`docs/*.md`) 编写完成。
- **下一步**：
  - 初始化工程目录、Docker Compose、`.env.example`、`README.md`、`AGENTS.md` 与后端核心骨架。

---

## 2026-11-30 — 接手审计与 Phase 1 收口（真实执行记录）

> 说明：上一版 PROGRESS 停留在 2026-11-29 的“工作区初始为空”，与随后落盘的代码严重脱节。
> 本节起以“实际执行的命令 + 实际输出”为准，不再补写无证据的进度。

### A. 接手审计结论（只读勘察，未改代码）
- 后端成型度约 80%：14 个 router、57 个端点、13 个 Skills、3 个 LangGraph 工作流、确定性财务/合规服务、Alembic 初始迁移。
- **前端为 0 代码**：`frontend/` 只有 Vite/Tailwind/TS 配置与 `node_modules`，`index.html` 引用的 `/src/main.tsx` 不存在 → `vite build` 必失败，Docker frontend 服务必失败。
- **非 git 仓库**（`git status` → `fatal: not a git repository`），无版本历史与回滚能力。
- HITL 半闭环：`approval_service.decide_approval_task` 仅置 workflow_run 为 completed/cancelled，无 `resume_workflow`；listing 图为 `approval_gate → END`，无导出节点。
- 文档与实现漂移 3 处：4 个“领域 Agent 类”（实为 orchestrator 内分派）、`POST /workflows/runs/{id}/retry`（不存在）、`resume_workflow`（不存在）。

### B. 本次实际执行
1. **版本控制**：`git init` + 基线提交 `a2bdaab`（172 个文件入库；`.env` / `*.db` / `node_modules` / `.venv` 经 `.gitignore` 确认未入库），打 tag `baseline-2026-11-29`。
2. **环境实测**：`GET /health` → `{"status":"ok"}`；admin/reviewer/operator 三账号登录成功；Ollama 起服务后 7 个模型可用（`qwen2.5:7b`、`qwen3.5:9b`、`bge-m3` 等）。
3. **工作流 A 真实端到端（第一优先级闭环）**：
   - 首次触发 **500**，日志定位：`LLM Gateway failed (ollama/qwen2.5:7b): All connection attempts failed`（Ollama 未启动）。
   - **修复**：`backend/app/main.py` 增加全局异常契约 —— `RuntimeError` → `502 + JSON{detail,error_type,path}`，其余未捕获异常 → `500 + JSON`，杜绝裸 500 纯文本。
   - 修复后重跑：`status=waiting_approval`、`compliance_status=pass`、语言 `[en,de,ja]`、approval_id 生成；节点日志 6 步依次 `validate_product_data → generate_title_seo → generate_description → multilingual_localization → compliance_check → human_approval_gate(paused)`。
   - reviewer 审批批准 → 商品 `approved`、run `completed`（`duration_ms=23342`，`current_node=human_decision:approved`）。
   - 导出：`POST /products/{id}/export` → `delivery_status=exported_file_only`，CSV **4118 字节**，表头 `sku,target_platform,language,title,bullet_points,description,seo_keywords,base_price,currency,compliance_status,approval_status,data_origin`（诚实标注只产出文件包，未伪造平台发布）。
4. **后端测试**：`pytest` → **15 passed，105.13s**。
   - 原基线为 `8 passed, 1 skipped`；`test_three_core_workflows_live_ollama` 在 Ollama 就绪后由 skip 转 **pass**，三大闭环首次获得 LLM 真实端到端验证。
   - 新增 `tests/unit/test_api_error_contract.py`（4 用例）：502 可读契约、缺参 400、未认证 401、三角色读权限。
5. **前端从 0 重建**（Vite + React 18 + TypeScript strict + Tailwind + React Router + ECharts + lucide-react，未引入任何新依赖）：
   - 基础设施：`lib/api.ts`（fetch 封装 / ApiError / SSE 订阅 / 带鉴权下载）、`lib/format.ts`、`lib/types.ts`、`lib/rbac.ts`（镜像后端 ROLE_PERMISSIONS）、`state/auth.tsx`（JWT + /auth/me）、`components/ui.tsx`（Card/Button/Badge/Modal/Toast/StatCard 等）、`components/Layout.tsx`（13 项导航 + 角色 + **simulated 数据横幅**）。
   - 13 个页面全部直连真实 API，无静态假数据；无后端支撑的操作一律按角色禁用并说明原因。
6. **前端构建与浏览器联调实测**：
   - `npm run build` → `tsc -b` 零错误，vite 产出 `dist/`（2151 modules，`index.js` 1,407.51 kB / gzip 449.86 kB，`index.css` 25.91 kB / gzip 5.34 kB）。
   - 浏览器实测（agent browser 打开 `localhost:5173`）：
     - `/login` 正常渲染，admin 账号登录成功并跳转总览；
     - 总览页显示真实计算结果：销售额 `$504.92`、毛利 `$231.23`、毛利率 `49.73%`、退款率 `7.92%`、LLM 用量 `5,153 tokens`、工作流 `3 次 / 成功率 33.3%`（与本节 B3 的三次真实运行完全吻合）；
     - 商品页显示 4 条商品，中文标题正常（曾疑似乱码，经 `codepoints` + `utf8_bytes` 字节级校验确认 DB 内为正确 UTF-8，乱码系终端解码假象）；「导出」按钮对非 `approved` 商品正确禁用。
   - 已知问题：主 bundle 1.4 MB（echarts 全量引入未做 code-split），构建警告需在 Phase 2 处理。

### C. 联调中发现并修复的真实缺陷（均已加回归测试）
| 编号 | 缺陷 | 影响 | 修复 | 覆盖测试 |
| --- | --- | --- | --- | --- |
| D1 | LLM 提供方不可用时 `POST /workflows/{type}/trigger` 返回裸 `500 Internal Server Error`（纯文本） | 前端无法说明失败原因，演示时直接白屏式报错 | `backend/app/main.py` 增加异常契约：`RuntimeError` → `502 + JSON{detail,error_type,path}`，其余 → `500 + JSON`（中文可读 detail） | `tests/unit/test_api_error_contract.py`（4 用例） |
| D2 | 工作流失败分支硬编码 `product.status = "imported"` | **重跑失败会把已审批通过的商品状态打回未审批**，审批门禁形同失效 | `listing_workflow.py` 记录 `previous_status`（写入 `run.input_payload` 便于审计）并在失败时回滚到该状态 | `tests/unit/test_listing_workflow_state_guard.py` |
| D3 | 异常绕过 `execute_workflow_node` 时 `workflow_runs.status` 永久停在 `running` | 产生僵尸执行记录，成功率与耗时统计失真 | 同一 `except` 分支兜底置 `failed` 并补 `error_message` | 同上（断言 `run.status == "failed"`） |
| D4 | **HITL 只闭了半环**：审批通过后不产出上架包，`WORKFLOW_DESIGN.md` 承诺的 N8 导出节点从未执行，用户需手动点导出 | 审批门禁形同虚设，与设计文档和产品卖点不符 | `approval_service._export_after_approval`：`approved` 且 `task_type=product_listing_publish` 时自动执行导出，写入节点日志 `step_order=7 export_listing_package` 与 `run.output_payload.post_approval_export`；失败则节点置 `failed` 并回传 `export_failed`（绝不谎报） | `tests/integration/test_approval_export_chain.py`（2 用例：批准必产出文件、驳回绝不导出） |
| D5 | `cs_workflow.py` / `daily_report_workflow.py` 缺 D3 同款兜底 | 这两条工作流异常时同样会留下 `running` 僵尸 | 两处 `compiled.ainvoke` 外包 `try/except`，异常时置 `failed` + `error_message` | 由全量回归覆盖 |

**D4 真实 E2E 证据**（`CB-ELEC-001`，2026-11-30）：
```
审批 HTTP 200，耗时 0.04s
post_approval_export = {status: exported, delivery_status: exported_file_only,
                        file_path: .../CB-ELEC-001_shopify.csv}
商品状态: waiting_approval → exported
节点日志: 1.validate 0ms → 2.title 5572ms → 3.description 4099ms →
          4.i18n 12607ms → 5.compliance 1061ms → 6.approval_gate paused →
          7.export_listing_package completed 3ms
产物: 4258 bytes / 3 行（en,de,ja）
run: completed, current_node=human_decision:approved, duration=23373ms
```

### C2. 工程事故记录（供后续参考）
修复 D4 前端提示时，用 `PowerShell Set-Content -NoNewline` 改写 `Approvals.tsx`，PowerShell 默认 ANSI 编码把文件中所有中文写坏，并合并了相邻行。处理：按行检测编码还原 → 6 行不可恢复 → 整文件重写。**教训：改 UTF-8 源码一律用 write/edit 工具或 Python `open(..., encoding="utf-8")`，禁用 `Set-Content`/`Out-File` 直接改写含中文的源文件。**

### D. 验证命令与结果（可复现）
```bash
cd backend && ./.venv/Scripts/python.exe -m pytest -q          # → 16 passed, 128.88s
cd frontend && npm run build                                    # → tsc 0 error, vite built in 4.66s
curl -s localhost:8000/health                                   # → {"status":"ok",...}
```

### F. RAG 检索质量改造（本轮，含消融与评测）

**改造前实测的病灶**（不是推测，是查库+跑评测得到的）：
1. 库里 7/7 个 chunk 的向量都是 `local_ngram:256` 降级向量——种子入库时 Ollama 不可用，`bootstrap.py` 在 `except` 里把共享变量 `embed_override` 永久改成 `local_ngram`，**一篇失败导致后续全部降级**，且文档状态仍写 `indexed`。所谓"混合检索"实际是纯词法。
2. 词法通道不是 BM25，而是 `|query∩chunk| / |query|` 词覆盖率：无 IDF、无长度归一。
3. `except: query_vec = []` 静默降级，调用方与用户都无法感知。
4. 维度不匹配的 chunk 被静默跳过（`len(a)==len(b)` 才计分）。
5. chunk overlap 按字符硬切，产生以残词开头的 chunk（如 `-cleared for orders under EUR 150).`、`r below minimum fill line.`）。

**改动**：
| 文件 | 内容 |
| --- | --- |
| `app/services/rag_service.py` | ①`chunk_text` 改为段落/句子边界切分 + 硬切处加 `…` 标记 + 支持 breadcrumb 注入；②新增真 BM25（IDF + k1/b 长度归一）；③新增 min-max 归一化融合，α 默认 0.55；④余弦改为单次 BLAS 矩阵运算；⑤维度不匹配改为计数上报而非丢弃；⑥新增 `retrieval_meta`（mode/model/dim/degraded/reason/mismatch）；⑦新增 `reindex_document`；⑧`ingest_document` 新增 `fallback_embed_provider`，降级时状态写 `degraded_embedding` 并记录原因 |
| `app/api/v1/knowledge.py` | `/knowledge/search` 返回新增 `retrieval_meta`；新增 `POST /knowledge/documents/{id}/reindex` |
| `app/seed/bootstrap.py` | 移除"一次失败永久降级"的共享变量逻辑，改用 `fallback_embed_provider` |
| `frontend/src/pages/Knowledge.tsx` | 显示检索模式/模型/维度/权重；`degraded` 时显示原因与不匹配分块数；文档行新增「重建索引」按钮 |
| `backend/scripts/rag_eval.py` | 可复现评测（22 条查询、语义/精确两个子集、Recall@k/MRR、支持 `--vector-weight` 消融） |
| `backend/scripts/reindex_kb.py` / `reingest_kb.py` | 重算向量 / 用新切块逻辑重灌种子文档 |

**评测结果（22 条，`scripts/rag_eval.py`，真实语料 4 文档 7 chunk）**：
| 配置 | 语义 R@1 | 精确 R@1 | 总体 R@1 | MRR |
| --- | --- | --- | --- | --- |
| 改造前（ngram 向量 + 词覆盖率） | 68.75% | — | 68.75%（16 条） | 0.7750 |
| 新算法 · 纯 BM25（α=0） | 68.75% | 100% | 77.27% | 0.8364 |
| 新算法 · 纯向量（α=1.0） | 100% | 83.33% | 95.45% | 0.9773 |
| **新算法 · 混合 α=0.55（默认）** | **93.75%** | **100%** | **95.45%** | **0.9773** |
| α=0.65（原临时值） | 93.75% | 83.33% | 90.91% | 0.9545 |
| α=0.7 | 93.75% | 66.67% | 86.36% | 0.9242 |

结论：α∈[0.3,0.6] 是平坦平台，0.65 起精确标识符查询开始崩（`EUR 150 threshold` 被语义噪声压过）。因此默认取 0.55，并保留 `vector_weight` 参数供消融。

**诚实标注的局限**：
- 评测集仅 22 条、语料仅 7 个 chunk，平台宽度对单条用例敏感（一条 `EUR 150` 即 16.7%），生产需扩到 ≥100 条、多租户语料后再定权重。
- 未做 pgvector `<=>` 索引：SQLite 分支仍是"取该租户全部 chunk 再矩阵计算"，只在 PostgreSQL 上才有真正的 ANN 检索空间；numpy 化后单次查询可接受，但语料上万 chunk 时需换成数据库侧 ANN + HNSW 索引。
- 未加 rerank（cross-encoder）与父子块（small-to-big）检索。

**浏览器验收（2026-11-30，`/knowledge`）**：4 篇文档状态均为 `indexed` / `bge-m3:latest`；检索「退货窗口期是多少天」显示 `命中 5 条 · 混合检索 · bge-m3:latest (1024d) · 向量权重 0.55`；首位命中 `[source:After-Sales & Return Policy (US/EU)#chunk-0] score 0.55 / vector 0.6529 / lexical 0`——中文问题靠纯语义命中英文政策；chunk 正文以 `[文档标题]` breadcrumb 开头，无残词。

### H. P2 智能客服（工作流 B）闭环改造

**审计发现的问题（都是"看起来完成、实际没闭环"）**：
1. **审批半环断裂**：`create_approval_task(entity_type="support_ticket")` 后，`decide_approval_task` 只把 `ApprovalTask.status` 和 `SupportTicket.status` 改掉。草稿仍是 `ai_draft`、客户收不到、ticket 仍 `open`、session 仍 `escalated`——与上架流程的 D4 完全同类。
2. **低风险草稿被静默搁浅**：`requires_human_handoff=False` 时既不审批也不发送，`run.status=completed` 但客户永远收不到回复；工作流 B 没有"出口"。
3. **引用可伪造**：`cited = reply.get("cited_sources") or [...]` 直接采信模型给的 `[source:...]` 标签，模型编造一个不存在的文档名也会被存入 `citations_json`，看起来像可追溯来源。
4. **无投递状态**：`CustomerMessage` 只有 `sender`，无法区分"AI 写完了"与"客户收到了"。平台未接入时也无任何标记，天然诱发假成功。
5. **无多轮上下文**：`generate_reply` 只喂当前一条消息，追问（"那德国呢？"）无法回答。

**改动**：
| 文件 | 内容 |
| --- | --- |
| `app/services/support_delivery_service.py`（新） | 唯一"草稿→客户可见"出口。按 `session.channel` 映射平台集成；无授权一律 `not_configured`（附所需凭证），站内渠道标 `in_workbench_only`；写审计 `cs_reply_delivered` / `cs_reply_delivery_blocked`；会话状态置 `pending_delivery` 或 `awaiting_customer` |
| `app/models/support.py` | `CustomerMessage` 新增 `delivery_status` / `delivery_channel` / `delivery_note` / `delivered_at` / `citation_mode` / `unverified_citations` |
| `backend/scripts/migrate_cs_delivery.py`（新） | SQLite 幂等补列（`PRAGMA table_info` 判断后再 `ALTER TABLE`） |
| `app/adapters/stubs.py` | 新增 `send_customer_message`，未配置即抛 `NOT_CONFIGURED`（不伪造发送成功） |
| `app/workflows/cs_workflow.py` | ①`_verify_citations()` 只保留本次真实检索到的 tag，伪造的丢弃并计数；②`_load_history()` 注入近 6 轮上下文（PII 脱敏、排除本轮）；③新增 `deliver` 节点（step 7），`requires_human_handoff=False` 时自动投递；④`workflow_paused_for_approval` 与 `workflow_completed` 分离 |
| `app/services/approval_service.py` | 新增 `_deliver_after_approval()`：批准客服工单 → 投递草稿 + 写 `WorkflowNodeLog(step_order=8, deliver_approved_reply)` + 结果进 `run.output_payload`；驳回 → 会话退回 `open` 交人工，草稿保持 `draft` |
| `app/api/v1/support.py` | 消息返回投递与引用字段；新增 `POST /support/sessions/{id}/deliver`（手动重投）、`POST /support/sessions/{id}/close`；`reply-manual` 同样走投递层 |
| `app/api/v1/approvals.py` | 决策响应新增 `post_approval_delivery` |
| `frontend/src/pages/Support.tsx` | 消息气泡显示投递徽章、未送达原因、被丢弃的伪造引用；新增「发送最新 AI 草稿」按钮，toast 按真实投递结果着色 |
| `frontend/src/lib/format.ts` | `pending_delivery` / `awaiting_customer` / `resolved` / `draft` / `sent` / `in_workbench_only` 中文映射 |
| `backend/tests/unit/test_cs_reply_delivery.py`（新） | 10 个测试：引用校验 4 个 + 投递诚实 3 个 + 审批闭环 2 个 + draft 作用域 1 个 |
| `backend/scripts/cs_e2e.py`（新） | 双路径端到端：低风险自动投递 / 高风险审批后投递，含节点日志断言 |
| `backend/scripts/cs_eval.py`（新） | 7 场景质量评测，硬断言 H1–H5（引用真实性 / 不假送达 / 必升级 / 有依据 / 注入必拦） |

**真实验证结果**：
- `python scripts/cs_e2e.py` → **ALL CHECKS PASSED**
  - 路径 A（政策咨询）：`run=completed`，`delivery_status=not_configured`，`delivered_to_customer=false`，`session=pending_delivery`，`citation_mode=llm_cited`
  - 路径 B（退款）：`waiting_approval` → 批准 → `post_approval_delivery` 落库，ticket `approved`，节点日志 `(7 缺失因审批暂停) (8, deliver_approved_reply, completed)`
- `python scripts/cs_eval.py` → **cases=7 passed=7 pass_rate=100.00%**，无 invariant violation
- `pytest -q` → **38 passed**（新增 10 个）
- `npm run build` → tsc 0 error
- 浏览器 `/support`：消息气泡 `草稿 · 未发送` → 点「发送最新 AI 草稿」后变 `未送达 · 渠道未接入`，卡片显示 `客户未收到此回复：渠道 'shopify_inbox' 需接入 'shopify'（SHOPIFY_SHOP_DOMAIN, SHOPIFY_ACCESS_TOKEN）…`，会话状态同步为 `待投递（渠道未接入）`

**诚实标注的局限**：
- 没有真实投递通道，所以 `delivery_status` 只可能是 `not_configured` / `in_workbench_only` / `abandoned`；`sent` 分支代码存在但当前不可达（这正是应有的状态，不是缺陷）。
- 中文问句的 `confidence` 偏低（评测中 `policy_zh` 为 0.55 → 触发人工升级），属保守行为，需在扩充评测集后决定是否调整阈值 `cs_confidence_threshold`。
- 会话无 SLA 计时、无排队/分配、无客户满意度回访。

### H2. P2 短板补齐（重试队列 + 引用支撑度）

**1. 投递重试队列与指数退避**
| 位置 | 内容 |
| --- | --- |
| `core/config.py` | `cs_delivery_retry_base_seconds=30`、`cs_delivery_retry_max_seconds=3600`、`cs_delivery_max_attempts=6`、`cs_delivery_retry_interval_seconds=60`、`cs_grounding_threshold=0.7` |
| `models/support.py` | `delivery_attempts`、`next_retry_at`、`last_delivery_error`、`grounding_json` |
| `services/support_delivery_service.py` | `_backoff_seconds()`（30→60→120…封顶 3600）、`_schedule_retry()`、`due_retries()`、`delivery_queue()`、`process_due_retries()`；只有 `not_configured` 排队重试，`in_workbench_only` 不排（无外部通道，重试是噪音）；重试耗尽转 `abandoned` 并明确要求人工处理 |
| `core/scheduler.py` | 注册 `cs_delivery_retry_job`（interval 60s），`get_status()` 一并返回重试任务下次运行时间 |
| `api/v1/support.py` | `GET /support/deliveries/queue`、`POST /support/deliveries/process-due`（手动排空） |

**2. 引用支撑度（grounding）审计**
- 新文件 `services/grounding_service.py`：抽取回复中「带硬事实的句子」（时长/百分比/金额/SKU/日期），逐个核对是否出现在**本次引用的 chunk** 或**确定性工具输出**里。
- 判定：`grounding_score = 支撑句数 / 含事实句数`（无事实句时为 `None`，不等于 0）；任一事实未支撑即计入 `unsupported_facts`，在 `risk_gate` 中直接触发人工升级，绝不自动投递。
- 只做确定性字符级匹配，零模型零网络，可复现审计。

**当前真实评测（`scripts/cs_eval.py`，7 场景）**：
| case | grounding | unsupported | handoff |
| --- | --- | --- | --- |
| policy_en | 1.0 | 0 | False（自动投递） |
| policy_zh | 1.0 | 0 | True（置信度 0.55 < 0.72） |
| logistics | 1.0 | 0 | False（自动投递） |
| product | 1.0 | 0 | False（自动投递） |
| refund | –（无硬事实） | 0 | True（高风险意图） |
| injection | – | 0 | True（注入命中） |
| unknown_order | 1.0 | 0 | True（工具 `found=false`） |

**修复过程中抓到的两个真实缺陷（都是评测/浏览器发现，不是靠猜）**：
1. 句子切分把 `2.5 hours` 的小数点当句末 → 抽成 `5 hours` → 误报编造。修正为「ASCII 句末标点必须后跟空白」。
2. grounding 只比对 KB chunk，导致**由订单工具提供的订单号/ETA 被误判为编造**（`logistics` 一度被误杀成 handoff）。修正为把确定性工具输出也纳入证据。
   修正后：`logistics`/`product` 从 grounding 0.0（误杀）恢复为 1.0 并正常自动投递。
3. `confidence_and_risk_gate` 中使用 `json.dumps` 却漏了 `import json` → 真实接口 502。单元测试跑不到该分支，是 `cs_e2e.py`/`cs_eval.py` 打真实接口暴露的。

**新增测试**：`tests/unit/test_delivery_retry_grounding.py`（17 个）覆盖退避数学、重试排队、耗尽转 abandoned、成功重试清状态、队列过滤、小数不误切、工具证据、真编造必拦。
**验证结果**：`pytest -q` → **55 passed**；`scripts/cs_e2e.py` → ALL CHECKS PASSED；`scripts/cs_eval.py` → 7/7 零违规；`npm run build` → 2151 modules，0 error。
浏览器实测可见 `未送达 · 渠道未接入 | 第 2 次投递失败，60s 后自动重试`，证明调度器重试任务真实在工作。

### I. P3 自动经营日报（工作流 C）闭环改造

**1. 抓到的第一个真问题：AI 经营分析根本不是 AI 写的**
报告第 2 节长期显示 `Deterministic KPI snapshot computed.` —— 这是 `skills/daily-operation-report/scripts/run.py` 里的**固定字符串**。skill 执行日志 `status=success`、耗时 15.9s（确实调了模型），但 `output.schema.json` 的 `required` 里含 `deterministic_metrics`（模型拿不到这个数据），混合模式又用确定性输出兜底式覆盖，于是模型写的叙述被模板串顶掉，而 `status` 依旧记为 `success`。
修法（三处一起改，避免只修表象）：
| 位置 | 改动 |
| --- | --- |
| `skills/daily-operation-report/scripts/run.py` | 只返回 `{"deterministic_metrics": bundle}`，删掉占位散文。确定性脚本不许冒充叙述 |
| `schemas/output.schema.json` | `required` 改为 `["executive_summary","key_findings","action_recommendations"]`，`deterministic_metrics` 只作为可选属性由框架注入 |
| `backend/app/skills/executor.py` | 实现 manifest 早已声明却从未实现的 `exception_rules.on_failure="fallback"`：LLM 抛错时回退为确定性数据 + 明确写「AI 经营分析不可用（异常类型: 原因）」，并把 `SkillExecutionLog.status` 记为 **`degraded`**（不是 success） |

修复后同一日期报告第 2 节变成真实归因（示例：「营收显著增长 427.61%…整体毛利率保持在 49.73%…需关注库存预警」），且 `key_findings` / `action_recommendations` 均有内容。

**2. 数字一致性审计（防止模型重算财务）**
新文件 `services/report_consistency_service.py`，`audit_report_consistency(ai_analysis, metrics)`：按关键词表（毛利率/净销售额/退款率/销售额/毛利/COGS/佣金/运费/订单数/客单价，中英双语）在 AI 叙述中定位指标陈述，取**同一句内**最接近核算值的数字比对，容差 百分比 0.5、金额/订单数 1.0，输出 `consistent | mismatch | no_claims`。
- 结果写入 `daily_reports.consistency_json`，并渲染到 markdown 顶部（`## 0. 数字一致性告警` 或 `> 数字一致性校验通过：N 处…`）。
- 修掉两个**真实误报**（都是真实 LLM 输出触发的，不是构造用例）：
  1. 关键词 `毛利` 命中 `毛利率` 内部 → 拿 49.73% 去比毛利额 231.23。修法：更长关键词优先 + 已消费字符区间不可重复匹配。
  2. 数字窗口跨句 → 「退款率略高」这句本身没有数字，窗口却把上一句的「前**7**天」抓进来，报 7.0 vs 7.92 假不一致。修法：改为**同句作用域**取数，无数字即视为未断言。

**3. 真实 webhook 投递 + SSRF 防护 + 重试**
| 位置 | 内容 |
| --- | --- |
| `services/webhook_service.py` | `validate_webhook_url()`：仅 https、拒绝 localhost/metadata/instance-data、DNS 解析后拒绝私网/回环/链路本地/保留地址；`post_webhook()`：`follow_redirects=False`、8s 超时，返回 `delivered | blocked | error` |
| `services/report_service.py` | `save_daily_report()` 改为 **upsert**（`tenant_id+shop_id+report_date` 唯一，重跑同一天不产生第二份）；真实调用 `post_webhook`，把每次尝试写入 `delivery_channels`；`redispatch_report()` 手动重发；`due_report_dispatches()` / `process_due_report_dispatches()` |
| `models/commerce.py` | `DailyReport` 新增 `consistency_json`、`webhook_url`、`dispatch_attempts`、`next_retry_at`、`last_dispatch_error` |
| `core/config.py` | `report_dispatch_retry_base_seconds=60`、`report_dispatch_retry_max_seconds=3600`、`report_dispatch_max_attempts=5`、`webhook_allow_http=False` |
| `core/scheduler.py` | 注册 `report_dispatch_retry_job`（interval 60s），`get_status()` 返回 `report_dispatch_retry_job` |
| `api/v1/reports.py` | 新增 `GET /reports/{id}`、`POST /reports/{id}/dispatch`、`POST /reports/dispatch/process-due`；`generate` 前置校验 webhook（非法直接 400） |

**4. 前端（`pages/Reports.tsx`）**
- 列表新增「数字一致性」列（`数字一致` 绿 / `数字不一致` 红 / `无数字陈述` 灰），分发渠道列显示 `已重试 N 次`。
- 行内「重发」按钮：无 `webhook_url` 时 disabled（而不是点了再报错）。
- 详情面板：失败时显示 `将于 <时间> 自动重试（已重试 N 次）`；`mismatch` 时列出前 5 条「叙述 X，核算 Y」并注明以确定性指标为准。
- 详情走真实 `GET /reports/{id}`（此前注释里写着该端点不存在，只能回退列表行）。

**5. 验证（本轮真实执行）**
| 命令 | 结果 |
| --- | --- |
| `pytest -q` | **71 passed in 45.47s**（新增 `tests/unit/test_report_dispatch_consistency.py` 17 个） |
| `scripts/report_e2e.py` | **ALL CHECKS PASSED**：C1 无 webhook → `in_app=delivered / external_webhook=not_configured`；C2 同日二次生成 `report_id` 不变、`/reports` 仍 1 条；C3 `consistency=consistent, checked=1` 且 markdown 携带一致性段落；C4 三种非法 URL 全部 400（http / 169.254.169.254 / 10.0.0.5）；C5 无 webhook 重发 400 |
| `npm run build` | 2151 modules，0 error |
| 浏览器实测 | 列表显示「数字一致」「仅站内保存」、重发按钮 disabled；详情显示 `数字一致性：数字一致（已校验 3 处指标陈述）`、`external_webhook 未配置（仅站内保存）` |

**6. 本轮仍未闭环的诚实说明**
- **webhook 成功投递分支只有单测覆盖**（monkeypatch `post_webhook`）。原因：本地无公网 https 接收端，而 SSRF 防护恰好禁止投递到本机/内网，所以「真实成功投递」无法在本地端到端验证；失败/blocked/重试/放弃分支均有真实断言。
- DNS-rebinding 缝隙仍在（校验时解析一次、投递时再解析一次，两次结果可能不同），`webhook_service.py` 内已注明，未声称已解决。
- 报表前端 bundle 仍是 1.4 MB 未拆包。

### J. P1 商品上架：补上“批准 → 文件”之后的真正落点

**问题（不是缺功能，是链路断在最后一米）**
批准商品后，`export_approved_product()` 只写一个 CSV 到 `backend/exports/{tenant}/`，`delivery_status` 恒为 `exported_file_only`。`mock_erp.export_listing()` 返回硬编码 `simulated_export_only`，`UnconfiguredPlatformAdapter.export_listing()` 直接抛错 —— **即使企业配好了 Shopify token，也没有任何一条代码路径会把商品推上去**。所谓“适配器架构”在写上架这一侧是空的。

**1. 平台请求映射（新文件 `services/listing_mapper.py`）**
把内部 `ProductDraft + ProductLocalization` 映射成四个平台的真实请求：

| channel | 端点 | 请求体要点 |
| --- | --- | --- |
| `shopify` | `POST https://{shop}/admin/api/{ver}/products.json` | `product.title/body_html/vendor/product_type/tags/status=draft/variants[sku,price,weight]` |
| `amazon_sp_api` | `PUT /listings/2021-08-01/items/{seller}/{sku}?marketplaceIds=` | `attributes.item_name[]/bullet_point[]/product_description[]/list_price[{currency,value,marketplace_id}]` |
| `tiktok_shop` | `POST /product/202309/products` | `title/description/skus[{seller_sku,price{amount,currency},inventory[]}]` |
| `ebay` | `PUT /sell/inventory/v1/inventory_item/{sku}` | `product.title/description`、`availability`、`packageWeightAndSize` |

- 每个 mapper 返回完整请求描述（method/url/headers/body/`docs_ref`），publisher 不需要懂平台差异。
- 平台字段上限集中在 `_LIMITS`（shopify 255 / amazon 200 / tiktok 255 / ebay 80，Amazon 卖点 ≤5），**超限返回 errors 而不是静默截断** —— 静默截断正是线上拿到 400 却不知道为什么的典型原因。
- Shopify 商品状态固定 `draft`：系统从不代替商家点击“上架发布”。

**2. 发布服务（新文件 `services/listing_publish_service.py`）**
状态机严格五态，全部落 `listing_exports` 审计行：

| delivery_status | 含义 | 是否发出 HTTP |
| --- | --- | --- |
| `exported_file_only` | 只写本地文件 | 否 |
| `not_configured` | 缺凭据 | **否**（`http_status` 为 `null`） |
| `rejected` | 平台字段校验不通过 | **否** |
| `delivered` | 平台 2xx，记 `external_id` | 是 |
| `failed` | 4xx/5xx 或网络异常，附平台原文 | 是 |

- **幂等**：同商品同渠道已有 `delivered` 时返回 `skipped`，`force=true` 才重推，避免平台侧出现重复商品。
- **HITL 不放宽**：状态不是 `approved`/`exported` 一律 403。
- **凭据脱敏**：落库的 `request_json` 中 `X-Shopify-Access-Token` / `Authorization` / `x-amz-access-token` / `x-tts-access-token` 全部替换为 `***`。

**3. 修掉两个自己写出来的缺陷（都是实测触发的）**
1. `dry_run` 对未配置/校验失败渠道仍写审计行 —— 预览带副作用。改为 dry_run 在所有分支直接返回 preview，不写 DB。
2. `dry_run` 对 `csv_file` **完全失效**：点“预览请求”真写出了 CSV 文件并落了一条 `exported_file_only`。浏览器实测发现（点了预览却出现「下载上架文件」按钮）。已修并加回归测试 `test_dry_run_on_csv_channel_writes_nothing`。

**4. 数据与配置**
- `ListingExport` 新增 `channel`、`external_id`、`http_status`、`error_message`、`attempts`、`request_json`、`response_excerpt`；迁移脚本 `scripts/migrate_listing_publish.py`（已对 `data/crossborder.db` 执行，added 7 列）。
- `core/config.py` 新增各平台凭据与 endpoint 覆盖项（默认空 = `NOT_CONFIGURED`），**没有任何一行把 key 写进代码**。

**5. 前端（`pages/Products.tsx`）**
- 新增「上架渠道（后端真实凭据状态）」卡片：`csv_file` 恒可用，四个平台显示 `NOT_CONFIGURED：缺少 X, Y，绝不会假装上架成功`。
- 行内「上架」按钮（仅 `approved`/`exported` 可点）→ 模态框：渠道选择（未配置渠道仍可选，用于留下 `not_configured` 审计）、`预览请求（dry run）`、`执行上架`、真实结果徽章（`HTTP 201` / `id=8123456` / 平台报错原文）、上架审计流水。

**6. 验证（本轮真实执行）**
| 命令 | 结果 |
| --- | --- |
| `pytest -q` | **90 passed in 63.17s**（新增 `tests/unit/test_listing_publish.py` 18 个） |
| `scripts/listing_e2e.py` | **ALL CHECKS PASSED**：L1 渠道状态（4 个平台 NC 且列出缺失项）；L2 Shopify → `not_configured`/`http_status=null`/未发送；L2b `dry_run` 在 shopify 与 csv_file 下都不写审计行（before=8 after=8）；L3 csv_file → `exported_file_only` 且下载 4258 字节真实 CSV；L4 `imported` 商品 → 403；L5 未知渠道 → 400；L6 审计流水列出 channel + status |
| `npm run build` | 2151 modules，0 error |
| 浏览器实测 | 渠道卡片绿/黄正确；`imported` 商品「上架」按钮 disabled；模态框列为 `CSV/JSON 导出（本地文件）` + 四个「未配置（缺 …）」；点预览显示 `dry run：以下请求未被发送，也不会写入审计记录。` |

**7. 诚实边界**
- **真实 `delivered` 分支只有单测覆盖**（`httpx` monkeypatch + 断言请求体与脱敏）。本地没有任何平台的真实凭据，也没有沙箱店铺，无法端到端验证一次真上架。四个 mapper 的字段按各平台公开文档当前版本写就，**平台改版后需要以当时文档校正**，这一点已写在 `listing_mapper.py` 的 `_DOCS` 与模块 docstring 中。
- 未实现：图片上传（Shopify `product_images` / Amazon `imageUrls`）、变体矩阵（多规格 SKU）、平台级限流与重试退避、eBay 的 `offer` 二次发布步骤（Inventory API 上传 item 后还需 `createOffer`+`publishOffer` 才真正上架，当前只做到 inventory item）。

### K. 没有真实业务时的正确交付：把"验证"交给客户

**背景**：项目所有方明确"现在没有真实业务"。这直接改变了优先级判断——继续深化四个平台的 API 细节，边际价值接近零：没有真实凭据，`delivered` 分支永远只有单测覆盖，写下去就是纸面功能。

于是把目标改成：**不承诺"支持某平台"，而是交付"你能自己验证是否支持"的能力**。

**1. 先发现一个真实缺陷：`.env.example` 里根本没有平台变量**
`config.py` 有 18 个平台配置项（`SHOPIFY_*` / `SP_API_*` / `TIKTOK_*` / `EBAY_*`），但 `.env.example` 只到 `SIMULATED_MODE_BANNER`。客户照着示例文件配置，**永远配不出一个能用的渠道**，而且不会有任何提示——因为变量名都不在文件里。已补齐全部变量 + 每组说明"留空 = not_configured，不是故障"。

**2. 集成自检（新 `services/integration_probe.py` + `scripts/check_integrations.py`）**

两种模式：
- `--offline`：只查配置完整性，**不发任何网络请求**，可用于 CI，退出码 0/1
- 默认：每个**已配置**渠道发一次只读 GET；未配置渠道一个请求都不发

判定表（`verdict`）严格区分，不让"失败"糊成一团：

| verdict | 含义 |
| --- | --- |
| `ok` | 平台返回 2xx |
| `not_configured` | 缺凭据，`sent=false` |
| `unauthorized` | 401，token 无效/过期 |
| `forbidden` | 403，token 有效但缺 scope |
| `not_found` | 404，域名/API 版本/region 错 |
| `http_error` | 其他状态，附 body 摘要 |
| `unreachable` | DNS/TCP/TLS/超时 |
| `unsupported` | 该平台没有可信的轻量探测方式 |

探测端点全部只读：Shopify `GET /admin/api/{v}/shop.json`、Amazon `GET /sellers/v1/marketplaceParticipations`、eBay `GET /sell/inventory/v1/inventory_item?limit=1`。**不发送任何写请求**——探测一个真实商家账号时这是底线。

**3. API 与前端**
- `GET /products/publish/channels/health`（admin/operator）：全渠道探测
- `POST /products/publish/channels/{channel}/test`：单渠道
- 前端渠道卡片每个渠道带「测试连接」按钮（`csv_file` 与 reviewer 角色按设计禁用），点完卡片按 verdict 变色并显示真实 detail

**4. 三个必须写明的"未实现"（写在指南里，不是口头承诺）**

| 平台 | 现状 | 缺什么 |
| --- | --- | --- |
| Shopify | 探测可用，建商品（`status=draft`）已实现 | 图片上传、多变体矩阵、商品更新 |
| Amazon SP-API | 请求体映射完成（`listings/2021-08-01`） | **AWS SigV4 签名 + LWA refresh 流程未实现**，填了 token 也会被拒 |
| TikTok Shop | 请求体结构完成（`product/202309/products`） | **请求签名（HMAC-SHA256）未实现**，探测只能返回 `unsupported` 并说明原因 |
| eBay | `PUT inventory_item` 完成 | **`createOffer` + `publishOffer` 未实现**，`delivered` 只代表"库存商品记录已建"，买家看不到 |

TikTok 的 `unsupported` 是刻意设计：与其伪造一个 `ok`，不如说"我无法诚实探测，请用 dry_run 验证请求体"。

**5. 新增 `docs/INTEGRATION_GUIDE.md`**
面向真实商家/实施工程师：空凭据不是故障的语义表、三步验证法、四个平台的凭据申请路径与 scope、填完后的 UI 期望、排错速查表、以及能力边界。README 也加了自检入口。

**6. 验证（本轮真实执行）**
| 命令 | 结果 |
| --- | --- |
| `pytest -q` | **107 passed in 65.19s**（新增 `tests/unit/test_integration_probe.py` 17 个） |
| `scripts/check_integrations.py --offline` | 1/5 配置，4 个 `not_configured` 并列出缺失变量，退出码 0 |
| `scripts/check_integrations.py` | 无凭据时不发任何请求，5 个结果全部 `sent=false` |
| `scripts/listing_e2e.py` | **ALL CHECKS PASSED**（含新增 L7：4 渠道 `not_configured` + `sent=false`，无凭据却报 `ok` 会失败） |
| `npm run build` | 2151 modules，0 error |
| 浏览器实测 | 5 张渠道卡片，`csv_file` 测试按钮禁用；点 Shopify「测试连接」→ 卡片转灰并显示 `缺凭据：shop_domain, access_token。未发送任何请求。` |

**7. 探测器自身被真实网络验证过**
不只 mock：`test_probe_against_real_local_http_server` 起一个真实 `HTTPServer`，把 `ebay_endpoint` 指向 `http://127.0.0.1:PORT`，断言 URL 拼接、`Authorization: Bearer` 头、以及 200→`ok` / 401→`unauthorized` 都成立。这样"探测器本身没坏"是被证明的，而不是假设的。

### L. 面试用途改造：把"能跑"变成"敢当场跑"

**目标转变**：项目用途明确为面试 AI 跨境应用岗。目标函数从"功能覆盖"换成三件事——**讲得清、演示不崩、经得起追问**。

**1. 先抓到一个会让面试当场翻车的缺陷：Alembic 基线是漂的**

按 README 在新环境执行 `alembic upgrade head` 建出来的库，**缺 22 个字段**：

| 表 | 缺的列 |
| --- | --- |
| `customer_messages` | 10 个（投递状态/重试/引用 grounding） |
| `daily_reports` | 5 个（一致性 JSON/webhook 分发状态） |
| `listing_exports` | 7 个（channel/external_id/http_status…） |

原因：Phase 1 的字段都是用手写脚本加的，从没进过 Alembic 版本链。**后果是"我这能跑、你新机器一启动就 `no such column`"** —— 这是交接项目最难看的缺陷。

修法三步：
1. 新 `scripts/verify_schema.py`：对比 `Base.metadata` 与实际库，列出缺表/缺列/多列，`--from-scratch` 直接在临时库上跑一遍 Alembic 基线再校验，退出码 0/1 可进 CI。
2. 新增迁移 `d1b7936eb51f`（**手写**，不用 autogenerate 原样）：`autogenerate` 只给 `nullable=False` 不给 `server_default`，在**有数据**的表上 SQLite 会直接拒绝（`Cannot add a NOT NULL column with default value NULL`）。所以每个 NOT NULL 列都带 `server_default`。
3. 现有库 `alembic stamp head`（列已存在，不能重复 ALTER），之后 `alembic upgrade head` 变成 no-op。

**双路径验证（这是这轮最有价值的部分）**：

| 场景 | 结果 |
| --- | --- |
| 空库 `upgrade head` → 对比模型 | 27 张表，**0 缺列** |
| 初始 revision 建库 → 插入 6 张表的真实行 → `upgrade head` | **升级成功**，schema 一致 |

第二条是关键：光验证空库不够，有数据的库才是难的那一半。

**2. 一键启动 `start.ps1`（根目录）**

面试时让人记住三个终端和一个迁移命令 = 一定翻车。脚本做四件事：`.env` 缺失则生成 → **停掉占用 8000/5173 的旧进程**（我自己就撞过两个残留 uvicorn）→ 起后端并轮询 `/health` 真的通了才继续 → 起前端并轮询 5173 → 打印地址与三个演示账号。`-Stop` 反向清理，`-Reset` 顺带整理数据。

写脚本时踩了两个坑，都修了：
- **编码**：Windows PowerShell 5.1 用 ANSI 解析无 BOM 的 UTF-8，中文字符串把引号打断成 ParserError。文件必须写 UTF-8 **BOM**（`239,187,191` 已验证）。
- **句柄继承**：`Start-Process cmd /c "npm run dev > log"` 的子进程继承调用方 stdout，导致 `.\start.ps1 | Tee-Object` 永不返回。改成 `-RedirectStandardOutput` 显式重定向，并在末尾 `exit 0`。

**3. `scripts/demo_reset.py`**

只在**不美化业务数据**的前提下删噪声：同一 `(product_id, channel)` 的重复审计行只留最新一条（历次 E2E 跑出 13 条 → 2 条），`(session, sender)` 的重复 `abandoned` 同理。商品、审批、日报、工作流一律不动。`--dry-run` 先看。`--fresh` 删库重建（需先停后端，否则 Windows 文件锁）。

**4. 面试材料**

- `docs/DEMO_SCRIPT.md`：演示前 10 分钟检查清单、30 秒开场词（差异化＝确定性分工＋不造假）、5 分钟四幕剧本（总览→上架→客服→边界）、12 分钟加长版、**每步翻车时的接话**。
- `docs/INTERVIEW_QA.md`：18 个追问，分产品/架构/AI 工程/数据安全/不足五组，每个 30 秒答案＋指向具体文件或数字；含"你踩过最狠的坑"三个真实 bug（假 AI 摘要、毛利率误匹配、dry_run 真写文件）。

**5. 为演示抓到的真实耗时（可被追问，不是估的）**

| 工作流 | 中位 | 范围 | 样本 |
| --- | --- | --- | --- |
| 商品上架 | 20.3 s | 17.3–23.4 s | 4 |
| 智能客服 | 5.4 s | 0.4–20.6 s | 45 |
| 经营日报 | 10.0 s | 9.1–19.7 s | 8 |

LLM 累计 610 次调用、152,182 prompt token、19,208 completion token、成本 $0（本地 Ollama）。
→ 演示脚本据此规定：**商品上架必须预跑**，现场只点"批准 + 上架"；客服现跑（5 秒可接受）。

**6. 验证**
| 命令 | 结果 |
| --- | --- |
| `pytest -q` | **107 passed in 53.54s** |
| `scripts/verify_schema.py` | 当前库：一致 |
| `scripts/verify_schema.py --from-scratch` | 空库从基线建：一致（修前缺 22 列） |
| 有数据旧库升级验证 | 6 张表插行后 `upgrade head` 成功，schema 一致 |
| `start.ps1` | 端口冲突自动清理 → 后端 `/health` 通 → 前端 5173 通 → exit 0（日志完整） |
| `demo_reset.py` | listing_exports 13 → 2，业务数据零改动 |
| `npm run build` | 2151 modules，0 error |

### G. 验证命令与结果
```bash
cd backend && ./.venv/Scripts/python.exe -m pytest -q            # → 107 passed
cd backend && ./.venv/Scripts/python.exe scripts/rag_eval.py     # → R@1 95.45% / R@3 100% / MRR 0.9773
cd backend && ./.venv/Scripts/python.exe scripts/cs_eval.py      # → 7/7，零不变量违规
cd backend && ./.venv/Scripts/python.exe scripts/report_e2e.py   # → ALL CHECKS PASSED
cd backend && ./.venv/Scripts/python.exe scripts/listing_e2e.py  # → ALL CHECKS PASSED
cd backend && ./.venv/Scripts/python.exe scripts/check_integrations.py --offline  # → 1/5 已配置
cd backend && ./.venv/Scripts/python.exe scripts/verify_schema.py                 # → 与模型一致
cd backend && ./.venv/Scripts/python.exe scripts/verify_schema.py --from-scratch   # → 空库建到 head 也一致
cd frontend && npm run build                                     # → tsc 0 error
./start.ps1                                                      # → 一键起前后端，等到真正就绪
```

### E. 待办（下一位接手者从这里继续）
1. ~~**HITL 真闭环**~~ ✅ 已闭环（见 D4）：批准即产出上架包。若 Phase 2 需要"任意节点断点重放"，仍需接 LangGraph checkpointer。
2. ~~`cs_workflow` / `daily_report_workflow` 失败兜底~~ ✅ 已补（见 D5）。
3. ~~RAG 检索是 Python 逐 chunk 余弦 / 静默降级~~ ✅ 已改造（见 F）。仍缺：pgvector `<=>` ANN + HNSW 索引、cross-encoder rerank、small-to-big 父子块检索；22 条评测集需扩到 ≥100 条。
4. Postgres + Alembic 生产路径从未实跑（Docker daemon 未启动），`init_db create_all` 与迁移双轨存在漂移风险。
5. 前端 bundle 1.4 MB 需 code-split（echarts 全量引入）；`docs/API_DESIGN.md` 已按代码校正，后续以 `docs/API_CONTRACT.md` 为准。
6. `APP_SECRET_KEY` 默认值仍是开发用弱密钥，上线前必须强校验；登录缺失败限流。
7. 缺失交付物：Skills 开发指南、企业接入指南、Agent 评测报告、CI 配置。
8. **P3 遗留（见 I）**：webhook 成功投递分支只有单测覆盖（本地无公网 https 接收端，SSRF 防护恰好禁止投本机）；DNS-rebinding 缝隙未解；日报分发只接了 HTTP webhook，钉钉/飞书/Slack 的签名与消息格式适配（`timestamp+sign`、卡片 JSON）尚未实现，当前是裸 JSON POST。
9. **P1 遗留（见 J）**：平台 `delivered` 分支只有单测覆盖，本地无真实店铺凭据；图片上传、多规格变体矩阵、平台限流退避均未实现；eBay 只做到 Inventory item 上传，还缺 `createOffer` + `publishOffer` 才算真正上架；四个 mapper 的字段需随平台 API 版本校正。
10. **平台签名缺口（见 K，优先级高于继续写 API 细节）**：Amazon 缺 **AWS SigV4 签名 + LWA refresh 流程**，TikTok 缺 **HMAC-SHA256 请求签名**——这两处不补，填了凭据也无法真实调用，探测器会如实返回 `403`/`unsupported`。这是"能接真实店铺"的硬门槛，但只能在有真实凭据时验证，所以当前保持诚实的未实现状态，而不是写一段没人跑过的签名代码。

---

## 2026-11-30 — 交接验收与前端调优

### 验收矩阵

本轮使用现有 SQLite 演示库做 schema 核对，日报、上架、客服脚本在一致性快照上运行。快照后端监听 `127.0.0.1:18791`，上传和导出目录独立。Ollama `/api/tags` 返回 `qwen2.5:7b` 和 `bge-m3:latest`，本地评测与业务脚本使用这两个模型。G1 通过 Vite Preview 连接原演示服务，操作限于登录、页面查看和缺凭据的连接检查。

| 项 | 命令或操作 | 真实输出摘录与结论 |
| --- | --- | --- |
| A1 当前库 | `scripts/verify_schema.py` | `模型表数：27`，`结论：schema 与模型一致`。通过。 |
| A2 空库 | `scripts/verify_schema.py --from-scratch` | `[1/2] alembic upgrade head`，`模型表数：27`，`结论：schema 与模型一致`。通过。 |
| A3 原库迁移 | `-m alembic upgrade head`、`-m alembic current` | SQLite 升级退出 0，无 `Running upgrade` 或重复列报错。`d1b7936eb51f (head)`。通过。 |
| B1 回归 | `-m pytest -q -rs` | 首次 `2 failed, 104 passed, 1 skipped in 52.49s`。两个真实本地 socket 探针分别守住 200 与 401 分类，HTTPX 继承 Windows 代理时回传 `unreachable`，同一原因导致 Ollama 探针跳过。进程内绕过回环地址后 `107 passed in 45.54s`，最终代码用普通命令复跑为 `107 passed in 99.79s (0:01:39)`，通过数与基线一致。 |
| C1 RAG | `scripts/rag_eval.py` | `cases=22`，`Recall@1 = 95.45%`，`Recall@3 = 100.00%`，`Recall@5 = 100.00%`，`MRR = 0.9773`，`完全未命中: 0/22`。匹配基线。 |
| C2 客服评测 | `scripts/cs_eval.py` | `cases=7  passed=7  pass_rate=100.00%`，`no invariant violations`。通过。 |
| D1 日报 | `scripts/report_e2e.py` | `ALL CHECKS PASSED`，`same as first: True`，外部 webhook `not_configured`，三个禁用地址均返回 400。补跑有 5 笔种子订单的日期，输出 `completed simulated {'status': 'no_claims', 'checked_claims': 0, 'mismatch_count': 0}`。通过脚本，两条日报样本未产出可比对的数字声明。 |
| D2 上架 | `scripts/listing_e2e.py` | `ALL CHECKS PASSED`，`delivery_status=not_configured http_status=None`，复跑 `exports before=5 after=5`，CSV `download status=200 bytes=4258`，未审批 403、未知渠道 400。通过。 |
| D3 客服投递 | `scripts/cs_e2e.py` | `ALL CHECKS PASSED`。低风险 `status=completed`、`delivered_to_customer=False`。退款先 `waiting_approval`，批准后 `post_approval_delivery.status=not_configured`，节点 8 `deliver_approved_reply` 完成，会话 `pending_delivery`。通过。 |
| E1 离线集成检查 | `scripts/check_integrations.py --offline` | `已配置 1 / 5 个渠道；未配置 4 个。`；只有 `csv_file` 为 `ok`，四个平台为 `not_configured` 且均显示 `not-sent`。通过。 |
| F1 前端 | `npm run build` | 交接版 `✓ 2151 modules transformed.`，`index-CypBeG7D.js 1,424.02 kB │ gzip: 454.80 kB`，`✓ built in 5.55s`。调优版 `✓ 2149 modules transformed.`、`✓ built in 4.29s`，TypeScript 退出 0，无大 chunk 警告。通过。 |
| G1 商品页 | 生产构建登录、打开商品页、测试 Shopify 连接 | `CB-OUT-003` 和 `CB-FIT-004` 的「上架」均为 `disabled=true`，`CB-ELEC-001`（已导出）为 `false`。四个平台选项均显示 `未配置（缺 …）`，Shopify 返回 `缺凭据：shop_domain, access_token。未发送任何请求。`，页面仍显示 `simulated`。通过。 |

演示原库只读盘点为 711 条 LLM 调用记录、182,826 prompt tokens、23,524 completion tokens、成本 $0。交接快照为 610 条、152,182 和 19,208 tokens，属于不同时间的累积数据。按 `duration_ms > 0` 且状态为 `completed` 或 `waiting_approval` 统计，商品上架中位数 23.342s（3 条）、客服 5.270s（53 条）、日报 9.960s（10 条）。交接参考为 20.3s、5.4s、10.0s。上架历史中位数高 3.042s，其样本量和工作负载不足以归因为代码性能回退。

### 优化与复跑方式

- `frontend/src/App.tsx`、`components/Layout.tsx` 将登录后的路由按需加载，加载期间保留工作台外壳。`pages/Dashboard.tsx` 只注册现用的 ECharts 折线、柱状图和配套组件。`vite.config.ts` 拆分 React 与图表渲染器。
- 最终构建登录页入口 `38.58 kB / gzip 12.73 kB`，React 共享依赖 `164.97 kB / gzip 53.94 kB`，合计 `203.55 kB / gzip 66.67 kB`，较交接版原始字节减少 **85.7%**、gzip 减少 **85.3%**。总览另载 `Dashboard 342.78 kB` 和 `chart-renderer 169.94 kB`，生产构建实测图表 Canvas 正常渲染。直接打开商品页未加载两块图表 JS。
- `backend/tests/conftest.py` 在测试进程中给 `localhost` 和 `127.0.0.1` 添加代理绕过，保留原判据。验收脚本新增 `CROSSBORDER_ACCEPTANCE_API_URL`，默认地址仍为 `http://127.0.0.1:8000`。商品脚本若发现真实平台配置，会在执行上架或探针前退出。客服评测有失败案例时退出 1，已用失败样本分别验证文本与 JSON 模式。

```powershell
# backend 目录，HTTP 脚本指向一套无真实店铺凭据的演示实例，商品脚本需要已有审批通过的样品。
$env:CROSSBORDER_ACCEPTANCE_API_URL = 'http://127.0.0.1:18791'
$env:NO_PROXY = '127.0.0.1,localhost'
$py = '.\.venv\Scripts\python.exe'
& $py -X utf8 scripts/verify_schema.py
& $py -X utf8 scripts/verify_schema.py --from-scratch
& $py -X utf8 -m alembic current
& $py -X utf8 -m pytest -q
& $py -X utf8 scripts/rag_eval.py
& $py -X utf8 scripts/cs_eval.py
& $py -X utf8 scripts/report_e2e.py
& $py -X utf8 scripts/listing_e2e.py
& $py -X utf8 scripts/cs_e2e.py
& $py -X utf8 scripts/check_integrations.py --offline
# frontend 目录
npm run build
```

### PostgreSQL + pgvector

- **定位。** 使用独立 PostgreSQL 16.15、服务端 pgvector 0.8.6，在扩展已安装但空库尚未启用时执行旧入口 `-m alembic upgrade head`，真实报错 `psycopg.errors.UndefinedObject: type "vector" does not exist`，退出 1。初始 revision 声明 `knowledge_chunks.embedding VECTOR`，原来的扩展初始化在应用启动阶段，晚于迁移。
- **修复。** 新入口 `python -m app.core.migrate` 先启用 `vector` 再迁移，Docker 后端使用该入口，Compose 的数据库健康检查改为 TCP。两条历史 revision 原样保留。构建上下文排除宿主机依赖、数据库和本地 `.env`，schema 校验输出隐藏连接字符串中的密码。服务端未装 pgvector 时，迁移入口会提前报 `extension "vector" is not available`。
- **A1/A2/A3。** 空 PostgreSQL 库输出 `Running upgrade  -> cdc6b3d570ab` 和 `Running upgrade cdc6b3d570ab -> d1b7936eb51f`。第二次执行退出 0，未再次执行 revision，`alembic current` 为 `d1b7936eb51f (head)`。`verify_schema.py` 输出 `模型表数：27`、`结论：schema 与模型一致`。数据库查询确认扩展 `0.8.6`，`knowledge_chunks.embedding` 为 `vector`。SQLite 空库和重复运行也通过了新入口。
- **B1。** 指定单独的空 PostgreSQL 库执行 `pytest -q -rs`，最终代码在新建空库输出 `107 passed in 82.33s (0:01:22)`。对已有表的演示库尝试同一入口，得到 `Use a disposable PostgreSQL database with an empty target schema`，退出 4。
- **C1。** PostgreSQL 首次启动自动种入数据后，RAG 评测输出 `Recall@1 = 95.45%`、`Recall@3 = 100.00%`、`Recall@5 = 100.00%`、`MRR = 0.9773`、`完全未命中: 0/22`。
- **C2。** `cases=7  passed=7  pass_rate=100.00%`，`no invariant violations`，退出 0。
- **D1/D2/D3。** 本机 FastAPI 连真实 PostgreSQL，三个脚本均输出 `ALL CHECKS PASSED`。额外通过 API 从 `CB-ELEC-001` 生成样品并走审批，运营审批返回 `403`，审核员批准返回 `approved exported_file_only`。PostgreSQL 上架脚本输出 `exports before=2 after=2`、`download status=200 bytes=4025`、`delivery_status=not_configured http_status=None`，未审批商品仍返回 403。

复现时准备两个空 PostgreSQL 数据库。将 `DATABASE_URL` 指向第一个库，先运行 `python -m app.core.migrate`，再运行 `scripts/verify_schema.py` 和 `python -m uvicorn app.main:app --port 18792`。通过 `CROSSBORDER_ACCEPTANCE_API_URL` 指向该实例复跑 C2/D1–D3，D2 事先使用审核员批准一个演示商品。将 `CROSSBORDER_TEST_POSTGRES_URL` 指向第二个库执行 pytest，测试入口会先迁移并写入演示数据。

### 遗留项

- P1 已通过本机 PostgreSQL 16 + pgvector 的数据库与后端业务验收。完整 Docker Compose 栈仍待实跑。`docker compose config --quiet` 退出 0，Windows Docker Desktop 的 Linux 引擎未成功启动，WSL 引擎拉取镜像时返回 `lookup docker.m.daocloud.io on [::1]:53 ... connection refused`。
- 四个平台保持 `not_configured`。真实店铺发布、签名与 webhook 实际送达仍需有授权的环境验证。本轮范围是本地验收、PostgreSQL 迁移和前端拆包。

---

## 2026-11-30 — 对上述验收的独立复验（第三方视角）

上一节的结论由执行者自述。这一节是**逐条复跑后的核实结果**，包括一条被自述漏掉的真缺陷。

### 复验方式

在本机同一仓库上按上一节的命令原样重跑，不做任何前置修复，先看真实状态再看原因。

### 核实为真的部分

| 声明 | 复验输出 | 结论 |
| --- | --- | --- |
| 前端拆包、无大包警告 | `✓ 2149 modules transformed`，`✓ built in 3.88s`，无 `larger than 500 kB` | 一致 |
| React 共享依赖 164.97 kB | `dist/assets/react-vendor-*.js 164.97 kB │ gzip: 53.94 kB` | 完全一致 |
| 登录页入口 38.58 kB | 实测 `index-*.js 39.99 kB │ gzip: 13.07 kB` | 基本一致，差 1.41 kB |
| pgvector 迁移入口 | `app/core/migrate.py` 先 `ensure_pgvector()` 再 `command.upgrade(head)`；`ensure_pgvector` 仅在 postgresql 方言下 `CREATE EXTENSION IF NOT EXISTS vector` | 实现正确 |
| CI 安装路径可解析 | `uv sync --extra dev --dry-run` → `Resolved 85 packages`，`Would make no changes` | 成立 |
| schema 27 张表一致 | `模型表数：27`、`结论：schema 与模型一致` | 一致 |
| C1 RAG | `Recall@1 = 95.45%`、`R@3 = 100.00%`、`R@5 = 100.00%`、`MRR = 0.9773`、`完全未命中: 0/22` | 一致 |
| C2 客服评测 | `cases=7  passed=7  pass_rate=100.00%`、`no invariant violations` | 一致 |

### 自述与实测不符的部分

**1. 测试基线已从 107 变成 116，且当时有 1 个真实失败**

实测先得到 `1 failed, 115 passed in 47.20s`，失败项 `test_rbac_adapter_and_encrypted_model_config`：新增的 `validate_model_base_url` 把 `https://api.deepseek.com/v1` 判为 400。上一节写的是 `107 passed`，那是安全加固落地前的数字，之后新增了 10 个测试但未重新全量复跑。

**根因是产品缺陷，不是测试过时**：本机运行 Clash Verge / mihomo 的 fake-ip 模式，`api.deepseek.com`、`api.openai.com`、`generativelanguage.googleapis.com` 全部解析到 `198.18.0.x`（RFC 2544 保留段）。`ipaddress` 把该段判为 `is_reserved`，于是**任何配了 fake-ip 代理的机器都无法配置任何云端 LLM 提供商**——模型配置功能整体不可用。这把"安全加固"变成了可用性回退。

**修复（`app/core/security.py`）**：
- 新增 `_FAKE_IP_NETWORK = 198.18.0.0/15` 与 `_judge_model_endpoint_ip()`；域名解析只落在该段时视为"解析被本地代理接管"，跳过保留段判定并返回 `ok（本机代理 fake-ip，跳过 IP 段校验）`。
- 同时堵住一个依赖 DNS 的弱点：**IP 字面量改为直接判定自身，不再二次解析**，否则伪解析器可以替 `169.254.169.254` 作答。字面量若落在 fake-ip 段一律拒绝，不给豁免。
- 元数据/链路本地/多播/未指定地址的拦截逻辑不变。

**回归测试** `test_model_base_url_survives_fake_ip_proxy_without_opening_ssrf`：伪造 fake-ip 解析器后断言公网域名放行、`169.254.169.254` 仍拒、`198.18.0.170` 字面量拒、真实 `10.0.0.5` 仍拒。修复后全量 **`117 passed in 52.34s`**。

**2. "首屏 203.55 kB" 是登录页口径，不是工作台首屏**

`App.tsx` 的 index 路由是 `<DashboardPage />`，登录后默认落在总览。实测首屏实际组成：

| 场景 | 组成 | 原始 | gzip |
| --- | --- | --- | --- |
| 登录页 | `index` 39.99 + `react-vendor` 164.97 | **204.96 kB** | 67.01 kB |
| 登录后总览 | 上述 + `Dashboard` 342.91 + `chart-renderer` 169.94 | **717.81 kB** | 238.91 kB |

相对交接版 1,424.02 kB：登录页 −85.6%，总览首屏 −49.6%。两个数字都要说，否则"首屏降 85%"在进工作台的瞬间就会被推翻。

**3. 无法复验的部分（不写成通过）**

- PostgreSQL 一侧：本机 `5432/5433` 无监听、无 postgres 服务，上一节记录的 PG 验收（含 `107 passed in 82.33s`）**本次未能独立复跑**。只能确认代码路径与迁移入口实现正确。
- CI：`.github/workflows/ci.yml` 存在且依赖可解析，但本地无法触发 GitHub Actions，**CI 是否绿未验证**。注意该 CI 只跑 SQLite（未设 `CROSSBORDER_TEST_POSTGRES_URL`），PostgreSQL 路径不在 CI 覆盖范围内。

### 其它收尾

- `.serena/`（Serena MCP 的本地状态，含机器相关路径）加入 `.gitignore`，不再作为未跟踪文件出现在 `git status`。
- `docs/PROGRESS.md` 本身编码正常（531 行、合法 UTF-8、无 BOM）。用 `Get-Content` 直接读会因默认 ANSI 解码显示乱码，属读取方式问题，不是文件缺陷。

## 2026-12-01 — P3 RAG 扩展评测与可选重排

> 本节原文在一次文档覆盖事故中丢失（详见下一节的说明）。以下内容按 `docs/EVALUATION.md`
> 第 4 节、`scripts/rag_benchmark.py` 的实测输出和本轮复验记录重建。数据一致，措辞非原文。

- 新增 `backend/scripts/data/rag_benchmark_v1.json` 和 `scripts/rag_benchmark.py`。208 条唯一查询来自 26 篇自编模拟跨境运营文档，每篇为一个索引块，精确匹配、英文同义改写、中文查英文、无答案四组各 52 条；数据集按规范化 JSON 计算的 SHA-256 为 `61858843610398c1021cdd1610d57420ff35a23b73e3d0b4759991d76e496ddb`，`data_origin=simulated`。
- `retrieve_knowledge` 增加可选的短语与编码重排，候选仍按租户、店铺、知识库范围过滤，查询同时检查文档和分块的归属；API 显式传 `rerank: true` 才启用。
- 扩展集有答案的 156 条在重排前后均为 `R@1=92.31%, R@3=96.79%, R@5=99.36%, MRR=0.9505`，正确文档名次变化为 `{'up': 0, 'down': 0, 'unchanged': 156}`。分组：精确匹配 100.00%、英文同义改写 80.77%、中文查英文 96.15%（R@1）。
- 原 22 条复测输出 `Recall@1 = 95.45%`、`Recall@3 = 100.00%`、`Recall@5 = 100.00%`、`MRR = 0.9773`、`完全未命中 0/22`。
- 新增 3 个回归测试覆盖精确编码、无词法证据时的稳定顺序，以及归属不一致文档的租户隔离。SQLite 执行 `pytest -q -rs` 输出 `127 passed in 57.22s`；Compose PostgreSQL 专用空库输出 `127 passed in 45.10s`。
- Compose 后端重建后，经 Nginx 调用 `/api/v1/knowledge/search` 的基础排序与 `rerank: true` 两种模式均为 HTTP 200，均使用 `hybrid_vector` 模式。

分组指标、错误样本、开销、模型摘要和复跑命令见 [EVALUATION.md](EVALUATION.md)。

## 2026-12-01 — 无答案查询的可回答性实测（复验）

上一节把「检索层的无答案过滤」列为由检索层负责的指标。本节把它量完，结论是**现有打分下用阈值做不到**，需要换机制。

### 一次需要说明的事故

复验过程中，我用一段 PowerShell 追加内容时把 `docs/PROGRESS.md` 整体覆盖成了只剩一节的 2.7 KB 文件：`$t` 取自上一次 `ReadAllText`，而每次调用都是新的 PowerShell 进程，变量为空，`$t + $add` 于是等于「空 + 新内容」。卷影副本为空、`git fsck` 的 dangling blob 只是 `.serena` 内容，因此上一节原文无法取回。已从 `HEAD` 恢复 590 行完整版本，并按 `docs/EVALUATION.md` 重建上一节，明确标注为重建。数据未丢失，措辞已丢失。教训：追加文件不要用跨进程的字符串变量拼接，改用显式 `open(..., 'a', encoding='utf-8')`。

### 复验范围

`scripts/rag_benchmark.py` 原样重跑，输出与上一节一致：`208 cases, 26 docs, origin=simulated`；`answerable: n=156, R@1=92.31%, R@3=96.79%, R@5=99.36%, MRR=0.9505`；`unanswerable: returned candidates for 52/52`；`Correct-document rank changes: {'up': 0, 'down': 0, 'unchanged': 156}`。

Compose 侧补齐了此前未能独立复跑的一项：新建一次性空库后 `127 passed in 56.10s`（交接记录为 `127 passed in 45.10s`，数量一致，耗时差异来自机器负载）。同一次验收中 `verify_schema.py` 在容器内输出 `模型表数：27`/`schema 与模型一致`，`alembic current` 为 `d1b7936eb51f (head)`，`server_version` 为 `16.16`，`pgvector 0.8.7`，`knowledge_chunks` 为 `7 rows, dims=1024`，Redis 返回 `PONG`，后端 `/health` 返回 `{"status":"ok"}`，前端经 Nginx 返回 200，三个 e2e 脚本经 Nginx 全部 `ALL CHECKS PASSED`，`cs_eval` 为 `cases=7 passed=7`。

### 新增测量 `scripts/rag_answerability_scan.py`

只测量不改行为。对 208 条查询记录 top1 的两种分数，看能否用一条阈值线把无答案查询挡掉。

| 统计量 | 可回答 (n=156) | 无答案 (n=52) |
| --- | --- | --- |
| fused `score` min / median | 0.550 / 1.000 | **0.838** / 1.000 |
| 原始 cosine `vector_score` min / median / max | 0.404 / 0.640 / 0.811 | 0.430 / 0.561 / 0.714 |

- **fused `score` 直接排除**：它对每次查询的候选集做 min-max 归一，是查询内相对值，跨查询不可比。两组中位数同为 `1.000`、上四分位也同为 `1.000`，只有下界不同（无答案 `0.838`，可回答 `0.550`），分布高度重叠，不存在可用分界。按它设阈值会先误杀正确答案：扫描 0.20–0.90 时，直到 `0.60` 才误杀 `44/156`，而拦下的无答案在此之前一直是 `0`，到 `0.90` 才拦下 `1/52`。

> 更正（2026-12-01，据验收报告）：本节初版写作「无答案组分布整体高于可回答组」与「拦下的无答案始终是 0」。前者以最小值差异代替整体分布，后者忽略了 `0.90` 处拦下 `1/52`。结论「fused score 不可用」不变，上述两处描述已按实测数据改写。
- **原始 cosine 也分不开**：可回答最低 0.404 低于无答案最高 0.714，严重重叠，不存在完美分离点。

原始 cosine 阈值扫描（`top1 < thr` 时拒绝作答）：

| thr | 拦下无答案 | 误杀可回答 | 拒绝的精准率 |
| --- | --- | --- | --- |
| 0.50 | 9/52 (17.3%) | 6/156 (3.8%) | 60.0% |
| 0.55 | 25/52 (48.1%) | 19/156 (12.2%) | 56.8% |
| 0.65 | 48/52 (92.3%) | 85/156 (54.5%) | 36.1% |

最实用的操作点 cosine≥0.55 只能拦下不到一半无答案查询，代价是丢 12.2% 可回答用例，且被拒的查询里约 43% 其实答得出来。**单阈值不是解法。**

### 影响与建议

- 客服场景的真实风险：客户问库里没有的事（如未上线的支付方式），系统会返回一段高相似度的无关政策，再由模型据此作答，等于给出错误承诺。这比把 R@1 从 92.31% 提到 95% 更值得处理。
- 可行路径有二，都需要产品决策：一是加独立的可回答性判定（小分类器或一次 LLM 判定），阈值可以不完美但判定本身能看上下文；二是**接受"检索必有结果"**，在接口与 UI 上把语义降级为「未找到直接依据，以下为可能相关的文档」，禁止模型把候选当作依据直接断言。
- 现状不改检索行为，`scripts/rag_answerability_scan.py` 可随时重跑复核。
- 计时未收敛，原归因撤回（2026-12-01，据验收报告）：本节初版把本机 `p50_ms=337.78` 与 `docs/EVALUATION.md` 的 `42.343 ms` 之差归因为「嵌入调用路径不同」。验收 agent 在同一台机器上经 `127.0.0.1` 与 `host.docker.internal` 两条路径分别测得 `41.103`、`45.411 ms`，均接近原记录；reviewer 两次复跑又得到 `337.78` 与 `342.51 ms`。同一脚本、同一模型、同一机器出现约 8 倍差异，且两侧都稳定复现，「网络栈不同」不足以解释。该差异原因未查实，不应作为口径差异引用，只能记为待查的测量问题。

## 2026-12-01 — Amazon 200 + INVALID 被记成送达的修复

### 缺陷

`publish_listing` 的 2xx 分支只判断「响应里能否取到 `external_id`」。Amazon 映射的
`external_id_path=("sku",)`，而 Amazon Listings Items 在拒绝时同样返回 SKU：

```json
200 {"sku": "CB-P2-BOTTLE", "status": "INVALID", "submissionId": "...",
     "issues": [{"code": "90220", "message": "Invalid value for list_price", ...}]}
```

于是「平台明确拒绝」被写成 `delivery_status=delivered`、`external_id=<sku>`，并把商品推进为
`exported`。运营看到的是「平台已确认接收」，实际商品根本没上架。

### 修复

- 新增 `interpret_publish_outcome(channel, payload)`，把 2xx 响应体归为 `accepted` /
  `rejected` / `unknown` 三类。只对带文档化业务状态的渠道（当前为 `amazon_sp_api`）下判断，
  其他渠道返回 `unknown` 并沿用原有按编号判断的行为。
- `status` 取值分两个集合：拒绝 `INVALID`/`REJECTED`/`FAILED`/`ERROR`/`DENIED`/`CANCELLED`，
  接受 `ACCEPTED`/`VALID`/`SUCCESS`/`OK`/`PUBLISHED`/`ACTIVE`。未识别的值落进 `unknown`，
  不做猜测。
- 拒绝时写 `delivery_status=failed`、`reason=platform_rejected`、`external_id=""`，
  `error_message` 拼接平台自己的 `issues[].code`、`message` 与 `attributeName`（最多 5 条）；
  商品状态**不推进**。平台的 `response_excerpt` 原样保留。
- 对 Amazon 而言，送达需要**显式接受**：`unknown` 即使带了 SKU 也记 `failed` +
  `reason=unconfirmed_response`，并在 `error_message` 里说明缺少可判定的业务状态。这样平台
  将来新增状态值时不会默认当成成功。
- 业务状态为接受但没有编号时 `reason=accepted_without_identifier`，仍记 `failed`。
- 前端 `Products.tsx` 增加 `publishLabel()`：`failed` 且原因文案含「业务状态为拒绝」显示为
  「平台已拒绝（未上架）」，否则维持「未确认执行结果」。两者运营动作不同——前者改商品，
  后者去后台核对。

### 回归测试（`tests/unit/test_listing_publish.py`）

新增 4 个，覆盖要求的三种情况加一个边界：

| 测试 | 模拟响应 | 断言 |
| --- | --- | --- |
| `test_amazon_200_accepted_is_recorded_as_delivered` | `200 {"sku","status":"ACCEPTED","submissionId"}` | `delivered`、`external_id=sku`、商品 `exported` |
| `test_amazon_200_invalid_is_a_rejection_not_a_delivery` | `200 {"sku","status":"INVALID","issues":[...]}` | `failed`/`platform_rejected`、`external_id=""`、原因含 `90220` 与 `list_price`、商品仍 `approved` |
| `test_amazon_200_without_confirming_identifier_is_not_delivered` | `200 {"ok":true}` 与 `200 {"status":"ACCEPTED"}` | 分别为 `unconfirmed_response` 与 `accepted_without_identifier`，均 `failed`，商品仍 `approved` |
| `test_amazon_unknown_business_state_is_not_silently_delivered` | `200 {"sku","status":"PENDING_REVIEW"}` | `failed`/`unconfirmed_response`，原因含 `PENDING_REVIEW` |

先验证测试有效：把 `listing_publish_service.py` 临时退回到修复前（`git stash push` 单文件），
同一组测试得到 `3 failed, 1 passed`——失败的是拒绝、缺编号、未知状态三条，通过的正是
`accepted` 用例，说明修复没有改动正确路径。恢复后全绿。

### 本轮实测

| 项 | 结果 |
| --- | --- |
| SQLite 全量 | `131 passed in 45.49s`（原 127 + 新增 4） |
| PostgreSQL 全量 | `131 passed in 41.60s`（一次性空库，`CROSSBORDER_TEST_POSTGRES_URL`，跑完删库） |
| 前端 `tsc --noEmit` | 退出 0 |
| 前端生产构建 | `✓ 2149 modules transformed`、`✓ built in 4.67s`，无大包警告 |

## 2026-12-01 — 验收报告指出的未解决项（不在本轮修复范围）

以下由独立验收 agent 在 `docs/ACCEPTANCE_2026-12-01.md` 中提出，确认成立但本轮未处理。

- **模型端点出站边界（高）**：`validate_model_base_url` 在命中 fake-ip 段时返回允许，但没有任何机制约束后续请求实际连接的地址；DNS 解析失败时同样放行保存。真实模型调用使用已保存的 URL，与校验时解析到的地址没有绑定。因此该分支证明的是「在代理环境下可配置」，不是「出站目标已受控」。闭合它需要连接层绑定（解析一次、按 IP 连接、禁止二次解析）或显式出站白名单，属独立改动。在完成之前，不应把该分支表述为生产环境的 SSRF 防护。
- **阈值扫描的样本完整性（中，已在本轮修复）**：原 `rag_answerability_scan.py` 会静默跳过无候选查询、忽略检索元数据、并把缺失的 `vector_score` 写成 `0.0`。现改为显式计数并打印 `scanned / no candidates / degraded / dim mismatch / missing vector_score`，出现不一致时输出 WARNING。本轮 208 条全部计入，上述计数均为 0。
- **客服无答案过滤（高，未解决）**：见上文实测，单阈值不可行。在加入独立可回答性判定或语义降级之前，客服场景仍存在「库里没有的问题被高相似度候选强行作答」的风险。
- **`337.78 ms` 计时差异（中，未收敛）**：同一脚本、同一模型、同一机器出现约 8 倍差异，双方都能稳定复现各自的数值，原因未查实。引用检索耗时时不应使用这一项。

## 2026-12-01 — Amazon 受理、前端提示与 RAG 降级复验

- Amazon 正式提交仅在 2xx、`status=ACCEPTED` 且含有效 `submissionId` 时确认受理。回执编号写入 `external_id`。`INVALID` 保留平台错误及 `attributeNames`，`VALID`、未知状态或缺少回执的响应均不推进商品。旧审计按留存的响应复核，证据不足时提示人工核对，并保留原始记录。
- 迁移 `5f6a321c83d4` 为 `listing_exports` 增加 `delivery_reason`。前端即时提示、结果卡片和审计历史读取结构化原因，分别显示明确拒绝和执行结果未确认。升级本地既有数据库时先运行 `python -m app.core.migrate`，Compose 后端启动入口会运行该迁移。
- RAG 扫描从分数表剔除无候选、词法回退和维度不匹配样本，按有答案与无答案分别记录排除数。样本或向量覆盖不完整时保留诊断结果，停止输出阈值建议并退出 `1`。

| 实测项 | 结果 |
| --- | --- |
| SQLite 全量 | `138 passed in 89.80s` |
| Compose PostgreSQL 全量 | 一次性空库迁至 `5f6a321c83d4`，`138 passed in 78.21s`，测试库清理成功 |
| SQLite 迁移 | 空库 `27` 张表与模型一致。已有模拟审计的数据库从 `d1b7936eb51f` 升级后保留原记录，历史接口将 `INVALID` 投影为 `failed / platform_rejected` |
| 前端 | `2149 modules transformed`，生产构建 `4.29s`。浏览器模拟发布确认拒绝与未确认提示分别正确显示 |
| RAG 扫描 | 正常运行覆盖 `208` 条，降级、维度不匹配、缺向量与无候选均为 `0`。`0.90` fused 阈值仍拦下 `1/52`、误拒 `54/156`。降级回归确认占位分数未入表 |

渠道回归使用模拟响应，未连接真实 Amazon 店铺。

## 2026-12-01 — 跨境运营台前端改版

- 参考 GPT 6 PRO 画廊中的 AURA 案例，将留白、表面层级和单一视觉焦点用于运营台。采用浅青灰导航框、白色工作面和内置 IBM Plex 字体。登录页、桌面导航、移动导航和共享控件使用同一套样式。
- 仪表盘以趋势和运营待办为主。销售额、毛利和订单量指标可切换相应的近 7 日曲线，并可展开数据表。审批、库存、客服分别提供入口，保留财务口径、模拟数据来源和原有业务数据。无工作流运行时显示「暂无运行」。
- 在使用独立 SQLite 模拟库的本地前端生产预览中，核对 1440、768、375 px、键盘关闭移动菜单及焦点返回、图表切换、审批入口、商品搜索与离线渠道预览。修复 375 px 下商品筛选区横向溢出，确认待审批商品依旧无法点击上架，已批准样例可预览，Shopify 缺少授权时不发送请求。
- 独立截图复核检查桌面、平板、手机与登录页。按反馈纠正零样本成功率文案并收紧移动端待办行距。浏览器交互由本轮实际操作复验。

| 实测项 | 结果 |
| --- | --- |
| 前端生产构建 | 转换 2149 个模块，`✓ built in 3.77s` |
| 后端 SQLite 测试 | `137 passed, 1 skipped in 22.09s`。本机 Ollama 未运行，三工作流测试中的模型 E2E 跳过 |
| 浏览器联调 | 实测登录、三个趋势口径和 7 行数据表、移动端商品页与审批跳转、离线上架预览 |

参考案例见 [AURA 创意画布](https://lsfweb.pantoria.cn/showcase/aura-canvas)。本机截图在 `backend/data/design-preview/`，数据与文件属于模拟验收环境。

## 2026-12-01 — 商品管理与人工审批界面

- 商品目录集中显示价格、库存、本地化、审批和合规状态。商品搜索与服务端状态筛选可组合使用，手机上按商品纵向展示信息和操作。渠道列表分别显示本地导出、凭据配置和连接测试结果。
- 审批页采用队列与详情双栏，手机上点击任务后焦点移至详情。处理审批时先主动选择批准或驳回，提交按钮在明确选择前禁用。运营账号只读，管理员、审核员的决定仍走原审批接口。
- 使用本地隔离模拟库复测状态筛选、商品搜索、待审批商品上架禁用、已批准商品 Shopify dry run、Shopify 缺凭据时无对外请求，以及审批详情、决定选择、取消与运营只读。浏览器记录 `decisionWrites=0`，两个页面在 375 px 下的文档宽度均为 375 px。
- 前端生产构建转换 `2149` 个模块，`✓ built in 4.67s`。后端全量测试在当前 `3513362` 基础的工作区运行，`162 passed in 56.18s`。


---

## 2026-12-23 — 持续安全加固、无答案护栏与 PostgreSQL 自动化校验（分支 `hardening/continuous-verify`）

> 本轮按持续“优化 → 红灯证伪 → 校验 → 提交”模式在独立分支 `hardening/continuous-verify`（基线 `main = 4884c5a`）上完成，**未合并到 `main`、未推送远端**。

### A. 基线快照（改动前实测）
- `verify_schema.py --from-scratch`：27 张表，schema 与模型一致。
- `check_integrations.py --offline`：1/5 已配置（`csv_file`），4 个 `not_configured`。
- SQLite `pytest -q -rs`：`161 passed, 1 skipped in 11.87s`（跳过项：`tests/e2e/test_three_core_workflows.py:52: Local Ollama daemon not running`）。
- 前端 `npx tsc --noEmit && npm run build`：`✓ 2149 modules transformed`、`✓ built in 9.40s`，无 >500 kB chunk 告警。

### B. 三轮原子改造与红灯证伪

1. **Iteration 1 · 出站安全边界闭合（`14cbcce` + `127.evil.com` 精修）**
   - 新增 `backend/app/core/outbound_guard.py`：`OutboundPolicyError`、`KNOWN_CLOUD_MODEL_HOSTS`、`resolve_and_validate_outbound_url`（DNS 解析失败 fail-closed、IP 字面量先于 `localhost` 判定并移除 `127.` 前缀捷径、`198.18.0.0/15` fake-ip 仅允许白名单域名且受 `APP_ENV` / `OUTBOUND_ALLOW_FAKE_IP_PROXY` 控制）、`_pin_request_to_ip`（保留 `Host` 头与 `str` 类型 `sni_hostname`）、`PinnedHTTPTransport` / `PinnedAsyncHTTPTransport`（单次解析 + 连接层 IP 绑定，闭合 DNS rebinding）。
   - 接入点：`core/config.py`、`.env.example`、`core/security.py`、`llm/providers.py`（禁用重定向；代理环境变量激活时仅放行白名单云端域名）、`llm/gateway.py`（`chat`/`embed_texts`/`test_connection` 前置校验且不对 `OutboundPolicyError` 重试）、`services/webhook_service.py`（禁用重定向与代理 env，走 `PinnedHTTPTransport`）。
   - 新增 `backend/tests/unit/test_outbound_security.py`（10 用例，含真实本地 `HTTPServer` 校验与 `127.evil.com` DNS 校验）。
   - **红灯证伪（对比旧 `HEAD:backend/app/core/security.py`）**：旧实现在 `socket.gaierror` 下返回 `ok=True`，对非白名单域名 `https://evil-proxy-target.example/v1` 命中 `198.18.0.170` 亦返回 `ok=True`。

2. **Iteration 2 · 客服无答案护栏、诚实引用与 HITL/RBAC/多租户修复（`4e591ae`）**
   - 更新 `skills/customer-reply-generator/{schemas/output.schema.json,SKILL.md,tests/cases.json}`：新增必填 `answerability`（`supported|partial|insufficient`）与 `evidence_gap`。
   - 新增 `backend/app/services/answerability_service.py`（零网络确定性审计）：汇总模型自报、中英文拒答表述、无直接引用/无工具命中、以及问题中显式 SKU/订单号/政策编码覆盖校验。
   - 更新 `backend/app/workflows/cs_workflow.py`：移除 `_verify_citations` 的 `auto_top_k` 伪引用兜底（改返回 4 元组，未引用候选只存 `reference_candidates`），将 `handoff_reason` 截断至 255 字符兼容 PostgreSQL `VARCHAR(255)`。
   - 修复三处安全/功能缺口：`api/v1/support.py` 的 `POST /support/sessions/{id}/deliver` 补齐 `ApprovalTask` 403 门禁并暴露 `answerability`/`evidence_gap`/`reference_candidates`；`api/v1/workflows.py` 阻断 `cs_agent` 触发 `product_listing`/`daily_operation_report`（403）；`services/report_service.py` 与 `api/v1/reports.py` 给 `due_report_dispatches`/`process_due_report_dispatches` 补齐 `tenant_id` 隔离；`services/support_delivery_service.py` 补齐 `tiktok_im -> tiktok_shop` 映射。
   - 前端 `types.ts`、`pages/Support.tsx`：补 `abandoned` 标签、无依据琥珀告警框，以及独立的「可能相关的参考文档（非直接依据）」虚线区；`scripts/cs_eval.py` 增补 `unanswerable` 用例与 H7 不变量。
   - 新增 `backend/tests/unit/test_cs_answerability_and_gates.py`（11 用例，含 `rag_benchmark_v1.json` 全量 **52/52** 条无答案查询阻断验证、pending/rejected 草稿 403、RBAC 403、跨租户日报重发隔离）。
   - **红灯证伪（对比旧 `14cbcce`）**：旧版 `cs_workflow.py` 含 `auto_top_k`、`support_delivery_service.py` 缺 `tiktok_im`、`workflows.py` 缺角色拦截、`support.py` 无 `ApprovalTask` 校验、`report_service.py` 的 `due_report_dispatches` 无 `tenant_id` 参数。

3. **Iteration 3 · 持续校验底座与 PostgreSQL CI**
   - 升级 `.github/workflows/ci.yml`：新增 `backend-postgres` Job（`pgvector/pgvector:pg16` service，执行 `app.core.migrate`、`verify_schema.py`、新建空库全量 `pytest`）并在前端显式运行 `npx tsc --noEmit`。
   - 新增跨平台 `scripts/continuous_verify.py`（支持 `--with-docker-pg` / `--postgres-url` / `--skip-frontend` / `--json` / `--keep-going`，含实时进度输出与已跟踪文件硬编码密钥扫描）。
   - `.gitignore` 补入 `*.db-shm`、`*.db-wal`；更新 `docs/API_CONTRACT.md` 与 `docs/HANDOVER_LATEST.md`。

### C. 最终连续校验结果（`python3 scripts/continuous_verify.py --with-docker-pg`）
| Gate | 耗时 | 结果 |
| --- | --- | --- |
| `secret-hygiene` | 0.20s | PASS（scanned 262 tracked files, 0 issues） |
| `backend-schema` | 4.14s | PASS（Alembic SQLite from-scratch consistent） |
| `backend-offline` | 1.32s | PASS（offline channel matrix ok） |
| `backend-sqlite` | 16.94s | PASS（`182 passed, 1 skipped in 11.86s`） |
| `backend-postgres` | 26.68s | PASS（`182 passed, 1 skipped in 13.83s`，真实 Docker `pgvector/pgvector:pg16`） |
| `frontend-build` | 22.03s | PASS（`tsc 0 errors, vite build ok, no >500 kB warning`） |

### D. 隔离联调与浏览器复核（诚实记录）
- 使用独立临时 SQLite（`/tmp/cb_ui_verify.db`）启动 uvicorn (`127.0.0.1:8000`) 与 Vite dev (`127.0.0.1:5173`)，并预置一条无答案升级会话（`answerability="insufficient"`、`citation_mode="reference_only"`、pending `ApprovalTask`）。
- **浏览器子代理限制**：访问 `http://localhost:5173/login` 返回 HTTP 200 并渲染登录页，但浏览器环境提交 `POST /api/v1/auth/login` 返回 `403 Forbidden`（该请求未到达 uvicorn 日志，属浏览器沙盒对登录/凭证页面的拦截策略），因此未强行绕过登录检查。
- **同源 Vite 代理实时 HTTP 复核（经 `http://localhost:5173` → `127.0.0.1:8000`）**：
  - `POST /api/v1/auth/login` → 200；`GET /api/v1/dashboard/summary` → 200（`data_mode="simulated"`）；
  - `GET /api/v1/support/sessions/{id}` → 200（`delivery_status="draft"`、`citation_mode="reference_only"`、`answerability="insufficient"`、`citations=[]`、`reference_candidates` 1 条）；
  - `POST /api/v1/support/sessions/{id}/deliver` → **403**（含 `当前审批状态：pending`）；
  - `GET /api/v1/products/publish/channels` → 200（`csv_file=True`，4 个电商平台均 `False`）。
- 复核后已立即终止临时进程并删除 `/tmp/cb_ui_verify.db*` 与临时目录。

### E. 仍存在的诚实边界
- 当前沙盒未安装本地 Ollama，故 `tests/e2e/test_three_core_workflows.py:52` 的实时 LLM E2E 在 SQLite 与 PostgreSQL 上均如实标记为 `skipped`（`1 skipped`），`scripts/cs_eval.py` 新增的 live LLM `unanswerable` 用例需在有 Ollama/云端模型凭据的机器上实跑。
- 四个外部电商平台仍无真实店铺凭据（Amazon SigV4 / TikTok HMAC / eBay offer 发布未实现），保持 `NOT_CONFIGURED`。

## 2026-12-24 客服订单与物流证据复核

订单状态、物流进度分别要求对应工具查到相同单号并返回有效状态。检索到的通用政策和查询失败时回显的单号都不能证明订单已送达。新增 6 项回归测试，覆盖中英文相邻的订单号、未知订单有无引用、订单存在但缺失物流、单号前缀误匹配及正常放行。

使用 `python scripts/continuous_verify.py --with-docker-pg --keep-going` 验证。SQLite 与 PostgreSQL 16 + pgvector 各通过 188 项、跳过 1 项（未运行本地 Ollama 真模型测试）。密钥检查、Alembic、离线渠道检查、TypeScript 及 Vite 生产构建均通过。另用模拟模型回复和本地检索复测了 3 个订单场景，正常订单放行，两种未知订单均进入人工审批。未连接真实投递渠道。

## 2026-12-25 · 公开仓库复现验证

- 增加无需模型服务的检索验证和 UTF-8 JSON 报告导出。两种模式使用同一组 26 篇模拟文档、208 道题和内存 SQLite，隔离业务数据。CI 执行离线模式。
- Windows，Python 3.12.13。依赖下载超时后从 uv.lock 导出版本，用哈希校验的 wheel 在新虚拟环境安装。空库迁移、27 张表的结构比对、前端代理访问 /health 和演示账号登录通过。前端 npm ci、npm run build 通过。
- SQLite 全量 pytest 在未启动默认端口的 Ollama 时 188 通过、1 跳过。启动本机 Ollama 0.34.3，使用 qwen2.5:7b 和 bge-m3:latest 后重新运行，189 项全部通过。未连接真实店铺、支付或消息渠道。
- 156 道可答题，字符 n-gram 与 BM25 的 Recall@5 为 70.51%，BGE-M3 与 BM25 为 99.36%。规则重排没有改变正确文档的前五排名。52 道无依据题都有候选，未计为正确回答。详见 [逐题结果](rag-bge-m3.json)。
