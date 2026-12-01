# 验收指令：核对 reviewer 在 2026-12-01 这一轮做的事

## 你的角色

你是验收者，不是继承者。这个仓库上一个 agent（下称 reviewer）刚做了一轮修复、测量和提交，并留下了大量断言。**你的任务不是确认它对，而是找出它哪里说错、哪里漏掉、哪里做坏了。**

reviewer 自己已经承认了三处失误（见「reviewer 已自曝」）。已验证属实的部分价值有限；能推翻或补充它的部分才是你的产出。

这是面试材料项目。最终标准是：**任何一句交付说明都能被当场复跑或当场推翻**。所以凡是核对不了的结论，你要明确写成「无法复验」，不要写成「通过」。

## 起点

- 工作区 `E:\AI—跨境`，分支 `master`，`HEAD` 应为 `bdbfdfa`。
- 相关提交，按时间顺序：

```
bdbfdfa  docs: measure whether retrieval can refuse unanswerable queries
4d9a054  feat: compose acceptance, product variants and images, expanded RAG benchmark
f6424ac  fix: fake-ip DNS made every cloud LLM provider unconfigurable
4b22290  feat: PostgreSQL support, route-level code splitting, security hardening
a527ba5  feat(phase1): finish the three workflow loops and remove every fake-success path
```

- **责任划分**：`4d9a054` 的内容是**另一个 executory agent 的代码与数据**，reviewer 只是核实后替它提交；`f6424ac` 的 `security.py` 修复和 `bdbfdfa` 的全部内容是 reviewer 自己写的。验收时不要把前者的问题记到 reviewer 头上，也不要因为后者被 reviewer 自己写就放宽标准。

## 必读

1. `AGENTS.md` — 六条铁律，接受任何结论前先对照
2. `docs/PROGRESS.md` — 倒数两节是 reviewer 写的，注意其中一节标注为「重建」
3. `docs/HANDOVER_2026-12-01.md` — executory agent 的交接记录（reviewer 核实的对象）
4. `docs/EVALUATION.md` 第 4 节 — P3 的原始数据来源

## 环境前提

不满足这些前提时，先修环境再判断，不要把环境问题记成代码问题。

```powershell
# 1. Ollama 模型目录（重启后环境变量会丢，这是本项目最常见的假故障）
$env:OLLAMA_MODELS = 'E:\Ollama\Models\models'
ollama list    # 必须看到 qwen2.5:7b 和 bge-m3:latest

# 2. 回环必须绕开代理，否则探针会误报 unreachable
$env:NO_PROXY = '127.0.0.1,localhost'

# 3. Compose 栈（reviewer 验收时它在运行，可能已停）
docker --context desktop-linux compose -p crossborder-check `
  -f docker-compose.yml -f backend/data/docker-acceptance/compose.override.yml ps
```

- 端口：前端 `15173`、后端 `18792`、PostgreSQL `15440`。PG 用户 `cb_user` / 库 `crossborder_db`。
- backend 一律用 `.\.venv\Scripts\python.exe -X utf8`，PowerShell 5.1 下不要用内联 `-c` 加嵌套引号。
- 本机若跑着 Clash/mihomo（fake-ip 模式），`api.deepseek.com` 会解析到 `198.18.0.x`——这是 reviewer 那个修复的起因，见下。

## 需要你核对的断言

每条都给验证方式和预期值。数字不符不一定是代码错，但**必须解释清楚为什么不符**，不能略过。

### A. 修复本身（`f6424ac`）

| # | reviewer 的断言 | 怎么验 | 预期 |
| --- | --- | --- | --- |
| A1 | fake-ip 环境下公网 LLM 端点可配置 | 直接跑 `validate_model_base_url("deepseek","https://api.deepseek.com/v1")` | `(True, 'ok（本机代理 fake-ip，跳过 IP 段校验）')`，前提是 DNS 确实返回 `198.18.x.x` |
| A2 | 元数据地址仍然被拦 | 同上，换 `http://169.254.169.254/latest` | `(False, ...)` |
| A3 | IP 字面量不再依赖 DNS | 读 `security.py` 的 `validate_model_base_url`，确认字面量分支走 `_judge_model_endpoint_ip` 而非 `getaddrinfo` | 代码结构成立 |
| A4 | 真实私网仍被拒 | 换 `https://internal.example.com/v1`（解析到内网时） | `(False, ...)` |
| A5 | 回归测试覆盖上述四种 | `pytest tests/unit/test_security_hardening.py -q` | 6 passed（原 5 + 新增 1） |

