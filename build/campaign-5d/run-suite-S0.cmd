@echo off
cd /d C:\hive-work\g1run
set HIVE_REAL_DOCKER=1
set PYTHONPATH=C:\hive-work\g1run\src
echo START %DATE% %TIME% > C:\hive-work\cmp\build\campaign-5d\suite-S0.log
python -m pytest tests -q -rs -p no:cacheprovider --basetemp D:/tmp/fs1 >> C:\hive-work\cmp\build\campaign-5d\suite-S0.log 2>&1
echo EXIT %ERRORLEVEL% %DATE% %TIME% >> C:\hive-work\cmp\build\campaign-5d\suite-S0.log
