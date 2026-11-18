# Register a Windows Task Scheduler job that runs scripts\run_daily.py at 08:40, Monday-Friday.
#
#   Install:   powershell -ExecutionPolicy Bypass -File scripts\schedule_windows.ps1
#   Other time: powershell -ExecutionPolicy Bypass -File scripts\schedule_windows.ps1 -At 8:30AM
#   Run now:   Start-ScheduledTask -TaskName "TCA-VN daily"
#   Remove:    Unregister-ScheduledTask -TaskName "TCA-VN daily" -Confirm:$false
#
# The task runs as the current user, only while that user is signed in, in a visible console
# window (so you can type an SMS OTP if needed). It wakes the computer from sleep (requires
# "Allow wake timers" in Power Options) and starts as soon as possible if the start time was missed.

param([string]$At = "8:40AM")

$ErrorActionPreference = "Stop"
$root   = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$script = Join-Path $root "scripts\run_daily.py"

if (-not (Test-Path $python)) { throw "Python virtualenv not found: $python" }

$action   = New-ScheduledTaskAction -Execute "`"$python`"" -Argument "`"$script`"" -WorkingDirectory $root
$trigger  = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $At
$settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries `
            -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 8) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName "TCA-VN daily" -Action $action -Trigger $trigger -Settings $settings `
    -Description "TCA-VN: collect SSI realtime quotes/trades, then fetch history after the close" -Force | Out-Null

Write-Host "Registered task 'TCA-VN daily' (Mon-Fri $At)."
Write-Host "Next run:" (Get-ScheduledTaskInfo -TaskName "TCA-VN daily").NextRunTime
