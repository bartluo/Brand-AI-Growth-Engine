# ============================================================================
# Stage 17 / T4 / P3 / Phase 3D — 安全停止并（可选）销毁 E2E 基础设施
#
# 红线（任务书第九阶段）：
#   - 只允许操作 Compose 项目 bage-e2e 的资源；禁止宽泛名称匹配。
#   - down -v 会删卷，执行前必须二次验证 project / compose file / 容器标签 /
#     卷标签 / 卷名归属；任何一项无法证明属于 bage-e2e 即停止并报 BLOCKED。
#   - 绝不触碰开发（brandaigrowthengine / bage-postgres / bage-redis）或生产资源。
#
# 用法：
#   .\e2e\infrastructure\stop_e2e_infra.ps1                 # 仅停止容器，保留卷
#   .\e2e\infrastructure\stop_e2e_infra.ps1 -RemoveVolumes  # 停止并删除 E2E 卷（需确认）
# ============================================================================
[CmdletBinding()]
param(
    [string]$ProjectName = "bage-e2e",
    [string]$ComposeFile = (Join-Path (Get-Location) "docker-compose.e2e.yml"),
    [string]$EnvFile = (Join-Path (Get-Location) ".env.e2e"),
    [switch]$RemoveVolumes,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
function Die($msg) { Write-Host "[BLOCKED] $msg" -ForegroundColor Red; exit 1 }
function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }

if (-not (Test-Path $ComposeFile)) { Die "找不到 Compose 文件：$ComposeFile" }

# compose 插值需要 env-file（与 start 一致）；缺失则 BLOCKED，避免误操作
if (-not (Test-Path $EnvFile)) { Die "找不到 $EnvFile，无法安全解析 compose 变量" }
$composeBase = @('-p', $ProjectName, '-f', $ComposeFile, '--env-file', $EnvFile)

# ---- 1) 核验容器标签归属（compose project 标签必须精确等于 bage-e2e）----
Write-Step "核验容器/网络/卷的项目归属"
$filter = "label=com.docker.compose.project=" + $ProjectName
# 用 label 过滤器圈定候选，再用 docker inspect 输出 JSON 解析含点号的标签键。
# 不直接用 Go 模板 '{{ index .Config.Labels "..." }}'：PowerShell 会剥离其中双引号。
$names = docker ps -a --filter $filter --format '{{.Names}}'
if ($names) {
    foreach ($name in $names) {
        $labels = docker inspect $name --format '{{json .Config.Labels}}' | ConvertFrom-Json
        $proj = $labels.'com.docker.compose.project'
        $cfg = $labels.'com.docker.compose.project.config_files'
        Write-Host "  container: $name project=$proj config=$cfg"
        if ("$proj" -ne $ProjectName) { Die "容器 $name 项目标签非 $ProjectName：$proj" }
        if ("$cfg" -and ("$cfg" -notmatch "docker-compose\.e2e\.yml")) {
            Die "容器 $name 来源 compose 文件非 E2E 文件：$cfg"
        }
    }
} else {
    Write-Host "  没有属于 $ProjectName 的运行/停止容器"
}

# 显式确认开发资源存在但不在本脚本操作范围（名称硬护栏，仅列出不操作）
$devNames = docker ps -a --filter "name=bage-postgres" --filter "name=bage-redis" --format '{{.Names}}'
if ($devNames) {
    Write-Host "  开发容器（不在操作范围）：$($devNames -join ', ')" -ForegroundColor Yellow
}

# ---- 2) 卷归属核验：仅允许名字与标签都属于 bage-e2e 的卷 ----
$volumes = docker volume ls --filter $filter --format '{{.Name}}'
foreach ($v in $volumes) {
    Write-Host "  volume: $v"
    if ($v -notin @("bage_e2e_pg_data", "bage_e2e_redis_data")) {
        Die "发现非预期卷名（不在 E2E 白名单）：$v"
    }
}

# ---- 3) 输出将操作的资源清单 ----
Write-Step "本次将操作的资源清单"
docker compose @composeBase config --volumes
docker compose @composeBase ps --format '{{.Name}} {{.Status}}'

if ($RemoveVolumes) {
    if (-not $Force) {
        $answer = Read-Host "确认删除 E2E 数据卷 bage_e2e_pg_data / bage_e2e_redis_data？输入 YES 继续"
        if ($answer -ne "YES") { Die "用户未确认，取消删卷" }
    }
    # 删卷前最后一次标签核验（双保险）
    $labeled = docker volume ls --filter $filter --format '{{.Name}}'
    foreach ($v in $labeled) {
        if ($v -notin @("bage_e2e_pg_data", "bage_e2e_redis_data")) { Die "删卷前核验失败：$v 非 E2E 卷" }
    }
    Write-Step "停止并删除 E2E 容器与卷"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    docker compose @composeBase down -v 2>&1 | ForEach-Object { Write-Host $_ }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
} else {
    Write-Step "仅停止 E2E 容器（保留数据卷）"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    docker compose @composeBase down 2>&1 | ForEach-Object { Write-Host $_ }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
}
if ($code -ne 0) { Die "docker compose down 失败" }

Write-Host "[OK] E2E 资源停止流程完成（项目=$ProjectName）" -ForegroundColor Green