**你要质疑的点**：A1 的豁免是否过宽？如果攻击者能让域名解析到 `198.18.0.0/15`，这个豁免会不会成为 SSRF 通道？reviewer 的判断是「该段不可路由，连不上，因此放行无实际风险」——请自己判断这个理由是否成立。

### A 续：reviewer 声称实现了却没验证的

| # | 断言 | 怎么验 |
| --- | --- | --- |
| A6 | 修复后全量 `117 passed` | `pytest -q` → 应 **127 passed**（因为 `4d9a054` 又加了 10 个测试）。reviewer 写 117 时还没合并那批 |
| A7 | `4b22290` 能复现失败 | `git checkout 4b22290` 后 `pytest -q` → 应 `1 failed, 115 passed`。**验完记得切回 `master`** |

### B. 测量（`bdbfdfa`）+ reviewer 的核心结论

| # | 断言 | 怎么验 | 预期 |
| --- | --- | --- | --- |
| B1 | benchmark 复现 | `python -X utf8 scripts/rag_benchmark.py` | `208 cases, 26 docs`；`answerable: n=156, R@1=92.31%, R@5=99.36%, MRR=0.9505`；`unanswerable: 52/52`；`rank changes {'up':0,'down':0,'unchanged':156}` |
| B2 | 原 22 条复现 | `python -X utf8 scripts/rag_eval.py` | `Recall@1 = 95.45%`、`MRR = 0.9773`、`完全未命中 0/22` |
| B3 | fused score 不可跨查询比较 | `python -X utf8 scripts/rag_answerability_scan.py` | 可回答 median 1.000，无答案 median 1.000、min **0.838** > 可回答 min 0.550 |
| B4 | 原始 cosine 分不开 | 同上 | 可回答 min 0.404 < 无答案 max 0.714；`perfectly separable: False` |
| B5 | 阈值不可行 | 同上，看扫描表 | `cosine≥0.55` 拦 25/52、误杀 19/156、精准率 56.8% |
| B6 | 计时 | B1 输出的 `base: {'p50_ms': ...}` | reviewer 实测 **337.78**，而 `EVALUATION.md` 记 **42.343**。这个差异 reviewer 已写入文档，你要判断解释是否成立（嵌入调用路径不同） |

**你要质疑的点**：B5 的结论「阈值不可行」是 reviewer 自己写的脚本自己读结果。请独立检查 `rag_answerability_scan.py` 有没有算错——特别是 `percentile()`、阈值方向（`< thr` 才是拒绝）、以及无答案组是否真的用了 `unanswerable` 分组而不是错标签。

### C. 对 executory agent 工作的核实（`4d9a054`）

| # | 断言 | 怎么验 | 预期 |
| --- | --- | --- | --- |
| C1 | Compose 全套可用 | health / nginx / PG 版本 / pgvector / 表数 / alembic | `{"status":"ok"}` / 200 / `16.16` / `0.8.7` / 27 表一致 / `d1b7936eb51f (head)` |
| C2 | 向量落库 | `select count(*), min(vector_dims(embedding)) from knowledge_chunks` | `7 rows, dims=1024` |
| C3 | PG 上 127 passed | 建一次性空库，设 `CROSSBORDER_TEST_POSTGRES_URL`，跑 pytest | `127 passed`，reviewer 实测 56.10s |
| C4 | 三个 e2e 经 nginx | 设 `CROSSBORDER_ACCEPTANCE_API_URL=http://127.0.0.1:15173`，跑 report/listing/cs_e2e | 三个都 `ALL CHECKS PASSED` |
| C5 | 前端拆包 | `npm run build` | `2149 modules`，无 `larger than 500 kB` |
| C6 | `unconfirmed_response` 诚实 | 读 `listing_publish_service.py` 约 355–395 行、`test_success_http_without_draft_id_does_not_confirm_delivery` | 2xx 无编号记 `failed` + 该 reason，不记 `delivered` |

