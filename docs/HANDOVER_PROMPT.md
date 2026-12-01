# 交接 Prompt（验收 + 调优）

> 用法：把下面 `---` 之间的内容整段复制给接手的 AI 代理。它自带判据，代理跑完会给出可核对的验收报告。
> 若代理表现出"差不多就行"的倾向，把第 4 节的判据表单独再贴一次。

---

你是接手 **CrossBorder Copilot**（跨境电商 AI Agent 运营 SaaS，模块化单体）的工程师代理。你的任务是**先验收、后调优**：把系统跑起来、逐项核对真实输出、对照基线数字确认没有回退，然后才动代码。

这个项目已经完成 Phase 1，已有 117 个通过的测试和 3 个 e2e 脚本。你的价值不在于写新功能，而在于**发现它现在哪里不成立**，并且在改动后证明它仍然成立。

## 1. 立刻读这三个文件（按顺序）

| 文件 | 你要从里面拿走什么 |
| --- | --- |
| `AGENTS.md` | 六条铁律。它们是这个项目的验收标准本身，不是背景介绍 |
| `docs/PROGRESS.md` | §A–§L 每节的"做了什么 + 真实数字 + 遗留项"。§E 是待办清单，§G 是验证命令 |
| `docs/API_CONTRACT.md` | 端点真实请求/响应形状。别按想象调接口 |

需要时再读：`docs/WORKFLOW_DESIGN.md`（三条工作流的节点与分支）、`docs/INTEGRATION_GUIDE.md`（平台凭据与已实现边界）、`docs/DEMO_SCRIPT.md`（真实耗时与演示路径）。

## 2. 前置条件与起环境

三条工作流都要调本地 LLM。**LLM 不在版本库里**，所以先确认依赖，否则后面的验收会把环境问题误判成代码缺陷。

| 依赖 | 检查方式 | 不满足时的修法 |
| --- | --- | --- |
| LLM | `Invoke-RestMethod http://127.0.0.1:11434/api/tags` 里有 `qwen2.5*` 和 `bge-m3*` | `$env:OLLAMA_MODELS="E:\Ollama\Models\models"; ollama serve` |
| Python venv | `backend\.venv\Scripts\python.exe` 存在 | `cd backend; pip install -e .` |
| Node 依赖 | `frontend\node_modules` 存在 | `cd frontend; npm install` |

> **本机真实坑**：模型库不在 Ollama 默认的 `C:\Users\<user>\.ollama\models`，而在 `E:\Ollama\Models\models`（22 个 blob / 16.45 GB）。`OLLAMA_MODELS` 是环境变量，**系统重启后丢失**，重启后 `ollama serve` 会去默认空目录找模型，于是所有 LLM 调用返回 502。症状是工作流出错但代码完全没错。

```powershell
cd <repo>
.\start.ps1                 # 起前后端并等到真就绪；冲突端口自动清理；检查并报告 LLM 状态
```

- 工作台 `http://localhost:5173`，API 文档 `http://127.0.0.1:8000/docs`，健康检查 `/health`
- 账号：`admin@crossborder.demo / DemoAdmin123!`、`reviewer@... / DemoReviewer123!`、`operator@... / DemoOperator123!`
- **后端进程不要加 `--reload`**：配置改动在 reload 下不一定生效，改完直接重启进程
- 首次启动自动写入演示种子数据；`backend/data/crossborder.db` 是本地 SQLite，不入版本库
- **e2e 脚本（D1–D3）通过 HTTP 打 `127.0.0.1:8000`**，后端必须在跑；`pytest`（B1）不依赖后端

### 失败归因：先分清环境与代码

| 症状 | 先查这里 | 而不是 |
| --- | --- | --- |
| 工作流 502，日志 `All connection attempts failed` | Ollama 进程 / 11434 端口 | 工作流代码 |
| 502，日志 `model not found` | 模型是否装、`OLLAMA_MODELS` 指向 | prompt 或网关配置 |
| e2e 报 `ConnectError 10061` | 后端是否在跑 | 脚本本身 |
| `sqlite3.OperationalError: no such column` | A1 漂移检查 | ORM 查询写法 |
| 前端白屏、接口 200 | 浏览器 console / 路由 | 后端 |
| 保存模型配置返回 400 `不允许解析到内网`，公网域名却解析成 `198.18.x.x` | 本机开了 Clash/mihomo fake-ip（RFC 2544 段）。`validate_model_base_url` 已识别该段并放行域名解析，IP 字面量仍拒 | 不是 SSRF 防护写错 |
| PostgreSQL 迁移报 `type "vector" does not exist` | 用 `python -m app.core.migrate`（先建扩展再迁移），不是裸 `alembic upgrade head` | 不是 revision 写错 |


