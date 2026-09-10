@echo off
rem Starts the GW2 Compass market recorder in this window.
rem Close the window or press Ctrl+C to stop it; it resumes where it left off.
cd /d "%~dp0"
set PYTHON=%LocalAppData%\Programs\Python\Python312\python.exe
if not exist "%PYTHON%" set PYTHON=python
"%PYTHON%" -m compass market run
echo.
echo The recorder has stopped. Press any key to close this window.
pause >nul