C3 用完记得删库，别留残留。

### D. reviewer 自己承认的缺陷（请复核是否成立，而不是照抄）

| # | 断言 | 你要做的 |
| --- | --- | --- |
| D1 | 前端 `PUBLISH_LABEL.failed = "未确认执行结果"` 掩盖了网络错误、平台 4xx/5xx、2xx 无编号三种情况 | 读 `frontend/src/pages/Products.tsx` 第 36–42 行，并看后端 `failed` 的三种写入点，判断这个批评是否过重或过轻 |
| D2 | 重排零收益，156 条名次全不变 | 已由 B1 覆盖。判断「保留为 opt-in」是否是合理处置 |
| D3 | 无答案 52/52 返回候选是最大业务风险 | 判断 reviewer 把优先级压在「可回答性」而非「抬 R@1」是否正确 |

## reviewer 已自曝，你要重点查的一条

**它把 `docs/PROGRESS.md` 覆盖了。** 过程：用 `$t + $add` 追加，`$t` 取自另一个 PowerShell 进程的 `ReadAllText`，进程重启后变量为空，于是整份文件被写成 2.7 KB。卷影副本为空，`git fsck` 只有 `.serena` 的 dangling blob，原文无法取回。

它恢复的做法是 `git checkout HEAD -- docs/PROGRESS.md` 取回 590 行版本，然后用 `docs/EVALUATION.md` 和 benchmark 输出**重建**了 executory agent 那一节，并在节首标注「原文在覆盖事故中丢失，措辞非原文」。

**你要验证的**：
1. 重建的那节数据是否与 `EVALUATION.md` 第 4 节逐项一致（R@1、分组、SHA-256、计时、错例）
2. 有没有把 executory agent 原本写在 PROGRESS 里的内容**漏掉**——原文已无法取得，请对照 `EVALUATION.md`、`HANDOVER_2026-12-01.md`、`API_CONTRACT.md` 里重复出现的事实，看重建版是否缺了某条
3. 重建节现在是否真的带着标注（不能让人误以为是原文）

这一条**只能验一致性，无法验原文**。请在报告里如实写成「一致性通过 / 可能遗漏 X 条」，不要写「原文已恢复」。

## 不要做的事

- 不要 `git push`、不要打 tag、不要新开分支替代当前历史
- 不要为了让数字对上而修改产品行为，尤其是 `rag_service.py` 的检索与打分
- 不要重跑任何会写真实业务数据的操作；e2e 与 demo_reset 只对模拟环境执行
- 不要用 `uvicorn --reload`
- 不要在 `docs/PROGRESS.md` 上用跨进程字符串变量拼接内容——本次事故就是这么来的，追加请用 `open(path,'a',encoding='utf-8')`

## 报告格式

先给结论，再给证据。

```
1. 结论一句话：这轮 work 能不能作为交接基线
2. 与 reviewer 断言不符的项（编号 + 实测 + 差异解释）
3. reviewer 没提但你发现的问题（按严重度排序，每条附复现命令）
4. 无法复验的项（说明缺什么前提）
5. 你认可的关键结论（简短，不重复上文）
```

## 停止并上报的条件

- `HEAD` 不是 `bdbfdfa`，或工作区有未提交改动（说明有人动过历史）
- 复跑 `pytest -q` 出现与 127 无关的失败，且无法归因为环境
- 发现 `security.py` 的 fake-ip 豁免可以被实际利用（这是唯一有安全含义的分支）
- 需要真实平台凭据、真实店铺、真实 webhook 才能继续，且无法用模拟替代
