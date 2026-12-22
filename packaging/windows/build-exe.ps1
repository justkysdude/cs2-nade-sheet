# Сборка готового Windows-пакета (PyInstaller, onedir) для CS2 Nade Sheet.
# Требует: Python 3.10+ для Windows, интернет для pip (один раз).
# Запуск из корня репозитория:
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build-exe.ps1
# Результат:
#   dist\CS2NadeSheet\CS2NadeSheet.exe          — Studio по умолчанию
#   dist\CS2NadeSheet\CS2NadeSheetStudio.exe    — Studio
#   dist\CS2NadeSheet\CS2NadeSheetOverlay.exe   — оверлей
#   dist\CS2NadeSheet\_internal\...             — общий Python/Tk runtime
#   dist\CS2NadeSheet-<версия>-windows-x86_64-exe.zip
#
# Почему onedir, а не onefile: onefile распаковывает ~40 МБ во временную папку
# при каждом старте (антивирус может растянуть это до десятков секунд), а
# onedir запускается за 1–2 секунды и надёжнее переживает обновления.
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

    python -m PyInstaller --noconfirm --clean --onedir --windowed --noupx `
        --distpath "$PyiDist" --workpath "$PyiWork" --specpath "$PyiWork" `
        --name "CS2NadeSheet" `
        --runtime-hook "$Hook" `
        --add-data "$Root\studio.html;." `
        --add-data "$Root\VERSION;." `
        --add-data "$Root\overlay.py;." `
        --add-data "$Root\overlay_win.py;." `
        --add-data "$Root\nade_config.py;." `
        --add-data "$Root\minimap.py;." `
        --add-data "$Root\nade_launcher.py;." `
        --add-data "$Root\updater.py;." `
        --add-data "$Root\nade_sheet_ctl;." `
        --add-data "$Root\run.sh;." `
        --add-data "$Root\README.md;." `
        --hidden-import overlay_win `
        --hidden-import nade_sheet_app `
        --hidden-import updater `
        --hidden-import nade_config `
        --hidden-import minimap `
        --hidden-import PIL._tkinter_finder `
        "$Root\nade_launcher.py"

    $AppDir = Join-Path $PyiDist "CS2NadeSheet"
    if (-not (Test-Path (Join-Path $AppDir "CS2NadeSheet.exe"))) {
        throw "PyInstaller не создал CS2NadeSheet.exe"
    }

    # Единый каталог: общий runtime, три имени .exe и общие данные рядом.
    if (Test-Path $Bundle) { Remove-Item -Recurse -Force $Bundle }
    Copy-Item -Recurse -Force $AppDir $Bundle
    Copy-Item -Force (Join-Path $Bundle "CS2NadeSheet.exe") (Join-Path $Bundle "CS2NadeSheetStudio.exe")
    Copy-Item -Force (Join-Path $Bundle "CS2NadeSheet.exe") (Join-Path $Bundle "CS2NadeSheetOverlay.exe")

    New-Item -ItemType Directory -Force -Path (Join-Path $Bundle "data") | Out-Null
    foreach ($f in @("VERSION", "studio.html", "README.md", "PUBLISHING.md", "nade_sheet_public_key.txt", "run.sh", "overlay.py", "overlay_win.py", "nade_config.py", "minimap.py", "nade_launcher.py", "updater.py", "nade_sheet_app.py", "nade_sheet_ctl", "NadeSheet.bat", "OverlayWindows.bat")) {
        if (Test-Path (Join-Path $Root $f)) { Copy-Item -Force (Join-Path $Root $f) $Bundle }
    }
    Copy-Item -Force (Join-Path $Root "data\lineups.json") (Join-Path $Bundle "data")
    if (Test-Path (Join-Path $Root "data\radars")) {
        Copy-Item -Recurse -Force (Join-Path $Root "data\radars") (Join-Path $Bundle "data")
    }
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
