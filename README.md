# CrossBorder Copilot — 跨境电商 AI Agent 智能运营平台

具备商业落地能力的跨境电商 AI Agent 智能运营与工作流自动化 SaaS 产品（Modular Monolith 架构）。

## 流程演示

**从退货咨询到退款审核**　买家用英文询问退货期限。客服检索 RTN-110 条款，起草带出处的答复。买家进一步要求退款时，系统创建人工审核任务，不直接执行退款。

![从退货咨询到退款审核，16 秒循环动画](docs/demo/walkthrough.gif)

[高清 MP4](docs/demo/walkthrough.mp4) · [模拟知识库](backend/scripts/data/rag_benchmark_v1.json) · [客服工作流](backend/app/workflows/cs_workflow.py)

> 动画根据仓库业务逻辑绘制，使用模拟数据，界面为示意图。示例数据标记为 `data_origin="simulated"`。

## Phase 1 核心业务闭环
1. **商品智能上架（Workflow A）**：CSV/Excel/JSON 导入 → 数据校验 → AI 标题/描述/SEO → 多语言本地化（EN/DE/JA/ES/FR）→ 规则+语义合规检查 → 人工审批 → 导出上架包。
2. **RAG 智能客服（Workflow B）**：多语言消息接收 → 意图分类 → 租户隔离知识库检索（带来源引用）→ 确定性订单/物流查询 → 生成回复 → 置信度检查与转人工审批。
3. **自动经营日报（Workflow C）**：定时/手动触发 → 订单与库存快照采集 → 确定性财务核算（毛利/佣金/运费/汇率）→ 异常检测 → Operation Agent 分析报告 → 持久化与渠道分发。

## 目录结构
- `backend/`: FastAPI + LangGraph + SQLAlchemy + Unified LLM Gateway + Skills Engine + Deterministic Services
- `frontend/`: React + TypeScript + Tailwind CSS + ECharts 企业级 SaaS 工作台（13 个运营视图）
- `skills/`: 可插拔、版本化的 Skills Registry（每个 Skill 含 `SKILL.md`, `manifest.json`, `schemas/`, `tests/`）
- `docs/`: PRD、架构、工作流、Skills 协议、安全、评测与进度文档

## 快速启动

### 一条命令起全套（推荐）

```powershell
cd E:\AI—跨境
.\start.ps1
```

脚本会：生成 `.env`（若缺）、停掉占用端口的旧进程、启动后端并等 `/health` 真正就绪、启动前端并等 `5173` 就绪，最后打印账号与地址。停止用 `.\start.ps1 -Stop`。

演示前建议再跑一次数据整理（只删历次测试留下的重复审计行，不美化任何业务数据）：

```powershell
backend\.venv\Scripts\python.exe -X utf8 backend\scripts\demo_reset.py --dry-run   # 先看
backend\.venv\Scripts\python.exe -X utf8 backend\scripts\demo_reset.py             # 再执行
```

演示脚本与追问准备见 [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md)、[docs/INTERVIEW_QA.md](docs/INTERVIEW_QA.md)。

### 方式一：手动启动（Windows / Mac / Linux，开箱直连本地 Ollama）
1. 复制环境变量模板：
   ```bash
   cp .env.example .env
   ```
2. 启动后端（Python 3.12 + uv）：
   ```bash
   cd backend
   uv sync
   uv run python -m app.core.migrate
   uv run uvicorn app.main:app --port 8000
   ```
   > 不要加 `--reload`：本项目的配置与工作流改动在 reload 下不一定生效，改完请直接重启进程。
   > 首次启动会自动写入演示种子数据（`app.seed.bootstrap.ensure_seed_data`）。
3. 启动前端（Node 20+）：
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
4. 访问工作台：`http://localhost:5173`，后端 API 文档：`http://localhost:8000/docs`。
   - 默认演示账号（全部标有模拟数据提示）：
     - 管理员：`admin@crossborder.demo` / `DemoAdmin123!`
     - 审核员：`reviewer@crossborder.demo` / `DemoReviewer123!`
     - 运营：`operator@crossborder.demo` / `DemoOperator123!`

### 方式二：Docker Compose 生产式栈（PostgreSQL + pgvector + Redis + Backend + Frontend）
```bash
docker compose up --build -d
```

后端启动时先通过 `python -m app.core.migrate` 启用 pgvector，再应用 Alembic 迁移。使用自管 PostgreSQL 时，服务端需要安装 pgvector，且在扩展尚未启用时需由具备权限的账号执行初始化。数据库已启用 `vector` 后可使用常规迁移账号运行该命令。

后端和前端构建分别使用 `uv.lock` 与 `package-lock.json`。如果当前 Docker 镜像站无法返回基础镜像，可以在本次构建中指定镜像地址：

```powershell
docker compose build --build-arg PYTHON_IMAGE=registry-1.docker.io/library/python:3.12-slim backend
docker compose build --build-arg NODE_IMAGE=registry-1.docker.io/library/node:22-alpine --build-arg NGINX_IMAGE=registry-1.docker.io/library/nginx:1.27-alpine frontend
docker compose up -d --no-build
```

Docker Desktop 默认从容器通过 `http://host.docker.internal:11434` 访问宿主机的 Ollama。参见 [Docker Desktop 网络文档](https://docs.docker.com/desktop/features/networking/)。

## 运行测试
```bash
cd backend
uv run pytest -v
```

默认测试使用隔离 SQLite。验证 PostgreSQL 时，将 `CROSSBORDER_TEST_POSTGRES_URL` 指向单独创建的空 PostgreSQL 测试库，再运行同一条 pytest 命令。测试会先迁移并写入演示数据，发现已有表会拒绝启动。

## 接入真实店铺前先跑自检

本项目默认**没有**任何真实店铺凭据，四个平台渠道全部是 `NOT_CONFIGURED`。这不是故障：
系统不会假装上架成功，每次尝试都会在 `listing_exports` 留下真实的 `delivery_status`。

准备好凭据后（复制 `.env.example` 为 `.env` 并填写），用自检确认到底能不能用：

```bash
cd backend
./.venv/Scripts/python.exe scripts/check_integrations.py --offline   # 只看缺哪个变量，不联网
./.venv/Scripts/python.exe scripts/check_integrations.py             # 每个已配置渠道发一次只读 GET
```

判定为 `ok` 才代表凭据真的可用；`unauthorized` / `forbidden` / `not_found` / `unreachable`
分别是 token 失效、权限不足、域名或版本错、网络不通。

各平台需要哪些凭据、去哪申请、**哪些能力尚未实现**（Amazon 缺 SigV4 签名、TikTok 缺请求签名、
eBay 缺 offer 发布步骤），见 [docs/INTEGRATION_GUIDE.md](docs/INTEGRATION_GUIDE.md)。
浏览器里也可以在「商品管理 → 上架渠道」卡片上直接点「测试连接」。
