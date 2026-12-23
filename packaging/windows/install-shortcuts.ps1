# Создание ярлыков CS2 Nade Sheet в меню «Пуск» и на рабочем столе.
# Работает и для исходников (NadeSheet.bat / OverlayWindows.bat), и для .exe-сборки.
# Запуск из каталога приложения:
#   powershell -ExecutionPolicy Bypass -File packaging\windows\install-shortcuts.ps1
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$AppDir = Split-Path -Parent (Split-Path -Parent $Here)
$StudioBat = Join-Path $AppDir "NadeSheet.bat"
$OverlayBat = Join-Path $AppDir "OverlayWindows.bat"
$Exe = Join-Path $AppDir "CS2NadeSheet.exe"
$StudioExe = Join-Path $AppDir "CS2NadeSheetStudio.exe"   # старые сборки
$OverlayExe = Join-Path $AppDir "CS2NadeSheetOverlay.exe" # старые сборки
$UseSingle = Test-Path $Exe
$UseExe = $UseSingle -or ((Test-Path $StudioExe) -and (Test-Path $OverlayExe))
if (-not $UseExe) {
    if (-not (Test-Path $StudioBat)) { throw "Не найден ни $Exe, ни $StudioBat" }
    if (-not (Test-Path $OverlayBat)) { throw "Не найден ни $Exe, ни $OverlayBat" }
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
$StudioDesc = "Конструктор оверлея и обновлений"
$OverlayDesc = "Оверлей-шпаргалка поверх игры"
if ($UseExe) {
    if ($UseSingle) {
        New-Shortcut (Join-Path $StartMenu "CS2 Nade Sheet.lnk") $Exe "" "CS2 Nade Sheet" $StudioDesc
        New-Shortcut (Join-Path $StartMenu "CS2 Nade Sheet Overlay.lnk") $Exe "--overlay" "CS2 Nade Sheet Overlay" $OverlayDesc
        New-Shortcut (Join-Path $Desktop "CS2 Nade Sheet.lnk") $Exe "" "CS2 Nade Sheet" $StudioDesc
    } else {
        New-Shortcut (Join-Path $StartMenu "CS2 Nade Sheet.lnk") $StudioExe "" "CS2 Nade Sheet Studio" $StudioDesc
        New-Shortcut (Join-Path $StartMenu "CS2 Nade Sheet Overlay.lnk") $OverlayExe "" "CS2 Nade Sheet Overlay" $OverlayDesc
        New-Shortcut (Join-Path $Desktop "CS2 Nade Sheet.lnk") $StudioExe "" "CS2 Nade Sheet Studio" $StudioDesc
    }
} else {
    New-CmdShortcut (Join-Path $StartMenu "CS2 Nade Sheet.lnk") $StudioBat "CS2 Nade Sheet Studio" $StudioDesc
    New-CmdShortcut (Join-Path $StartMenu "CS2 Nade Sheet Overlay.lnk") $OverlayBat "CS2 Nade Sheet Overlay" $OverlayDesc
    New-CmdShortcut (Join-Path $Desktop "CS2 Nade Sheet.lnk") $StudioBat "CS2 Nade Sheet Studio" $StudioDesc
}
Write-Host "Ярлыки созданы: $StartMenu и рабочий стол."
Write-Host "Для автозапуска оверлея положи ярлык Overlay в папку автозагрузки: $([Environment]::GetFolderPath('Startup'))"
