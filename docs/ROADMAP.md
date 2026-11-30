# 开发路线图与阶段验收标准 (ROADMAP)

## Phase 0：需求分析与架构设计（当前已完成基线）
- [x] 工作区与运行环境审计（Windows, Python 3.12.13, Node 26.2.0, Docker CLI, Ollama 本地 `qwen2.5:7b` & `bge-m3`）
- [x] 输出 PRD、系统架构、数据库/API/Workflow/Skills 规范、安全与评测方案
- **验收标准**：10 份核心设计文档齐全且一致，待确认业务规则明确列出。

## Phase 1：可运行 MVP（当前核心交付阶段）
聚焦三大商业闭环与核心底座：
1. **底座能力**
   - Multi-tenant 数据库模型、Alembic 迁移、初始化模拟数据（带 `simulated` 标记）
   - JWT 认证 + RBAC + 脱敏 + Prompt Injection 防护
   - Unified LLM Gateway（Ollama / OpenAI / DeepSeek / Gemini / OpenAI-Compatible，支持切换、重试与成本记录）
   - Pluggable Skills Registry（Phase 1 全部 Skills 注册、启用/禁用、Schema 校验、独立测试）
   - Agent Orchestrator + Trace/Span 追踪 + SSE 流式推送
2. **闭环 A：商品智能上架**
   - CSV/Excel/JSON 导入 → 数据校验 → AI 标题/描述/SEO → 多语言本地化 → 合规检查 → 人工审批 → 导出上架包
3. **闭环 B：RAG 智能客服**
   - PDF/MD/TXT/CSV 知识库解析分块向量化（租户隔离）→ 意图识别 → 知识检索（带引用）→ 确定性订单/物流查询 → 回复生成与置信度检查 → 转人工/审批建议
4. **闭环 C：自动经营日报**
   - 订单与库存拉取 → 确定性利润/佣金/汇率/库存计算 → 异常检测 → Operation Agent 分析 → 日报生成与定时调度
5. **前端 SaaS 工作台**
   - 覆盖 13 个核心页面，所有交互直连后端真实 API，无虚假静态数据。
- **验收标准**：后端单元/集成/E2E 测试全部通过，前后端可独立及联调启动，三大闭环可真实跑通并查看 Trace 与评测结果。

## Phase 2：业务自动化扩展
- 订单异常检测自动化工作流（Workflow D：超时未发货、物流停滞、高风险退货待办）
- 库存预警与补货建议细化
- 真实电商平台适配器增量接入（根据企业选定优先对接 Shopify / Amazon SP-API / TikTok Shop）
- 外部通知渠道（飞书/钉钉/企微/Slack Webhook 真实联调）

## Phase 3：企业级能力强化
- 完整多企业/多店铺自助入驻与配额控制
- 工作流可视化规则配置与审批流多级配置
- 自动化回归评测 CI 与模型成本预算熔断
- 安全渗透测试与 Docker Compose 生产优化

## Phase 4：商业化准备
- 标准化演示沙盒与一键 Demo 重置
- 企业接入指南、管理员/运营操作手册
- 创业项目申请展示材料与真实企业试运行效果对比报告
