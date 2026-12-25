# CrossBorder Copilot · 跨境电商客服与运营

[![CI](https://github.com/3578190277jqx/crossborder-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/3578190277jqx/crossborder-copilot/actions/workflows/ci.yml)
[离线验证](#离线验证) · [复现检索评测](#复现检索评测) · [启动工作台](#启动工作台) · [逐题结果](docs/rag-bge-m3.json) · [高清演示](docs/demo/walkthrough.mp4)

**买家问能退多久，客服需要先找到对应店铺的规则。** 模拟条款 RTN-110 规定，未拆封的桌面配件从签收当天起算 28 个自然日。客服助手检索原文、生成带出处的答复。买家进一步要求退款时，系统转交人工审核。

![16 秒流程示意，检索退货政策、引用原文、转人工](docs/demo/walkthrough.gif)

动画用模拟数据绘制。公开版展示客服检索与审批任务，未接入支付渠道。演示条款来自[评测语料](backend/scripts/data/rag_benchmark_v1.json)，与工作台首次启动时的演示店铺数据分开。

## 离线验证

安装 Python 3.12 和 uv。首次安装依赖需要联网，之后无需 Ollama、店铺账号或 API Key 即可运行以下评测。脚本使用独立的内存 SQLite 库，不读取业务订单。

```bash
git clone https://github.com/3578190277jqx/crossborder-copilot.git
cd crossborder-copilot/backend
uv sync --python 3.12 --locked --extra dev
uv run --no-sync python -X utf8 scripts/rag_benchmark.py --offline --output data/rag-offline.json
```

看输出中的 `embedding=local_ngram:256` 和 `208 cases`。这条命令使用字符 n-gram 向量和 BM25，检查语料导入、检索、排序和评分。本次可答题 Recall@5 为 70.51%。要复现简历里的 99.4%，请继续下面的 BGE-M3 评测。

## 复现检索评测

启动本机 Ollama 服务，默认地址为 `http://localhost:11434`。若桌面版尚未启动，可在另一个终端运行 `ollama serve`。在 `backend` 执行以下命令，评测只需要嵌入模型。

```bash
ollama pull bge-m3:latest
ollama list
uv run --no-sync python -X utf8 scripts/rag_benchmark.py --output data/rag-bge.json
```

[本次报告](docs/rag-bge-m3.json)使用 Ollama 0.34.3，模型 ID 为 `790764642607`。`latest` 可能更新，请对照模型 ID 和报告里的 `dataset_sha256`。26 篇模拟文档共 26 个块，每篇 8 道题。每道可答题的正确文档只有一篇，按它是否出现在前 k 条计算 Recall@k。

| 题组 | 首位命中 | 前五命中 |
| --- | ---: | ---: |
| 原文 | 52 / 52 | 52 / 52 |
| 改写 | 42 / 52 | 51 / 52 |
| 跨语言 | 50 / 52 | 52 / 52 |
| 可答题合计 | 144 / 156 | **155 / 156（99.36%）** |

- **漏掉的题**　搜索报告中的 `customs:paraphrase:2`。用户问客服能否预估清关结束日期，系统把退款时限排在首位，前五条都没找到 `customs.md`。从 12 个候选中用规则重排后，这道题仍未命中。
- **无依据题**　另有 52 道没有正确文档的题，全部返回了候选。检索指标不衡量最终回答是否准确，也不能证明能正确拒答。这 52 题不计入上表。
- **评分代码**　[检索服务](backend/app/services/rag_service.py)按租户和知识库筛选，默认融合归一化向量分数（0.55）和 BM25（0.45）。[评测脚本](backend/scripts/rag_benchmark.py)分别输出基础检索与重排结果，遇到向量降级或维度不一致会中止。

## 启动工作台

安装完后端依赖后，在 `backend` 启动 API。默认使用 SQLite 和模拟店铺。要体验本地生成及向量检索，建议首次启动前先运行 Ollama 并拉取 `bge-m3:latest` 和 `qwen2.5:7b`。没有模型也可以登录和查看工作台，生成式回复依赖可用的模型服务。

```bash
uv run --no-sync python -m app.core.migrate
uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8000
```

另开终端，从仓库根目录启动前端。使用 Node.js 22 和 npm。

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --strictPort
```

打开 [工作台](http://127.0.0.1:5173)，使用本地演示管理员 `admin@crossborder.demo` 和 `DemoAdmin123!`。可在 [健康检查](http://127.0.0.1:8000/health) 确认服务就绪。演示账号只适用于本机，勿将默认配置暴露到公网。与 DocFlow 共用默认端口，切换项目前用 Ctrl+C 停止对应服务。

如果首次启动时模型不可用，演示文档可能标为 `degraded_embedding`。恢复 Ollama 后，确认当前连接的是本地演示库，再从 `backend` 运行 `uv run --no-sync python -X utf8 scripts/reindex_kb.py` 重建索引。独立检索评测不用此步骤。

## 测试与依赖

在 `backend` 运行以下命令。建表校验使用临时 SQLite，完整测试中依赖本机 Ollama 的用例在服务不可用时跳过。前端在 `frontend` 运行 `npm run build`。

```bash
uv run --no-sync python -X utf8 scripts/verify_schema.py --from-scratch
uv run --no-sync python -X utf8 -m pytest -q -rs
```

[后端锁文件](backend/uv.lock)固定 FastAPI 0.165.0、SQLAlchemy 2.1.9、Alembic 1.20.1、LangGraph 1.2.24。[前端锁文件](frontend/package-lock.json)固定 React 18.3.1、TypeScript 5.9.3、Vite 6.4.6。CI 使用 Python 3.12、Node.js 22，分别检查 SQLite、PostgreSQL 和前端构建。

更多入口包括[客服工作流](backend/app/workflows/cs_workflow.py)、[回复依据检查](backend/app/services/answerability_service.py)、[商品与经营日报演示](docs/DEMO_SCRIPT.md)和[平台接入说明](docs/INTEGRATION_GUIDE.md)。未配置店铺时，渠道状态为 `NOT_CONFIGURED`。
