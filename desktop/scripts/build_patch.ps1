<#
.SYNOPSIS
    构建作战面板 v2 轻量高频热更包（patch-latest.zip）与版本清单（version.json）。

.DESCRIPTION
    职责：
      将仓库中的 app/、themes/、tools/、config/、requirements.txt、requirements-full.txt
      干净打包为约 1.5~2MB 的 patch-latest.zip（剔除 tests/、__pycache__/、*.pyc、
      data/、tools/data_sources/_out/、.pytest_cache/ 等非运行文件）。
      若检测到环境变量 BATTLE_PANEL_SIGN_KEY 且本机可用 go，则自动调用
      desktop/cmd/signpatch 生成 Ed25519 签名的 patch_sig.json（写入包内）与
      version.json；否则输出明示 "unsigned": true 的本地测试清单。

    初心：
      支撑「一天 10+ 版」高频迭代，用户仅需下载 ~1.5MB 代码补丁即可热更新，
      无需重复下载 ~100MB 完整绿色包，且绝不触碰用户 data/ 与 state/ 目录。

    上下游：
      上游：仓库源码 + GitHub Secret / 环境变量 BATTLE_PANEL_SIGN_KEY + desktop/cmd/signpatch
      下游：.github/workflows/hotfix-patch.yml、release-portable.yml、BattlePanel.exe 热更引擎
#>

[CmdletBinding()]
param(
    [string]$OutDir = "",
    [string]$Version = "",
    [string]$Commit = "",
    [string]$Summary = "",
    [string]$Repo = "svswlove/battle-panel-v2",
    [string]$ReleaseTag = "hotfix-latest",
    [string]$DownloadUrl = "",
    [string]$MinRuntime = "3.12"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = (Resolve-Path (Join-Path $scriptDir "..\..")).Path
$desktopDir = Join-Path $repoRoot "desktop"

if ([string]::IsNullOrWhiteSpace($OutDir)) {
    $OutDir = Join-Path ([System.IO.Path]::GetTempPath()) "battlepanel-patch-out"
}
if (-not (Test-Path $OutDir)) {
    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
}
$OutDir = (Resolve-Path $OutDir).Path

function Get-GitValue {
    param([string[]]$GitArgs, [string]$Fallback)
    $gitCmd = Get-Command git -ErrorAction SilentlyContinue
    if (-not $gitCmd) { return $Fallback }
    try {
        $val = & git -C $repoRoot @GitArgs 2>$null
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($val | Out-String))) {
            return ($val | Out-String).Trim()
        }
    } catch {
    }
    return $Fallback
}

if ([string]::IsNullOrWhiteSpace($Commit)) {
    $Commit = Get-GitValue -GitArgs @("rev-parse", "HEAD") -Fallback "unknown"
}
$shortSha = if ($Commit.Length -ge 7) { $Commit.Substring(0, 7) } else { $Commit }

if ([string]::IsNullOrWhiteSpace($Version)) {
    $utcDate = (Get-Date).ToUniversalTime().ToString("yyyy.MM.dd.HHmm")
    $Version = "$utcDate+$shortSha"
}
if ([string]::IsNullOrWhiteSpace($Summary)) {
    $Summary = Get-GitValue -GitArgs @("log", "-1", "--pretty=%s") -Fallback "Rolling hotfix patch"
}
if ([string]::IsNullOrWhiteSpace($DownloadUrl)) {
    $DownloadUrl = "https://github.com/$Repo/releases/download/$ReleaseTag/patch-latest.zip"
}

$excludedDirNames = @("tests", "__pycache__", ".pytest_cache", "data", "_tmp", ".git")
$excludedRelPrefixes = @(
    "tools/data_sources/_out",
    "docs/archive",
    "docs/AGENT_ARENA_ROADMAP.md",
    "docs/AGENT_ARENA_TEST_FINDINGS_20261219.md",
    "docs/cutover_gate_latest.md",
    "docs/BUG_TO_PBT_MAP.md",
    "docs/PERF_BENCHMARK_REPORT.md"
)
$excludedExtensions = @(".pyc", ".pyo", ".bak", ".db", ".db-wal", ".db-shm")

