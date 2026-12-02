# CrossBorder Copilot 交接记录（最新）

本文件是**最新**交接入口，取代 [HANDOVER_2026-12-01.md](HANDOVER_2026-12-01.md)（那份截止 `f6424ac`，历史内容仍有效）。
记录时：`master`、`HEAD = 3513362`、工作区**有未提交改动**（见第 2 节）。

项目定位：跨境电商 AI Agent SaaS，用于**AI 跨境应用岗位的面试演示与追问**。
所以判断标准不是"功能多"，而是**每一条结论都能被复验、被追问时不塌**。

工程铁律见 [AGENTS.md](../AGENTS.md)。核心四条：模拟数据必须标 `simulated`；未授权渠道只能返回
`NOT_CONFIGURED`；钱和佣金只能由确定性 Python 计算；高风险操作必须过人工审批。

---

## 1. 最近四个提交做了什么

| 提交 | 内容 | 为什么重要 |
| --- | --- | --- |
| `1da0e45` | 修 Amazon `200 + status=INVALID` 被记成 `delivered` | 之前"平台明确拒绝"会写成"已确认接收"，商品还被推进为 `exported`。现在按平台业务状态判定，拒绝原因进 `error_message`，商品不推进 |
| `bd272de` | 撤回两个被验收报告证伪的断言，加固扫描脚本 | 我上一轮写的"无答案组整体高于可回答组""拦下的无答案始终是 0""337.78ms 差异来自网络栈"三处，验收 agent 逐条证伪，已更正并保留更正痕迹 |
| `3513362` | 修 LLM 失败消息为空 + 本地模型流量不再走代理 | 用户看到 `LLM Gateway failed (ollama/qwen2.5:7b): ` 冒号后什么都没有 |

逐条细节见 [PROGRESS.md](PROGRESS.md) 尾部三节，以及 [LLM_FAILURE_DIAGNOSIS.md](LLM_FAILURE_DIAGNOSIS.md)。

---

## 2. ⚠️ 工作区状态：有并行改动，不是我做的

`git status` 显示 22 项未提交改动，**属于另一个并行协作的 agent**，我没有提交它们：

```
后端：app/models/product.py、app/services/listing_mapper.py、
      app/services/listing_publish_service.py（200 行重写）、scripts/rag_answerability_scan.py、
      tests/unit/test_listing_publish.py
迁移：alembic/versions/5f6a321c83d4_listing_delivery_reason.py（新增 delivery_reason 列）
前端：Layout / ui / Approvals / Dashboard / Login / Products / index.css / types.ts /
      tailwind.config.js / workspace.css / public/
文档：docs/API_CONTRACT.md、docs/PROGRESS.md
```

它在我的 `platform_rejected` 基础上继续做**原因码落库**——正是我上一轮建议的下一步。
实测这套改动当下是健康的：后端 `162 passed`，前端 `tsc` 退出 0、构建 `2149 modules`。

**接手前先确认这些改动的归属**：若对方仍在进行，不要提交或回滚它们；若对方已停止，需要单独评审后提交。
`delivery_reason` 是新列且有迁移，任何只提交部分文件的动作都会让迁移与模型脱节。

---

## 3. 当前实测基线

时点不同，数字不同，请对照使用：

| 项 | 数值 | 时点 |
| --- | --- | --- |
| 后端全量（SQLite） | **162 passed in 50.12s** | 当前工作区，含并行未提交改动 |
| 后端全量（SQLite） | 162 passed in 40.90s | `3513362` 提交时 |
| 后端全量（PostgreSQL） | 131 passed in 41.60s | `1da0e45` 时的一次性空库；**此后未在 PG 复跑** |
| 前端类型检查 | `tsc --noEmit` 退出 0 | 当前工作区 |
| 前端生产构建 | `2149 modules transformed`、`built in 4.56s` | 当前工作区 |
| LLM 冒烟 | chat 0.73s / 0.60s、embed 0.29s/1024 维、`all checks passed` | 当前工作区 |
| 模型驻留 | `qwen2.5:7b` 4.75 GB / 4.75 GB VRAM，约 85 tok/s | 当前机器 |

PG 那行是**旧数**。`delivery_reason` 迁移后必须重跑 PG，见第 5 节。

---

## 4. 已知缺陷与风险（按严重度，全部未解决）

### 高 · 客服场景对"库里没有的问题"照样作答

