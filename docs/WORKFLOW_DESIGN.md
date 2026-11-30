# 工作流引擎设计 (WORKFLOW_DESIGN)

## 1. 工作流状态与可靠性机制
所有工作流基于 **LangGraph `StateGraph`** 编排，并由数据库表 `workflow_runs` 与 `workflow_node_logs` 持久化运行时状态：
- **状态枚举**：`pending` → `running` → `waiting_approval` → `completed` / `failed` / `cancelled`
- **幂等性**：支持传入 `idempotency_key`，同一键在未强制重跑时返回已存在运行实例，避免重复导入或重复发送报告。
- **失败重试与超时控制**：每个节点包装超时控制（`asyncio.wait_for`）及可配置重试次数；失败原因、堆栈摘要及输入输出快照记录至 `workflow_node_logs`。
- **暂停与人工恢复（Phase 1 实际实现）**：工作流运行至人工审批门禁节点时创建 `approval_tasks` 记录、节点日志置 `paused`、工作流置 `waiting_approval` 后结束本次图执行。审核员调用 `POST /api/v1/approvals/{id}/decision` 后：
  - `approved` → 由审批服务执行**审批后导出节点**（`export_listing_package`，写入 `workflow_node_logs` 的 `step_order=7`），产出文件上架包（`delivery_status=exported_file_only`，未接平台时绝不伪造已发布），并把结果写入 `workflow_runs.output_payload.post_approval_export`，随后工作流置 `completed`；
  - `rejected` → 关联实体置 `rejected`，工作流置 `cancelled`，不产生任何导出。
  - ⚠️ Phase 1 的 LangGraph 未挂 checkpointer，因此不是"从暂停点原地恢复"，而是"由审批决策触发后续节点"：语义等价、可审计（节点日志连续），但不支持任意节点断点重放。若 Phase 2 需要真正的断点恢复/时间旅行，需接入 LangGraph checkpointer（如 `SqliteSaver`/`PostgresSaver`）。

---

## 2. Phase 1 核心工作流定义

### 工作流 A：商品智能上架 (`product_listing`)
```mermaid
flowchart LR
    N1["1. 导入与解析"] --> N2["2. 确定性数据校验"]
    N2 --> N3["3. 属性提取与归一化"]
    N3 --> N4["4. AI 标题/描述/SEO 生成"]
    N4 --> N5["5. 多语言本地化"]
    N5 --> N6["6. 合规规则+AI辅助检查"]
    N6 --> N7["7. 人工审批门禁 (PAUSE)"]
    N7 -->|批准 → 审批决策端点触发| N8["8. 导出上架包 / 调用已授权适配器"]
    N7 -->|驳回| N9["8b. 标记需修改并归档"]
    N8 --> N10["9. 记录结果与耗时"]
    N8 --> N11["10. 上架渠道推送 (PAUSE 之外的人工动作)<br/>POST /products/{id}/publish"]
    N11 --> N12{"channel"}
    N12 -->|csv_file| N13["exported_file_only（本地文件）"]
    N12 -->|shopify / amazon / tiktok / ebay| N14{"凭据齐全?"}
    N14 -->|否| N15["not_configured<br/>未发送任何请求"]
    N14 -->|是| N16{"平台字段校验?"}
    N16 -->|不通过| N17["rejected（未发送）"]
    N16 -->|通过| N18["真实 HTTP → delivered / failed"]
```

实现要点（与代码一致，勿按图臆测）：
- 节点 8 的产物是**本地文件**（`exported_file_only`），不代表平台上架；节点 10 才是真正的平台推送，且**必须由人在审批通过后再次触发**（`POST /products/{id}/publish`），不做成自动链式动作。
- 节点 10 的四种拒绝/成功状态全部落 `listing_exports` 审计行：`not_configured`（缺凭据）、`rejected`（标题超长/售价≤0/缺 SKU 等平台字段校验失败）、`delivered`（2xx，记 `external_id`）、`failed`（4xx/5xx 或网络异常，附平台原文）。
- `dry_run=true` 在任何渠道都不发请求、不写审计行，仅返回将发送的请求（凭据已脱敏为 `***`）。
- 同一商品同一渠道已 `delivered` 时不会重复推送（`force=true` 才重推），避免平台侧出现重复商品。
- 各平台请求体由 `services/listing_mapper.py` 生成，字段版本集中在该文件；换平台 API 版本只改这一处，工作流与审批门禁不动。

