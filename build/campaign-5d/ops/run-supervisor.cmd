@echo off
cd /d C:\hive-work\cmp
set PYTHONPATH=C:\hive-work\cmp\src
set PYTHONDONTWRITEBYTECODE=1
set HIVE_REAL_DOCKER=1
echo START %DATE% %TIME% >> C:\hive-work\cmp\build\campaign-5d\ops\supervisor.log
python -B -m hive --store C:\hive-work\demo\c5d supervisor run >> C:\hive-work\cmp\build\campaign-5d\ops\supervisor.log 2>&1
echo EXIT %ERRORLEVEL% %DATE% %TIME% >> C:\hive-work\cmp\build\campaign-5d\ops\supervisor.log
