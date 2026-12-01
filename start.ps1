# CrossBorder Copilot — one-command demo startup
#
# Why this exists: a demo that needs the presenter to remember three terminals, a migration
# command and a port-conflict workaround is a demo that breaks in front of an interviewer.
# This script is the path that was actually executed and verified end to end.
#
#   .\start.ps1              start backend + frontend, wait until both answer
#   .\start.ps1 -Reset       also clean duplicated audit rows first (demo_reset.py)
#   .\start.ps1 -Stop        stop both
#   .\start.ps1 -BackendOnly
#
[CmdletBinding()]
param(
    [switch]$Reset,
    [switch]$Stop,
    [switch]$BackendOnly,
    [int]$TimeoutSeconds = 90
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg) { Write-Host "    $msg" -ForegroundColor Green }
function Write-Warn2($msg) { Write-Host "    $msg" -ForegroundColor Yellow }

function Get-ListenerPid([int]$Port) {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($conn) { return $conn.OwningProcess }
    return $null
}

function Stop-PortProcess([int]$Port, [string]$Name) {
    $procId = Get-ListenerPid $Port
    if (-not $procId) { return }
    Write-Warn2 "端口 $Port 被 pid=$procId 占用，正在停止（$Name）"
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    for ($i = 0; $i -lt 15; $i++) {
        Start-Sleep -Milliseconds 400
        if (-not (Get-ListenerPid $Port)) { return }
    }
    throw "无法释放端口 $Port（pid=$procId 仍存活）"
}

function Stop-Demo {
    Stop-PortProcess 8000 "backend"
    Stop-PortProcess 5173 "frontend"
    Write-Ok "已停止"
}

function Wait-Http([string]$Url, [int]$Seconds, [string]$Label, [string]$LogPath) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -TimeoutSec 3 -UseBasicParsing -ErrorAction Stop
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 500) { return $true }
        } catch {
            # connection refused while booting is expected; keep polling
        }
        Start-Sleep -Milliseconds 700
    }
    Write-Host "    $Label 在 $Seconds 秒内没有响应" -ForegroundColor Red
    if ($LogPath -and (Test-Path $LogPath)) {
        Write-Host "    ---- 日志尾部 ($LogPath) ----" -ForegroundColor DarkGray
        Get-Content $LogPath -Tail 25 | ForEach-Object { Write-Host "    $_" -ForegroundColor DarkGray }
    }
    return $false
}

if ($Stop) { Stop-Demo; return }

# ---------------------------------------------------------------- llm check
# The three workflows call a local LLM. If it is down, every LLM step answers 502 and the
# failure looks like an application bug rather than a missing dependency. Check it up front
# and say which part of the demo is affected.
function Test-Llm {
    $root = "http://127.0.0.1:11434"
    $tags = $null
    try { $tags = Invoke-RestMethod "$root/api/tags" -TimeoutSec 3 } catch { }
    if (-not $tags -or -not $tags.models) {
        Write-Warn2 "LLM 不可用：$root 无响应。客服/日报/上架工作流会返回 502，其余功能正常。"
        Write-Warn2 '修复：$env:OLLAMA_MODELS="E:\Ollama\Models\models"; ollama serve'
        return $false
    }
    $names = @($tags.models | ForEach-Object { $_.name })
    $missing = @()
    foreach ($need in @('qwen2.5', 'bge-m3')) {
        $hit = $names | Where-Object { $_ -like "$need*" }
        if (-not $hit) { $missing += $need }
    }
    if ($missing.Count -gt 0) {
        Write-Warn2 "LLM 缺模型：$($missing -join ', ')；当前已装 $($names.Count) 个（$($names -join ', ')）"
        Write-Warn2 "修复：ollama pull <模型>，或把 OLLAMA_MODELS 指向已有模型库后重启 ollama serve"
        return $false
    }
    Write-Ok "LLM 就绪：$($names.Count) 个模型可用（qwen2.5 / bge-m3 已装）"
    return $true
}

# ---------------------------------------------------------------- preflight
Write-Step "预检"
if (-not (Test-Path $Python)) {
    throw "找不到虚拟环境：$Python`n请先在 backend 目录创建 venv 并安装依赖（pip install -e . 或 uv sync）。"
}
$envFile = Join-Path $Root ".env"
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $Root ".env.example") $envFile
    Write-Warn2 "已从 .env.example 生成 .env（平台凭据全部留空 = not_configured，这是正常状态）"
}
Write-Ok "python: $Python"
$llmOk = Test-Llm

