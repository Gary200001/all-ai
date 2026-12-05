# Registers the monthly model survey (day 1, 10:00). Catches up at next start if the PC was off.
# Runs only as the current user, only while logged on. Usage: powershell -File scripts\register_survey_task.ps1
$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $env:USERPROFILE ".venvs\all-ai\Scripts\all-ai-survey.exe"
if (-not (Test-Path $exe)) { throw "找不到 $exe，請先在專案資料夾執行 uv sync（UV_PROJECT_ENVIRONMENT=$env:USERPROFILE\.venvs\all-ai）" }

$action = New-ScheduledTaskAction -Execute $exe -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -Monthly -DaysOfMonth 1 -At 10:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName "AllAI-MonthlySurvey" -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "AI 呼叫站每月模型調查（提案需使用者核准才生效）" -Force | Out-Null
Get-ScheduledTask -TaskName "AllAI-MonthlySurvey" | Format-List TaskName, State
