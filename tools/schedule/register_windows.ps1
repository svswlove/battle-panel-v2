<#
.SYNOPSIS
    注册 / 注销 panel-v2 每日数据更新的 Windows 计划任务（schtasks）。

.DESCRIPTION
    默认只打印将执行的 schtasks 命令行（dry-run），加 -Apply 才真的注册。
    这样谁想「先看一眼再说」都不会误建任务。

    注册出来的任务形态：
      · 盘后主链：每周一至周五（MON,TUE,WED,THU,FRI）指定时间，默认 17:30（A 股收盘后）跑 daily_update.py
      · 龙队穿透：每周一至周五指定时间，默认 22:15（双所官档放数窗口）跑 dragon_penetration_build.py --update-today --wait-retry（可用 -SkipDragon 跳过）
      · 动作：cmd /c cd /d <WorkDir> && <python> <script> >> <日志> 2>&1
      · 身份：当前用户，不存密码（schtasks 缺省 = 仅当该用户登录时运行）
      · 优先级：/RL LIMITED（普通权限）

    日志：<WorkDir>\_logs\scheduled_daily_update.log 与 scheduled_dragon_penetration.log（Append，不覆盖；目录不存在会自动建）

.PARAMETER Time
    每日盘后主链触发时间，HH:mm，默认 17:30。

.PARAMETER DragonTime
    每日龙队穿透日更触发时间，HH:mm，默认 22:15。

.PARAMETER PythonPath
    跑脚本的解释器绝对路径。缺省依次取 $env:PANEL_V2_PYTHON、PATH 里的 python。

.PARAMETER WorkDir
    仓库根（panel-v2）。缺省按本脚本位置推断（tools\schedule 往上两层）。

.PARAMETER TaskName
    盘后主链计划任务名，默认 PanelV2_DailyUpdate。

.PARAMETER DragonTaskName
    龙队穿透计划任务名，默认 PanelV2_DragonPenetration。

.PARAMETER IncludeDragon
    显式包含龙队穿透 22:15 计划任务（默认已包含，除非指定 -SkipDragon）。

.PARAMETER SkipDragon
    跳过龙队穿透 22:15 计划任务，仅操作盘后主链任务。

.PARAMETER DryRun
    只打印命令，不注册。**这是默认行为**，写上只为显式表达。

.PARAMETER Apply
    真的执行 schtasks。没有这个开关就什么都不改。

.PARAMETER Unregister
    注销任务；同样默认只打印，要配 -Apply 才真删。

.EXAMPLE
    powershell -File tools\schedule\register_windows.ps1 -DryRun

.EXAMPLE
    powershell -File tools\schedule\register_windows.ps1 -Apply -Time 17:45

.EXAMPLE
    powershell -File tools\schedule\register_windows.ps1 -Unregister -Apply
#>
[CmdletBinding()]
param(
    [string]$Time = "17:30",
    [string]$DragonTime = "22:15",
    [string]$PythonPath = "",
    [string]$WorkDir = "",
    [string]$TaskName = "PanelV2_DailyUpdate",
    [string]$DragonTaskName = "PanelV2_DragonPenetration",
    [switch]$IncludeDragon,
    [switch]$SkipDragon,
    [switch]$DryRun,
    [switch]$Apply,
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"

# ---------------------------------------------------------------- 参数校验
if ($Time -notmatch '^\d{1,2}:\d{2}$') {
    throw "-Time 要 HH:mm（例：17:30），收到 '$Time'"
}
$hh, $mm = $Time.Split(':')
if ([int]$hh -gt 23 -or [int]$mm -gt 59) { throw "-Time 不合法：'$Time'" }
# schtasks 的 /ST 要两位数
$Time = ('{0:00}:{1:00}' -f [int]$hh, [int]$mm)

if ($DragonTime -notmatch '^\d{1,2}:\d{2}$') {
    throw "-DragonTime 要 HH:mm（例：22:15），收到 '$DragonTime'"
}
$dhh, $dmm = $DragonTime.Split(':')
if ([int]$dhh -gt 23 -or [int]$dmm -gt 59) { throw "-DragonTime 不合法：'$DragonTime'" }
$DragonTime = ('{0:00}:{1:00}' -f [int]$dhh, [int]$dmm)

$doDragon = (-not $SkipDragon) -or $IncludeDragon

if (-not $WorkDir) {
    $WorkDir = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)   # tools\schedule → panel-v2
}
if (-not (Test-Path -LiteralPath $WorkDir -PathType Container)) {
    throw "-WorkDir 不存在：$WorkDir"
}
$WorkDir = (Resolve-Path -LiteralPath $WorkDir).Path

