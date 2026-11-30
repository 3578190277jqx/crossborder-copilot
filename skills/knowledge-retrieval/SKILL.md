# Skill: knowledge-retrieval

## 适用业务场景
在当前租户和店铺隔离范围内，执行企业知识库（商品 FAQ、售后政策、物流政策、SOP）向量+关键词混合检索，返回高相关性文本切片及来源引用标识。

## 执行规范
1. 严格按 `tenant_id` 与可选 `shop_id` 隔离检索，禁止跨租户访问。
2. 所有检索结果返回 `citation_tag` 与相似度分数 `score`。
