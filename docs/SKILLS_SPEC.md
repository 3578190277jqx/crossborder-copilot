# Pluggable Skills Registry 协议规范 (SKILLS_SPEC)

## 1. 设计目标
- **业务能力插件化**：新增业务能力时，仅需在 `skills/<skill-name>/` 目录下新增符合规范的目录，无需改动 Agent Orchestrator 核心调度代码。
- **人机双可读**：`SKILL.md` 为领域专家与 AI 提供业务规范、Prompt 约束与边界说明；`manifest.json` 提供结构化契约用于自动发现、Schema 校验、权限与风险门控。

## 2. 标准目录结构
```text
skills/<skill-id>/
├── SKILL.md           # 人类与 Agent 可读的业务知识、执行规范、禁令与样例
├── manifest.json      # 机器可读注册清单（版本、权限、风险、Schema、执行器配置）
├── schemas/
│   ├── input.schema.json
│   └── output.schema.json
├── scripts/           # 可选：确定性 Python 脚本或后处理脚本
├── references/        # 可选：合规词库、模板或行业参考文档
└── tests/             # 独立测试用例（供 CLI / Skills 管理中心单测运行）
    └── cases.json
```

## 3. `manifest.json` 规范字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | string | 全局唯一 kebab-case 标识，如 `product-title-generator` |
| `name` | string | 展示名称 |
| `version` | string | SemVer 版本号，如 `1.0.0` |
| `category` | string | 所属领域：`product` / `customer_service` / `order` / `operation` |
| `description` | string | 适用业务场景描述（用于 Orchestrator 动态路由发现） |
| `execution_mode` | string | `llm`（大模型推理+Schema校验）/ `deterministic`（纯确定性脚本）/ `hybrid`（先确定性计算再AI解释） |
| `entry_script` | string? | 当模式为 `deterministic` 或 `hybrid` 时执行的脚本路径 |
| `required_tools` | string[] | 依赖的工具白名单 |
| `permission_level` | string | 最低调用权限：`read` / `write` / `admin` |
| `risk_level` | string | 风险等级：`low` / `medium` / `high` |
| `requires_human_approval` | boolean | 是否涉及高风险且默认需要人工审批 |
| `allowed_agents` | string[] | 允许调用此 Skill 的 Agent 列表 |
| `timeout_seconds` | integer | 单次执行超时时间 |
| `exception_rules` | object | 失败重试次数、降级策略（`fallback` / `escalate`） |
| `input_schema` | string | 相对路径，指向 `schemas/input.schema.json` |
| `output_schema` | string | 相对路径，指向 `schemas/output.schema.json` |

## 4. 第一阶段交付 Skills 清单

| Skill ID | 模式 | 风险等级 | 需审批 | 核心职责 |
| --- | --- | --- | --- | --- |
| `product-title-generator` | `llm` | `low` | 否 | 生成符合目标平台字符限制与搜索习惯的标题 |
| `product-description-generator` | `llm` | `low` | 否 | 生成结构化卖点（Bullet Points）与详述文案 |
| `multilingual-localization` | `llm` | `low` | 否 | 英/德/日/西/法等跨境本地化翻译与度量单位提示 |
| `listing-compliance-check` | `hybrid` | `medium` | 建议复核 | 确定性违禁词/属性规则 + AI 语义违规排查 |
| `customer-intent-classifier` | `llm` | `low` | 否 | 识别客户语言、意图类别、情绪及紧急程度 |
| `knowledge-retrieval` | `deterministic` | `low` | 否 | 租户隔离向量+关键词混合检索并输出带分数引用 |
| `customer-reply-generator` | `llm` | `medium` | 条件审批 | 严格基于知识库与工具事实生成带引用的多语言回复 |
| `order-status-query` | `deterministic` | `low` | 否 | 查询租户内真实/模拟订单明细与状态 |
| `logistics-tracking` | `deterministic` | `low` | 否 | 查询物流节点、轨迹、签收与预计时效 |
| `order-anomaly-detection` | `deterministic` | `medium` | 是(处置时) | 识别超时未发货、揽收停滞、高退货风险订单 |
| `profit-calculator` | `deterministic` | `low` | 否 | 精确计算销售额、成本、佣金、运费、汇率、毛利 |
| `inventory-alert` | `deterministic` | `low` | 否 | 检测低于安全库存及断货天数预警 SKU |
| `daily-operation-report` | `hybrid` | `low` | 否 | 汇总确定性财务/库存数据并由 AI 生成归因与建议 |
