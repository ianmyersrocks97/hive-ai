@echo off
cd /d C:\hive-work\cmp
set HIVE_REAL_DOCKER=1
python -m pytest tests -q -rs -p no:cacheprovider --basetemp D:/tmp/fs1 > build\prototype\full-suite.log 2>&1
echo EXIT %ERRORLEVEL% >> build\prototype\full-suite.log
