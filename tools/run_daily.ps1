param()

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$wsRoot = Split-Path -Parent (Split-Path -Parent $root)
$panelDataDir = if ($env:PANEL_V2_OUT_DIR) { $env:PANEL_V2_OUT_DIR } else { Join-Path $wsRoot "data\panel_v2" }
$logDir = Join-Path $panelDataDir "logs"
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$log = Join-Path $logDir ((Get-Date -Format "yyyyMMdd_HHmmss") + ".log")

function Log([string]$msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $msg
    Write-Host $line
    Add-Content -LiteralPath $log -Value $line -Encoding UTF8
}

# Tee-Object 在 PS5.1 默认写 UTF-16LE，与 Log 的 UTF-8 混在同一文件会乱码；
# 这里改为逐行 UTF-8 追加，日志全程单编码。
function Write-LogTee {
    param([Parameter(ValueFromPipeline = $true)]$Line, [string]$Path)
    process {
        $text = [string]$Line
        Add-Content -LiteralPath $Path -Value $text -Encoding UTF8
        Write-Host $text
    }
}

try {
    Log "ensure 8810"
    $prevFeed = $env:PANEL_V2_FEED
    $prevKlineLocal = $env:PANEL_KLINE_LOCAL
    try {
        & (Join-Path $PSScriptRoot "ensure_8810.ps1") -Once *>&1 | Write-LogTee -Path $log
        $ensureExit = $LASTEXITCODE
    } finally {
        $env:PANEL_V2_FEED = $prevFeed
        $env:PANEL_KLINE_LOCAL = $prevKlineLocal
    }
    if ($ensureExit -ne 0) {
        Log "ensure_8810 FAILED exit=$ensureExit"
        exit 1
    }

    Log "cutover gate"
    $py = $env:PANEL_V2_PYTHON
    if (-not $py) { $py = "python" }
    & $py (Join-Path $PSScriptRoot "cutover_gate.py") *>&1 | Write-LogTee -Path $log
    $code = $LASTEXITCODE
    Log "cutover_gate exit=$code"
    Log "log=$log"
    exit $code
}
catch {
    Log ("ERROR: " + $_.Exception.Message)
    exit 1
}
