<#
.SYNOPSIS
    构建作战面板 v2 Windows 完整绿色便携整合包（BattlePanel-Portable-win64.zip）。

.DESCRIPTION
    职责：
      1. 在 desktop/ 目录调用 cmd/gensyso 生成 rsrc_windows_amd64.syso 资源文件，
         并以 CGO_ENABLED=0 -ldflags "-H=windowsgui -s -w" 编译零黑框 BattlePanel.exe；
      2. 下载官方 Windows Embeddable Python（默认 3.12.9）与 get-pip.py，
         配置 runtime/python312._pth（启用 import site 与 ..\app）及
         runtime/Lib/site-packages/sitecustomize.py（强制 UTF-8 标准输出/错误）；
      3. 将 requirements-full.txt 安装至 runtime/Lib/site-packages，写入 runtime/runtime_version.txt；
      4. 复制干净的 app/ 代码层（剔除 tests/、__pycache__/、*.pyc、data/ 等）；
      5. 打包输出 BattlePanel-Portable-win64.zip、独立 BattlePanel.exe 与 SHA256SUMS.txt
         至 -OutDir（默认指向系统临时目录，绝不向仓库内遗留大文件）。

    初心：
      让普通 Windows 用户无需安装 Python 或配置环境，解压即可双击使用。

    上下游：
      上游：desktop/ Go 源码、desktop/assets/icon_app.ico、仓库 app/themes/tools/config、requirements-full.txt
      下游：.github/workflows/release-portable.yml、GitHub Releases 正式版资产
#>

[CmdletBinding()]
param(
    [string]$OutDir = "",
    [string]$Version = "",
    [string]$PythonVersion = "3.12.9",
    [string]$PipIndexUrl = "",
    [switch]$KeepStaging
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = (Resolve-Path (Join-Path $scriptDir "..\..")).Path
$desktopDir = Join-Path $repoRoot "desktop"

if ([string]::IsNullOrWhiteSpace($OutDir)) {
    $OutDir = Join-Path ([System.IO.Path]::GetTempPath()) "battlepanel-portable-out"
}
if (-not (Test-Path $OutDir)) {
    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
}
$OutDir = (Resolve-Path $OutDir).Path

$goCmd = Get-Command go -ErrorAction SilentlyContinue
if (-not $goCmd) {
    throw "[build_portable] 未找到 Go 编译器，请先安装 Go 并加入 PATH。"
}

function Get-GitShortSha {
    $gitCmd = Get-Command git -ErrorAction SilentlyContinue
    if (-not $gitCmd) { return "unknown" }
    try {
        $sha = & git -C $repoRoot rev-parse --short=7 HEAD 2>$null
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($sha | Out-String))) {
            return ($sha | Out-String).Trim()
        }
    } catch {
    }
    return "unknown"
}

$shortSha = Get-GitShortSha
if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = (Get-Date).ToUniversalTime().ToString("yyyy.MM.dd") + "+$shortSha"
}

# 解析 Python 主次版本号（如 3.12.9 -> 312）
$pyParts = $PythonVersion.Split(".")
if ($pyParts.Length -lt 2) {
    throw "[build_portable] 无效的 -PythonVersion 参数：$PythonVersion（期望形如 3.12.9）"
}
$pyMajorMinor = "$($pyParts[0])$($pyParts[1])"

$stageRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("bp_portable_" + [Guid]::NewGuid().ToString("N"))
$bundleDir = Join-Path $stageRoot "BattlePanel"
$runtimeDir = Join-Path $bundleDir "runtime"
$appDstDir = Join-Path $bundleDir "app"
$dlDir = Join-Path $stageRoot "downloads"
New-Item -ItemType Directory -Path $bundleDir, $runtimeDir, $appDstDir, $dlDir -Force | Out-Null

$sysoPath = Join-Path $desktopDir "rsrc_windows_amd64.syso"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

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
    param([string]$RelUnixPath)
    $norm = $RelUnixPath.TrimStart("/")
    foreach ($prefix in $excludedRelPrefixes) {
        if ($norm -eq $prefix -or $norm.StartsWith("$prefix/", [System.StringComparison]::OrdinalIgnoreCase)) {
            return $false
        }
    }
    foreach ($part in $norm.Split("/")) {
        if ($excludedDirNames -contains $part.ToLowerInvariant()) {
            return $false
        }
    }
    $ext = [System.IO.Path]::GetExtension($norm).ToLowerInvariant()
    if ($excludedExtensions -contains $ext) {
        return $false
    }
    return $true
}

