# 系统架构设计 (ARCHITECTURE)

## 1. 架构总览

系统初期采用**模块化单体架构（Modular Monolith）**，以降低跨服务调用复杂度，确保事务一致性与开发迭代效率。所有模块按职责严格分层，未来可按边界拆分为独立 Worker 或微服务。

```mermaid
flowchart TB
    UI["React + TypeScript + Tailwind + ECharts (SaaS Workbench)"]
    API["FastAPI REST + SSE Gateway"]
    AUTH["Auth / RBAC / PII Masking / Prompt Injection Guard"]
    ORCH["Agent Orchestrator (Intent, Routing, Planning, Trace)"]
    WF["LangGraph Stateful Workflow Engine (Persist / Retry / Pause-Resume / HITL)"]
    SKILLS["Pluggable Skills Registry (skills/*/manifest.json + SKILL.md)"]
    SVC["Deterministic Business Services (Product / Finance / Commerce / RAG / Approval / Eval)"]
    LLM["Unified LLM Gateway (Ollama / Gemini / OpenAI / DeepSeek / OpenAI-Compatible)"]
    ADP["Commerce Provider Adapters (Mock / CSV-Excel / Shopify* / Amazon* / TikTok* / ERP*)"]
    DB[("PostgreSQL + pgvector (or Local SQLite Dev)")]
    CACHE[("Redis / Async Scheduler & Queue")]

    UI --> API
    API --> AUTH
    AUTH --> ORCH
    AUTH --> WF
    ORCH --> SKILLS
    WF --> SKILLS
    ORCH --> SVC
    WF --> SVC
    SKILLS --> LLM
    ORCH --> LLM
    SVC --> ADP
    SVC --> DB
    WF --> DB
    LLM --> DB
    WF --> CACHE
```

---

## 2. 分层职责原则

1. **展示层 (`frontend/`)**：
   - React + TypeScript + Tailwind CSS + ECharts。
   - 通过 REST API 与 SSE（Server-Sent Events）获取实时 Agent 执行进度、工具调用结果和审批请求。
   - 不做纯聊天框；按企业运营台组织 13 个核心功能视图。

2. **接口与安全层 (`backend/app/api/`, `backend/app/core/security.py`)**：
   - JWT 身份认证 + RBAC 细粒度权限控制。
   - `tenant_id` 与 `shop_id` 从认证上下文与请求作用域双重校验，防止跨租户越权访问。
   - Prompt Injection 检测、日志敏感信息脱敏、API Key 对称加密落库。

3. **智能编排层 (`backend/app/agents/`, `backend/app/workflows/`)**：
   - **Agent Orchestrator**：负责意图识别、任务分类、单 Agent 或工作流路由、动态发现匹配 Skills、记录 `AgentTrace` 与 `AgentSpan`。简单任务走单 Agent 或直接确定性 Service，不强行多 Agent 协作。
   - **领域 Agent**：
     - `ProductAgent`：标题、描述、SEO、多语言本地化、合规辅助分析。
     - `CustomerServiceAgent`：意图识别、RAG 检索、订单/物流工具调用、带引用回复与转人工评估。
     - `OrderAgent`：订单查询、物流状态分析、异常辅助研判。
     - `OperationAgent`：接收确定性财务结果，产出异常洞察与运营优化建议。
   - **LangGraph Workflow Engine**：管理跨步骤、长周期、需要失败重试和人工审批暂停/恢复的流程，每一步节点状态写入 `workflow_runs` 与 `workflow_node_logs`。

4. **可插拔能力层 (`skills/`, `backend/app/skills/`)**：
   - 启动时扫描 `skills/` 下独立目录，解析 `manifest.json`（机器可读契约）和 `SKILL.md`（业务知识与执行规范）。
   - 支持注册、启用/禁用、版本管理、权限/风险等级校验、独立沙盒测试和执行日志记录。

5. **确定性业务服务层 (`backend/app/services/`)**：
   - 利润、佣金、运费、汇率、库存告警、CSV 解析与导出、文件分块、权限检查均由纯 Python 确定性代码实现。
   - **严格禁止大模型执行金额与财务公式计算**。

6. **模型网关层 (`backend/app/llm/`)**：
   - 统一封装 Ollama（默认本地零成本可运行：`qwen2.5:7b` / `bge-m3`）、Gemini、OpenAI、DeepSeek、OpenAI-Compatible。
   - 内置超时控制、指数退避重试、Token 计数、成本估算与 `llm_call_logs` 持久化。

7. **外部适配器层 (`backend/app/adapters/`)**：
   - 定义统一抽象 `CommerceProviderInterface`（商品拉取/导出、订单查询、物流跟踪、库存读取）。
   - Phase 1 优先落地 `MockCommerceProvider`（明确标记 `simulated`）与 `CSVExcelAdapter`（支持真实企业导表导入导出）。
   - Shopify / Amazon SP-API / TikTok Shop / eBay / ERP / Logistics 保留标准化适配器接口桩，未配置真实凭证时明确返回 `NOT_CONFIGURED`，绝不伪造成功状态。

8. **数据与检索层 (`backend/app/models/`, `backend/app/services/rag_service.py`)**：
   - 生产环境使用 PostgreSQL 16 + `pgvector` + Redis。
   - 本地轻量开发/CI 测试支持 SQLite + 内置向量余弦检索（同套 SQLAlchemy 模型与严格 `tenant_id` 过滤），确保在未启动 Docker 时仍可完整运行真实持久化与端到端测试。
