@echo off
title Job Agent
cd /d "%~dp0"
rem Use the Python bundled with the package if present, otherwise an installed one (3.10 or newer).
set "PYEXE=%~dp0runtime\python\python.exe"
set "PYARGS="
if exist "%PYEXE%" goto run
set "PYCHECK=import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
py -3 -c "%PYCHECK%" >nul 2>nul
if not errorlevel 1 (
  set "PYEXE=py"
  set "PYARGS=-3"
  goto run
)
python -c "%PYCHECK%" >nul 2>nul
if not errorlevel 1 (
  set "PYEXE=python"
  goto run
)
echo.
echo  Job Agent could not find Python 3.10 or newer.
echo  Please download the full Job Agent package again, or install Python from https://www.python.org/downloads/
echo.
pause
exit /b 1
:run
echo.
echo  Starting Job Agent... your browser will open in a moment.
echo  Keep this window open while you use Job Agent. Close it to stop.
echo  (If Job Agent already runs in the background, this just opens it.)
echo.
"%PYEXE%" %PYARGS% server.py %*
if errorlevel 1 pause
