@echo off
cd /d C:\hive-work\cmp
python scripts\g2_qualify.py --phase run --store C:\t\g2gate10 --require-new-external --model openai/gpt-oss-20b --admit-key %USERPROFILE%\.hive-admission\admission_ed25519 --out build\g-series\g2\run-gate10 > build\g-series\g2\run-gate10.log 2>&1
echo EXIT=%ERRORLEVEL% >> build\g-series\g2\run-gate10.log
