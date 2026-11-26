@echo off
cd /d C:\hive-work\cmp
python scripts\g2_qualify.py --phase reuse --store C:\t\g2gate12 --unseen-seed 303 --drop-image --out build\g-series\g2\run-gate12 > build\g-series\g2\run-gate12-reuse.log 2>&1
echo EXIT=%ERRORLEVEL% >> build\g-series\g2\run-gate12-reuse.log
