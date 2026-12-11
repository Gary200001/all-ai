# Put an "all-ai" shortcut on the desktop that opens the dashboard (狀態 tab first), with no console window.
# Usage:  powershell -File scripts\make_shortcut.ps1          (create or overwrite)
#         powershell -File scripts\make_shortcut.ps1 -WhatIf  (only show what would be created)
[CmdletBinding(SupportsShouldProcess = $true)]
param()

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $HOME '.venvs\all-ai\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "找不到 $pythonw：請先照 docs/connect.md 建立 all-ai 執行環境。" }
$desktop = [Environment]::GetFolderPath('Desktop')
$link = Join-Path $desktop 'all-ai.lnk'

if ($PSCmdlet.ShouldProcess($link, '建立 all-ai 桌面捷徑')) {
    $shell = New-Object -ComObject WScript.Shell
    $s = $shell.CreateShortcut($link)
    $s.TargetPath = $pythonw
    $s.Arguments = '-m all_ai.view'
    $s.WorkingDirectory = $project
    $s.IconLocation = "$pythonw,0"
    $s.Description = 'all-ai 狀態與儀表板'
    $s.Save()
    Write-Output "已建立 $link"
}
