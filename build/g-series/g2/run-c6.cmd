@echo off
cd /d C:\hive-work\cmp
python scripts\c6_acceptance.py --out build\g-series\g2\c6-g2 > build\g-series\g2\c6-g2.log 2>&1
echo EXIT=%ERRORLEVEL% >> build\g-series\g2\c6-g2.log