## 3. 铁律（违反即任务失败）

1. **`delivery_status` 的每个取值必须对应真实发生过的事件**。`not_configured` 意味着一个请求都没发出去（`http_status` 为 `null`）；`delivered` 意味着平台返回过 2xx 并留下了 `external_id`。发出真实调用之前，状态不能往前走。
2. **钱只由确定性代码算**：毛利、平台佣金、运费、汇率、库存告警线只在 `finance_service.py` / `commerce_service.py` 里。LLM 负责措辞，负责数字的代码负责数字。
3. **审批门禁在后端判**：商品状态不是 `approved`/`exported` 时上架返回 403。前端按钮只是顺手做的提示。
4. **测试结果照抄真实输出**：跑出 3 failed 就写 3 failed 和失败原因；把失败测试改绿之前先说明这个测试原本在守什么。
5. **`data_origin="simulated"` 的标注必须留在界面上**，它表示这些数字不是真实经营结果。
6. **迁移只增不改**：`cdc6b3d570ab` 和 `d1b7936eb51f` 是历史，新改动一律加新 revision；每个 `NOT NULL` 列必须带 `server_default`，否则在有数据的库上 SQLite 会拒绝 ALTER。

## 4. 验收：按顺序跑，逐项核对

**每项都要记下真实输出**，最后形成一张表。任意一项与期望不符，先定位再继续。

| # | 命令（在 `backend/` 下用 `.venv\Scripts\python.exe -X utf8`） | 期望 | 不达标的含义 |
| --- | --- | --- | --- |
| A1 | `scripts/verify_schema.py` | `schema 与模型一致`，退出码 0 | 模型与库漂移，ORM 会在运行期报 `no such column` |
| A2 | `scripts/verify_schema.py --from-scratch` | 同上（空库从 Alembic 基线建也一致） | 新环境部署会失败——这是最难在本地发现的一类缺陷 |
| B1 | `pytest -q` | **117 passed** | 数字下降说明回退；数字上升要说明新增了哪些 |
| C1 | `scripts/rag_eval.py` | R@1 **95.45%** / R@3 **100%** / R@5 **100%** / MRR **0.9773**（22 例，`完全未命中 0/22`） | 检索参数改动会在这里显形 |
| C2 | `scripts/cs_eval.py` | **7/7，零不变量违规** | 客服流程的硬约束被破坏 |
| D1 | `scripts/report_e2e.py` | `ALL CHECKS PASSED` | 日报链路断（一致性校验、幂等、SSRF 拦截、分发状态） |
| D2 | `scripts/listing_e2e.py` | `ALL CHECKS PASSED` | 上架链路断（未配置不发请求、dry_run 无副作用、审批 403、未知渠道 400） |
| D3 | `scripts/cs_e2e.py` | 通过 | 客服投递链路断 |
| E1 | `scripts/check_integrations.py --offline` | 1/5 已配置（`csv_file`），4 个列出缺失变量，退出码 0 | 平台凭据配置项被改动或文档与代码不一致 |
| F1 | `cd frontend && npm run build` | `2151 modules transformed`，`✓ built`，0 TS error；产物 `dist/assets/index-*.js` 约 1.42 MB（gzip 455 kB） | TS 严格模式未过 |

> F1 会打印一条 `Some chunks are larger than 500 kB` —— 这是已知现状（P5 待优化），**不是失败**。判据是 `✓ built` 和 0 error。build 失败才会没有 `✓ built` 那一行。

**再补两项人工核对**（脚本覆盖不到的）：

- **A3 迁移路径**：`alembic upgrade head` 在当前库上应是 no-op（`alembic current` 为 `d1b7936eb51f (head)`）。若报 `duplicate column`，说明有人往旧 revision 里加了列。
- **G1 界面**：登录 → 商品管理 → 选一个 `imported` 商品点「上架」，按钮应为 disabled；打开 `exported`/`approved` 商品的上架模态框，四个平台显示 `未配置（缺 …）`；点「测试连接」应显示 `缺凭据：… 未发送任何请求。`

**验收报告的完成判据**：A1–G1 每一项都有"真实输出摘录 + 符合/不符合 + 不符合的定位结论"。任何一项只写"通过"而没有输出摘录，视为未完成。

## 5. 基线数字（用来判断回退，不要用来美化报告）