# ---------------------------------------------------------------- optional reset
if ($Reset) {
    Write-Step "整理演示数据（只删除重复审计行）"
    & $Python -X utf8 (Join-Path $Backend "scripts\demo_reset.py")
}

# ---------------------------------------------------------------- backend
Write-Step "启动后端 (:8000)"
Stop-PortProcess 8000 "backend"
$outLog = Join-Path $Backend "uvicorn.out.log"
$errLog = Join-Path $Backend "uvicorn.err.log"
Start-Process -FilePath $Python `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $Backend -WindowStyle Hidden `
    -RedirectStandardOutput $outLog -RedirectStandardError $errLog

if (-not (Wait-Http "http://127.0.0.1:8000/health" $TimeoutSeconds "后端" $errLog)) { throw "后端启动失败" }
$health = (Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -UseBasicParsing).Content
Write-Ok "backend /health -> $health"

# ---------------------------------------------------------------- frontend
if (-not $BackendOnly) {
    Write-Step "启动前端 (:5173)"
    if (-not (Test-Path (Join-Path $Frontend "node_modules"))) {
        Write-Warn2 "未安装前端依赖，正在 npm install（首次约 1 分钟）"
        Push-Location $Frontend
        try { & npm install --no-audit --no-fund } finally { Pop-Location }
    }
    Stop-PortProcess 5173 "frontend"
    $viteLog = Join-Path $Frontend "vite.out.log"
    $viteErrLog = Join-Path $Frontend "vite.err.log"
    # Redirect instead of `cmd /c ... > file`: a child that inherits our stdout keeps the
    # caller's pipe open, which hangs `.\start.ps1 | Tee-Object`-style invocations.
    Start-Process -FilePath "cmd.exe" `
        -ArgumentList "/c", "npm run dev" `
        -WorkingDirectory $Frontend -WindowStyle Hidden `
        -RedirectStandardOutput $viteLog -RedirectStandardError $viteErrLog

    if (-not (Wait-Http "http://localhost:5173" $TimeoutSeconds "前端" $viteLog)) { throw "前端启动失败" }
    Write-Ok "frontend http://localhost:5173 已就绪"
}

# ---------------------------------------------------------------- summary
Write-Host ""
Write-Host ("=" * 66) -ForegroundColor DarkGray
Write-Host " 演示环境就绪" -ForegroundColor Green
Write-Host ("=" * 66) -ForegroundColor DarkGray
Write-Host " 工作台    http://localhost:5173"
Write-Host " API 文档  http://127.0.0.1:8000/docs"
Write-Host " 健康检查  http://127.0.0.1:8000/health"
Write-Host ""
Write-Host " 演示账号（数据来源 simulated）"
Write-Host "   admin@crossborder.demo     / DemoAdmin123!"
Write-Host "   reviewer@crossborder.demo  / DemoReviewer123!"
Write-Host "   operator@crossborder.demo  / DemoOperator123!"
Write-Host ""
Write-Host " 集成状态（四个平台默认全部未配置，这是诚实状态而非故障）"
Write-Host "   $Python -X utf8 backend\scripts\check_integrations.py --offline"
Write-Host ""
if ($llmOk) {
    Write-Host " LLM 就绪：三条工作流可完整跑通" -ForegroundColor Green
    Write-Host " 验收/演示前建议：backend\.venv\Scripts\python.exe -X utf8 backend\scripts\verify_schema.py"
} else {
    Write-Host " LLM 未就绪：客服/日报/上架工作流会 502，基础页面与 CSV 导出正常" -ForegroundColor Yellow
    Write-Host ' 修复：$env:OLLAMA_MODELS="E:\Ollama\Models\models"; ollama serve' -ForegroundColor Yellow
}
Write-Host ""
Write-Host " 停止： .\start.ps1 -Stop" -ForegroundColor DarkGray
Write-Host ""

# Explicit exit: Start-Process children can inherit the caller's stdout, which leaves a parent
# pipeline (e.g. `.\start.ps1 | Select-Object`) waiting forever even though the script is done.
exit 0
