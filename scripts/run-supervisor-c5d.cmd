@echo off
setlocal
set "PYTHONPATH=D:\Repos\hive-ai\src"
set "PYTHONDONTWRITEBYTECODE=1"
set "HIVE_IDLE_JOBS_CONFIG=C:\hive-work\demo\c5d\idle-jobs.json"
set "OLLAMA_BASE_URL=http://127.0.0.1:8080"
set "NO_PROXY=127.0.0.1,localhost"
if "%HIVE_STARTED_BY%"=="" set "HIVE_STARTED_BY=scheduler"
"D:\Plans\hexGenieOS\runtime\python\Scripts\python.exe" -B -m hive --store "C:\hive-work\demo\c5d" supervisor run
exit /b %ERRORLEVEL%
