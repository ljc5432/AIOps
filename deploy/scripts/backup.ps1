# AIOps 备份脚本：MySQL 全量逻辑备份 + Qdrant 集合快照
# 用法：powershell -ExecutionPolicy Bypass -File deploy/scripts/backup.ps1 [-KeepDays 7]
# 依赖：Docker 运行中的 deploy-mysql-1 / deploy-qdrant-1

param(
    [int]$KeepDays = 7
)

$ErrorActionPreference = 'Stop'

$deployDir = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $deployDir '.env'
$backupRoot = Join-Path $deployDir 'backups'
$mysqlDir = Join-Path $backupRoot 'mysql'
$qdrantDir = Join-Path $backupRoot 'qdrant'

if (-not (Test-Path $envFile)) { throw "未找到 .env: $envFile" }
New-Item -ItemType Directory -Force $mysqlDir, $qdrantDir | Out-Null

$cfg = @{}
foreach ($line in Get-Content -LiteralPath $envFile) {
    if ($line -match '^\s*([A-Za-z0-9_]+)\s*=\s*(.*)$') {
        $cfg[$Matches[1]] = $Matches[2].Trim()
    }
}

$dbName = if ($cfg['MYSQL_DATABASE']) { $cfg['MYSQL_DATABASE'] } else { 'aiops' }
$collection = if ($cfg['QDRANT_COLLECTION']) { $cfg['QDRANT_COLLECTION'] } else { 'aiops_knowledge' }
$qdrantPort = if ($cfg['QDRANT_HOST_PORT']) { $cfg['QDRANT_HOST_PORT'] } else { '6333' }
$ts = Get-Date -Format 'yyyyMMdd-HHmmss'

# ---- MySQL ----
$sqlTmp = Join-Path $mysqlDir "aiops-$ts.sql"
$gzPath = "$sqlTmp.gz"
Write-Host "[1/3] 导出 MySQL: $dbName"
$dumpCmd = "docker exec -e MYSQL_PWD=$($cfg['MYSQL_ROOT_PASSWORD']) deploy-mysql-1 sh -c ""exec mysqldump -uroot --single-transaction --routines --triggers --default-character-set=utf8mb4 $dbName"" > ""$sqlTmp"""
cmd /c $dumpCmd
if ($LASTEXITCODE -ne 0) { throw "mysqldump 失败 (exit=$LASTEXITCODE)" }

$in = [IO.File]::OpenRead($sqlTmp)
try {
    $out = [IO.File]::Create($gzPath)
    try {
        $gz = New-Object IO.Compression.GZipStream($out, [IO.Compression.CompressionMode]::Compress)
        try { $in.CopyTo($gz) } finally { $gz.Dispose() }
    } finally { $out.Dispose() }
} finally { $in.Dispose() }
Remove-Item -LiteralPath $sqlTmp -Force

# ---- Qdrant ----
Write-Host "[2/3] 创建 Qdrant 快照: $collection"
$headers = @{ 'api-key' = $cfg['QDRANT_API_KEY'] }
$snapshotApi = "http://127.0.0.1:$qdrantPort/collections/$collection/snapshots"
$resp = Invoke-RestMethod -Method Post -Uri "$snapshotApi`?wait=true" -Headers $headers
$snapName = $resp.result.name
if (-not $snapName) { throw "Qdrant 快照创建失败: $($resp | ConvertTo-Json -Compress)" }
Invoke-WebRequest -Method Get -Uri "$snapshotApi/$snapName" -Headers $headers -OutFile (Join-Path $qdrantDir $snapName)

# ---- 清理过期备份 ----
Write-Host "[3/3] 清理 $KeepDays 天前的备份"
$cutoff = (Get-Date).AddDays(-$KeepDays)
Get-ChildItem -LiteralPath $mysqlDir, $qdrantDir -File |
    Where-Object { $_.LastWriteTime -lt $cutoff } |
    Remove-Item -Force

$mysqlSize = [math]::Round((Get-Item $gzPath).Length / 1MB, 2)
$snapSize = [math]::Round((Get-Item (Join-Path $qdrantDir $snapName)).Length / 1MB, 2)
Write-Host ("OK mysql/{0} ({1} MB), qdrant/{2} ({3} MB)" -f (Split-Path -Leaf $gzPath), $mysqlSize, $snapName, $snapSize)