try {
    # 1. 生成 PE 图标/DPI 清单资源并编译无黑框 BattlePanel.exe
    Write-Host "[build_portable] [1/5] 生成 .syso 资源并编译 BattlePanel.exe (CGO_ENABLED=0)..."
    $exeStagePath = Join-Path $bundleDir "BattlePanel.exe"
    Push-Location $desktopDir
    try {
        & go run ./cmd/gensyso
        if ($LASTEXITCODE -ne 0) {
            throw "go run ./cmd/gensyso failed with exit code $LASTEXITCODE"
        }

        $prevCgo = $env:CGO_ENABLED
        $prevGoos = $env:GOOS
        $prevGoarch = $env:GOARCH
        try {
            $env:CGO_ENABLED = "0"
            $env:GOOS = "windows"
            $env:GOARCH = "amd64"
            & go build -trimpath -ldflags "-H=windowsgui -s -w" -o $exeStagePath .
            if ($LASTEXITCODE -ne 0) {
                throw "go build BattlePanel.exe failed with exit code $LASTEXITCODE"
            }
        } finally {
            $env:CGO_ENABLED = $prevCgo
            $env:GOOS = $prevGoos
            $env:GOARCH = $prevGoarch
        }
    } finally {
        Pop-Location
        if (Test-Path $sysoPath) {
            Remove-Item -Path $sysoPath -Force -ErrorAction SilentlyContinue
        }
    }

    # 2. 下载并配置便携 Python Embeddable Runtime
    Write-Host "[build_portable] [2/5] 下载官方 python-$PythonVersion-embed-amd64.zip 与 get-pip.py..."
    $pyEmbedUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
    $getPipUrl = "https://bootstrap.pypa.io/get-pip.py"
    $pyZipPath = Join-Path $dlDir "python-$PythonVersion-embed-amd64.zip"
    $getPipPath = Join-Path $dlDir "get-pip.py"

    Invoke-WebRequest -Uri $pyEmbedUrl -OutFile $pyZipPath -UseBasicParsing
    Invoke-WebRequest -Uri $getPipUrl -OutFile $getPipPath -UseBasicParsing

    [System.IO.Compression.ZipFile]::ExtractToDirectory($pyZipPath, $runtimeDir)

    # 配置 runtime/python312._pth（启用 site-packages 与 ..\app）
    $pthPath = Join-Path $runtimeDir "python$pyMajorMinor._pth"
    $pthContent = @(
        "python$pyMajorMinor.zip"
        "."
        "Lib\site-packages"
        "..\app"
        "import site"
    ) -join "`r`n"
    [System.IO.File]::WriteAllText($pthPath, $pthContent + "`r`n", $utf8NoBom)

    # 写入 sitecustomize.py（强制 UTF-8 标准输出/错误流，防止 GBK/cp1252 乱码）
    $sitePkgDir = Join-Path $runtimeDir "Lib\site-packages"
    New-Item -ItemType Directory -Path $sitePkgDir -Force | Out-Null
    $siteCustomizePath = Join-Path $sitePkgDir "sitecustomize.py"
    $siteCustomizeCode = @'
import sys

for _stream_name in ("stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
'@
    [System.IO.File]::WriteAllText($siteCustomizePath, $siteCustomizeCode + "`n", $utf8NoBom)

    # 3. 安装 pip 与 requirements-full.txt 至 runtime/Lib/site-packages
    Write-Host "[build_portable] [3/5] 安装 pip 与 requirements-full.txt..."
    $pyExe = Join-Path $runtimeDir "python.exe"
    $pipExtra = @()
    if (-not [string]::IsNullOrWhiteSpace($PipIndexUrl)) {
        $pipExtra += @("-i", $PipIndexUrl)
    }

    & $pyExe $getPipPath --no-warn-script-location @pipExtra
    if ($LASTEXITCODE -ne 0) {
        throw "get-pip.py failed with exit code $LASTEXITCODE"
    }

    $reqFullPath = Join-Path $repoRoot "requirements-full.txt"
    & $pyExe -m pip install --no-cache-dir --no-warn-script-location -r $reqFullPath @pipExtra
    if ($LASTEXITCODE -ne 0) {
        throw "pip install requirements-full.txt failed with exit code $LASTEXITCODE"
    }

    # 写入 runtime/runtime_version.txt
    $runtimeVerPath = Join-Path $runtimeDir "runtime_version.txt"
    $builtAt = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    $runtimeMeta = @(
        "python=$PythonVersion"
        "bundle_version=$Version"
        "commit=$shortSha"
        "built_at=$builtAt"
    ) -join "`n"
    [System.IO.File]::WriteAllText($runtimeVerPath, $runtimeMeta + "`n", $utf8NoBom)

    # 4. 复制干净的 app/ 代码层
    Write-Host "[build_portable] [4/5] 复制干净的 app/ 代码层..."
    $includeDirs = @("app", "themes", "tools", "config", "examples", "docs")
    $includeFiles = @("requirements.txt", "requirements-full.txt")

    foreach ($dirName in $includeDirs) {
        $srcDir = Join-Path $repoRoot $dirName
        if (-not (Test-Path $srcDir)) {
            throw "Required directory missing: $srcDir"
        }
        $files = Get-ChildItem -Path $srcDir -Recurse -File -Force
        foreach ($f in $files) {
            $relPath = $f.FullName.Substring($repoRoot.Length).TrimStart('\', '/')
            $relUnix = $relPath -replace '\\', '/'
            if (-not (Test-ShouldIncludeRelPath -RelUnixPath $relUnix)) {
                continue
            }
            $dstFile = Join-Path $appDstDir $relPath
            $dstParent = Split-Path -Parent $dstFile
            if (-not (Test-Path $dstParent)) {
                New-Item -ItemType Directory -Path $dstParent -Force | Out-Null
            }
            Copy-Item -Path $f.FullName -Destination $dstFile -Force
        }
    }

    foreach ($fileName in $includeFiles) {
        $srcFile = Join-Path $repoRoot $fileName
        if (Test-Path $srcFile) {
            Copy-Item -Path $srcFile -Destination (Join-Path $appDstDir $fileName) -Force
        }
    }

    $guideSrc = Join-Path $repoRoot "docs\PORTABLE_GUIDE.md"
    if (Test-Path $guideSrc) {
        Copy-Item -Path $guideSrc -Destination (Join-Path $bundleDir "PORTABLE_GUIDE.md") -Force
    }
    [System.IO.File]::WriteAllText((Join-Path $appDstDir "app_version.txt"), $Version + "`n", $utf8NoBom)

    # 5. 打包输出 BattlePanel-Portable-win64.zip、BattlePanel.exe 与 SHA256SUMS.txt
    Write-Host "[build_portable] [5/5] 打包 BattlePanel-Portable-win64.zip 与 SHA256SUMS.txt..."
    $outZipPath = Join-Path $OutDir "BattlePanel-Portable-win64.zip"
    $outExePath = Join-Path $OutDir "BattlePanel.exe"
    $outSumsPath = Join-Path $OutDir "SHA256SUMS.txt"

    if (Test-Path $outZipPath) { Remove-Item -Path $outZipPath -Force }
    Copy-Item -Path $exeStagePath -Destination $outExePath -Force

    $zipStream = [System.IO.File]::Open($outZipPath, [System.IO.FileMode]::Create)
    try {
        $archive = New-Object System.IO.Compression.ZipArchive($zipStream, [System.IO.Compression.ZipArchiveMode]::Create, $false)
        try {
            $bundleFiles = Get-ChildItem -Path $bundleDir -Recurse -File -Force
            foreach ($bf in $bundleFiles) {
                $relPath = $bf.FullName.Substring($bundleDir.Length).TrimStart('\', '/')
                $relUnix = $relPath -replace '\\', '/'
                [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                    $archive,
                    $bf.FullName,
                    $relUnix,
                    [System.IO.Compression.CompressionLevel]::Optimal
                ) | Out-Null
            }
        } finally {
            $archive.Dispose()
        }
    } finally {
        $zipStream.Dispose()
    }

    $sumLines = foreach ($assetName in @("BattlePanel-Portable-win64.zip", "BattlePanel.exe")) {
        $assetPath = Join-Path $OutDir $assetName
        $h = (Get-FileHash -Path $assetPath -Algorithm SHA256).Hash.ToLowerInvariant()
        "$h  $assetName"
    }
    [System.IO.File]::WriteAllLines($outSumsPath, $sumLines, $utf8NoBom)

    $zipMB = [Math]::Round((Get-Item $outZipPath).Length / 1MB, 2)
    $exeMB = [Math]::Round((Get-Item $outExePath).Length / 1MB, 2)
    Write-Host "[build_portable] 构建完成："
    Write-Host "  - $outZipPath ($zipMB MB)"
    Write-Host "  - $outExePath ($exeMB MB)"
    Write-Host "  - $outSumsPath"
} finally {
    if (-not $KeepStaging -and (Test-Path $stageRoot)) {
        Remove-Item -Path $stageRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
