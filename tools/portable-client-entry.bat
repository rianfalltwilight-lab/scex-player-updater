@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
set "PORTABLE_ENTRY_FILE=%~f0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop';$s=[IO.File]::ReadAllText($env:PORTABLE_ENTRY_FILE,[Text.Encoding]::UTF8);try { & ([ScriptBlock]::Create(($s -split '(?m)^# PORTABLE_ENTRY_SCRIPT\r?$')[1])); exit $LASTEXITCODE } catch { Write-Host $_.Exception.Message; if($env:PORTABLE_ENTRY_NO_PAUSE -ne '1'){Read-Host '按回车键关闭窗口'}; exit 2 }" & call exit /b %%errorlevel%%
# PORTABLE_ENTRY_SCRIPT
$ErrorActionPreference = 'Stop'
function Assert-Unlinked([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    while ($item) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "不支持符号链接或联接目录：$Path" }
        $item = if ($item -is [IO.FileInfo]) { $item.Directory } else { $item.Parent }
    }
}
function Test-Client([string]$Path) {
    if (!(Test-Path -LiteralPath $Path -PathType Container)) { return $false }
    if ((Test-Path -LiteralPath (Join-Path $Path 'server.properties')) -or (Test-Path -LiteralPath (Join-Path $Path 'eula.txt'))) { return $false }
    return ((Test-Path -LiteralPath (Join-Path $Path '_updater\Windows-sync.bat') -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $Path '_updater\player-update-generic.ps1') -PathType Leaf) -and
        ((Test-Path -LiteralPath (Join-Path $Path 'UPDATE-URL.txt') -PathType Leaf) -or
         (Test-Path -LiteralPath (Join-Path $Path 'PORTABLE-UPDATE-URL.txt') -PathType Leaf) -or
         (Test-Path -LiteralPath (Join-Path $Path '_updater\UPDATE-URL.txt') -PathType Leaf)))
}
$base = Split-Path -Parent $env:PORTABLE_ENTRY_FILE
if (-not $env:PORTABLE_INSTANCE_DIR -and $base -match '(?i)\\Temp\\(Rar\$|7z[A-Z0-9]|Temp\d+_|wz[0-9a-f]{4}|BNZ\.)') {
    throw "检测到你正在压缩包内直接双击运行！`n请先把整个压缩包【全部解压】到普通文件夹（例如 D:\SCEX），再双击解压后的更新脚本。"
}
$candidates = New-Object 'System.Collections.Generic.List[string]'
function Add-Candidate([string]$Path) {
    if (Test-Client $Path) {
        Assert-Unlinked $Path
        $p = (Get-Item -LiteralPath $Path).FullName
        if (!$candidates.Contains($p)) { $candidates.Add($p) }
    }
}
if ($env:PORTABLE_INSTANCE_DIR) {
    $explicit = $env:PORTABLE_INSTANCE_DIR
    if (![IO.Path]::IsPathRooted($explicit)) { $explicit = Join-Path $base $explicit }
    if (!(Test-Client $explicit)) { throw 'PORTABLE_INSTANCE_DIR 指向的目录不是完整的更新器客户端实例（缺少 _updater 或 UPDATE-URL.txt）。' }
    Add-Candidate $explicit
} else {
    # Bounded launcher layouts. Never search the entire disk or launcher accounts.
    Add-Candidate $base
    if ((Split-Path -Leaf $base) -ieq '_updater') { Add-Candidate (Split-Path -Parent $base) }
    foreach ($name in @('.minecraft','minecraft','client','main-client')) { Add-Candidate (Join-Path $base $name) }
    foreach ($name in @('.minecraft\versions','versions','instances')) {
        $container = Join-Path $base $name
        if (Test-Path -LiteralPath $container -PathType Container) {
            Assert-Unlinked $container
            foreach ($child in @(Get-ChildItem -LiteralPath $container -Directory -Force | Sort-Object Name)) {
                Assert-Unlinked $child.FullName
                Add-Candidate $child.FullName
                Add-Candidate (Join-Path $child.FullName '.minecraft')
                Add-Candidate (Join-Path $child.FullName 'minecraft')
            }
        }
    }
}
if ($candidates.Count -eq 0) {
    throw "未找到可更新的客户端实例。`n请把这个更新脚本放在启动器旁边，或整合包实例文件夹内（并保留里面的 _updater 文件夹与 UPDATE-URL.txt）。`n如果是自定义目录结构，可设置环境变量 PORTABLE_INSTANCE_DIR。"
}
if ($env:PORTABLE_ENTRY_DETECT_ONLY -eq '1') {
    ConvertTo-Json -InputObject @($candidates.ToArray()) -Compress
    $global:LASTEXITCODE = 0
    return
}
$selected = 0
if ($candidates.Count -gt 1) {
    Write-Host '检测到多个客户端实例，请输入编号选择要更新的那一个：'
    for ($i=0; $i -lt $candidates.Count; $i++) { Write-Host ('{0}. {1}' -f ($i+1), $candidates[$i]) }
    $number = 0
    $answer = Read-Host '请输入编号（直接按回车取消）'
    if (![int]::TryParse($answer, [ref]$number) -or $number -lt 1 -or $number -gt $candidates.Count) { throw '已取消，未修改任何客户端文件。' }
    $selected = $number - 1
}
$instance = $candidates[$selected]
$engine = Join-Path $instance '_updater\Windows-sync.bat'
Assert-Unlinked $engine
Assert-Unlinked (Join-Path $instance '_updater\player-update-generic.ps1')
Write-Host ('客户端实例：' + $instance)
# Do not inherit an old bootstrap directory from a parent updater process.
$env:PORTABLE_SYNC_BOOTSTRAPPED = $null
$env:PORTABLE_SYNC_HOME = $null
$env:PORTABLE_INSTANCE_DIR = $instance
& $engine
$result = $LASTEXITCODE
$global:LASTEXITCODE = $result
