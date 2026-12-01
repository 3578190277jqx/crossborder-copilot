# CrossBorder Copilot 前后端验收报告

2026-12-01 · `master` · `22b38e8`

## 1. 验收结论

**可作为模拟环境交接基线。真实渠道发布验收有阻塞，生产启用可配置模型端点前仍需验证出站安全边界。**

验收前工作区干净。实际 `HEAD` 与验收文档指定的 `bdbfdfa` 不同，经 `git diff --name-only bdbfdfa..HEAD` 核对，仅新增验收说明，前后端和 Compose 源码相同，因此继续验收 `22b38e8`。历史版本 `4b22290` 使用 `git archive` 导出到忽略目录复跑。验收过程中未切换分支、未推送、未打标签，产品代码及 `PROGRESS.md` 未改动。

## 2. 与 reviewer 断言有差异的项目

| 编号 | 实测与判断 |
| --- | --- |
| A1 · fake-IP | 本机 DNS 返回 `198.18.0.170`，DeepSeek 端点通过配置校验，复现了兼容修复。仅验证了配置入口的行为，出站安全见第 3 节。 |
| A6 · 全量 | 当前 SQLite `127 passed in 108.90s`。`117` 是历史版本的数量。 |
| B3 · fused 分数 | 两组中位数均为 `1.000`，可回答组和无答案组最小值分别为 `0.550` 和 `0.838`。最小值差异无法支持“整体高于”。按 `score < 0.90` 拒绝时，拦下 `1/52` 条无答案、误拒 `54/156` 条有答案，与进度文档所写「无答案始终是 0」不符。`0.60` 阈值则是 `0/52` 和 `44/156`。 |
| B5 · cosine 阈值 | 独立复算确认 `cosine < 0.55` 拒绝 `25/52` 条无答案和 `19/156` 条有答案，拒绝准确率为 `25/44 = 56.8%`。脚本按 `blocked_rate - 2 × kill_rate` 从离散阈值中选出该点。结论限于本数据集、融合榜首的原始 cosine 和当前拒绝方向。 |
| B6 · 计时 | 复跑同一份语料和同一模型。在 Windows 宿主经 `127.0.0.1` 调用 Ollama，基础检索 P50/P95 为 `41.103/50.725 ms`，在容器经 `host.docker.internal` 调用同一宿主 Ollama 为 `45.411/51.598 ms`。两条路径本次都接近原记录的 `42.343 ms`，没有复现 `337.78 ms`。网络路径不同是事实，现有证据无法把历史差值归因于路径。 |
| C3 · PostgreSQL | 从本地 Compose PostgreSQL 创建一次性空库，全量通过 `127 passed in 121.77s`，验收后已删除该测试库。历史和本次耗时有差异，通过数量一致。 |
| D1 · 前端失败提示 | 徽标共享「未确认执行结果」，混合了网络失败、平台 HTTP 错误和 2xx 缺少回执三种情况。立即结果与历史详情仍展示可用的 HTTP 状态和错误文本，普遍“掩盖原因”的表述过重。即时 toast 对缺少回执的情况使用「未上架」，有可能把未知状态描述成确定结果。见 [Products.tsx](../frontend/src/pages/Products.tsx#L249)。 |
| D3 · 无答案 | `52/52` 是检索返回候选的数量。它说明候选存在无法证明知识库可回答，未测量最终答案的幻觉率。对高风险客服问题，先验证有依据的回答、拒答和转人工有业务价值。现有 7 条客服样本仍不足以比较全量业务风险。 |

### B5 计算口径复核

四组标签均为原样读取，`exact`、`paraphrase`、`cross_language`、`unanswerable` 各 52 条，仅 `unanswerable` 进入无答案组。使用排序后的 `bisect_left` 独立统计严格小于阈值的记录，与扫描脚本计数相同。分位数实现按 `round(q * (n - 1))` 取样本值，中位数另用 `statistics.median`，分位数算法不参与拒绝计数。可回答组 cosine 范围 `0.404–0.811`，无答案组 `0.430–0.714`，两组重叠。原始 cosine 指融合排序榜首的向量分数。见 [扫描脚本](../backend/scripts/rag_answerability_scan.py) 和 [评测记录](EVALUATION.md#4-p3-rag-检索对照2026-12-01)。

### `PROGRESS.md` 重建检查

**已重建字段的一致性通过。** 重建节首明确注明覆盖事故及「措辞非原文」。四组样本量、分组 R@1、总体检索指标、156 条排名无变化和原 22 条基线与 `EVALUATION.md` 相符。独立复跑的数据集 SHA-256 为 `61858843610398c1021cdd1610d57420ff35a23b73e3d0b4759991d76e496ddb`，与记录一致。

按其它交接材料对照，重建节有四类可确认的摘要缺项，详情仍可从引用文档追溯。

1. P3 分组 R@5、MRR 和三个具体错例保存在 `EVALUATION.md`。52 条无答案全部有候选的事实写在后续复验节。
2. P3 首次运行的基础检索与重排耗时、索引耗时、嵌入用量和模型摘要保存在 `EVALUATION.md`。重建节未逐项转录。
3. Docker 整栈、迁移和 Nginx 三条业务 E2E 的阶段记录在 `HANDOVER_2026-12-01.md` 可追溯，当前进度文档没有对应的阶段验收小节。
4. P2 多变体、主图引用、渠道预览、审批门禁与 dry run 审计验证在 `HANDOVER_2026-12-01.md` 和 `API_CONTRACT.md` 可追溯，当前进度文档没有对应的 P2 阶段验收小节。

现有材料能证明已重建数据一致，无法确认覆盖前的原文与未被其它文档记录的内容是否齐全。见 [重建说明](PROGRESS.md#L591)、[详细评测](EVALUATION.md#L22)、[项目交接](HANDOVER_2026-12-01.md#L13) 和 [接口契约](API_CONTRACT.md)。

## 3. 额外发现（按严重度）

### 高 · Amazon 明确拒绝时仍写入 `delivered`

在内存数据库和模拟 HTTP 响应中，Amazon 返回 HTTP 200、`status=INVALID` 并附 SKU 时，本地审计记录为 `delivered`，商品推进为 `exported`。当前映射器使用响应里的 `sku` 作为外部编号，服务只以 2xx 与非空编号判断送达。Amazon 的 `INVALID` 表示该提交未被接受处理。真实发布验收在此处阻塞。见 [Amazon 映射](../backend/app/services/listing_mapper.py#L322)、[发布判定](../backend/app/services/listing_publish_service.py#L366) 和 [Amazon putListingsItem](https://developer-docs.amazon.com/sp-api/reference/putlistingsitem)。

在 `backend` 中运行本机留存的回归脚本。脚本使用模拟传输，不访问 Amazon 或修改业务数据库。

```powershell
.\.venv\Scripts\python.exe -X utf8 data/final-acceptance/amazon-invalid-audit.py
```

本次输出 `provider: INVALID audit: delivered reason: delivered external id: SIM-001 product: exported`。脚本位于 Git 忽略目录。回归判据应检查明确拒绝时审计和商品均不推进到成功状态。

### 高 · 模型端点校验不足以确认生产出站边界

fake-IP 命中时校验返回允许，未验证代理来源或最终目的地，DNS 查询失败也允许保存。后续模型测试直接使用已保存 URL，HTTP 客户端发请求时没有绑定到校验批准的地址。IANA 将该网段标为可转发、非全球可达，代理可使用 fake-IP 建立地址映射。因此，“不具全球可达性”不足以证明本地、代理或服务网络不可达。验收仅检查代码与校验行为，未建立实际可利用链路。见 [模型端点校验](../backend/app/core/security.py#L212)、[配置保存](../backend/app/api/v1/models_config.py#L69)、[模型测试](../backend/app/api/v1/models_config.py#L114)、[IANA 地址登记](https://www.iana.org/assignments/iana-ipv4-special-registry/iana-ipv4-special-registry.xhtml) 和 [Mihomo DNS 文档](https://wiki.metacubex.one/config/dns/#fake-ip-range)。

本地复核命令只运行既有校验回归。

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/test_security_hardening.py -q
```

### 中 · 阈值扫描可能静默漏计样本或混入降级分数

`collect()` 跳过无候选查询，未使用返回的检索元数据，缺失的 `vector_score` 被写作 `0.0`。如果后续语料出现零候选或嵌入降级，样本分母或原始 cosine 分布可能变化而无提示。本次结果完整覆盖 208 条查询。见 [扫描样本采集](../backend/scripts/rag_answerability_scan.py#L63)。

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/rag_answerability_scan.py
```

## 4. 本次无法复验

- 缺少真实店铺、平台授权和真实 webhook 环境。Shopify、Amazon SP-API、TikTok Shop 与 eBay 的实际鉴权、提交和送达均未验。模拟渠道保持 `NOT_CONFIGURED`，也没有向真实客户发消息。
- 生产部署的 DNS、代理和出站策略未提供，不能确认 fake-IP 分支的实际可利用性或生产防护效果。A1–A5 只覆盖配置校验与本机 DNS 场景。真实 DeepSeek 调用未纳入本次验收。
- 缺少 `337.78 ms` 那次的逐请求计时及运行状态，历史慢点原因未查实。GitHub Actions 的实际运行状态未检查。
- 现存文件没有覆盖前的完整 `PROGRESS.md` 原文，无法确认全部历史记录是否齐全。

## 5. 已确认的关键结果

### 后端与基础设施

- **A2–A5、A7**　元数据地址及 fake-IP 字面量均被拒绝，字面量分支不调用 DNS，模拟 DNS 返回私网地址也被拒绝。安全专题 `6 passed in 2.34s`。历史 `4b22290` 为 `1 failed, 115 passed in 54.73s`，失败用例是 `test_rbac_adapter_and_encrypted_model_config`，预期 HTTP 200，实测 HTTP 400。
- **C1、C2**　Compose 四个服务可用。后端 `/health` 为 `{"status":"ok"}`，Nginx HTTP 200，PostgreSQL `16.16`，pgvector `0.8.7`，Redis `PONG`，Alembic `d1b7936eb51f (head)`。SQLite 空库和 Compose PostgreSQL 均与 27 张模型表一致。`knowledge_chunks` 共有 7 条，7 条均有向量，最小与最大维度均为 1024。
- **C4**　日报、上架、客服三条 E2E 经 Nginx 均输出 `ALL CHECKS PASSED`。日报重复请求命中幂等，本次生成内容为 `no_claims`，数字核查项为 0。上架 CSV 可下载，dry run 审计数量保持 `6 → 6`。客服模拟评测 `7/7`，高风险 E2E 有一条缺少证据的陈述并触发转人工，退款流程保持人工审批。相关业务数据的来源为 `simulated`。
- **C6**　既有回归确认 2xx 缺少平台编号时写入 `failed`，原因 `unconfirmed_response`，审批状态不被推进。Amazon 明确拒绝且附 SKU 的情况属于额外发现。

### 前端

- **C5**　生产构建处理 `2149` 个模块，`✓ built in 5.12s`，没有超过 500 kB 的 chunk 告警。实际浏览器观察到登录页未加载图表包，进入仪表盘才加载仪表盘与图表 chunk，canvas 正常显示。
- 浏览器核对了导入商品的审批按钮禁用、`CB-P2-BOTTLE` 的两个变体和一张主图、切换渠道后清除旧预览、TikTok 图片上传前置提示、Shopify 缺授权提示。浏览器流程通过 Compose Nginx 访问。

### RAG 与启用决定

- **B1、B2、B4、D2**　208 条模拟评测的 156 条有答案查询为 `R@1 92.31%`、`R@3 96.79%`、`R@5 99.36%`、`MRR 0.9505`，重排前后正确文档名次全部持平。原 22 条基线为 `R@1 95.45%`、`R@3/R@5 100%`、`MRR 0.9773`、完全未命中 `0/22`。独立复跑使用同一 `bge-m3:latest` 模型摘要。两组原始 cosine 重叠，重排继续 opt-in 有实验依据。

本机原始产物位于 `backend/data/final-acceptance/`，其中 `rag-host.json`、`rag-container.json` 包含逐例指标，`report_e2e.log`、`listing_e2e.log`、`cs_e2e.log`、`cs_eval.log` 包含业务验证输出。该目录由 Git 忽略。
