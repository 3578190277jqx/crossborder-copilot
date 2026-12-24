# CrossBorder Copilot 交接记录（最新）

本文件是**最新**交接入口，取代 [HANDOVER_2026-12-01.md](HANDOVER_2026-12-01.md)（历史内容仍有效）。
本轮从 `4884c5a` 开始。2026-12-24 补充了订单与物流证据校验，最新验证结果见 [PROGRESS.md](PROGRESS.md) 末尾。

项目定位：跨境电商 AI Agent SaaS，用于**AI 跨境应用岗位的面试演示与追问**。
所以判断标准不是"功能多"，而是**每一条结论都能被复验、被追问时不塌**。

工程铁律见 [AGENTS.md](../AGENTS.md)。核心四条：模拟数据必须标 `simulated`；未授权渠道只能返回
`NOT_CONFIGURED`；钱和佣金只能由确定性 Python 计算；高风险操作必须过人工审批。

---

## 1. 本轮（2026-12-23）在 `hardening/continuous-verify` 上做了什么

| 批次 | 内容 | 为什么重要 |
| --- | --- | --- |
| `14cbcce` + `127.evil.com` 精修 | 新增 `backend/app/core/outbound_guard.py`，闭合模型端点与 Webhook 出站 SSRF / DNS-rebinding 边界 | 之前 DNS 失败放行、任意域名 fake-ip 放行、校验与连接二次解析。现在 fail-closed、IP 字面量先于 `localhost` 判定、去除 `127.` 前缀捷径、`PinnedHTTPTransport`/`PinnedAsyncHTTPTransport` 单次解析并按 IP 绑定连接（保留 `Host` 与 `str` SNI） |
| `4e591ae` | 客服无答案护栏 + 取消 `auto_top_k` 伪引用 + HITL 投递门禁 + 工作流 RBAC + 日报重发租户隔离 + `tiktok_im` 映射 | 之前无引用候选会被包装为正式引用，未审批/驳回的高风险草稿可经 `/deliver` 绕过审批，`cs_agent` 可直调上架/日报工作流，日报重发接口缺 `tenant_id` 过滤。现全部闭合，52/52 无答案查询在无直接依据时被确定性阻断并转人工 |
| Iteration 3 | `.github/workflows/ci.yml` 增加 `backend-postgres`（`pgvector/pgvector:pg16`），新增 `scripts/continuous_verify.py` 一键连续校验脚本 | 过去 PG 仅靠手工验证且无统一校验入口；现在一条命令跑完密钥扫描、Alembic SQLite、离线渠道、SQLite pytest、Docker PG+pgvector pytest 与前端类型/打包校验 |

逐条细节与历史提交记录见 [PROGRESS.md](PROGRESS.md) 尾部 `2026-12-23` 节，接口契约见 [API_CONTRACT.md](API_CONTRACT.md)。

---

## 2. 2026-12-23 实测基线（2026-12-23，`python3 scripts/continuous_verify.py --with-docker-pg`）

| Gate | 数值 / 状态 | 备注 |
| --- | --- | --- |
| `secret-hygiene` | **PASS**（0.20s） | 扫描 262 个已跟踪文件，0 问题，无 `.env` 入库 |
| `backend-schema` | **PASS**（4.14s） | Alembic SQLite 从零建库 27 张表一致 |
| `backend-offline` | **PASS**（1.32s） | `csv_file` 可用，4 个平台均 `not_configured` |
| `backend-sqlite` | **PASS**（`182 passed, 1 skipped in 11.86s`） | 较基线 `161 passed` 新增 21 个安全/护栏/隔离回归 |
| `backend-postgres` | **PASS**（`182 passed, 1 skipped in 13.83s`） | 真实 Docker `pgvector/pgvector:pg16` + 迁移 + 一次性空库 |
| `frontend-build` | **PASS**（22.03s） | `tsc --noEmit` 0 error，Vite 生产构建无 >500 kB chunk 告警 |

注：当前沙盒未安装本地 Ollama，因此 `tests/e2e/test_three_core_workflows.py:52` 的 live LLM 用例在 SQLite 和 PG 上均如实 `skipped`（1 项）。

---

## 3. 已知边界与仍未解决项（诚实保留）

