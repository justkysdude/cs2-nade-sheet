@echo off
rem CS2 Nade Sheet Studio из каталога packaging\windows.
setlocal
set "ROOT=%~dp0..\.."
set "NADE_SHEET_HOME=%ROOT%"
if exist "%ROOT%\CS2NadeSheetStudio.exe" (
  start "" "%ROOT%\CS2NadeSheetStudio.exe" %*
  exit /b 0
)
where pyw >nul 2>nul
if %errorlevel%==0 (
  start "" pyw -3 "%ROOT%\nade_sheet_app.py" %*
  exit /b 0
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw "%ROOT%\nade_sheet_app.py" %*
  exit /b 0
)
where py >nul 2>nul
if %errorlevel%==0 (
  start "" py -3 "%ROOT%\nade_sheet_app.py" %*
) else (
  start "" python "%ROOT%\nade_sheet_app.py" %*
)
