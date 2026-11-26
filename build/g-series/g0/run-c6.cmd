@echo off
cd /d D:\Repos\hive-ai
python scripts\c6_acceptance.py --out build\g-series\g0\c6-run > build\g-series\g0\c6-run.log 2>&1
echo EXIT=%ERRORLEVEL% >> build\g-series\g0\c6-run.log
