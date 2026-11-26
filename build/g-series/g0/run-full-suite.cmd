@echo off
cd /d D:\Repos\hive-ai
if not exist C:\t\g0 mkdir C:\t\g0
echo START %DATE% %TIME% HEAD=626b2ec > build\g-series\g0\full-suite.log
python -m pytest -q -p no:cacheprovider --basetemp C:\t\g0 >> build\g-series\g0\full-suite.log 2>&1
echo EXIT=%ERRORLEVEL% >> build\g-series\g0\full-suite.log
echo END %DATE% %TIME% >> build\g-series\g0\full-suite.log
