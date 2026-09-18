@echo off
rem  Take GW2 Compass off this PC.  Double-click it; nothing here needs an
rem  administrator, and nothing runs hidden.
rem
rem  It removes the two logon tasks, the desktop shortcut and C:\Projects\Compass.
rem  It never touches %UserProfile%\GW2Compass: your settings, your copy of the
rem  data, your state and your logs stay exactly where they are, so installing
rem  again picks up where you left off.
rem
rem      Remove Compass.cmd             takes it off
rem      Remove Compass.cmd --dry-run   says every step and changes nothing
rem
rem  Block 4, section 4.
setlocal enableextensions
title GW2 Compass - remove

set "APP=C:\Projects\Compass"
set "MINE=%UserProfile%\GW2Compass"
set "SHORTCUT=%UserProfile%\Desktop\GW2 Compass.lnk"
set "TASK=GW2 Compass Window"
rem  Where things are.  The four COMPASS_* names below are only ever set by the
rem  test that runs the dry run in a scratch folder; nothing else sets them, and
rem  without them these are the real places.
if defined COMPASS_APP set "APP=%COMPASS_APP%"
if defined COMPASS_HOME set "MINE=%COMPASS_HOME%"
if defined COMPASS_SHARE set "SHARE=%COMPASS_SHARE%"
if defined COMPASS_DESKTOP set "SHORTCUT=%COMPASS_DESKTOP%\GW2 Compass.lnk"

set "HEALTH_TASK=GW2 Compass Health"
set "DRY="

for %%A in (%*) do (
    if /I "%%~A"=="--dry-run" set "DRY=1"
    if /I "%%~A"=="/dry-run" set "DRY=1"
)

echo.
echo GW2 Compass - remove
echo --------------------
if defined DRY echo This is a dry run: it will say every step and change nothing.
echo.
echo Your settings, your copy of the data, your state and your logs are in
echo %MINE% and nothing below touches them.
echo.

echo 1. Removing the logon task that opens the window.
if defined DRY (
    echo    would remove the task "%TASK%"
) else (
    schtasks /Delete /TN "%TASK%" /F >nul 2>&1
    if errorlevel 1 (
        echo    ok - there was no such task
    ) else (
        echo    ok - removed
    )
)
echo.

echo 2. Removing the logon task that opens the health window.
if defined DRY (
    echo    would remove the task "%HEALTH_TASK%"
) else (
    schtasks /Delete /TN "%HEALTH_TASK%" /F >nul 2>&1
    if errorlevel 1 (
        echo    ok - there was no such task
    ) else (
        echo    ok - removed
    )
)
echo.

echo 3. Removing "GW2 Compass" from your desktop.
if defined DRY (
    echo    would remove "%SHORTCUT%"
) else (
    if exist "%SHORTCUT%" (
        del /F /Q "%SHORTCUT%" >nul 2>&1
        echo    ok - removed
    ) else (
        echo    ok - there was no shortcut
    )
)
echo.

echo 4. Removing the program folder %APP%.
if defined DRY (
    echo    would remove "%APP%"
) else (
    if exist "%APP%\" (
        rmdir /S /Q "%APP%" >nul 2>&1
        if exist "%APP%\" (
            echo    STOPPED - %APP% would not go. Is Compass still running?
            echo    Close the Compass window and run this file again.
            echo.
            pause
            exit /b 1
        )
        echo    ok - removed
    ) else (
        echo    ok - there was no program folder
    )
)
echo.

if defined DRY (
    echo Dry run finished: nothing on this PC was changed.
) else (
    echo Compass is off this PC.  %MINE% is untouched: install it again and
    echo everything of yours is still there.
)
echo.
pause
exit /b 0
