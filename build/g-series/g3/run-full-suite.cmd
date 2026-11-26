@echo off
cd /d C:\hive-work\cmp
if not exist C:\t\g3full mkdir C:\t\g3full
echo START %DATE% %TIME% HEAD=9566ee1 > build\g-series\g3\full-suite.log
python -m pytest -q -p no:cacheprovider --basetemp C:\t\g3full >> build\g-series\g3\full-suite.log 2>&1
echo EXIT=%ERRORLEVEL% >> build\g-series\g3\full-suite.log
echo END %DATE% %TIME% >> build\g-series\g3\full-suite.log
python scripts\c6_acceptance.py --out build\g-series\g3\c6-g3 > build\g-series\g3\c6-g3.log 2>&1
echo C6EXIT=%ERRORLEVEL% >> build\g-series\g3\c6-g3.log
