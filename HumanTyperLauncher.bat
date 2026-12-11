@echo off
setlocal
rem Human Typer launcher: downloads the app on first run, then starts it.
set "APPDIR=%LOCALAPPDATA%\HumanTyper"
set "EXE=%APPDIR%\HumanTyper.exe"
set "URL=https://github.com/LucasFarmer33/Human-Typer-Script/releases/latest/download/HumanTyper.exe"

if not exist "%EXE%" (
    echo Downloading Human Typer ^(about 500 MB, one time only^)...
    if not exist "%APPDIR%" mkdir "%APPDIR%"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='Continue'; try { Invoke-WebRequest -Uri '%URL%' -OutFile '%EXE%.part' -UseBasicParsing; Move-Item -Force '%EXE%.part' '%EXE%' } catch { Write-Host $_.Exception.Message; exit 1 }"
    if errorlevel 1 (
        echo.
        echo Download failed. Check your internet connection and try again.
        if exist "%EXE%.part" del "%EXE%.part"
        pause
        exit /b 1
    )
)

start "" "%EXE%"
endlocal
