@echo off
cd /d C:\hive-work\cmp
if not exist C:\t\g1full3 mkdir C:\t\g1full3
echo START %DATE% %TIME% HEAD=74a97c0 > build\g-series\g1\full-suite-g1final.log
python -m pytest -q -p no:cacheprovider --basetemp C:\t\g1full3 >> build\g-series\g1\full-suite-g1final.log 2>&1
echo EXIT=%ERRORLEVEL% >> build\g-series\g1\full-suite-g1final.log
echo END %DATE% %TIME% >> build\g-series\g1\full-suite-g1final.log