$Script = Join-Path $WorkDir "tools\daily_update.py"
if (-not (Test-Path -LiteralPath $Script -PathType Leaf)) {
    throw "找不到 $Script（-WorkDir 指错？当前 = $WorkDir）"
}
$DragonScript = Join-Path $WorkDir "tools\dragon_penetration_build.py"
if ($doDragon -and -not (Test-Path -LiteralPath $DragonScript -PathType Leaf)) {
    Write-Warning "找不到 $DragonScript，将跳过龙队穿透任务"
    $doDragon = $false
}

if (-not $PythonPath) {
    if ($env:PANEL_V2_PYTHON) {
        $PythonPath = $env:PANEL_V2_PYTHON
    } else {
        # Get-Command -All 会同时返回 WindowsApps 下的应用执行别名（商店占位符）——
        # 那个 shim 在非交互 / 无会话环境里跑不起来，优先挑真解释器。
        $cands = @(Get-Command python -All -ErrorAction SilentlyContinue | ForEach-Object { $_.Source })
        $real = @($cands | Where-Object { $_ -and $_ -notmatch '\\WindowsApps\\' })
        if ($real.Count -gt 0) { $PythonPath = $real[0] }
        elseif ($cands.Count -gt 0) { $PythonPath = $cands[0] }
        else { $PythonPath = "python" }
    }
}
$pythonIsPath = Test-Path -LiteralPath $PythonPath -PathType Leaf
if (-not $pythonIsPath) {
    $cmd = Get-Command $PythonPath -ErrorAction SilentlyContinue
    if ($cmd) { $pythonIsPath = $true; $PythonPath = $cmd.Source }
}
if (-not $pythonIsPath) {
    $msg = "解释器不可用：'$PythonPath'（既不是文件也不在 PATH 上）——用 -PythonPath 指到 python.exe"
    if ($Apply) { throw $msg } else { Write-Warning $msg }
}
if ($PythonPath -match '\\WindowsApps\\') {
    Write-Warning ("解释器指向应用商店别名：$PythonPath\n" +
                   "    这个 shim 在计划任务（非交互会话）里通常会失败——用 -PythonPath 指到真实的 python.exe。")
}

$logDir = Join-Path $WorkDir "_logs"
$logFile = Join-Path $logDir "scheduled_daily_update.log"
$dragonLogFile = Join-Path $logDir "scheduled_dragon_penetration.log"

# ---------------------------------------------------------------- 命令行拼装
# schtasks 没有 working-directory 选项，所以用 cmd /c cd /d 先切目录；
# 日志重定向放在 /TR 里，任务运行时没有控制台，输出全靠这个文件留痕。
$tasks = New-Object System.Collections.Generic.List[object]

$targetDaily = 'cmd /c cd /d "{0}" && "{1}" "{2}" >> "{3}" 2>&1' -f $WorkDir, $PythonPath, $Script, $logFile
$targetDailyEsc = $targetDaily -replace '"', '\"'
$argDaily = if ($Unregister) {
    '/Delete /TN "{0}" /F' -f $TaskName
} else {
    '/Create /TN "{0}" /TR "{1}" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST {2} /F /RL LIMITED' -f $TaskName, $targetDailyEsc, $Time
}
$tasks.Add([pscustomobject]@{
    Label   = "盘后主链（daily_update.py）"
    Name    = $TaskName
    Time    = $Time
    Note    = "A 股收盘后"
    Script  = $Script
    LogFile = $logFile
    ArgLine = $argDaily
})

