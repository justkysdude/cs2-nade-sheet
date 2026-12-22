@echo off
rem CS2 Nade Sheet Overlay: exe-сборка (если рядом) или запуск из исходников.
rem `&&` вместо `if %errorlevel%` — внутри блоков cmd раскрывает %errorlevel%
rem заранее, из-за чего проверки срабатывали неверно.
setlocal
set "NADE_SHEET_HOME=%~dp0"
if exist "%~dp0CS2NadeSheetOverlay.exe" (
  start "" "%~dp0CS2NadeSheetOverlay.exe" %*
  exit /b 0
)
where pyw >nul 2>nul && (
  start "" pyw -3 "%~dp0overlay_win.py" %*
  exit /b 0
)
where pythonw >nul 2>nul && (
  start "" pythonw "%~dp0overlay_win.py" %*
  exit /b 0
)
where py >nul 2>nul && (
  start "" py -3 "%~dp0overlay_win.py" %*
  exit /b 0
)
where python >nul 2>nul && (
  start "" python "%~dp0overlay_win.py" %*
  exit /b 0
)
chcp 65001 >nul 2>nul
echo.
echo Не найден CS2NadeSheetOverlay.exe рядом с этим файлом и не установлен Python.
echo Скачай готовую сборку: https://github.com/justkysdude/cs2-nade-sheet/releases/latest
echo.
pause
