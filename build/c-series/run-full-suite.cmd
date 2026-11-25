@echo off
cd /d D:\Repos\hive-ai
if not exist D:\tmp\cfull mkdir D:\tmp\cfull
python -m pytest -q -p no:cacheprovider --basetemp D:\tmp\cfull > build\c-series\full-suite.log 2>&1
echo EXIT=%ERRORLEVEL% >> build\c-series\full-suite.log
