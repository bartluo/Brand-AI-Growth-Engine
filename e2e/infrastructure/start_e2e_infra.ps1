# ============================================================================
# Stage 17 / T4 / P3 / Phase 3D — 启动独立 E2E 基础设施（PostgreSQL + Redis）
#
# 安全约束：
#   - 仅操作 Compose 项目 bage-e2e 与 docker-compose.e2e.yml，不触碰开发/生产资源。
#   - 凭据只从 .env.e2e（gitignore 忽略）读入当前进程，不回显、不写入仓库。
#   - 启动前先跑 database_guard 静态门禁；任何必填变量缺失或身份非法立即终止。
#   - 不启动 backend / frontend / worker；本阶段只起 PG 与 Redis。
#
# 用法（在仓库根目录）：
#   .\e2e\infrastructure\start_e2e_infra.ps1
# ============================================================================
[CmdletBinding()]
param(
    [string]$EnvFile = (Join-Path (Get-Location) ".env.e2e"),
    [string]$ComposeFile = (Join-Path (Get-Location) "docker-compose.e2e.yml"),
    [string]$ProjectName = "bage-e2e"
)

$ErrorActionPreference = "Stop"

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Die($msg) { Write-Host "[BLOCKED] $msg" -ForegroundColor Red; exit 1 }

if (-not (Test-Path $ComposeFile)) { Die "找不到 Compose 文件：$ComposeFile" }
if (-not (Test-Path $EnvFile)) {
    Die "找不到 $EnvFile；请从 .env.e2e.example 复制并填入本机强随机值（勿提交）。"
}

# ---- 1) 读取 .env.e2e 到当前进程环境变量（不回显值）----
Write-Step "加载 E2E 环境变量（值不回显）"
Get-Content $EnvFile | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $idx = $line.IndexOf("=")
        $k = $line.Substring(0, $idx).Trim()
        $v = $line.Substring($idx + 1).Trim()
        if ($k -and -not $v.StartsWith("REPLACE_ME")) {
            Set-Item -Path ("Env:" + $k) -Value $v
        }
    }
}

# ---- 2) 必填变量校验（防止静默回退到开发库 bage）----
$required = @(
    "E2E_POSTGRES_USER", "E2E_POSTGRES_PASSWORD", "E2E_POSTGRES_DB",
    "E2E_POSTGRES_HOST", "E2E_POSTGRES_PORT",
    "E2E_OWNER_USER", "E2E_OWNER_PASSWORD",
    "E2E_APP_USER", "E2E_APP_PASSWORD",
    "E2E_REDIS_PASSWORD", "E2E_JWT_SECRET", "E2E_TEST_PASSWORD"
)
foreach ($name in $required) {
    if (-not [Environment]::GetEnvironmentVariable($name)) {
        Die "必填环境变量缺失：$name（禁止以默认值回退到开发库）"
    }
}
if ([Environment]::GetEnvironmentVariable("E2E_POSTGRES_DB") -ne "bage_e2e") {
    Die "E2E_POSTGRES_DB 必须且只能是 bage_e2e"
}
if ([Environment]::GetEnvironmentVariable("APP_ENV") -match "prod") {
    Die "APP_ENV 不允许为 production/prod"
}

# ---- 3) 数据库身份静态门禁（连接前，任何容器/迁移操作之前）----
Write-Step "执行 database_guard 静态身份门禁"
$py = Join-Path (Get-Location) ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }
& $py (Join-Path (Get-Location) "e2e\infrastructure\database_guard.py")
if ($LASTEXITCODE -ne 0) { Die "数据库身份门禁未通过，终止启动" }

# ---- 4) 端口占用检查（5435 / 6381 必须空闲）----
foreach ($p in @(5435, 6381)) {
    $busy = (Test-NetConnection -ComputerName 127.0.0.1 -Port $p -WarningAction SilentlyContinue).TcpTestSucceeded
    if ($busy) { Die "E2E 端口 $p 已被占用，拒绝启动以免冲突" }
}

# ---- 5) 启动独立 Compose 项目（凭据经 --env-file 注入，不进命令行参数）----
# docker compose 把正常进度写到 stderr；ErrorActionPreference=Stop 下会被误判为终止错误，
# 故合并 stderr 到 stdout 并仅以退出码判定成败。
Write-Step "启动 Compose 项目 $ProjectName"
# docker compose 把正常进度写到 stderr；局部降级 EAP，仅以退出码判定，避免 RemoteException 误终止。
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
docker compose -p $ProjectName -f $ComposeFile --env-file $EnvFile up -d 2>&1 | ForEach-Object { Write-Host $_ }
$upCode = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($upCode -ne 0) { Die "docker compose up 失败" }

# ---- 6) 等待健康检查 ----
Write-Step "等待 PostgreSQL / Redis 健康检查通过"
$deadline = (Get-Date).AddSeconds(120)
$healthy = $false
while ((Get-Date) -lt $deadline) {
    $pg = docker inspect --format '{{.State.Health.Status}}' bage-e2e-postgres 2>$null
    $rd = docker inspect --format '{{.State.Health.Status}}' bage-e2e-redis 2>$null
    if ($pg -eq "healthy" -and $rd -eq "healthy") { $healthy = $true; break }
    if ($pg -eq "unhealthy" -or $rd -eq "unhealthy") { break }
    Start-Sleep -Seconds 3
}
if (-not $healthy) {
    docker ps -a --filter "name=bage-e2e" --format "{{.Names}} {{.Status}}"
    Die "E2E 容器健康检查超时"
}

Write-Host "[OK] E2E 基础设施已启动（项目=$ProjectName，PG=127.0.0.1:5435/bage_e2e，Redis=127.0.0.1:6381）" -ForegroundColor Green
Write-Host "下一步：运行 verify_e2e_infra.py 做连接实证与迁移。" -ForegroundColor Green
