<#
.SYNOPSIS
    一键同步本地便携测试目录（默认 <repoRoot>\BattlePanel_本地测试）。

.DESCRIPTION
    职责：
      1. 在 desktop/ 目录重新生成图标清单 .syso 并编译零黑框 BattlePanel.exe；
      2. 将干净的 app/ 代码层与 PORTABLE_GUIDE.md 镜像同步至目标目录（自动剔除
         tests/、__pycache__/、data/、app/plugins/perfect_chart 等），保留目标目录的
         runtime/、data/、state/、夏天-activity/、projects/ 不被覆盖；
      3. 可选传入 -InitRuntime 时，自动下载官方便携 Python（默认 3.12.9）并安装
         requirements-full.txt 至 <TargetDir>\runtime\，与 GitHub Release 绿色整合包保持一致。

    日常开发改动代码后，只需执行：
      powershell -ExecutionPolicy Bypass -File .\desktop\scripts\sync_local_dev.ps1
    即可在 3 秒内更新 BattlePanel_本地测试\BattlePanel.exe 与 app\。
#>

[CmdletBinding()]
param(
    [string]$TargetDir = "",
    [string]$Version = "",
    [string]$PythonVersion = "3.12.9",
    [string]$PipIndexUrl = "",
    [switch]$InitRuntime,
    [switch]$StandalonePip
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = (Resolve-Path (Join-Path $scriptDir "..\..")).Path
$desktopDir = Join-Path $repoRoot "desktop"

if ([string]::IsNullOrWhiteSpace($TargetDir)) {
    $TargetDir = Join-Path $repoRoot "BattlePanel_本地测试"
}
if (-not (Test-Path $TargetDir)) {
    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
}
$TargetDir = (Resolve-Path $TargetDir).Path

function Resolve-ToolPath {
    param(
        [string]$Name,
        [string[]]$Fallbacks
    )
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($fb in $Fallbacks) {
        if (-not [string]::IsNullOrWhiteSpace($fb) -and (Test-Path $fb)) {
            return $fb
        }
    }
    return ""
}

$goExe = Resolve-ToolPath -Name "go" -Fallbacks @(
    (Join-Path $env:LOCALAPPDATA "Programs\Go\bin\go.exe"),
    "C:\Program Files\Go\bin\go.exe"
)
if ([string]::IsNullOrWhiteSpace($goExe)) {
    throw "[sync_local_dev] 未找到 Go 编译器，请先安装 Go 或将其加入 PATH。"
}

$gitExe = Resolve-ToolPath -Name "git" -Fallbacks @(
    "C:\Program Files\HanaAgent\resources\git\cmd\git.exe",
    "C:\Program Files\Git\cmd\git.exe"
)

function Get-GitShortSha {
    if ([string]::IsNullOrWhiteSpace($gitExe)) { return "local" }
    try {
        $sha = & $gitExe -C $repoRoot rev-parse --short=7 HEAD 2>$null
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace(($sha | Out-String))) {
            return ($sha | Out-String).Trim()
        }
    } catch {
    }
    return "local"
}

$shortSha = Get-GitShortSha
if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = "local-dev+$shortSha"
}

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$sysoPath = Join-Path $desktopDir "rsrc_windows_amd64.syso"

$excludedDirNames = @("tests", "__pycache__", ".pytest_cache", "data", "_tmp", ".git")
$excludedRelPrefixes = @("tools/data_sources/_out", "app/plugins/perfect_chart")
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

# 1. 编译 BattlePanel.exe（如旧进程正在运行，采用 .old 重命名热替，避免锁文件报错）
Write-Host "[sync_local_dev] [1/3] 编译 BattlePanel.exe -> $TargetDir ..."
$exeDstPath = Join-Path $TargetDir "BattlePanel.exe"
$exeTmpPath = Join-Path $TargetDir "BattlePanel.exe.new"
$exeOldPath = Join-Path $TargetDir "BattlePanel.exe.old"

