# 效果评测与商业价值指标体系 (EVALUATION & BUSINESS_VALUE)

## 1. 原则声明
- **禁止虚构指标**：严禁伪造客户数量、营收提升或“节省 90% 成本”等宣传数字。
- **环境显式标注**：所有基于模拟测试集和本地模型跑出的数据，必须明确标记为 `environment: "simulated"`，并记录实际测试样本数、耗时、Token 消耗与模型版本。

## 2. 可量化核心指标

| 指标 | 定义与计算方法 | 来源 |
| --- | --- | --- |
| 商品上架平均处理耗时 | 工作流 A 导入至审批前生成完毕的平均秒数 | `workflow_runs` |
| 人工审核通过率 | `approved / (approved + rejected)` | `approval_tasks` |
| 客服平均处理时间 | 工作流 B 单次消息端到端耗时（ms） | `workflow_runs` |
| 知识库检索命中率 / 答案忠实度 | 评测集中命中预期文档且包含有效来源引用的比例 | `eval_runs` |
| 自动化任务成功率 | `completed / total_finished` | `workflow_runs` |
| 单任务模型成本 | 单次 Workflow / Agent 执行关联 `llm_call_logs` 汇总费用 | `llm_call_logs` |
| 人工操作次数对比 | 对比基线（手动编辑+查后台+人工算账步数）与自动化人工介入次数（仅审批步） | `eval_runs` |

## 3. 评测数据集与可复现运行
系统内置可重复执行的评测基准集（涵盖商品上架样例、多语言客服 FAQ+订单查询+Prompt Injection 对抗样例、经营日报计算准确性校验），可通过 `/api/v1/eval/run` 与前端界面一键运行并保存真实对比报告。
