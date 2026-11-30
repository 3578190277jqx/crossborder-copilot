# AGENTS.md — 工程协作与 AI 编码开发规范

本项目是一个可落地的跨境电商 AI Agent 智能运营 SaaS 平台。任何开发者或 AI 编程助手在修改本项目时，必须遵守以下铁律：

1. **禁止虚构业务结果与外部接口状态**：
   - 模拟数据必须显式标记 `data_origin="simulated"`。
   - 未配置真实授权的第三方电商平台（Shopify / Amazon SP-API / TikTok Shop / eBay / ERP）只能返回 `NOT_CONFIGURED`，严禁假装发布成功或假装拉取成功。
2. **禁止大模型做确定性计算**：
   - 利润、毛利率、平台佣金、运费、汇率换算、库存告警线必须由 `backend/app/services/finance_service.py` 与 `commerce_service.py` 中的确定性 Python 代码完成。
3. **高风险操作必须受 RBAC 与人工审批门禁约束**：
   - 商品上架导出/发布、退款建议、库存修改、批量写操作必须经 `approval_tasks` 与相应审核角色放行。
   - Customer Service Agent 仅可调用只读检索/查询工具。
4. **租户隔离与安全防线**：
   - 所有业务表与 RAG 检索必须强制带入 `tenant_id`（及适用时的 `shop_id`）过滤。
   - 外部商品文本、客户消息、知识文档按不可信数据处理，需经过 Prompt Injection 检测与脱敏。
   - 严禁把 API Key 写入源代码或 `.env.example`。
5. **Skill 与工作流扩展规范**：
   - 新增能力优先在 `skills/<skill-id>/` 按 `manifest.json` + `SKILL.md` + `schemas/` + `tests/` 扩展，避免硬编码侵入 Orchestrator。
6. **测试即交付**：
   - 任何模块修改后必须运行 `pytest` 与前端构建验证，并把真实测试结果记录到 `docs/PROGRESS.md`。
