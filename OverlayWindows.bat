@echo off
rem CS2 Nade Sheet Overlay: exe-сборка (если рядом) или запуск из исходников.
setlocal
set "NADE_SHEET_HOME=%~dp0"
if exist "%~dp0CS2NadeSheetOverlay.exe" (
  start "" "%~dp0CS2NadeSheetOverlay.exe" %*
  exit /b 0
)
where pyw >nul 2>nul
if %errorlevel%==0 (
  start "" pyw -3 "%~dp0overlay_win.py" %*
  exit /b 0
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw "%~dp0overlay_win.py" %*
  exit /b 0
)
where py >nul 2>nul
if %errorlevel%==0 (
  start "" py -3 "%~dp0overlay_win.py" %*
) else (
  start "" python "%~dp0overlay_win.py" %*
)
