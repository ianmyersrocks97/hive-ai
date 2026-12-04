@echo off
setlocal
set "HIVE_ROOT=%~dp0.."
set "PYTHONPATH=%HIVE_ROOT%\src"
if "%~1"=="" (
  echo Usage: scripts\hive-work.cmd work-order.json state-folder
  exit /b 2
)
if "%~2"=="" (
  echo Supply the existing HIVE state folder as the second argument.
  exit /b 2
)
python -m hive --store "%~2" work launch --contract "%~1"
