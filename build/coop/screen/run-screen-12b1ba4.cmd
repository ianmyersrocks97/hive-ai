@echo off
cd /d C:\hive-work\cmp
set HIVE_REAL_DOCKER=1
for /f "tokens=2,*" %%a in ('reg query HKCU\Environment /v NVIDIA_API_KEY ^| findstr NVIDIA_API_KEY') do set NVIDIA_API_KEY=%%b
python scripts\backend_screen.py --live --out C:\hive-work\demo\backend-screen-12b1ba4 --private-root C:\hive-work\eval-private\backend-screen-12b1ba4 --admission build\coop\resource\admission-profile-v1.json > build\coop\screen-12b1ba4.log 2>&1
echo EXIT %ERRORLEVEL% >> build\coop\screen-12b1ba4.log