### 工作流 B：智能客服 (`customer_service`)
```mermaid
flowchart LR
    B1["1. 接收与安全清洗<br/>(注入检测 + PII 脱敏)"] --> B2["2. 语言识别与意图分类"]
    B2 --> B3["3. 租户隔离 KB 检索"]
    B3 --> B4{"需查询订单/物流?"}
    B4 -->|是| B5["4. 调用确定性订单/物流工具"]
    B4 -->|否| B6["5. 生成带引用回复<br/>(注入近 6 轮上下文)"]
    B5 --> B6
    B6 --> B7["6. 置信度与高风险规则检查<br/>(引用真实性校验)"]
    B7 -->|置信度达标且低风险| B8["7. 投递回复<br/>(渠道未接入则 not_configured)"]
    B7 -->|低置信度/退款/投诉| B9["7b. 转人工 + 生成审批单<br/>(workflow 暂停于 waiting_approval)"]
    B9 -->|审批通过 → 审批决策端点触发| B8b["8. 投递已批准回复<br/>(WorkflowNodeLog step_order=8)"]
    B9 -->|审批驳回| B9b["8b. 会话退回 open，草稿保持 draft"]
    B8 --> B10["9. 记录投递结果与质量指标"]
    B8b --> B10
```

实现要点（与代码一致，勿按图臆测）：
- 节点 7 与 8 共用 `support_delivery_service.deliver_reply()`；当前无任何平台授权，所以 `delivery_status` 只会是 `not_configured` 或 `in_workbench_only`，**不会**是 `sent`。
- 会话状态流转：`open` →（需人工）`escalated` →（批准后投递）`pending_delivery`；投递失败不置 `resolved`，避免"客户已解决"的假象。
- 引用：`_verify_citations()` 只保留本轮真实检索到的 `citation_tag`，模型编造的标签进 `unverified_citations` 并被丢弃（同时计入升级原因）。
- 事实校验：`grounding_service.assess_grounding()` 比对「回复中的硬事实」与「引用 chunk + 确定性工具输出」。任一事实找不到依据 → 强制人工升级，绝不自动投递。
- 投递重试：失败回复按 30s/60s/120s…（封顶 3600s）退避自动重试，最多 6 次；耗尽转 `abandoned` 并在 UI 明示需人工处理平台接入。调度器 `cs_delivery_retry_job` 每 60s 排空一次。

### 工作流 C：经营日报 (`daily_operation_report`)
```mermaid
flowchart LR
    C1["1. 定时/手动触发"] --> C2["2. 采集周期订单与库存快照"]
    C2 --> C3["3. 确定性财务与异常指标计算"]
    C3 --> C4["4. Operation Agent 归因与建议"]
    C4 --> C5["4b. 数字一致性审计<br/>叙述 vs 核算"]
    C5 --> C6["5. 保存日报（按 租户+店铺+日期 upsert）"]
    C6 --> C7{"6. webhook 已配置?"}
    C7 -->|否| C8["6a. 仅站内保存<br/>delivery_channels: not_configured"]
    C7 -->|是| C9["6b. 真实 POST（SSRF 校验后）"]
    C9 --> C10{"投递成功?"}
    C10 -->|是| C11["delivered"]
    C10 -->|否| C12["failed → 指数退避重试<br/>60/120/240… 上限 5 次"]
    C12 -->|耗尽| C13["abandoned（需人工）"]
```

**实现要点（真实行为，非设计意图）**
- **第 3 步独占所有数字**：GMV/退款/毛利/毛利率/佣金/运费/库存水位全部由 `finance_service` + `commerce_service` 计算，LLM 只写叙述。
- **第 4 步的产物必须是模型的**：`skills/daily-operation-report/scripts/run.py` 只返回 `deterministic_metrics`。曾经它返回 `executive_summary: "Deterministic KPI snapshot computed."` 的占位散文，导致报告的「AI 分析」长期是模板串；现已删除，叙述缺失即视为 skill 失败（`on_failure="fallback"` 时降级为显式「AI 经营分析不可用：…」并把执行日志记为 `degraded`）。
- **第 4b 步是不可省的**：模型写的「毛利率 62%」若与核算的 49.73% 不符，报告顶部会出现 `## 0. 数字一致性告警`，并写入 `consistency_json`；判定粒度是**同句**（跨句数字不算该指标的断言），避免把「较前 7 天增长」误读成退款率。
- **幂等**：`(tenant_id, shop_id, report_date)` 唯一，同一日期重跑是更新而不是追加，避免日报中心出现重复日期。
- **投递诚实性**：未配置 webhook 时状态为 `not_configured`，永远不写 `sent`；被策略拒绝的 URL（http、私网、元数据地址）记 `blocked` 且**不排重试**（重试不可能改变结果）；仅网络/HTTP 失败走退避重试。
- **调度**：`report_dispatch_retry_job` 每 60s 扫一次到期的 `next_retry_at`；也可用 `POST /reports/dispatch/process-due` 手动排空。


### 工作流 D（Phase 2 扩展预留）：异常订单处理 (`order_anomaly`)
已在架构与 `order-anomaly-detection` Skill 中预留检测接口与基础能力，待 Phase 2 完整接入事件触发器与自动化处置规则。
