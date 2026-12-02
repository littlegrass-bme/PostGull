@echo off
REM Start Antigravity with the CDP flag PostGull needs.
REM That flag is the only thing this script adds. PostGull finds the port itself.
setlocal

set "FLAG=--remote-debugging-port=9222"
set "EXE="

if exist "%LOCALAPPDATA%\Programs\antigravity\Antigravity.exe" set "EXE=%LOCALAPPDATA%\Programs\antigravity\Antigravity.exe"
if not defined EXE if exist "%LOCALAPPDATA%\Programs\Antigravity\Antigravity.exe" set "EXE=%LOCALAPPDATA%\Programs\Antigravity\Antigravity.exe"
if not defined EXE if exist "%ProgramFiles%\Antigravity\Antigravity.exe" set "EXE=%ProgramFiles%\Antigravity\Antigravity.exe"
if not defined EXE if exist "%ProgramFiles%\antigravity\Antigravity.exe" set "EXE=%ProgramFiles%\antigravity\Antigravity.exe"

if not defined EXE (
  echo Antigravity.exe not found.
  echo Looked in %%LOCALAPPDATA%%\Programs\antigravity and %%ProgramFiles%%\Antigravity.
  echo Pass the full path as the first argument, for example:
  echo   start-antigravity.bat "C:\path\to\Antigravity.exe"
  if "%~1"=="" exit /b 1
  set "EXE=%~1"
)

if not exist "%EXE%" (
  echo Not found: %EXE%
  exit /b 1
)

tasklist /FI "IMAGENAME eq Antigravity.exe" 2>nul | find /I "Antigravity.exe" >nul
if not errorlevel 1 (
  echo Antigravity is already running.
  echo The debug flag only takes effect on a fresh start, so quit it first,
  echo then run this script again.
  echo Quit from the app menu, or run: taskkill /IM Antigravity.exe /F
  exit /b 1
)

echo Starting: "%EXE%" %FLAG%
start "" "%EXE%" %FLAG%
exit /b 0
