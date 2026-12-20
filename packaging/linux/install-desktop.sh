#!/usr/bin/env bash
# Установка ярлыка CS2 Nade Sheet Studio в меню приложений (Linux).
# Запуск из каталога приложения: ./packaging/linux/install-desktop.sh
# Создаёт ~/.local/share/applications/cs2-nade-sheet-studio.desktop и иконку.
set -e
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
APP_DIR="$(cd "$HERE/../.." && pwd)"
LAUNCHER="$APP_DIR/cs2-nade-sheet"
[ -x "$LAUNCHER" ] || { echo "Не найден $LAUNCHER — запусти из распакованного релиза/каталога приложения." >&2; exit 1; }
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
mkdir -p "$DATA/applications" "$DATA/icons/hicolor/scalable/apps"
cp -f "$HERE/cs2-nade-sheet.svg" "$DATA/icons/hicolor/scalable/apps/cs2-nade-sheet.svg"
DESK="$DATA/applications/cs2-nade-sheet-studio.desktop"
cat > "$DESK" <<EOF
[Desktop Entry]
Type=Application
Name=CS2 Nade Sheet Studio
Comment=Конструктор оверлея-шпаргалки по раскидкам CS2
Exec=$LAUNCHER
Icon=cs2-nade-sheet
Terminal=false
Categories=Game;Utility;
StartupNotify=false
EOF
chmod +x "$DESK"
echo "Готово: $DESK"
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
fi
echo "Ярлык «CS2 Nade Sheet Studio» появится в меню приложений."
