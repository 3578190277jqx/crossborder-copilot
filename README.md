# CrossBorder Copilot — 跨境电商 AI Agent 智能运营平台

具备商业落地能力的跨境电商 AI Agent 智能运营与工作流自动化 SaaS 产品（Modular Monolith 架构）。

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

### 方式一：本地开发启动（Windows / Mac / Linux，开箱直连本地 Ollama）
1. 复制环境变量模板：
   ```bash
   cp .env.example .env
   ```
2. 启动后端（Python 3.12 + uv）：
   ```bash
   cd backend
   uv sync
   uv run alembic upgrade head
   uv run uvicorn app.main:app --reload --port 8000
   ```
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

## 运行测试
```bash
cd backend
uv run pytest -v
```
