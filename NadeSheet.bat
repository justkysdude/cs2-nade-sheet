@echo off
rem CS2 Nade Sheet Studio: exe-сборка (если рядом) или запуск из исходников.
setlocal
set "NADE_SHEET_HOME=%~dp0"
if exist "%~dp0CS2NadeSheetStudio.exe" (
  start "" "%~dp0CS2NadeSheetStudio.exe" %*
  exit /b 0
)
where pyw >nul 2>nul
if %errorlevel%==0 (
  start "" pyw -3 "%~dp0nade_sheet_app.py" %*
  exit /b 0
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw "%~dp0nade_sheet_app.py" %*
  exit /b 0
)
where py >nul 2>nul
if %errorlevel%==0 (
  start "" py -3 "%~dp0nade_sheet_app.py" %*
) else (
  start "" python "%~dp0nade_sheet_app.py" %*
)
