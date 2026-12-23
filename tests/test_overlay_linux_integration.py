"""Интеграционный тест GTK-оверлея (Linux/Wayland).

Запускается только при наличии Wayland-сеанса, GTK/gi и разрешающей переменной
NADE_SHEET_GTK_TEST=1 (в CI без дисплея тест пропускается с кодом 0).
Живой оверлей пользователя не затрагивается: тест поднимает свой экземпляр
в изолированном XDG_RUNTIME_DIR и на своём сокете.
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
fails = []


def check(name, cond, extra=""):
    if cond:
        print("PASS", name)
    else:
        print("FAIL", name, extra)
        fails.append(name)


def skip(reason):
    print("SKIP:", reason)
    print("RESULT: SKIPPED")
    sys.exit(0)


if os.environ.get("NADE_SHEET_GTK_TEST") != "1":
    skip("NADE_SHEET_GTK_TEST != 1")
if os.name == "nt":
    skip("Linux/Wayland only")
xdg = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
if not (Path(xdg) / "wayland-1").exists():
    skip(f"нет Wayland-дисплея {xdg}/wayland-1")
try:
    import gi  # noqa: F401
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk  # noqa: F401
except Exception as e:  # noqa: BLE001
    skip(f"нет GTK/gi: {e}")

tmp = Path(tempfile.mkdtemp(prefix="nade-ovtest-"))
data = tmp / "data"
(data / "img").mkdir(parents=True)
shutil.copy(REPO / "data" / "lineups.json", data / "lineups.json")
SOCK = tmp / "overlay.sock"

env = os.environ.copy()
env.update({
    "NADE_SHEET_HOME": str(REPO),
    "NADE_SHEET_DATA_DIR": str(data),
    "NADE_SHEET_DATA": str(data / "lineups.json"),
    "NADE_SHEET_CONFIG": str(data / "config.json"),
    "NADE_SHEET_FAV": str(data / "favorites.json"),
    "NADE_SHEET_CUSTOM": str(data / "custom_lineups.json"),
    "NADE_SHEET_IMG": str(data / "img"),
    "NADE_SHEET_SKIP_SWAY": "1",
    "NADE_SHEET_NO_AUTOCHECK": "1",
    "NADE_TEST_SOCK": str(SOCK),
    "NADE_TEST_STATE": str(tmp / "state.json"),
})
log_path = tmp / "overlay.log"
logf = open(log_path, "w")
proc = subprocess.Popen([sys.executable, str(REPO / "tests" / "run_overlay_test_instance.py")],
                        env=env, stdout=logf, stderr=subprocess.STDOUT)


def req(payload, timeout=3.0):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(str(SOCK))
    s.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode())
    buf = b""
    while b"\n" not in buf:
        ch = s.recv(65536)
        if not ch:
            break
        buf += ch
    s.close()
    return json.loads(buf.decode().split("\n", 1)[0])


try:
    for _ in range(100):
        if SOCK.exists():
            break
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    check("overlay started and created socket", SOCK.exists())
    st = req({"cmd": "ping"})
    check("ping ok, hidden", st.get("ok") and st.get("visible") is False, str(st))
    st = req({"cmd": "show"})
    check("show -> visible", st.get("visible") is True, str(st))
    time.sleep(0.3)
    st = req({"cmd": "set_map", "arg": "inferno"})
    check("set_map inferno", st.get("map") == "inferno", str(st))
    inf_total = st.get("total", 0)
    st = req({"cmd": "open_search"})
    check("open_search active", st.get("searchActive") is True, str(st))
    st = req({"cmd": "set_query", "arg": "banana"})
    check("set_query + filter combined",
          st.get("query") == "banana" and 0 < st.get("total", 0) < inf_total,
          str((st.get("total"), inf_total)))
    st = req({"cmd": "clear_search"})
    check("clear_search keeps map and search active",
          st.get("query") == "" and st.get("map") == "inferno" and st.get("searchActive") is True, str(st))
    st = req({"cmd": "close_search"})
    check("close_search", st.get("searchActive") is False and st.get("map") == "inferno")
    st = req({"cmd": "set_page", "arg": 2})
    page_before = st.get("page")
    st = req({"cmd": "toggle_help"})
    check("toggle_help", st.get("helpOpen") is True)
    st = req({"cmd": "reload"})
    check("reload preserves map/page/help state",
          st.get("map") == "inferno" and st.get("helpOpen") is True and st.get("page") == page_before,
          str((st.get("map"), st.get("page"), page_before, st.get("helpOpen"))))
    st = req({"cmd": "close_help"})
    check("close_help", st.get("helpOpen") is False)
    st = req({"cmd": "set_mouse", "arg": "on"})
    check("mouse on", st.get("mouseMode") is True)
    st = req({"cmd": "set_mouse", "arg": "off"})
    check("mouse off", st.get("mouseMode") is False)
    st = req({"cmd": "toggle_favorite", "arg": st.get("favIds", [None])[0] if st.get("favIds") else "nope"})
    # ---- два кадра раскидки и крупный просмотр
    lineups = json.loads((data / "lineups.json").read_text(encoding="utf-8"))["lineups"]
    off = next((r for r in lineups
                if not r.get("community")
                and (REPO / "data" / "img" / f"{r['id']}_land.jpg").is_file()
                and (REPO / "data" / "img" / f"{r['id']}_stand.jpg").is_file()), None)
    check("в базе есть раскидка с двумя кадрами", off is not None)
    if off:
        for suf in ("_land.jpg", "_stand.jpg"):
            shutil.copy(REPO / "data" / "img" / f"{off['id']}{suf}",
                        data / "img" / f"{off['id']}{suf}")
        st = req({"cmd": "set_map", "arg": off["map"]})
        check("set_map для кадров", st.get("map") == off["map"], str(st)[:200])
        req({"cmd": "set_favorite", "arg": off["id"], "value": "on"})
        st = req({"cmd": "set_fav_only", "arg": "on"})
        check("только избранные: одна карточка", st.get("total") == 1, str(st)[:200])
        st = req({"cmd": "toggle_big"})
        check("toggle_big открывает крупный кадр",
              st.get("bigOpen") is True and st.get("bigId") == off["id"], str(st)[:300])
        time.sleep(0.4)
        st = req({"cmd": "next_type"})
        check("другое действие закрывает крупный кадр", st.get("bigOpen") is False, str(st)[:200])
        req({"cmd": "toggle_big"})
        st = req({"cmd": "toggle_big"})
        check("повторный toggle_big закрывает", st.get("bigOpen") is False, str(st)[:200])
        st = req({"cmd": "open_big"})
        check("open_big открывает", st.get("bigOpen") is True, str(st)[:200])
        st = req({"cmd": "close_big"})
        check("close_big закрывает", st.get("bigOpen") is False, str(st)[:200])
        req({"cmd": "set_fav_only", "arg": "off"})
        # ---- кнопка «крупно» на карточке: open_big с id конкретной раскидки
        other = next((r for r in lineups
                      if r.get("map") == off["map"] and r["id"] != off["id"]
                      and not r.get("community")), None)
        if other is not None:
            st = req({"cmd": "open_big", "arg": other["id"]})
            check("open_big с id открывает именно эту раскидку",
                  st.get("bigOpen") is True and st.get("bigId") == other["id"]
                  and isinstance(st.get("bigIndex"), int), str(st)[:300])
            st = req({"cmd": "close_big"})
            check("close_big после open_big с id", st.get("bigOpen") is False)
        # ---- листание раскидок внутри крупного кадра
        req({"cmd": "set_map", "arg": off["map"]})
        st = req({"cmd": "toggle_big"})
        first = st.get("bigId")
        count = st.get("bigCount") or 0
        check("крупный кадр знает всю выборку", st.get("bigOpen") is True and count > 1,
              str(st)[:300])
        st = req({"cmd": "next_page"})
        check("next_page листает внутри крупного кадра, не закрывая его",
              st.get("bigOpen") is True and st.get("bigId") not in (None, first)
              and st.get("bigIndex") == 1, str(st)[:300])
        st = req({"cmd": "prev_page"})
        check("prev_page возвращает прежнюю раскидку",
              st.get("bigOpen") is True and st.get("bigId") == first, str(st)[:300])
        req({"cmd": "close_big"})
    # ---- «только карточки» и размер панели
    st = req({"cmd": "toggle_focus"})
    check("toggle_focus включает «только карточки»", st.get("focusMode") is True, str(st)[:200])
    time.sleep(0.3)
    st = req({"cmd": "set_focus", "arg": "off"})
    check("set_focus off возвращает шапку", st.get("focusMode") is False, str(st)[:200])
    st = req({"cmd": "set_focus", "arg": "maybe"})
    check("set_focus с мусором — ошибка", st.get("ok") is False, str(st)[:200])
    st = req({"cmd": "resize_panel", "arg": "800x900"})
    check("resize_panel 800x900 меняет размер",
          st.get("panelWidth") == 800 and st.get("panelHeight") == 900, str(st)[:200])
    st = req({"cmd": "resize_panel", "arg": "10x10"})
    check("resize_panel держит минимум",
          st.get("panelWidth") == 420 and st.get("panelHeight") == 280, str(st)[:200])
    st = req({"cmd": "resize_panel", "arg": "мусор"})
    check("resize_panel с мусором — ошибка", st.get("ok") is False, str(st)[:200])
    st = req({"cmd": "resize_panel", "arg": "720x0"})
    check("resize_panel 720x0 — высота авто",
          st.get("panelWidth") == 720 and (st.get("panelHeight") or 0) > 900, str(st)[:200])
    cfg_now = json.loads((data / "config.json").read_text(encoding="utf-8"))
    check("размер панели сохранён в config.json",
          cfg_now["layout"].get("panel_width") == 720
          and cfg_now["layout"].get("panel_height") == 0, cfg_now["layout"])
    st = req({"cmd": "status"})
    check("status still ok", st.get("ok") is True and st.get("panelSide") in ("left", "right")
          and "gsi" not in st, str(st)[:300])
    time.sleep(0.3)
    st = req({"cmd": "hide"})
    check("hide -> hidden", st.get("visible") is False)
    st = req({"cmd": "unknown_cmd"})
    check("unknown command returns error", st.get("ok") is False and "unknown" in st.get("error", ""))
finally:
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    logf.close()

log = log_path.read_text(encoding="utf-8", errors="replace")
errs = [ln for ln in log.splitlines() if "Traceback" in ln or "Error" in ln or "error" in ln.lower()]
check("no errors in overlay log", not errs, "\n".join(errs[:5]) + "\n---\n" + log[-1500:])
print("---- overlay log tail ----")
print("\n".join(log.splitlines()[-8:]))
shutil.rmtree(tmp, ignore_errors=True)
print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