52 条无答案查询**全部**返回候选。单阈值不可行已被实测否定：
`cosine ≥ 0.55` 只拦下 `25/52`，同时误杀 `19/156`，拒绝精确率 `56.8%`；
fused score 两组中位数同为 `1.000`，不存在可用分界。
→ 需要独立的可回答性判定或语义降级，不是调参能解决的。

### 高 · 模型端点出站边界未闭合（验收报告提出）

`validate_model_base_url` 在 fake-ip 段放行，但**没有任何机制把"校验时解析到的地址"与"实际连接的地址"绑定**，DNS 解析失败时也放行保存。
它证明的是"代理环境下可配置"，**不是**"出站目标已受控"。
→ 需要 resolve-once + 按 IP 连接，或显式出站白名单。在闭合前，不要把该分支说成生产 SSRF 防护。

### 中 · Ollama 只监听回环，Compose 容器连不上

`Get-NetTCPConnection -LocalPort 11434` 为 `127.0.0.1`。Windows 容器的 `host.docker.internal` 解析到宿主非回环地址，因此容器访问不到。
这是 Windows Docker 固有限制。要用整栈：

```powershell
[Environment]::SetEnvironmentVariable("OLLAMA_HOST", "0.0.0.0:11434", "User")
# 重启 Ollama。0.0.0.0 会监听所有网卡，按需用防火墙限制来源
```

### 中 · reranker 实测零收益

156 条查询重排前后正确文档名次**全部持平**，额外开销 0.102 ms p50。
目前默认关闭、`rerank: true` 显式开启是正确状态。**不要**在演示中宣称重排提升了效果。

### 中 · `337.78 ms` 计时差异未收敛

同一脚本、同一模型、同一机器，验收方测到 `41.103` / `45.411 ms`，我测得 `337.78` / `342.51 ms`，
双方都能稳定复现各自的数。原因未查实。**引用检索耗时时不要使用这一项**。

### 低 · 真实平台链路全部未打通

Amazon（SigV4 + LWA）、TikTok Shop（HMAC）、eBay（`createOffer` + `publishOffer`）都只有请求映射，
没有真实签名与调用；Shopify 只到草稿。二值图片上传、Amazon 多变体 parent/child 也未做。
这些必须继续如实返回 `NOT_CONFIGURED`，**不能**假装成功。

### 已解决（供对照，勿重复修）

- `failed` 状态同时覆盖"平台明确拒绝"和"未确认"，UI 一律显示"未确认执行结果" → 已由 `publishLabel()` 区分。
- 2xx 无编号 → `unconfirmed_response`，商品不推进 → 已覆盖测试。
- LLM 失败消息为空 → 已改为带异常类型与可读原因。

---

## 5. 复跑入口

### 后端（SQLite，最快）

```powershell
cd backend
$env:PYTHONIOENCODING = "utf-8"
.\.venv\Scripts\python.exe -X utf8 -m pytest -q -rs
```

### 后端（PostgreSQL，一次性空库）

```powershell
$compose = @('--context','desktop-linux','compose','-p','crossborder-check',
             '-f','docker-compose.yml','-f','backend/data/docker-acceptance/compose.override.yml')
docker @compose exec -T postgres psql -U cb_user -d crossborder_db -c "CREATE DATABASE pgtest_x;"
cd backend
$env:CROSSBORDER_TEST_POSTGRES_URL = 'postgresql+psycopg://cb_user:cb_password@127.0.0.1:15440/pgtest_x'
$env:NO_PROXY = '127.0.0.1,localhost'
.\.venv\Scripts\python.exe -X utf8 -m pytest -q
# 跑完删库
docker @compose exec -T postgres psql -U cb_user -d crossborder_db -c "DROP DATABASE pgtest_x;"
```

测试入口遇到**非空库会退出码 4**，所以每次都要新建。

### 前端

```powershell
cd frontend
npx tsc --noEmit
npm run build
```

### 链路与一致性

```powershell
cd backend
.\.venv\Scripts\python.exe -X utf8 scripts/llm_smoke_test.py        # 模型链路
.\.venv\Scripts\python.exe -X utf8 scripts/verify_schema.py         # 模型/迁移一致
.\.venv\Scripts\python.exe -X utf8 scripts/check_integrations.py --offline
```

### 证明测试真的能抓缺陷

修改缺陷类问题时，把实现临时退回旧版跑一遍，确认测试变红：

