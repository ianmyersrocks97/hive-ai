@echo off
rem HIVE WINDOW: start the read-only monitor if it is not already up, then open it.
netstat -ano | findstr /R /C:":8790 .*LISTENING" >nul || start "HIVE WINDOW" /min "C:\Users\ianmy\AppData\Local\Programs\Python\Python311\python.exe" "%~dp0hive_window.py" --port 8790
timeout /t 2 /nobreak >nul
if not "%1"=="nobrowser" start "" http://127.0.0.1:8790/
