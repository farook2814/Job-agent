@echo off
title Job Agent
cd /d "%~dp0"

rem Use the Node.js bundled with the package if present, otherwise an installed one.
set "NODE=%~dp0runtime\node.exe"
if not exist "%NODE%" (
  where node >nul 2>nul
  if errorlevel 1 (
    echo.
    echo  Job Agent could not find Node.js.
    echo  Please download the full Job Agent package again, or install Node.js from https://nodejs.org
    echo.
    pause
    exit /b 1
  )
  set "NODE=node"
)

echo.
echo  Starting Job Agent... your browser will open in a moment.
echo  Keep this window open while you use Job Agent. Close it to stop.
echo  (If Job Agent already runs in the background, this just opens it.)
echo.
"%NODE%" server.js %*
if errorlevel 1 pause
