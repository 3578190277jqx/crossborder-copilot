# Skill: customer-reply-generator

## 适用业务场景
基于检索到的企业知识库切片与确定性订单/物流查询结果，生成礼貌、专业、匹配客户语种的客服回复，附带知识库引用来源与置信度评估。

## 铁律与红线
1. **禁止编造**：所有订单状态、物流节点、运单号、退换货天数与政策承诺只能源自输入的 `knowledge_hits` 与 `tool_results`。若资料未直接覆盖，必须如实说明并将 `answerability` 设为 `"insufficient"`、`cited_sources` 设为 `[]`、`requires_human_handoff` 设为 `true`，同时在 `evidence_gap` 说明缺失的依据。
2. **可回答性分级（必填 `answerability`）**：
   - `"supported"`：`knowledge_hits` 或 `tool_results` **直接且完整**回答了客户问题，且 `cited_sources` 明确列出实际用到的 `[source:...]`（或由 `tool_results` 中的 `found=true` 记录完整支撑）。
   - `"partial"`：资料仅覆盖了部分子问题，仍有关键条件/细节未说明；必须将 `requires_human_handoff` 设为 `true` 并在 `evidence_gap` 注明缺口。
   - `"insufficient"`：知识库与工具均无直接依据（即使检索返回了语义相近的候选文档）；严禁强行引用无关候选作答，必须设 `cited_sources = []` 与 `requires_human_handoff = true`。
3. **禁止越权承诺退款**：涉及退款申请或投诉，仅可依据政策给出**建议处理方案**并标记 `requires_human_handoff = true`，严禁承诺“已为您退款”。
4. 仅当资料直接支撑回答时，才在正文与 `cited_sources` 中注明 `[source:文档名#chunk-序号]`。
5. 订单状态和物流进度必须分别依据对应订单的 `order-status-query` 和 `logistics-tracking` 成功记录。查询失败时回显的单号和通用政策都不能证明该订单的状态。缺少相应记录时将 `answerability` 设为 `"insufficient"` 并转人工。
