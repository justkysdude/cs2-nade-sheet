# Сборка готового Windows-пакета .exe (PyInstaller) для CS2 Nade Sheet.
# Требует: Python 3.10+ для Windows, интернет для pip (один раз).
# Запуск из корня репозитория:
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build-exe.ps1
# Результат:
#   dist\CS2NadeSheet\CS2NadeSheetStudio.exe
#   dist\CS2NadeSheet\CS2NadeSheetOverlay.exe
#   dist\CS2NadeSheet\data\lineups.json, data\img\..., VERSION, studio.html
#   dist\CS2NadeSheet-<версия>-windows-x86_64-exe.zip
$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "..\..")
$Hook = Join-Path $Root "packaging\windows\pyi_rth_home.py"
$Version = (Get-Content (Join-Path $Root "VERSION") -Raw).Trim()
$Dist = Join-Path $Root "dist"
$PyiDist = Join-Path $Dist "_pyi"
$PyiWork = Join-Path $Root "build\pyi"
$Bundle = Join-Path $Dist "CS2NadeSheet"
Push-Location $Root
try {
    python -m pip install --upgrade pyinstaller pillow cryptography

    New-Item -ItemType Directory -Force -Path $Dist, $PyiWork | Out-Null
    if (Test-Path $PyiDist) { Remove-Item -Recurse -Force $PyiDist }

    python -m PyInstaller --noconfirm --clean --onefile --windowed `
        --distpath "$PyiDist" --workpath "$PyiWork" --specpath "$PyiWork" `
        --name "CS2NadeSheetStudio" `
        --runtime-hook "$Hook" `
        --add-data "$Root\studio.html;." `
        --add-data "$Root\VERSION;." `
        --add-data "$Root\overlay.py;." `
        --add-data "$Root\overlay_win.py;." `
        --add-data "$Root\nade_config.py;." `
        --add-data "$Root\gsi.py;." `
        --add-data "$Root\updater.py;." `
        --add-data "$Root\nade_sheet_ctl;." `
        --add-data "$Root\run.sh;." `
        --add-data "$Root\README.md;." `
        --hidden-import updater `
        --hidden-import gsi `
        --hidden-import PIL._tkinter_finder `
        "$Root\nade_sheet_app.py"

    python -m PyInstaller --noconfirm --clean --onefile --windowed `
        --distpath "$PyiDist" --workpath "$PyiWork" --specpath "$PyiWork" `
        --name "CS2NadeSheetOverlay" `
        --runtime-hook "$Hook" `
        --add-data "$Root\studio.html;." `
        --add-data "$Root\VERSION;." `
        --add-data "$Root\nade_config.py;." `
        --add-data "$Root\gsi.py;." `
        --hidden-import gsi `
        --hidden-import PIL._tkinter_finder `
        "$Root\overlay_win.py"

    # Единый каталог: оба .exe и общие данные рядом (картинки и база общие).
    if (Test-Path $Bundle) { Remove-Item -Recurse -Force $Bundle }
    New-Item -ItemType Directory -Force -Path (Join-Path $Bundle "data") | Out-Null
    Copy-Item -Force (Join-Path $PyiDist "CS2NadeSheetStudio.exe") $Bundle
    Copy-Item -Force (Join-Path $PyiDist "CS2NadeSheetOverlay.exe") $Bundle
    foreach ($f in @("VERSION", "studio.html", "README.md", "PUBLISHING.md", "nade_sheet_public_key.txt", "run.sh", "overlay.py", "overlay_win.py", "nade_config.py", "gsi.py", "updater.py", "nade_sheet_app.py", "nade_sheet_ctl", "NadeSheet.bat", "OverlayWindows.bat")) {
        if (Test-Path (Join-Path $Root $f)) { Copy-Item -Force (Join-Path $Root $f) $Bundle }
    }
    Copy-Item -Force (Join-Path $Root "data\lineups.json") (Join-Path $Bundle "data")
    if (Test-Path (Join-Path $Root "data\img")) {
        Copy-Item -Recurse -Force (Join-Path $Root "data\img") (Join-Path $Bundle "data")
    }
    if (Test-Path (Join-Path $Root "packaging")) {
        Copy-Item -Recurse -Force (Join-Path $Root "packaging") $Bundle
    }
    Copy-Item -Force (Join-Path $Root "packaging\windows\README-windows.txt") (Join-Path $Bundle "README-WINDOWS.txt")

    $Zip = Join-Path $Dist ("CS2NadeSheet-{0}-windows-x86_64-exe.zip" -f $Version)
    if (Test-Path $Zip) { Remove-Item -Force $Zip }
    Compress-Archive -Path $Bundle -DestinationPath $Zip -CompressionLevel Optimal

    Write-Host "Готово: $Bundle"
    Write-Host "Архив:  $Zip"
    Write-Host "Запускай CS2NadeSheetStudio.exe (конструктор) или CS2NadeSheetOverlay.exe (оверлей)."
} finally {
    Pop-Location
}
