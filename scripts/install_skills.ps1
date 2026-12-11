# Copy every skill under <project>\skills into the skill folders of Claude Code, Antigravity (agy) and Codex.
# Usage:  powershell -File scripts\install_skills.ps1           (copy)
#         powershell -File scripts\install_skills.ps1 -WhatIf   (only list what would be copied)
[CmdletBinding(SupportsShouldProcess = $true)]
param()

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
        if ($PSCmdlet.ShouldProcess($dest, "複製 skill $($s.Name)（$($t.Name)）")) {
            New-Item -ItemType Directory -Force -Path $dest | Out-Null
            Copy-Item -Path (Join-Path $s.FullName '*') -Destination $dest -Recurse -Force
            Write-Output "已複製 $($s.Name) -> $dest（$($t.Name)）"
        }
    }
}
Write-Output '完成。各家要開新對話才會看到新的 skill（agy 也可以打 /skills reload）。'
