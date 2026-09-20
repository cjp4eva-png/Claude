@echo off
rem  Install (and update) GW2 Compass on this PC.  Double-click it; nothing here
rem  needs an administrator, and nothing runs hidden.
rem
rem  Every step says what it is about to do before it does it, and then says
rem  "ok" or the reason it stopped.  Run it again whenever there is a newer
rem  version on the NAS: it does the same thing with the newest one.
rem
rem      Install Compass.cmd            the window, the desktop shortcut and the
rem                                     Startup shortcut that opens it at logon
rem      Install Compass.cmd health     ...and the health window's logon task
rem      Install Compass.cmd --dry-run  says every step and changes nothing
rem
rem  Block 4, section 4.
setlocal enableextensions
title GW2 Compass - install

set "APP=C:\Projects\Compass"
set "MINE=%UserProfile%\GW2Compass"
set "SHARE=N:\GW2 Compass\compass"
set "SHORTCUT=%UserProfile%\Desktop\GW2 Compass.lnk"
set "STARTUP=%AppData%\Microsoft\Windows\Start Menu\Programs\Startup\GW2 Compass.lnk"
set "TASK=GW2 Compass Window"
rem  Where things are.  The four COMPASS_* names below are only ever set by the
rem  test that runs the dry run in a scratch folder; nothing else sets them, and
rem  without them these are the real places.
if defined COMPASS_APP set "APP=%COMPASS_APP%"
if defined COMPASS_HOME set "MINE=%COMPASS_HOME%"
if defined COMPASS_SHARE set "SHARE=%COMPASS_SHARE%"
if defined COMPASS_DESKTOP set "SHORTCUT=%COMPASS_DESKTOP%\GW2 Compass.lnk"
if defined COMPASS_STARTUP set "STARTUP=%COMPASS_STARTUP%\GW2 Compass.lnk"
set "CONFIG=%MINE%\config\config.local.json"

set "HEALTH_TASK=GW2 Compass Health"
set "DRY="
set "WITH_HEALTH="
set "PY="
set "PYW="

for %%A in (%*) do (
    if /I "%%~A"=="--dry-run" set "DRY=1"
    if /I "%%~A"=="/dry-run" set "DRY=1"
    if /I "%%~A"=="health" set "WITH_HEALTH=1"
)

echo.
echo GW2 Compass - install
echo ---------------------
if defined DRY echo This is a dry run: it will say every step and change nothing.
echo.

rem ---------------------------------------------------------------- 1. Python
echo 1. Looking for Python 3.12 or newer on this PC.
set "PYVER="
for /f "tokens=2" %%V in ('python -V 2^>^&1') do set "PYVER=%%V"
if not defined PYVER goto :no_python
for /f "tokens=1,2 delims=." %%a in ("%PYVER%") do (
    set "PYMAJ=%%a"
    set "PYMIN=%%b"
)
if not "%PYMAJ%"=="3" goto :no_python
if %PYMIN% LSS 12 goto :no_python
for /f "delims=" %%P in ('where python 2^>nul') do if not defined PY set "PY=%%P"
for /f "delims=" %%P in ('where pythonw 2^>nul') do if not defined PYW set "PYW=%%P"
if not defined PYW set "PYW=%PY%"
echo    ok - Python %PYVER% at %PY%
echo.

rem ------------------------------------------------------------------- 2. N:
echo 2. Looking for the N: drive, where Compass and its data live.
if not exist "%SHARE%\" goto :no_share
echo    ok - %SHARE%
echo.

rem -------------------------------------------------------- 3. newest version
echo 3. Finding the newest version of Compass on N:.
set "NEWEST="
for /f "delims=" %%D in ('dir "%SHARE%" /b /ad /o-d 2^>nul') do if not defined NEWEST set "NEWEST=%%D"
if not defined NEWEST goto :no_version
set "FROM=%SHARE%\%NEWEST%"
if not exist "%FROM%\compass\" goto :no_version
echo    ok - %NEWEST%
echo.

rem ------------------------------------------------------------ 4. the copy
echo 4. Copying it to %APP% (the code is replaced; nothing stale is kept).
if defined DRY (
    echo    would copy "%FROM%" to "%APP%"
) else (
    robocopy "%FROM%" "%APP%" /MIR /NFL /NDL /NJH /NJS /NP /R:1 /W:1 >nul
    if errorlevel 8 goto :copy_failed
    echo    ok - copied
)
echo.

rem --------------------------------------------------------- 5. the settings
echo 5. Writing your settings file, if you have not got one already.
if exist "%CONFIG%" (
    echo    ok - you already have one: %CONFIG%
) else (
    if defined DRY (
        echo    would write "%CONFIG%" from "%FROM%\config.viewer.json"
    ) else (
        if not exist "%MINE%\config\" mkdir "%MINE%\config" >nul 2>&1
        copy /Y "%FROM%\config.viewer.json" "%CONFIG%" >nul
        if errorlevel 1 goto :config_failed
        echo    ok - written: %CONFIG%
    )
)
echo.

