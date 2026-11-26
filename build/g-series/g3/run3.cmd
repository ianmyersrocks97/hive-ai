@echo off
cd /d C:\hive-work\cmp
set K=%USERPROFILE%\.hive-admission\admission_ed25519
set L=build\g-series\g3\run3.log
echo PHASE acquire > %L%
python scripts\g3_qualify.py --phase acquire --store C:\t\g3s3 --out build\g-series\g3\run3 --admit-key %K% --model openai/gpt-oss-20b >> %L% 2>&1
echo ACQUIRE_EXIT=%ERRORLEVEL% >> %L%
echo PHASE composite >> %L%
python scripts\g3_qualify.py --phase composite --store C:\t\g3s3 --out build\g-series\g3\run3 --unseen-seed 411 >> %L% 2>&1
echo COMPOSITE_EXIT=%ERRORLEVEL% >> %L%
echo PHASE repeat >> %L%
python scripts\g3_qualify.py --phase repeat --store C:\t\g3s3 --out build\g-series\g3\run3 --unseen-seed 523 >> %L% 2>&1
echo REPEAT_EXIT=%ERRORLEVEL% >> %L%
echo PHASE baseline >> %L%
python scripts\g3_qualify.py --phase baseline --store C:\t\g3base3 --out build\g-series\g3\run3 --unseen-seed 411 >> %L% 2>&1
echo BASELINE_EXIT=%ERRORLEVEL% >> %L%
echo EXIT=done >> %L%
