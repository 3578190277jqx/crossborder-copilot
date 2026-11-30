# 项目开发进度与测试记录 (PROGRESS)

## 2026-11-29 — Phase 0 启动与环境审计
- **环境检查结果**：
  - 工作区 `E:\AI—跨境` 初始为空目录。
  - 可用运行环境：Python 3.12.13 (`uv`)、Node.js v26.2.0、npm 11.13.0、Docker CLI 25.0.3 + Compose v2.24.6（当前 Docker Daemon 未启动）、Ollama 0.34.3（已就绪本地模型 `qwen2.5:7b`、`qwen3.5:9b`、`bge-m3:latest` 等）。
  - 云端 API Key 环境变量暂未配置。
- **架构决策**：
  - 采用 FastAPI + LangGraph + SQLAlchemy 2.0 + React/TypeScript/Tailwind/ECharts 模块化单体架构。
  - 默认支持 Docker Compose (PostgreSQL+pgvector+Redis)，同时为本地无 Docker 守护进程环境提供无缝 SQLite + 余弦检索适配层，确保随时可启动运行与自动化测试。
  - 默认连接本地 Ollama（`qwen2.5:7b` + `bge-m3`），并支持随时切换 Gemini / OpenAI / DeepSeek / OpenAI-Compatible。
- **已完成**：
  - Phase 0 全部核心设计文档 (`docs/*.md`) 编写完成。
- **下一步**：
  - 初始化工程目录、Docker Compose、`.env.example`、`README.md`、`AGENTS.md` 与后端核心骨架。