Push-Location $desktopDir
try {
    & $goExe run ./cmd/gensyso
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
        & $goExe build -trimpath -ldflags "-H=windowsgui -s -w" -o $exeTmpPath .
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

if (Test-Path $exeOldPath) {
    Remove-Item -Path $exeOldPath -Force -ErrorAction SilentlyContinue
}
if (Test-Path $exeDstPath) {
    try {
        Remove-Item -Path $exeDstPath -Force -ErrorAction Stop
    } catch {
        Write-Warning "[sync_local_dev] BattlePanel.exe 正在运行，采用 .old 重命名替换（下次启动自动清理）"
        Move-Item -Path $exeDstPath -Destination $exeOldPath -Force
    }
}
Move-Item -Path $exeTmpPath -Destination $exeDstPath -Force

# 2. 镜像同步干净的 app/ 代码层（保留 runtime/、data/、state/、夏天-activity/、projects/）
Write-Host "[sync_local_dev] [2/3] 镜像同步 app/ 代码层..."
$appDstDir = Join-Path $TargetDir "app"
$appStageDir = Join-Path $TargetDir "app._sync_stage"
if (Test-Path $appStageDir) {
    Remove-Item -Path $appStageDir -Recurse -Force
}
New-Item -ItemType Directory -Path $appStageDir -Force | Out-Null

$includeDirs = @("app", "themes", "tools", "config", "examples", "docs")
$includeFiles = @("requirements.txt", "requirements-full.txt")

try {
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
            $dstFile = Join-Path $appStageDir $relPath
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
            Copy-Item -Path $srcFile -Destination (Join-Path $appStageDir $fileName) -Force
        }
    }
    [System.IO.File]::WriteAllText((Join-Path $appStageDir "app_version.txt"), $Version + "`n", $utf8NoBom)

    if (Test-Path $appDstDir) {
        robocopy $appStageDir $appDstDir /MIR /R:2 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) {
            throw "[sync_local_dev] robocopy 镜像同步 app/ 失败（exit=$LASTEXITCODE）"
        }
    } else {
        Move-Item -Path $appStageDir -Destination $appDstDir -Force
    }
} finally {
    if (Test-Path $appStageDir) {
        Remove-Item -Path $appStageDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

$guideSrc = Join-Path $repoRoot "docs\PORTABLE_GUIDE.md"
if (Test-Path $guideSrc) {
    Copy-Item -Path $guideSrc -Destination (Join-Path $TargetDir "PORTABLE_GUIDE.md") -Force
}

# 3. 可选：初始化便携 Python Embeddable Runtime（-InitRuntime）
$runtimeDir = Join-Path $TargetDir "runtime"
$runtimePy = Join-Path $runtimeDir "python.exe"
if ($InitRuntime) {
    Write-Host "[sync_local_dev] [3/3] 初始化便携 Python $PythonVersion 运行时..."
    $pyParts = $PythonVersion.Split(".")
    if ($pyParts.Length -lt 2) {
        throw "[sync_local_dev] 无效的 -PythonVersion 参数：$PythonVersion"
    }
    $pyMajorMinor = "$($pyParts[0])$($pyParts[1])"
    $dlDir = Join-Path ([System.IO.Path]::GetTempPath()) ("bp_runtime_dl_" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $dlDir -Force | Out-Null

    try {
        if (Test-Path $runtimeDir) {
            Remove-Item -Path $runtimeDir -Recurse -Force
        }
        New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null

        $pyEmbedUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
        $pyZipPath = Join-Path $dlDir "python-$PythonVersion-embed-amd64.zip"

        Invoke-WebRequest -Uri $pyEmbedUrl -OutFile $pyZipPath -UseBasicParsing
        [System.IO.Compression.ZipFile]::ExtractToDirectory($pyZipPath, $runtimeDir)

        $sharedSitePkg = ""
        $candidateSitePkg = Join-Path $repoRoot "..\..\envs\qmt312\Lib\site-packages"
        if (-not $StandalonePip -and (Test-Path $candidateSitePkg)) {
            $sharedSitePkg = (Resolve-Path $candidateSitePkg).Path
        }

        $pthPath = Join-Path $runtimeDir "python$pyMajorMinor._pth"
        $pthLines = @(
            "python$pyMajorMinor.zip"
            "."
            "Lib\site-packages"
            "..\app"
        )
        if (-not [string]::IsNullOrWhiteSpace($sharedSitePkg)) {
            $pthLines += $sharedSitePkg
        }
        $pthLines += "import site"
        $pthContent = $pthLines -join "`r`n"
        [System.IO.File]::WriteAllText($pthPath, $pthContent + "`r`n", $utf8NoBom)

        $sitePkgDir = Join-Path $runtimeDir "Lib\site-packages"
        New-Item -ItemType Directory -Path $sitePkgDir -Force | Out-Null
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
        [System.IO.File]::WriteAllText((Join-Path $sitePkgDir "sitecustomize.py"), $siteCustomizeCode + "`n", $utf8NoBom)

        $runtimeMode = "standalone-pip"
        if (-not [string]::IsNullOrWhiteSpace($sharedSitePkg)) {
            $runtimeMode = "shared-qmt312-site-packages"
            Write-Host "[sync_local_dev] 已关联工作区 cp312 依赖目录：$sharedSitePkg（免重复下载）"
        } else {
            $getPipUrl = "https://bootstrap.pypa.io/get-pip.py"
            $getPipPath = Join-Path $dlDir "get-pip.py"
            Invoke-WebRequest -Uri $getPipUrl -OutFile $getPipPath -UseBasicParsing

            $pipExtra = @()
            if (-not [string]::IsNullOrWhiteSpace($PipIndexUrl)) {
                $pipExtra += @("-i", $PipIndexUrl)
            }
            & $runtimePy $getPipPath --no-warn-script-location @pipExtra
            if ($LASTEXITCODE -ne 0) {
                throw "get-pip.py failed with exit code $LASTEXITCODE"
            }
            $reqFullPath = Join-Path $repoRoot "requirements-full.txt"
            & $runtimePy -m pip install --no-cache-dir --no-warn-script-location -r $reqFullPath @pipExtra
            if ($LASTEXITCODE -ne 0) {
                throw "pip install requirements-full.txt failed with exit code $LASTEXITCODE"
            }
        }

        $builtAt = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        $runtimeMeta = @(
            "python=$PythonVersion"
            "mode=$runtimeMode"
            "bundle_version=$Version"
            "commit=$shortSha"
            "built_at=$builtAt"
        ) -join "`n"
        [System.IO.File]::WriteAllText((Join-Path $runtimeDir "runtime_version.txt"), $runtimeMeta + "`n", $utf8NoBom)
    } finally {
        if (Test-Path $dlDir) {
            Remove-Item -Path $dlDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
} else {
    Write-Host "[sync_local_dev] [3/3] 保留现有 runtime/（如需重建内置 Python，请加 -InitRuntime）。"
}

$exeMB = [Math]::Round((Get-Item $exeDstPath).Length / 1MB, 2)
Write-Host "[sync_local_dev] 同步完成："
Write-Host "  - 目录: $TargetDir"
Write-Host "  - 执行文件: $exeDstPath ($exeMB MB)"
Write-Host "  - 版本标记: $Version"
