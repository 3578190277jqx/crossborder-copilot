# LLM 调用失败诊断：`LLM Gateway failed (ollama/qwen2.5:7b): `

2026-12-01 · 症状报告与根因

## 1. 症状

后端返回：

```
LLM Gateway failed (ollama/qwen2.5:7b):
```

冒号之后**什么都没有**。没有异常类型，没有原因，没有任何可搜索的线索。

## 2. 根因是两层，缺一不可

### 第一层：`str(httpx.ReadTimeout())` 是空字符串

`gateway.py` 原来的写法：

```python
raise RuntimeError(f"LLM Gateway failed ({provider}/{model}): {last_err}") from last_err
```

`httpx.ReadTimeout` 在无消息时 `str()` 返回 `""`，于是整句退化成「冒号 + 空格」。实测：

```
BEFORE: 'LLM Gateway failed (ollama/qwen2.5:7b): '
AFTER : 'LLM Gateway failed (ollama/qwen2.5:7b): ReadTimeout: 模型服务超过 45s 未返回（共尝试 3 次）'
```

同一行还写进了 `llm_call_logs.error_message`，所以数据库里也查不到原因。

### 第二层：本地模型端点的请求被系统代理拦截

触发那个 `ReadTimeout` 的原因不是模型慢。当时的证据：

- `llm_call_logs` 里 2026-12-01 03:26 连续 8 条 `bge-m3` 失败：
  `Server error '502 Bad Gateway' for url 'http://localhost:11434/api/embed'`
- **502 是代理产生的**，Ollama 自身不会对 `/api/embed` 回 502。
- 本机系统代理开启：`ProxyEnable=1`，`ProxyServer=127.0.0.1:7897`（Clash 类）。
  这类工具的 TUN 模式可以接管发往 `127.0.0.1` 的连接。embedding 请求被快速拒绝（502），
  chat 请求则挂起到读超时（`ReadTimeout`，空消息）。

`providers.py` 当时用默认的 `httpx.AsyncClient(timeout=timeout)`，即 `trust_env=True`，
会读取 `HTTP_PROXY`/`HTTPS_PROXY`。本次复测时 `HTTP_PROXY` 为空、环境已恢复，
因此链路正常；但配置一旦变化就会复发，且复发时错误消息仍是空的。

## 3. 修复

### 3.1 失败描述永不为空（`app/llm/gateway.py`）

新增 `describe_llm_failure(exc, timeout_seconds, attempts)`：

- 总是带上异常类型名；
- `httpx.TimeoutException` → 「模型服务超过 Ns 未返回（共尝试 M 次）」；
- `httpx.ConnectError` → 提示确认服务已启动、端口正确、**没有被代理拦截**；
- 异常无消息 → 「异常未携带任何消息」；
- 完全没有异常 → 「未知错误」。

`_record_log(error_message=...)` 与 `raise RuntimeError(...)` 都改用它，所以**数据库里也存得下原因**。

### 3.2 本地模型流量绕过代理（`app/llm/providers.py`）

新增 `is_local_endpoint(base_url)` 与 `model_http_client(base_url, timeout)`：

- 回环、私有、链路本地地址，以及 `host.docker.internal`，
  → `trust_env=False`，**不读代理环境变量**；
- 公网端点（DeepSeek / OpenAI / DashScope / Gemini）
  → `trust_env=True`，**保留代理**（大陆访问这些端点通常需要代理）。

Gemini 的两个函数使用固定公网 URL，保持原样。

## 4. 测试

`tests/unit/test_llm_error_message.py`（7 个）
无法构造的空消息、连接失败提示、普通异常保留原文、无消息异常、无异常、
「任何输入都不得产出空描述或裸冒号」，以及一个端到端用例：让 `call_ollama_chat`
抛 `httpx.ReadTimeout("")`，断言 `LLM Gateway failed (...): ` 之后的部分**非空且含类型名**。

`tests/unit/test_llm_transport.py`（17 个）
8 个本地/私有地址判为 local，6 个公网地址判为非 local；
拦截 `httpx.AsyncClient` 构造参数，断言本地端点 `trust_env=False`、
`host.docker.internal` 同样为 `False`、公网端点 `trust_env=True`。

合计 24 个新测试。

## 5. 实测

| 项 | 结果 |
| --- | --- |
| 新增测试 | `24 passed in 0.21s` |
| SQLite 全量 | `162 passed in 40.90s`（此前 131） |
| 真实链路（`scripts/llm_smoke_test.py`） | chat 短请求 `0.73s`、业务请求 `0.60s`、embedding `0.29s`，维度 1024，`all checks passed` |

环境读数（供对照）：`qwen2.5:7b` 常驻显存 4.75 GB / 4.75 GB，生成约 85 tok/s，
800 token 文案耗时 6.96s——45 秒超时对该模型是充裕的，超时不是模型能力问题。

## 6. 复现与排查工具

```powershell
cd backend
.\.venv\Scripts\python.exe -X utf8 scripts/llm_smoke_test.py
```

输出使用的 provider/model/base URL、是否判定为本地端点，然后跑一次短对话、一次业务对话、
一次 embedding。失败时打印异常类型与可读原因。退出码 0 表示全通。

## 7. 未解决：Ollama 只监听回环，Compose 容器连不上

`Get-NetTCPConnection -LocalPort 11434` 显示 `LocalAddress=127.0.0.1`。
Windows 上 Docker 容器的 `host.docker.internal` 解析到宿主的非回环地址，
因此容器**无法**访问只绑回环的 Ollama。容器运行时这会表现为 502 或同样的读超时。

这是 Windows Docker 的固有限制，与本轮的代码修复无关。若要用 Compose 整栈：

```powershell
[Environment]::SetEnvironmentVariable("OLLAMA_HOST", "0.0.0.0:11434", "User")
# 然后重启 Ollama
```

注意 `0.0.0.0` 会监听所有网卡，应按需用防火墙限制来源网段，或改用内网模型网关；
不应把这一设置当作生产配置直接沿用。
