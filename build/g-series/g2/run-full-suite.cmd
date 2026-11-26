@echo off
cd /d C:\hive-work\cmp
if not exist C:\t\g2full3 mkdir C:\t\g2full3
echo START %DATE% %TIME% HEAD=84b9b1d > build\g-series\g2\full-suite-g2b.log
python -m pytest -q -p no:cacheprovider --basetemp C:\t\g2full3 >> build\g-series\g2\full-suite-g2b.log 2>&1
echo EXIT=%ERRORLEVEL% >> build\g-series\g2\full-suite-g2b.log
echo END %DATE% %TIME% >> build\g-series\g2\full-suite-g2b.log