```powershell
git stash push -- app/services/listing_publish_service.py
.\.venv\Scripts\python.exe -X utf8 -m pytest tests/unit/test_listing_publish.py -k amazon -q
# 预期 3 failed, 1 passed（通过的是 accepted 用例，说明没碰坏正确路径）
git stash pop
```

---

## 6. 环境陷阱（都踩过，别再踩）

| 陷阱 | 事实 |
| --- | --- |
| Docker 连不上 | 必须带 `--context desktop-linux`；缺了会报 `dockerDesktopLinuxEngine` 找不到 |
| PowerShell 5.1 | 没有 `-NoProxy` 参数；用 `curl.exe -s --noproxy "*"` |
| PostgreSQL 账号 | 用户 `cb_user`、密码 `cb_password`、库 `crossborder_db`；`crossborder` 这个角色不存在 |
| 文件编码 | PowerShell `>` / `Out-File` 写 UTF-16；`Get-Content` 默认按 ANSI 读，UTF-8 会显示乱码。校验用 `[System.IO.File]::ReadAllBytes` + 严格 `UTF8Encoding($false,$true)` |
| **追加文档** | **绝不要跨进程做字符串拼接追加**。我曾用"上个进程读到的内容 + 新内容"写回，导致 `PROGRESS.md` 被截断到 2.7 KB。append 一律用 Python `open(..., 'a', encoding='utf-8')` |
| uvicorn | 不要用 `--reload`，与后台任务/Scheduler 冲突 |
| Ollama 模型目录 | 重启后 `OLLAMA_MODELS` 会丢，模型"消失"表现为 502/404。本机目录 `E:\Ollama\Models\models` |
| 系统代理 | 本机 `127.0.0.1:7897`（Clash 类）TUN 模式可接管 `127.0.0.1`，导致本地模型 502 或读超时。代码层已对本地端点 `trust_env=False`，但环境层仍可能干扰其他工具 |
| PowerShell 管道 | `Select-Object -First N` 会截断上游导致 `exit code 1`，不代表命令失败 |

---

## 7. 下一步优先级

1. **真实平台签名**（面试价值最高）：Amazon SigV4 + LWA 换 token、TikTok HMAC、eBay `createOffer` → `publishOffer`。哪怕只在一个渠道打通真链路，"能上架"这个说法才立得住。
2. **客服无答案过滤**：当前 52/52 全作答是最大的业务风险。方向是可回答性分类器或"证据不足则转人工"，不是继续调阈值。
3. **出站边界闭合**：resolve-once 连接绑定或白名单，闭合验收报告那条高severity。
4. **`delivery_reason` 落库收尾**：并行方在做，完成后需补 PG 复跑与 `API_CONTRACT.md` 同步。
5. **CI 加 PostgreSQL service**：`.github/workflows/ci.yml` 目前只有 SQLite，PG 靠手工验证，是一条会退化的保障。

---

## 8. 文档地图

| 文档 | 用途 |
| --- | --- |
| [PROGRESS.md](PROGRESS.md) | 逐轮实测记录，数字的唯一出处 |
| [ACCEPTANCE_2026-12-01.md](ACCEPTANCE_2026-12-01.md) | 独立验收 agent 的报告，含对我的反驳与高severity发现 |
| [REVIEW_PROMPT_2026-12-01.md](REVIEW_PROMPT_2026-12-01.md) | 给验收方的可证伪清单（A1–D3），可复用为下一轮验收模板 |
| [EVALUATION.md](EVALUATION.md) | RAG 评测的权威数据与复算口径 |
| [LLM_FAILURE_DIAGNOSIS.md](LLM_FAILURE_DIAGNOSIS.md) | 本轮 LLM 故障的完整归因 |
| [API_CONTRACT.md](API_CONTRACT.md) | 接口契约，`delivery_status` / `reason` 取值 |
| [HANDOVER_2026-12-01.md](HANDOVER_2026-12-01.md) | 上一份交接（Compose、P1–P3 阶段细节） |
| [INTERVIEW_QA.md](INTERVIEW_QA.md)、[DEMO_SCRIPT.md](DEMO_SCRIPT.md) | 面试问答与演示脚本 |

---

## 9. 交接时的三条底线

1. **不编数字**。每个结论要么有命令输出，要么标注"未复验"。
2. **不静默改历史**。发现之前的记录有错，加"更正（日期，依据）"而不是覆盖。
3. **不假装外部系统成功**。未打通的渠道继续返回 `NOT_CONFIGURED`。
