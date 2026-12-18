@echo off
rem ============================================================
rem  NOVA Installer launcher (developer / tester convenience)
rem  Double-click this file to open the NOVA Installer GUI.
rem  Sets the engine path + bundled libusb so no terminal or
rem  environment setup is needed.
rem ============================================================

set "ROOT=%~dp0"
set "GX80_ENGINE_DIR=%ROOT%installer"
set "GX80_ENGINE_CMD=py -3 -m gx80inst"
set "GX80_LIBUSB=%ROOT%installer\libusb\libusb-1.0.dll"

set "EXE=%ROOT%app\bin\Release\net8.0\NOVA-Installer.exe"

if not exist "%EXE%" (
    echo.
    echo  NOVA-Installer.exe not found at:
    echo    %EXE%
    echo.
    echo  Build it first:  cd app  ^&^&  dotnet build -c Release
    echo.
    pause
    exit /b 1
)

start "" "%EXE%"
