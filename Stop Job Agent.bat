@echo off
rem Stops Job Agent when it runs in the background (it listens on http://127.0.0.1:4321).
set "PORT=%JOB_AGENT_PORT%"
if "%PORT%"=="" set "PORT=4321"
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue; if (-not $c) { Write-Host 'Job Agent is not running.'; exit 0 }; $c | Select-Object -Expand OwningProcess -Unique | ForEach-Object { $p = Get-Process -Id $_ -ErrorAction SilentlyContinue; if ($p -and $p.ProcessName -in @('python', 'pythonw')) { Stop-Process -Id $_ -Force; Write-Host 'Job Agent stopped.' } else { Write-Host 'Port %PORT% is used by another program, not Job Agent.' } }"
timeout /t 3 >nul