rem --------------------------------------------------------- 6. the shortcut
echo 6. Putting "GW2 Compass" on your desktop.
if defined DRY (
    echo    would make "%SHORTCUT%" opening "%PYW%" -m compass window in "%APP%"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%SHORTCUT%'); $s.TargetPath='%PYW%'; $s.Arguments='-m compass window'; $s.WorkingDirectory='%APP%'; $s.IconLocation='%PYW%,0'; $s.Description='GW2 Compass'; $s.Save()"
    if errorlevel 1 goto :shortcut_failed
    echo    ok - %SHORTCUT%
)
echo.

rem ---------------------------------------------------------- 7. at logon
rem  A second shortcut, in your own Startup folder.  It used to be a scheduled
rem  task, which Windows refuses to register from a double-clicked file without
rem  an administrator ("Access is denied") - and the task it would have made ran
rem  pythonw with no start-in folder, from where compass cannot be imported, so
rem  it could never have opened the window anyway (block 10, section 10).
echo 7. Putting "GW2 Compass" in your Startup folder, so it opens when you log on.
if defined DRY (
    echo    would make "%STARTUP%" opening "%PYW%" -m compass window in "%APP%"
) else (
    if not exist "%AppData%\Microsoft\Windows\Start Menu\Programs\Startup\" (
        if not defined COMPASS_STARTUP goto :startup_failed
    )
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%STARTUP%'); $s.TargetPath='%PYW%'; $s.Arguments='-m compass window'; $s.WorkingDirectory='%APP%'; $s.IconLocation='%PYW%,0'; $s.Description='GW2 Compass'; $s.Save()"
    if errorlevel 1 goto :startup_failed
    echo    ok - %STARTUP%
)
echo.

if defined WITH_HEALTH (
    echo 8. Asking Windows to open the health window when you log on.
    if defined DRY (
        echo    would register the logon task "%HEALTH_TASK%" running "%PYW%" -m compass health-window
    ) else (
        schtasks /Create /TN "%HEALTH_TASK%" /TR "\"%PYW%\" -m compass health-window" /SC ONLOGON /RL LIMITED /F >nul
        if errorlevel 1 goto :health_failed
        echo    ok - "%HEALTH_TASK%"
    )
    echo.
) else (
    echo 8. The health window's logon task is not registered - you keep that one
    echo    on DEDICATED-PC.  Run "Install Compass.cmd health" if you ever want it here.
    echo.
)

if defined DRY (
    echo Dry run finished: nothing on this PC was changed.
) else (
    echo Compass is installed: double-click GW2 Compass on your desktop.
)
echo.
pause
exit /b 0

rem ------------------------------------------------------------ what stopped it
:no_python
echo    STOPPED - Python 3.12 or newer is not on this PC (found "%PYVER%").
echo.
echo    Python 3.12.10 is the version both PCs run, and the last 3.12 with a
echo    Windows installer of its own - the newer 3.12 releases have none:
echo.
echo        https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe
echo.
echo    It is opening now, with the downloads page behind it.  On the first
echo    screen of the installer, tick "Add python.exe to PATH" before you press
echo    Install.  Then run this file again.
if not defined DRY start "" "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"
if not defined DRY start "" "https://www.python.org/downloads/windows/"
echo.
pause
exit /b 1

:no_share
echo    STOPPED - the N: drive is not there.
echo.
echo    Open a Command Prompt and run this one line, with your NAS password:
echo.
echo        net use N: \\192.168.1.88\NAZ /persistent:yes
echo.
echo    Then run this file again.
echo.
pause
exit /b 1

:no_version
echo    STOPPED - there is no version of Compass in %SHARE% yet.
echo    Ask the PC that publishes it to export one, then run this file again.
echo.
pause
exit /b 1

:copy_failed
echo    STOPPED - the copy did not finish.  Is N: still there?
echo.
pause
exit /b 1

:config_failed
echo    STOPPED - your settings file could not be written to %CONFIG%.
echo.
pause
exit /b 1

:shortcut_failed
echo    STOPPED - the desktop shortcut could not be made.
echo.
pause
exit /b 1

:startup_failed
echo    STOPPED - the Startup shortcut could not be made in
echo    %STARTUP%
echo    Everything else is installed: the desktop shortcut opens Compass.
echo.
pause
exit /b 1

:task_failed
echo    STOPPED - Windows would not register the logon task "%TASK%".
echo    Everything else is installed: the desktop shortcut opens Compass.
echo.
pause
exit /b 1

:health_failed
echo    STOPPED - Windows would not register the logon task "%HEALTH_TASK%".
echo.
pause
exit /b 1