function Test-ShouldIncludeRelPath {
    param([string]$RelUnixPath, [bool]$IsDirectory)
    $norm = $RelUnixPath.TrimStart("/")
    foreach ($prefix in $excludedRelPrefixes) {
        if ($norm -eq $prefix -or $norm.StartsWith("$prefix/", [System.StringComparison]::OrdinalIgnoreCase)) {
            return $false
        }
    }
    $parts = $norm.Split("/")
    foreach ($part in $parts) {
        if ($excludedDirNames -contains $part.ToLowerInvariant()) {
            return $false
        }
    }
    if (-not $IsDirectory) {
        $ext = [System.IO.Path]::GetExtension($norm).ToLowerInvariant()
        if ($excludedExtensions -contains $ext) {
            return $false
        }
    }
    return $true
}

$zipPath = Join-Path $OutDir "patch-latest.zip"
$versionJsonPath = Join-Path $OutDir "version.json"
$workTemp = Join-Path ([System.IO.Path]::GetTempPath()) ("bp_patch_" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $workTemp -Force | Out-Null

try {
    if (Test-Path $zipPath) { Remove-Item -Path $zipPath -Force }
    if (Test-Path $versionJsonPath) { Remove-Item -Path $versionJsonPath -Force }

    $includeDirs = @("app", "themes", "tools", "config", "examples", "docs")
    $includeFiles = @("requirements.txt", "requirements-full.txt")

    $fileCount = 0
    $zipStream = [System.IO.File]::Open($zipPath, [System.IO.FileMode]::Create)
    try {
        $archive = New-Object System.IO.Compression.ZipArchive($zipStream, [System.IO.Compression.ZipArchiveMode]::Create, $false)
        try {
            foreach ($dirName in $includeDirs) {
                $srcDir = Join-Path $repoRoot $dirName
                if (-not (Test-Path $srcDir)) {
                    throw "Required directory missing: $srcDir"
                }
                $allFiles = Get-ChildItem -Path $srcDir -Recurse -File -Force
                foreach ($f in $allFiles) {
                    $relPath = $f.FullName.Substring($repoRoot.Length).TrimStart('\', '/')
                    $relUnix = $relPath -replace '\\', '/'
                    if (-not (Test-ShouldIncludeRelPath -RelUnixPath $relUnix -IsDirectory $false)) {
                        continue
                    }
                    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                        $archive,
                        $f.FullName,
                        $relUnix,
                        [System.IO.Compression.CompressionLevel]::Optimal
                    ) | Out-Null
                    $fileCount++
                }
            }

            foreach ($fileName in $includeFiles) {
                $srcFile = Join-Path $repoRoot $fileName
                if (Test-Path $srcFile) {
                    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                        $archive,
                        $srcFile,
                        $fileName,
                        [System.IO.Compression.CompressionLevel]::Optimal
                    ) | Out-Null
                    $fileCount++
                }
            }
        } finally {
            $archive.Dispose()
        }
    } finally {
        $zipStream.Dispose()
    }

    $signKey = $env:BATTLE_PANEL_SIGN_KEY
    $goCmd = Get-Command go -ErrorAction SilentlyContinue
    $signpatchDir = Join-Path $desktopDir "cmd\signpatch"

    if (-not [string]::IsNullOrWhiteSpace($signKey) -and $goCmd -and (Test-Path $signpatchDir)) {
        Write-Host "[build_patch] 检测到 BATTLE_PANEL_SIGN_KEY 与 Go，执行 Ed25519 正式签名..."
        $tmpVer1 = Join-Path $workTemp "version_pass1.json"
        $tmpSig1 = Join-Path $workTemp "patch_sig.json"
        $tmpSig2 = Join-Path $workTemp "patch_sig_pass2.json"

        Push-Location $desktopDir
        try {
            # 第一遍：对内容包签名生成 patch_sig.json
            & go run ./cmd/signpatch -sign `
                -zip $zipPath `
                -version $Version `
                -commit $Commit `
                -summary $Summary `
                -url $DownloadUrl `
                -min-runtime $MinRuntime `
                -out-version $tmpVer1 `
                -out-sig $tmpSig1
            if ($LASTEXITCODE -ne 0) {
                throw "signpatch pass 1 failed with exit code $LASTEXITCODE"
            }

            # 将 patch_sig.json 写入 patch-latest.zip 根目录
            $updArchive = [System.IO.Compression.ZipFile]::Open($zipPath, [System.IO.Compression.ZipArchiveMode]::Update)
            try {
                $existing = $updArchive.GetEntry("patch_sig.json")
                if ($existing) { $existing.Delete() }
                [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                    $updArchive,
                    $tmpSig1,
                    "patch_sig.json",
                    [System.IO.Compression.CompressionLevel]::Optimal
                ) | Out-Null
            } finally {
                $updArchive.Dispose()
            }

            # 第二遍：对最终落盘的 patch-latest.zip 计算真实体积、SHA256 与 Ed25519 签名输出 version.json
            & go run ./cmd/signpatch -sign `
                -zip $zipPath `
                -version $Version `
                -commit $Commit `
                -summary $Summary `
                -url $DownloadUrl `
                -min-runtime $MinRuntime `
                -out-version $versionJsonPath `
                -out-sig $tmpSig2
            if ($LASTEXITCODE -ne 0) {
                throw "signpatch pass 2 failed with exit code $LASTEXITCODE"
            }
        } finally {
            Pop-Location
        }
    } else {
        Write-Warning "[build_patch] 未检测到 BATTLE_PANEL_SIGN_KEY 或本机缺少 go，生成明示 unsigned=true 的本地测试清单。"
        $builtAt = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        $preSize = (Get-Item $zipPath).Length
        $preSha = (Get-FileHash -Path $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()

        $sigObj = [ordered]@{
            version    = $Version
            commit     = $Commit
            built_at   = $builtAt
            size       = $preSize
            sha256     = $preSha
            signature  = ""
            public_key = ""
            unsigned   = $true
        }
        $tmpSigPath = Join-Path $workTemp "patch_sig.json"
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($tmpSigPath, ($sigObj | ConvertTo-Json -Depth 4) + "`n", $utf8NoBom)

        $updArchive = [System.IO.Compression.ZipFile]::Open($zipPath, [System.IO.Compression.ZipArchiveMode]::Update)
        try {
            $existing = $updArchive.GetEntry("patch_sig.json")
            if ($existing) { $existing.Delete() }
            [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                $updArchive,
                $tmpSigPath,
                "patch_sig.json",
                [System.IO.Compression.CompressionLevel]::Optimal
            ) | Out-Null
        } finally {
            $updArchive.Dispose()
        }

        $finalSize = (Get-Item $zipPath).Length
        $finalSha = (Get-FileHash -Path $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
        $verObj = [ordered]@{
            version     = $Version
            commit      = $Commit
            built_at    = $builtAt
            summary     = $Summary
            url         = $DownloadUrl
            size        = $finalSize
            sha256      = $finalSha
            signature   = ""
            public_key  = ""
            min_runtime = $MinRuntime
            unsigned    = $true
        }
        [System.IO.File]::WriteAllText($versionJsonPath, ($verObj | ConvertTo-Json -Depth 4) + "`n", $utf8NoBom)
    }

    $sizeBytes = (Get-Item $zipPath).Length
    $sizeMB = [Math]::Round($sizeBytes / 1MB, 2)
    Write-Host "[build_patch] 打包完成：$zipPath（$fileCount 个文件，$sizeMB MB）"
    Write-Host "[build_patch] 清单输出：$versionJsonPath"
    if ($sizeMB -gt 10) {
        Write-Warning "[build_patch] 补丁包体积 $sizeMB MB 偏大，请检查是否误打包了数据或缓存目录！"
    }
} finally {
    if (Test-Path $workTemp) {
        Remove-Item -Path $workTemp -Recurse -Force -ErrorAction SilentlyContinue
    }
}
