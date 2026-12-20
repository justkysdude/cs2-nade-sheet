# Создание ярлыков CS2 Nade Sheet Studio / Overlay в меню «Пуск» и на рабочем столе.
# Работает и для исходников (NadeSheet.bat / OverlayWindows.bat), и для .exe-сборки.
# Запуск из каталога приложения:
#   powershell -ExecutionPolicy Bypass -File packaging\windows\install-shortcuts.ps1
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$AppDir = Split-Path -Parent (Split-Path -Parent $Here)
$StudioBat = Join-Path $AppDir "NadeSheet.bat"
$OverlayBat = Join-Path $AppDir "OverlayWindows.bat"
$StudioExe = Join-Path $AppDir "CS2NadeSheetStudio.exe"
$OverlayExe = Join-Path $AppDir "CS2NadeSheetOverlay.exe"
$UseExe = (Test-Path $StudioExe) -and (Test-Path $OverlayExe)
if (-not $UseExe) {
    if (-not (Test-Path $StudioBat)) { throw "Не найден ни $StudioExe, ни $StudioBat" }
    if (-not (Test-Path $OverlayBat)) { throw "Не найден ни $OverlayExe, ни $OverlayBat" }
}
$Wsh = New-Object -ComObject WScript.Shell
$Desktop = [Environment]::GetFolderPath("Desktop")
$StartMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "CS2 Nade Sheet"
New-Item -ItemType Directory -Force -Path $StartMenu | Out-Null
function New-Shortcut($Path, $Target, $Args, $Title, $Desc) {
    $sc = $Wsh.CreateShortcut($Path)
    $sc.TargetPath = $Target
    $sc.Arguments = $Args
    $sc.WorkingDirectory = $AppDir
    $sc.Description = $Desc
    $sc.WindowStyle = 7
    $sc.Save()
}
function New-CmdShortcut($Path, $Bat, $Title, $Desc) {
    $sc = $Wsh.CreateShortcut($Path)
    $sc.TargetPath = "$env:ComSpec"
    $sc.Arguments = "/c `"$Bat`""
    $sc.WorkingDirectory = $AppDir
    $sc.Description = $Desc
    $sc.WindowStyle = 7
    $sc.Save()
}
if ($UseExe) {
    New-Shortcut (Join-Path $StartMenu "CS2 Nade Sheet Studio.lnk") $StudioExe "" "CS2 Nade Sheet Studio" "Конструктор оверлея и обновлений"
    New-Shortcut (Join-Path $StartMenu "CS2 Nade Sheet Overlay.lnk") $OverlayExe "" "CS2 Nade Sheet Overlay" "Оверлей-шпаргалка поверх игры"
    New-Shortcut (Join-Path $Desktop "CS2 Nade Sheet Studio.lnk") $StudioExe "" "CS2 Nade Sheet Studio" "Конструктор оверлея и обновлений"
} else {
    New-CmdShortcut (Join-Path $StartMenu "CS2 Nade Sheet Studio.lnk") $StudioBat "CS2 Nade Sheet Studio" "Конструктор оверлея и обновлений"
    New-CmdShortcut (Join-Path $StartMenu "CS2 Nade Sheet Overlay.lnk") $OverlayBat "CS2 Nade Sheet Overlay" "Оверлей-шпаргалка поверх игры"
    New-CmdShortcut (Join-Path $Desktop "CS2 Nade Sheet Studio.lnk") $StudioBat "CS2 Nade Sheet Studio" "Конструктор оверлея и обновлений"
}
Write-Host "Ярлыки созданы: $StartMenu и рабочий стол."
Write-Host "Для автозапуска оверлея положи ярлык Overlay в папку автозагрузки: $([Environment]::GetFolderPath('Startup'))"