### 中 · Live Ollama 实测与 `337.78 ms` 计时差异未收敛
- 本机无 Ollama 服务，`scripts/cs_eval.py` 新增的 `unanswerable` live LLM 用例及三大工作流真模型 E2E 需在带 Ollama 或云端 LLM 凭据的环境复跑。
- 历史 `337.78 ms` vs `42 ms` 检索耗时差异仍未查实，引用检索耗时时不要使用该数值。

### 中 · 浏览器登录页交互受沙盒策略拦截
- 浏览器子代理访问 `http://localhost:5173/login` 返回 200，但提交 `POST /api/v1/auth/login` 在浏览器环境被拦截返回 `403 Forbidden`（未到达 uvicorn）。已通过同源 Vite 代理（`http://localhost:5173` → `127.0.0.1:8000`）完成实时 HTTP 复核（登录 200、模拟仪表盘 200、无答案草稿 `reference_only`、未审批 `/deliver` 403、渠道未配置）。

### 中 · reranker 实测零收益
- 156 条查询重排前后正确文档名次全部持平，默认关闭、`rerank: true` 显式开启。

### 低 · 真实平台链路全部未打通
- Amazon（SigV4 + LWA）、TikTok Shop（HMAC）、eBay（`createOffer` + `publishOffer`）都只有请求映射，没有真实签名与调用；Shopify 只到草稿。必须继续如实返回 `NOT_CONFIGURED`。

### 已解决（本轮闭环，勿重复修）
- 模型端点 & Webhook 出站 SSRF / DNS-rebinding / 非白名单 fake-ip / DNS 失败放行 → 已由 `outbound_guard.py` 闭合。
- 客服无答案查询强行引用候选并自动投递 → 已由 `answerability_service.py` + 移除 `auto_top_k` 闭合（52/52 无答案阻断）。
- 高风险客服草稿经 `POST /support/sessions/{id}/deliver` 绕过审批 → 已强制 403 门禁。
- `cs_agent` 直调 `POST /workflows/{product_listing,daily_operation_report}/trigger` → 已强制 403 门禁。
- `POST /reports/dispatch/process-due` 跨租户处理 → 已补 `tenant_id` 过滤。
- `tiktok_im` 渠道报「未知渠道」→ 已映射 `tiktok_shop`。
- CI 缺失 PostgreSQL + pgvector 验证 → 已加入 `backend-postgres` Job 与 `scripts/continuous_verify.py`。

---

## 4. 一键复跑入口

```bash
# 全量连续校验（含 Docker PostgreSQL 16 + pgvector + 前端 + 密钥检查）
python3 scripts/continuous_verify.py --with-docker-pg

# 无 Docker 时跳过 PG
python3 scripts/continuous_verify.py

# 指向已有 PostgreSQL 实例
python3 scripts/continuous_verify.py --postgres-url postgresql+psycopg://cb_user:cb_password@127.0.0.1:5432/crossborder_db
```

---

## 5. 文档地图

| 文档 | 用途 |
| --- | --- |
| [PROGRESS.md](PROGRESS.md) | 逐轮实测记录，数字的唯一出处 |
| [ACCEPTANCE_2026-12-01.md](ACCEPTANCE_2026-12-01.md) | 独立验收 agent 的原始报告 |
| [API_CONTRACT.md](API_CONTRACT.md) | 接口契约（含 `answerability`、`reference_candidates`、403 门禁） |
| [EVALUATION.md](EVALUATION.md) | RAG 评测的权威数据与复算口径 |
| [LLM_FAILURE_DIAGNOSIS.md](LLM_FAILURE_DIAGNOSIS.md) | 历史 LLM 故障完整归因 |
| [INTERVIEW_QA.md](INTERVIEW_QA.md)、[DEMO_SCRIPT.md](DEMO_SCRIPT.md) | 面试问答与演示脚本 |

---

## 6. 交接时的三条底线

1. **不编数字**。每个结论要么有命令输出，要么标注"未复验/skipped"。
2. **不静默改历史**。`PROGRESS.md` 一律追加，发现错误加「更正」。
3. **不假装外部系统成功**。未打通的渠道继续返回 `NOT_CONFIGURED`。