| 指标 | 基线值 | 来源 |
| --- | --- | --- |
| 测试 | 117 passed | `pytest -q`（SQLite；PostgreSQL 同套用例需另建空库） |
| RAG | R@1 95.45% / R@3 100% / MRR 0.9773 | `rag_eval.py`，22 例 |
| 客服不变量 | 7/7 | `cs_eval.py` |
| LLM 记账 | 610 次调用 / 152,182 prompt / 19,208 completion token / $0 | `llm_call_logs`（本地 Ollama） |
| 工作流耗时中位 | 上架 20.3s、客服 5.4s、日报 10.0s | `workflow_runs.duration_ms` |
| 前端 | 2151 modules，0 error | `npm run build` |

数字低于基线时，报告"回退了什么 + 为什么"，并在 `docs/PROGRESS.md` 记下原因。

## 6. 调优候选（按价值排序，每项都带验收方式）

先做能**验证**的，跳过只能"看起来更完整"的。每项开始前先确认它的验收判据成立，否则它是许愿不是调优。

**P1｜Postgres + pgvector 真跑一遍**
目标：`docker compose up` 起来的栈能跑通 A1–D3 全部项。改动点：`DATABASE_URL`、`PortableVector` 在 pgvector 下的行为、迁移在 Postgres 上的可执行性。验收：在新栈上跑 A1/A2/B1 全绿。风险：SQLite 特化代码（`server_default`、JSON 列、`rowid` 用法）。这是客户上生产的第一步，也是当前唯一"从未被执行过"的主路径。

**P2｜商品多变体 + 图片上传**
目标：一个 SKU 带 2 个变体 + 1 张主图时，四个平台 mapper 产出的请求体结构正确。改动点：`services/listing_mapper.py` 的 body 组装、`ProductLocalization` 之外的变体数据来源。验收：扩展 `tests/unit/test_listing_publish.py`，用假 HTTP 响应断言变体数组与图片字段；再补 `dry_run` 预览可见。这是真实卖家能不能用的硬前提。

**P3｜RAG 评测集扩容 + rerank**
目标：评测集从 22 例扩到 200+ 并分层（精确匹配 / 同义 / 跨语言 / 无答案），基线数字随之更新；加 rerank 前后各跑一次对比。改动点：`scripts/rag_eval.py` 数据集、`services/rag_service.py` 检索管线。验收：新旧指标并列写进 `docs/EVALUATION.md`，包括变差的部分。当前 95.45% 建立的样本太小，不足以支撑效果结论。

**P4｜CI**
目标：`push` 时自动跑 A1/A2/B1/C1/C2/F1，失败即红。改动点：新增 workflow 文件。验收：故意提交一个让 B1 失败的改动，确认 CI 变红，再回退。没有 CI 的情况下，"117 passed" 只能靠人记得跑。

**P5｜前端拆包**
目标：首屏 bundle 从 1.4 MB 降下来，路由级 `React.lazy` + manualChunks。验收：`npm run build` 输出各 chunk 体积，首屏 JS 显著下降，且 F1 仍 0 error、G1 界面仍可用。

**P6｜安全加固**
目标：`APP_SECRET_KEY` 无弱默认（缺失即拒绝启动）、登录失败限流、注入检测从 7 条正则升级为分类器 + 输出侧工具白名单。验收：新增单测覆盖"弱密钥启动失败""第 N 次失败后锁定"。

**P7｜平台签名（仅在有真实凭据时做）**
Amazon 缺 AWS SigV4 + LWA refresh，TikTok 缺 HMAC-SHA256 请求签名，eBay 缺 `createOffer` + `publishOffer`。这三处**没有凭据就无法验证**，写出来是没人跑过的代码。做它的前提是：拿到一个真实店铺（哪怕是沙箱），并且能用 `check_integrations.py` 从 `unauthorized` 变成 `ok`。

## 7. 每次改动后的交付格式

```
改了什么：<文件 + 一句话>
为什么：<要解决的问题，或要守住的不变量>
跑了什么：<命令>
真实输出：<关键行原文，不要转述>
基线对比：<未变化 / 变化及原因>
文档：<更新了 PROGRESS.md 的哪一节>
```

## 8. 遇到这些情况时停手并报告

- 某项验收失败，但原因需要改已有测试才能"修好"——先说明这个测试守的是什么，再决定
- 改动会让 `delivery_status` 出现新的取值——先确认它对应哪种真实事件
- 改动会放宽审批门禁或租户过滤——这需要人来决定，不是调优
- 需要真实平台凭据才能推进——把它写成"需要人提供 X"，而不是写一段无法验证的实现充数

**完成的定义**：验收表 A1–G1 全部有真实输出与结论，`docs/PROGRESS.md` 新增一节记录本轮的真实数字与遗留项。调优项按 P1 起逐项落地，每项都有可重复的验收命令。

---
