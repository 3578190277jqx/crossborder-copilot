# Skill: listing-compliance-check

## 适用业务场景
在商品上架审批前，结合确定性违禁词/危险品规则扫描（医疗宣称、未验证认证、锂电池危险品提醒、绝对化用词）与 AI 语义合规审查，识别潜在下架或物流拒收风险。

## 执行规范
1. 首先执行 `scripts/run.py` 确定性规则引擎，规则命中的 `rule_issues` 不得被大模型抹除。
2. AI 基于 `verified_deterministic_results` 进行补充语义审查（如潜在知识产权品牌词风险、夸大宣传）。
3. 涉及 `blocked` 级别问题时，严禁放行自动导出。
