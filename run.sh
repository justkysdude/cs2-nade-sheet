#!/usr/bin/env bash
# Всё приложение и управление оверлеем CS2 Nade Sheet.
#   ./run.sh                 Studio + оверлей одной командой
#   ./run.sh app [--hidden]  то же самое, явно
#   ./run.sh start           только оверлей (видимый), --hidden — скрытый
#   ./run.sh toggle | next-map | status | stop | restart
set -u

BASE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}"
SOCK="$XDG_RUNTIME_DIR/cs2-nade-sheet.sock"
PIDFILE="$XDG_RUNTIME_DIR/cs2-nade-sheet.pid"
LOG="$XDG_RUNTIME_DIR/cs2-nade-sheet.log"
PY=/usr/bin/python3
CTL="$BASE/nade_sheet_ctl"
OVERLAY="$BASE/overlay.py"

ctl_ping() {
    "$PY" "$CTL" ping >/dev/null 2>&1
}

is_running() {
    [ -S "$SOCK" ] && ctl_ping
}

start_overlay() {
    if is_running; then
        return 0
    fi
    rm -f "$SOCK"
    : > "$LOG"
    nohup "$PY" "$OVERLAY" "$@" >>"$LOG" 2>&1 &
    local pid=$!
    echo "$pid" > "$PIDFILE"
    for _ in $(seq 1 40); do
        if [ -S "$SOCK" ] && ctl_ping; then
            return 0
        fi
        if ! kill -0 "$pid" 2>/dev/null; then
            break
        fi
        sleep 0.1
    done
    echo "Оверлей не запустился. Лог: $LOG" >&2
    tail -n 25 "$LOG" >&2 || true
    return 1
}

stop_overlay() {
    local pid=""
    if [ -f "$PIDFILE" ]; then
        pid="$(cat "$PIDFILE" 2>/dev/null || true)"
    fi
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        kill "$pid" 2>/dev/null || true
        for _ in $(seq 1 25); do
            if ! kill -0 "$pid" 2>/dev/null; then
                break
            fi
            sleep 0.1
        done
        if kill -0 "$pid" 2>/dev/null; then
            kill -9 "$pid" 2>/dev/null || true
        fi
    else
        # На случай запуска без pid-файла.
        pkill -f "^${PY} ${OVERLAY}" 2>/dev/null || true
    fi
    rm -f "$PIDFILE" "$SOCK"
}

apply_restart() {
    # Перезапуск оверлея после обновления кода с сохранением видимости.
    if ! is_running; then
        return 0
    fi
    local was_visible=0 js=""
    js="$("$PY" "$CTL" --json status 2>/dev/null || true)"
    was_visible="$("$PY" -c 'import json,sys
try:
    print(1 if json.load(sys.stdin).get("visible") else 0)
except Exception:
    print(0)' <<<"$js" 2>/dev/null || echo 0)"
    stop_overlay >/dev/null
    if [ "$was_visible" = "1" ]; then
        start_overlay
    else
        start_overlay --hidden
    fi
    rc=$?
    if [ "$rc" -eq 0 ]; then
        echo "Оверлей перезапущен: $("$PY" "$CTL" status)"
    fi
    return "$rc"
}

case "${1:-app}" in
    app|"")
        shift 2>/dev/null || true
        # Единая точка входа: Studio поднимает сервер и запускает оверлей,
        # выгрузка оверлея закрывает и Studio.
        exec "$PY" "$BASE/nade_launcher.py" "$@"
        ;;
    start)
        shift
        start_overlay "$@"
        rc=$?
        if [ "$rc" -eq 0 ]; then
            echo "Оверлей запущен: $( "$PY" "$CTL" status )"
        fi
        exit "$rc"
        ;;
    stop)
        stop_overlay
        echo "Оверлей остановлен."
        ;;
    restart)
        shift
        stop_overlay
        start_overlay "$@"
        rc=$?
        if [ "$rc" -eq 0 ]; then
            echo "Оверлей перезапущен: $( "$PY" "$CTL" status )"
        fi
        exit "$rc"
        ;;
    apply-restart)
        apply_restart
        exit $?
        ;;
    studio)
        shift
        nohup "$PY" "$BASE/nade_sheet_app.py" "$@" >/dev/null 2>&1 &
        echo "CS2 Nade Sheet Studio запущена (локальный веб-интерфейс откроется в браузере)."
        ;;
    toggle)
        if is_running; then
            exec "$PY" "$CTL" toggle
        else
            start_overlay
            rc=$?
            [ "$rc" -eq 0 ] && "$PY" "$CTL" status
            exit "$rc"
        fi
        ;;
    status|ping)
        if is_running; then
            exec "$PY" "$CTL" status
        else
            echo "Оверлей не запущен."
            exit 1
        fi
        ;;
    -*)
        # Флаги самого приложения: --version, --selftest, --hidden, --no-browser…
        exec "$PY" "$BASE/nade_launcher.py" "$@"
        ;;
    *)
        # Навигационные команды: при необходимости сначала поднимаем оверлей.
        if ! is_running; then
            start_overlay >/dev/null || exit 1
        fi
        exec "$PY" "$CTL" "$@"
        ;;
esac
