# 工作流引擎设计 (WORKFLOW_DESIGN)

## 1. 工作流状态与可靠性机制
所有工作流基于 **LangGraph `StateGraph`** 编排，并由数据库表 `workflow_runs` 与 `workflow_node_logs` 持久化运行时状态：
- **状态枚举**：`pending` → `running` → `waiting_approval` → `completed` / `failed` / `cancelled`
- **幂等性**：支持传入 `idempotency_key`，同一键在未强制重跑时返回已存在运行实例，避免重复导入或重复发送报告。
- **失败重试与超时控制**：每个节点包装超时控制（`asyncio.wait_for`）及可配置重试次数；失败原因、堆栈摘要及输入输出快照记录至 `workflow_node_logs`。
- **暂停与人工恢复**：当工作流运行至人工审批门禁节点时，创建 `approval_tasks` 记录，挂起并置状态为 `waiting_approval`；待审核员批准或驳回后，通过 `resume_workflow` 从断点继续执行或安全中止。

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
    N7 -->|批准| N8["8. 导出上架包 / 调用已授权适配器"]
    N7 -->|驳回| N9["8b. 标记需修改并归档"]
    N8 --> N10["9. 记录结果与耗时"]
```

### 工作流 B：智能客服 (`customer_service`)
```mermaid
flowchart LR
    B1["1. 接收与安全清洗"] --> B2["2. 语言识别与意图分类"]
    B2 --> B3["3. 租户隔离 KB 检索"]
    B3 --> B4{"需查询订单/物流?"}
    B4 -->|是| B5["4. 调用确定性订单/物流工具"]
    B4 -->|否| B6["5. 生成带引用回复"]
    B5 --> B6
    B6 --> B7["6. 置信度与高风险规则检查"]
    B7 -->|置信度达标且低风险| B8["7a. 输出自动回复建议"]
    B7 -->|低置信度/退款/投诉| B9["7b. 转人工/生成审批单"]
    B8 --> B10["8. 记录会话与质量指标"]
    B9 --> B10
```

### 工作流 C：经营日报 (`daily_operation_report`)
```mermaid
flowchart LR
    C1["1. 定时/手动触发"] --> C2["2. 采集周期订单与库存快照"]
    C2 --> C3["3. 确定性财务与异常指标计算"]
    C3 --> C4["4. Operation Agent 归因与建议"]
    C4 --> C5["5. 保存日报 & 推送已配置渠道"]
```

### 工作流 D（Phase 2 扩展预留）：异常订单处理 (`order_anomaly`)
已在架构与 `order-anomaly-detection` Skill 中预留检测接口与基础能力，待 Phase 2 完整接入事件触发器与自动化处置规则。
