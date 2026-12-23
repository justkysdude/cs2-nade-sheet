#!/usr/bin/env bash
# Ярлык CS2 Nade Sheet (Studio + оверлей) в меню приложений Linux.
#   ./packaging/linux/install-desktop.sh           — поставить ярлык и команду
#   ./packaging/linux/install-desktop.sh --remove  — убрать
# После установки приложение запускается одной командой: cs2-nade-sheet
set -eu
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
APP_DIR="$(cd "$HERE/../.." && pwd)"
LAUNCHER="$APP_DIR/cs2-nade-sheet"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
DESK="$DATA/applications/cs2-nade-sheet.desktop"
BIN_DIR="$HOME/.local/bin"
LINK="$BIN_DIR/cs2-nade-sheet"

refresh_menu() {
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
    fi
}

if [ "${1:-}" = "--remove" ]; then
    rm -f "$DESK" "$LINK"
    refresh_menu
    echo "Ярлык и команда cs2-nade-sheet удалены."
    exit 0
fi

[ -x "$LAUNCHER" ] || chmod +x "$LAUNCHER" 2>/dev/null || true
[ -f "$LAUNCHER" ] || { echo "Не найден $LAUNCHER — запусти из распакованного релиза." >&2; exit 1; }

mkdir -p "$DATA/applications" "$DATA/icons/hicolor/scalable/apps"
cp -f "$HERE/cs2-nade-sheet.svg" "$DATA/icons/hicolor/scalable/apps/cs2-nade-sheet.svg"

cat > "$DESK" <<EOF
[Desktop Entry]
Type=Application
Name=CS2 Nade Sheet
Comment=Оверлей-шпаргалка и конструктор раскидок CS2
Exec="$LAUNCHER"
Path=$APP_DIR
Icon=cs2-nade-sheet
Terminal=false
Categories=Game;Utility;
StartupWMClass=cs2-nade-sheet
StartupNotify=false
EOF
chmod +x "$DESK"

# Команда cs2-nade-sheet из любого терминала и из ярлыков Sway/i3.
mkdir -p "$BIN_DIR"
ln -sfn "$LAUNCHER" "$LINK"

# Старый ярлык Studio отдельным пунктом больше не нужен.
rm -f "$DATA/applications/cs2-nade-sheet-studio.desktop"

refresh_menu
echo "Готово: $DESK"
echo "Команда: cs2-nade-sheet"
case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) echo "Подсказка: добавь $BIN_DIR в PATH, чтобы команда работала без полного пути." ;;
esac
echo "Ярлык «CS2 Nade Sheet» появится в меню приложений."