if ($doDragon) {
    $targetDragon = 'cmd /c cd /d "{0}" && "{1}" -X utf8 "{2}" --update-today --wait-retry >> "{3}" 2>&1' -f $WorkDir, $PythonPath, $DragonScript, $dragonLogFile
    $targetDragonEsc = $targetDragon -replace '"', '\"'
    $argDragon = if ($Unregister) {
        '/Delete /TN "{0}" /F' -f $DragonTaskName
    } else {
        '/Create /TN "{0}" /TR "{1}" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST {2} /F /RL LIMITED' -f $DragonTaskName, $targetDragonEsc, $DragonTime
    }
    $tasks.Add([pscustomobject]@{
        Label   = "龙队穿透（dragon_penetration_build.py --update-today --wait-retry）"
        Name    = $DragonTaskName
        Time    = $DragonTime
        Note    = "沪深官方份额放数窗口"
        Script  = $DragonScript
        LogFile = $dragonLogFile
        ArgLine = $argDragon
    })
}

# ---------------------------------------------------------------- 输出
$mode = if ($Unregister) { "注销" } else { "注册" }
Write-Host "== panel-v2 每日数据更新 · 计划任务$mode =="
foreach ($t in $tasks) {
    Write-Host ("-- {0} --" -f $t.Label)
    if (-not $Unregister) {
        Write-Host ("  任务名   : {0}" -f $t.Name)
        Write-Host ("  触发     : 每周一至周五 {0}（{1}）" -f $t.Time, $t.Note)
        Write-Host ("  工作目录 : {0}" -f $WorkDir)
        Write-Host ("  解释器   : {0}" -f $PythonPath)
        Write-Host ("  脚本     : {0}" -f $t.Script)
        Write-Host ("  日志     : {0}" -f $t.LogFile)
    } else {
        Write-Host ("  任务名   : {0}" -f $t.Name)
    }
    Write-Host "  将执行的命令："
    Write-Host ("    schtasks.exe {0}" -f $t.ArgLine)
    Write-Host ""
}

if (-not $Apply) {
    Write-Host "（dry-run：未做任何改动。确认无误后加 -Apply 真执行。）"
    if (-not $Unregister -and -not (Test-Path -LiteralPath $logDir)) {
        Write-Host "（提示：$logDir 还不存在，任务首次运行时日志重定向会失败——先用手动跑一次，或提前建好目录。）"
    }
    exit 0
}

if (-not $Unregister -and -not (Test-Path -LiteralPath $logDir)) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    Write-Host "已建日志目录：$logDir"
}

foreach ($t in $tasks) {
    # Start-Process -ArgumentList 单个字符串 = 原样传给目标程序，避免 PowerShell 再给内层引号补刀
    $p = Start-Process -FilePath "schtasks.exe" -ArgumentList $t.ArgLine -NoNewWindow -Wait -PassThru
    if ($p.ExitCode -ne 0) {
        $hex = '0x{0:X}' -f $p.ExitCode
        throw "schtasks 失败（$($t.Name)），退出码 $($p.ExitCode)（$hex）"
    }
    Write-Host ""
    Write-Host "schtasks 返回 0（$($t.Name)）。当前任务状态："
    if (-not $Unregister) {
        & schtasks.exe /Query /TN $t.Name /FO LIST | ForEach-Object { "  $_" }
    }
}
Write-Host ""
if ($Unregister) {
    Write-Host "已注销。"
} else {
    Write-Host "已注册。默认只在当前用户登录时运行（没存密码）；要关机也跑请改任务属性里的「不管用户是否登录」并配凭据。"
    Write-Host "手工触发一次验证：schtasks.exe /Run /TN $TaskName"
}
exit 0
