@echo off
rem CS2 Nade Sheet Overlay из каталога packaging\windows.
setlocal
set "ROOT=%~dp0..\.."
set "NADE_SHEET_HOME=%ROOT%"
if exist "%ROOT%\CS2NadeSheetOverlay.exe" (
  start "" "%ROOT%\CS2NadeSheetOverlay.exe" %*
  exit /b 0
)
where pyw >nul 2>nul
if %errorlevel%==0 (
  start "" pyw -3 "%ROOT%\overlay_win.py" %*
  exit /b 0
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw "%ROOT%\overlay_win.py" %*
  exit /b 0
)
where py >nul 2>nul
if %errorlevel%==0 (
  start "" py -3 "%ROOT%\overlay_win.py" %*
) else (
  start "" python "%ROOT%\overlay_win.py" %*
)
