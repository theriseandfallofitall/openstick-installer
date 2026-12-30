@echo off
rem Turn automatic opening on or off for this Windows user. No administrator rights needed.
setlocal
set "DIR=%LOCALAPPDATA%\OpenStick"
set "KEY=HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
set "RUN=powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File \"%DIR%\openstick-autoopen.ps1\""
set "ANSWER=%~1"
if not "%ANSWER%"=="" goto chosen
echo Open the dongle's desktop by itself whenever the dongle is plugged into this computer?
echo   on  = yes, for your Windows account
echo   off = stop doing that, and remove the helper
set /p "ANSWER=Type on or off: "
:chosen
if /i "%ANSWER%"=="on" goto on
if /i "%ANSWER%"=="off" goto off
echo Nothing was changed.
goto end

:on
call :stop
if not exist "%DIR%" mkdir "%DIR%"
copy /y "%~dp0openstick-autoopen.ps1" "%DIR%\" >nul || goto failed
reg add "%KEY%" /v OpenStick /t REG_SZ /d "%RUN%" /f >nul || goto failed
start "" /min powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%DIR%\openstick-autoopen.ps1"
echo On. The desktop opens now, and each time the dongle is plugged in.
goto end

:off
call :stop
reg delete "%KEY%" /v OpenStick /f >nul 2>nul
del "%DIR%\openstick-autoopen.ps1" 2>nul
rmdir "%DIR%" 2>nul
echo Off.
goto end

:stop
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -like '*-File*OpenStick\openstick-autoopen.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
exit /b 0

:failed
echo Something went wrong. Automatic opening is not set up.
:end
if "%~1"=="" pause
