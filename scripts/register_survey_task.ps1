# Registers the monthly model survey (day 1, 10:00). Catches up at next start if the PC was off.
# Runs only as the current user, only while logged on. Usage: powershell -File scripts\register_survey_task.ps1
$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $env:USERPROFILE ".venvs\all-ai\Scripts\all-ai-survey.exe"
if (-not (Test-Path $exe)) { throw "Missing $exe - run 'uv sync' in the project first (UV_PROJECT_ENVIRONMENT=$env:USERPROFILE\.venvs\all-ai)" }

# schtasks gives a real monthly trigger (New-ScheduledTaskTrigger has no -Monthly); /RL LIMITED, /IT = only when logged on
schtasks /Create /F /TN "AllAI-MonthlySurvey" /TR "`"$exe`"" /SC MONTHLY /D 1 /ST 10:00 /RL LIMITED /IT | Out-Null
if ($LASTEXITCODE -ne 0) { throw "schtasks failed ($LASTEXITCODE)" }

# StartWhenAvailable = run a missed schedule at next start; also work from the project folder
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$action = New-ScheduledTaskAction -Execute $exe -WorkingDirectory $project
Set-ScheduledTask -TaskName "AllAI-MonthlySurvey" -Settings $settings -Action $action | Out-Null
Get-ScheduledTask -TaskName "AllAI-MonthlySurvey" | Format-List TaskName, State
