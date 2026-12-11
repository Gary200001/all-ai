# Copy every skill under <project>\skills into the skill folders of Claude Code, Antigravity (agy) and Codex.
# Usage:  powershell -File scripts\install_skills.ps1             (copy)
#         powershell -File scripts\install_skills.ps1 -WhatIf     (only list what would be done)
#         powershell -File scripts\install_skills.ps1 -Uninstall  (remove these skills from all three places)
[CmdletBinding(SupportsShouldProcess = $true)]
param([switch]$Uninstall)

$ErrorActionPreference = 'Stop'
$source = Join-Path (Split-Path -Parent $PSScriptRoot) 'skills'
$targets = @(
    @{ Name = 'Claude Code'; Path = Join-Path $HOME '.claude\skills' },
    @{ Name = 'agy (Antigravity)'; Path = Join-Path $HOME '.gemini\skills' },
    @{ Name = 'Codex'; Path = Join-Path $HOME '.agents\skills' }
)

$skills = Get-ChildItem -LiteralPath $source -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'SKILL.md') }
if (-not $skills) { Write-Output "在 $source 找不到任何 skill。"; exit 1 }

foreach ($t in $targets) {
    foreach ($s in $skills) {
        $dest = Join-Path $t.Path $s.Name
        if ($Uninstall) {
            if ((Test-Path $dest) -and $PSCmdlet.ShouldProcess($dest, "移除 skill $($s.Name)（$($t.Name)）")) {
                Remove-Item -LiteralPath $dest -Recurse -Force
                Write-Output "已移除 $dest（$($t.Name)）"
            }
            continue
        }
        if ($PSCmdlet.ShouldProcess($dest, "複製 skill $($s.Name)（$($t.Name)）")) {
            New-Item -ItemType Directory -Force -Path $dest | Out-Null
            Copy-Item -Path (Join-Path $s.FullName '*') -Destination $dest -Recurse -Force
            Write-Output "已複製 $($s.Name) -> $dest（$($t.Name)）"
        }
    }
}
if ($Uninstall) { Write-Output '完成。各家開新對話後就不會再看到這些 skill。' }
else { Write-Output '完成。各家要開新對話才會看到新的 skill（agy 也可以打 /skills reload）。' }
