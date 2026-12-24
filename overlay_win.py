#!/usr/bin/env python3
"""CS2 Nade Sheet — оверлей для Windows (tkinter + Win32 layered click-through).

Полнофункциональная Windows-версия: прозрачная панель поверх игры, глобальные
горячие клавиши через WH_KEYBOARD_LL, click-through (WS_EX_TRANSPARENT),
режим мыши, поиск, избранное по картам, свои раскидки, панель «?».
Управляется тем же data/config.json и тем же Unix-сокетом (AF_UNIX есть в
Windows 10+), что и Studio. Запуск: pythonw overlay_win.py (или NadeSheet.bat).
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import traceback
from collections import OrderedDict
from pathlib import Path

BASE_DIR = Path(os.environ.get("NADE_SHEET_HOME") or Path(__file__).resolve().parent).resolve()
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("NADE_SHEET_HOME", str(BASE_DIR))
import minimap as mmap  # noqa: E402
import nade_config as ncfg
import updater  # noqa: E402

try:
    import tkinter as tk
    import tkinter.font as tkfont
except Exception:  # noqa: BLE001
    tk = None
    tkfont = None

try:
    from PIL import Image, ImageOps, ImageTk  # type: ignore
except Exception:  # noqa: BLE001
    Image = None
    ImageOps = None
    ImageTk = None

for _stream in (sys.stdout, sys.stderr):
    try:
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

IS_WIN = os.name == "nt"
# Шаг квантования раскладки при перетаскивании угла размера: геометрия окна
# едет плавно каждый кадр, а сотни карточек пересчитываются раз в 8 px.
RESIZE_LAYOUT_STEP = 8
if IS_WIN:
    from ctypes import wintypes
    # Приватные экземпляры WinDLL: argtypes/restype не пересекаются с другими модулями.
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
else:
    wintypes = None
    user32 = None
    kernel32 = None

# ---- Win32-константы и прототипы (64-бит-безопасные: HWND/LONG_PTR/LRESULT) ----
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
GW_HWNDPREV = 3
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
LWA_ALPHA = 0x0002
_WIN_VKS = (0x5B, 0x5C)  # VK_LWIN, VK_RWIN
# Ограничение кэша метрик карточек (id × размер панели × настройки).
CARD_CACHE_MAX = 2200

if IS_WIN:
    _GetParent = user32.GetParent
    _GetParent.argtypes = [wintypes.HWND]
    _GetParent.restype = wintypes.HWND

    _GetForegroundWindow = user32.GetForegroundWindow
    _GetForegroundWindow.argtypes = []
    _GetForegroundWindow.restype = wintypes.HWND

    _SetForegroundWindow = user32.SetForegroundWindow
    _SetForegroundWindow.argtypes = [wintypes.HWND]
    _SetForegroundWindow.restype = wintypes.BOOL

    _BringWindowToTop = user32.BringWindowToTop
    _BringWindowToTop.argtypes = [wintypes.HWND]
    _BringWindowToTop.restype = wintypes.BOOL

    _SetFocus = user32.SetFocus
    _SetFocus.argtypes = [wintypes.HWND]
    _SetFocus.restype = wintypes.HWND

    _GetWindowThreadProcessId = user32.GetWindowThreadProcessId
    _GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
    _GetWindowThreadProcessId.restype = wintypes.DWORD

    _AttachThreadInput = user32.AttachThreadInput
    _AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _AttachThreadInput.restype = wintypes.BOOL

    _GetCursorPos = user32.GetCursorPos
    _GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _GetCursorPos.restype = wintypes.BOOL

    _SetWindowPos = user32.SetWindowPos
    _SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _SetWindowPos.restype = wintypes.BOOL

    _GetWindow = user32.GetWindow
    _GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _GetWindow.restype = wintypes.HWND

    _GetAsyncKeyState = user32.GetAsyncKeyState
    _GetAsyncKeyState.argtypes = [ctypes.c_int]
    _GetAsyncKeyState.restype = ctypes.c_short

    _GetWindowLong = user32.GetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user32.GetWindowLongW
    _GetWindowLong.argtypes = [wintypes.HWND, ctypes.c_int]
    _GetWindowLong.restype = ctypes.c_ssize_t
    _SetWindowLong = user32.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user32.SetWindowLongW
    _SetWindowLong.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _SetWindowLong.restype = ctypes.c_ssize_t

    _UnhookWindowsHookEx = user32.UnhookWindowsHookEx
    _UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    _UnhookWindowsHookEx.restype = wintypes.BOOL

    _SetLayeredWindowAttributes = user32.SetLayeredWindowAttributes
    _SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD,
                                            wintypes.BYTE, wintypes.DWORD]
    _SetLayeredWindowAttributes.restype = wintypes.BOOL

    _GetWindowRect = user32.GetWindowRect
    _GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _GetWindowRect.restype = wintypes.BOOL

    _GetSystemMetrics = user32.GetSystemMetrics
    _GetSystemMetrics.argtypes = [ctypes.c_int]
    _GetSystemMetrics.restype = ctypes.c_int

    _ShowWindow = user32.ShowWindow
    _ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _ShowWindow.restype = wintypes.BOOL

    _IsWindowVisible = user32.IsWindowVisible
    _IsWindowVisible.argtypes = [wintypes.HWND]
    _IsWindowVisible.restype = wintypes.BOOL

    try:
        user32.GetDpiForSystem.restype = wintypes.UINT
    except Exception:  # noqa: BLE001
        pass
    try:
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    except Exception:  # noqa: BLE001
        pass


def _enable_dpi_awareness() -> None:
    """Включить DPI-awareness ДО создания окон Tk: чёткий текст и правильный масштаб
    на мониторах 125/150/200 % (иначе Windows растягивает окно как мыло)."""
    if not IS_WIN:
        return
    try:
        fn = user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wintypes.BOOL
        if fn(ctypes.c_void_p(-4)):  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
            return
    except Exception:  # noqa: BLE001
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:  # noqa: BLE001
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001
        pass


def _log_error(name: str, text: str) -> None:
    """Пишем ошибки в data/<name> — у .exe без консоли иначе нечего смотреть."""
    try:
        p = ncfg.DATA_DIR / name
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}]\n{text}\n")
    except Exception:  # noqa: BLE001
        pass


def _log_startup(text: str) -> None:
    """Короткий журнал запуска: помогает понять, где именно падает оверлей."""
    try:
        p = ncfg.DATA_DIR / "overlay-startup.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size > 200_000:
            p.write_text("", encoding="utf-8")
        with p.open("a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")
    except Exception:  # noqa: BLE001
        pass


def _foreground_window_info() -> str:
    """Что сейчас на переднем плане и занимает ли оно весь экран.

    Нужно для диагностики «оверлей не видно»: если игра идёт в эксклюзивном
    полноэкранном режиме, topmost-окно всё равно остаётся под ней.
    """
    if not IS_WIN:
        return ""
    try:
        hwnd = int(_GetForegroundWindow() or 0)
        if not hwnd:
            return "fg=none"
        rect = wintypes.RECT()
        if not _GetWindowRect(hwnd, ctypes.byref(rect)):
            return "fg=?"
        sw, sh = int(_GetSystemMetrics(0)), int(_GetSystemMetrics(1))
        w, h = rect.right - rect.left, rect.bottom - rect.top
        full = w >= sw and h >= sh
        return f"fg={w}x{h}{'+' if rect.left <= 0 and rect.top <= 0 else ''} screen={sw}x{sh} fullscreen={full}"
    except Exception:  # noqa: BLE001
        return "fg=?"


if not IS_WIN:
    if __name__ == "__main__" and "--version" not in sys.argv[1:]:
        print("overlay_win.py предназначен для Windows. На Linux используй overlay.py (Wayland/Sway).",
              file=sys.stderr)
    # Всё равно импортируем модуль без падения, чтобы py_compile/тесты работали.

TYPE_ORDER = ["smoke", "flash", "molotov", "he"]
TYPE_LABEL = {"smoke": "ДЫМ", "flash": "ФЛЕШ", "molotov": "МОЛОТОВ", "he": "ХЕ"}
TYPE_RU = {"all": "все", "smoke": "дым", "flash": "флеш", "molotov": "молотов", "he": "ХЕ"}
SIDE_RU = {"all": "все", "t": "T", "ct": "CT", "any": "T/CT"}
TECH_RU = {"left": "ЛКМ", "right": "ПКМ", "both": "ЛКМ+ПКМ", "left_jump": "Прыжок + ЛКМ",
           "right_jump": "Прыжок + ПКМ", "both_jump": "Прыжок + ЛКМ+ПКМ", "jump": "Прыжок"}
MOVE_RU = {"stationary": "стоя", "crouched_stationary": "стоя в приседе",
           "walking": "шагом", "crouched_walking": "шагом в приседе", "running": "бегом"}
PREC_RU = {"loose": "свободно", "precise": "точно", "very_precise": "очень точно"}
SEARCH_ALIASES = {
    "smoke": "smoke дым дымовая дымка смок", "flash": "flash флеш флешка вспышка",
    "molotov": "molotov молотов молотовка коктейль поджог",
    "he": "he хе граната осколочная фраг",
    "t": "t terrorist террор террорист атака", "ct": "ct counter-terrorist спецназ защита",
}


def search_norm(text: str) -> str:
    import re
    text = str(text or "").replace("ё", "е").replace("Ё", "Е").lower()
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def _enum_monitor_rects() -> list[dict]:
    """Список мониторов Windows в физических пикселях (рабочая область)."""
    if not IS_WIN:
        return []
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT),
                        ("rcWork", RECT), ("dwFlags", wintypes.DWORD)]

        out: list[dict] = []
        proc_t = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.POINTER(RECT), ctypes.c_void_p)

        def _cb(hmon, hdc, lprc, data):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            try:
                if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    r = mi.rcWork
                    out.append({"x": int(r.left), "y": int(r.top),
                                "w": int(r.right - r.left), "h": int(r.bottom - r.top),
                                "primary": bool(mi.dwFlags & 1)})
            except Exception:  # noqa: BLE001
                pass
            return 1

        user32.EnumDisplayMonitors(None, None, proc_t(_cb), 0)
        out.sort(key=lambda m: (m["x"], m["y"]))
        return out
    except Exception:  # noqa: BLE001
        return []


def _state_path() -> str:
    rt = os.environ.get("XDG_RUNTIME_DIR") or os.environ.get("TEMP") or os.environ.get("TMP") or "."
    return os.path.join(rt, "cs2-nade-sheet.state.json")


def _search_blob(r: dict) -> str:
    typ, side = r.get("type") or "", r.get("side") or ""
    parts = [r.get("titleFrom") or "", r.get("titleTo") or "", r.get("description") or "",
             r.get("slug") or "", r.get("author") or "", r.get("source") or "", typ,
             TYPE_RU.get(typ, ""), TYPE_LABEL.get(typ, ""), side, SIDE_RU.get(side, ""),
             TECH_RU.get(r.get("technique") or "", ""), MOVE_RU.get(r.get("movement") or "", ""),
             PREC_RU.get(r.get("precision") or "", ""), SEARCH_ALIASES.get(typ, ""),
             SEARCH_ALIASES.get(side, "")]
    return " ".join(search_norm(p) for p in parts if p)


# Подписи кадров как на сайтах-справочниках (примеры в Download): тёмная
# полоса во всю ширину кадра с акцентной линией сверху. Первый вариант полный,
# остальные короче — берётся первый, который влезает по ширине.
FRAME_CAPTION_FROM = (ncfg.FRAME_LABEL_FROM, "1 · ОТКУДА", "ОТКУДА")
FRAME_CAPTION_TO = (ncfg.FRAME_LABEL_TO, "3 · КУДА", "КУДА")
FRAME_CAPTION_AIM = (ncfg.FRAME_LABEL_AIM, "2")
FRAME_CAPTION_VIDEO = ("КАДР ИЗ ВИДЕО", "ВИДЕО")
FRAME_CAPTION_BOTH = ("ОТКУДА КИДАТЬ → КУДА ПАДАЕТ", "ОТКУДА → КУДА")
# Одиночный кадр-прицел из справочников (cs2util без обложки).
FRAME_CAPTION_AIM_VIEW = ("2 · ЦЕЛИМСЯ", "ЦЕЛИМСЯ", "ПРИЦЕЛ")


class WinOverlay:
    def __init__(self):
        self.safe_mode = "--safe" in sys.argv[1:] or os.environ.get("NADE_SHEET_SAFE") == "1"
        _enable_dpi_awareness()
        self.cfg = ncfg.load_config()
        self.root = tk.Tk()
        self.root.report_callback_exception = self._report_cb_exception
        self.root.title("CS2 Nade Sheet" + (" — безопасный режим" if self.safe_mode else ""))
        # В безопасном режиме — обычное окно с заголовком: его видно и можно
        # закрыть, даже если слоистые стили/click-through на системе не работают.
        self.root.overrideredirect(not self.safe_mode)
        try:
            self.root.attributes("-topmost", True)
        except Exception:  # noqa: BLE001
            pass
        self.root.configure(bg=self.cfg["theme"]["bg"])
        self.canvas = tk.Canvas(self.root, highlightthickness=0, bd=0, bg=self.cfg["theme"]["bg"])
        self.canvas.pack(fill="both", expand=True)
        self._card_cache: dict = {}
        self.scale = float(self.cfg["layout"]["font_scale"])
        self._init_dpi()
        self._init_fonts()
        self.visible = True
        self.mouse_mode = False
        self.search_active = False
        self.help_open = False
        self.big_open = False
        self.big_id = None
        self.big_ids: list[str] = []
        self.big_index = 0
        self._last_action = None
        self.fav_only = False
        self.images = bool(self.cfg["layout"].get("show_images", True)) and not self.safe_mode
        self.minimap = bool(self.cfg["layout"].get("show_minimap", True)) and not self.safe_mode
        # «Видео: выкл» — скрыть community-карточки, где есть только кадр из видео.
        self.hide_video = bool(self.cfg["layout"].get("hide_video_cards", False))
        # «setpos: выкл» — без строки setpos; карточки без фото убираются.
        self.hide_setpos = bool(self.cfg["layout"].get("hide_setpos", False))
        # Сообщение в подвале («setpos скопирован») — на пару секунд.
        self._toast = ""
        self._toast_job = None
        # «Только карточки»: без шапки (карта/тип/сторона/поиск) и подвала.
        self.focus_mode = bool(self.cfg["layout"].get("focus_mode", False))
        # Угол «тянуть размер»: None — не тянем.
        self._resize = None
        self._resize_render_job = None
        self._resize_geo_job = None
        self._resize_target = None
        self.query = ""
        self.page = 0
        self.hover = None
        self.hits: list[dict] = []
        self._img_cache: "OrderedDict[str, object]" = OrderedDict()
        self._img_cache_max = 32
        # Кэши измерений текста: Tk measure — самое дорогое в раскладке.
        self._ms_cache: dict = {}
        self._wrap_cache: dict = {}
        self._lh_cache: dict = {}
        self._frames_cache: dict = {}
        self._counts: dict | None = None
        self._prewarm_i = 0
        self._prewarm_sig = None
        self._pressed = set()
        self._hotkeys: list[tuple[frozenset, int, str]] = []
        self._mouse_hotkeys: list[tuple[frozenset, str, str]] = []
        self._mouse_pressed: set[str] = set()
        self._wheel_ts = 0.0
        self._cursor_on_overlay = False
        # Перетаскивание панели кнопкой «гребёнка» в шапке: None — не тащим.
        self._drag: dict | None = None
        self._drag_pos: tuple[int, int] | None = None
        self._drag_geo_job = None
        self._drag_target: tuple[int, int] | None = None
        self._quit_armed = False
        self._quit_timer = None
        self._hotkeys_q: "queue.Queue[str]" = queue.Queue()
        self._updates_q: "queue.Queue[str]" = queue.Queue()
        self.update_available = ""
        self._prev_fg = 0
        self._win_used = False
        self._last_ex = None
        self._ticks = 0
        self._ipc = None
        self._ipc_thread = None
        self.panel_side = "right"
        self._load_data()
        self._load_favorites()
        self._load_state()
        self._apply_geometry()
        self._make_entry()
        self._bind_events()
        self._install_keyboard_hook()
        self._install_mouse_hook()
        self._start_ipc()
        self.reload_config_only()
        self.render()
        # Явно показать и поднять окно: на некоторых системах overrideredirect
        # + WS_EX_NOACTIVATE оставляет окно за другими или без отрисовки.
        try:
            self.root.deiconify()
            self.root.update_idletasks()
            self.root.lift()
            if not self.root.winfo_viewable():
                # Окно создано, но не отображено (встречается при overrideredirect
                # на некоторых драйверах): повторно маппим и пишем в журнал.
                self.root.withdraw()
                self.root.update_idletasks()
                self.root.deiconify()
                self.root.update_idletasks()
                _log_startup("window was not viewable; remapped")
        except Exception:  # noqa: BLE001
            pass
        self._raise_topmost()
        self._poll_cursor()
        self._start_update_check()

    def _start_update_check(self):
        """Фоновый вопрос «есть ли новая версия» — без задержки запуска окна."""
        if os.environ.get("NADE_SHEET_NO_AUTOCHECK") == "1":
            return
        cfg = self.cfg.get("updater") or {}

        def worker():
            try:
                time.sleep(4.0)
                if not cfg.get("auto_check", True):
                    return
                chk = updater.check_for_update(
                    cfg.get("manifest_url") or ncfg.DEFAULT_MANIFEST_URL,
                    channel=cfg.get("channel") or "stable",
                    public_key=cfg.get("public_key") or ncfg.DEFAULT_PUBLIC_KEY)
                if chk.get("available"):
                    self._updates_q.put(str(chk.get("latest") or ""))
            except Exception:  # noqa: BLE001
                pass

        try:
            threading.Thread(target=worker, daemon=True, name="nade-update-check").start()
        except Exception:  # noqa: BLE001
            pass

    def _report_cb_exception(self, exc, val, tb):
        """Ошибки в Tk-колбэках — в data/overlay-error.log, а не в никуда
        (у pythonw/.exe нет консоли)."""
        try:
            _log_error("overlay-error.log", "".join(traceback.format_exception(exc, val, tb)))
        except Exception:  # noqa: BLE001
            pass

    # ----------------------------------------------------------- DPI/масштаб
    def _init_dpi(self):
        """dpi = физические пиксели / логические (96 dpi). Вся вёрстка — в логических
        пикселях, шрифты Tk масштабируются сами; canvas в конце render умножается на dpi."""
        dpi = 0
        if IS_WIN:
            # DPI монитора, на котором стоит окно (на мультимониторных системах
            # надёжнее, чем GetDpiForSystem), с откатом к системному DPI.
            try:
                fn = user32.GetDpiForWindow
                fn.argtypes = [wintypes.HWND]
                fn.restype = wintypes.UINT
                dpi = int(fn(int(self.root.winfo_id())))
            except Exception:  # noqa: BLE001
                dpi = 0
            if not dpi:
                try:
                    dpi = int(user32.GetDpiForSystem())
                except Exception:  # noqa: BLE001
                    dpi = 0
        if not dpi:
            try:
                dpi = int(round(float(self.root.winfo_fpixels("1i"))))
            except Exception:  # noqa: BLE001
                dpi = 96
        dpi = max(96, min(384, dpi))
        self.dpi = dpi / 96.0
        try:
            cur = float(self.root.winfo_fpixels("1i"))
            if abs(cur - dpi) > 3:
                # Tk не подхватил системный DPI — выставляем scaling вручную (пикселей на пункт).
                self.root.tk.call("tk", "scaling", dpi / 72.0)
        except Exception:  # noqa: BLE001
            pass

    def _ms(self, font, text) -> float:
        """font.measure в логических пикселях (с кэшем: Tk-вызов дорогой)."""
        key = (getattr(font, "name", id(font)), text)
        cache = getattr(self, "_ms_cache", None)
        if cache is None:
            cache = self._ms_cache = {}
        val = cache.get(key)
        if val is None:
            val = float(font.measure(text)) / self.dpi
            if len(cache) >= 20000:
                cache.clear()
            cache[key] = val
        return val

    def _lh(self, font) -> float:
        """Высота строки шрифта в логических пикселях (с кэшем: Tk-вызов дорогой)."""
        key = (getattr(font, "name", id(font)), self.dpi)
        cache = getattr(self, "_lh_cache", None)
        if cache is None:
            cache = self._lh_cache = {}
        val = cache.get(key)
        if val is None:
            val = float(font.metrics("linespace")) / self.dpi
            cache[key] = val
        return val

    def _elide(self, text: str, font, max_w: float) -> str:
        """Обрезать строку с «…», если она шире max_w (узкая панель)."""
        text = str(text or "")
        if max_w <= 0:
            return ""
        if self._ms(font, text) <= max_w:
            return text
        out = ""
        for ch in text:
            if self._ms(font, out + ch + "…") > max_w:
                break
            out += ch
        return (out.rstrip() + "…") if out else "…"

    # ----------------------------------------------------------- data/config
    def _init_fonts(self):
        s = self.scale
        fam = "Segoe UI"
        self.f_title = tkfont.Font(family=fam, size=max(9, int(15 * s)), weight="bold")
        self.f_sub = tkfont.Font(family=fam, size=max(7, int(9 * s)))
        self.f_chip = tkfont.Font(family=fam, size=max(7, int(9 * s)), weight="bold")
        self.f_small = tkfont.Font(family=fam, size=max(7, int(8 * s)))
        self.f_card_title = tkfont.Font(family=fam, size=max(8, int(12 * s)), weight="bold")
        self.f_meta = tkfont.Font(family=fam, size=max(7, int(9 * s)))
        self.f_mono = tkfont.Font(family="Consolas", size=max(7, int(9 * s)))
        self.f_star = tkfont.Font(family=fam, size=max(9, int(13 * s)), weight="bold")
        self.f_help = tkfont.Font(family=fam, size=max(8, int(10 * s)))
        cache = getattr(self, "_card_cache", None)
        if cache is not None:
            cache.clear()
        for name in ("_ms_cache", "_wrap_cache", "_lh_cache"):
            c = getattr(self, name, None)
            if c is not None:
                c.clear()

    def _load_data(self):
        try:
            raw = json.loads(ncfg.DATA_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            raw = {"meta": {}, "lineups": []}
        self.meta = raw.get("meta") or {}
        self.lineups = list(raw.get("lineups") or [])
        custom = ncfg.load_custom_lineups()
        ids = {r.get("id") for r in self.lineups}
        for r in custom:
            if r.get("id") and r["id"] not in ids:
                self.lineups.append(r)
        self._by_id = {r["id"]: r for r in self.lineups}
        self._blob = {r["id"]: _search_blob(r) for r in self.lineups}
        self._counts = None
        self._prewarm_i = 0
        self._prewarm_sig = None
        self._frames_cache = {}
        self._frame_sizes = {}
        self.total = len(self.lineups)
        counts = {}
        for r in self.lineups:
            counts[r["map"]] = counts.get(r["map"], 0) + 1
        names = {m["slug"]: m["name"] for m in (self.meta.get("maps") or [])}
        order = [m["slug"] for m in (self.meta.get("maps") or [])]
        idx = {s: i for i, s in enumerate(order)}
        for r in self.lineups:
            if r["map"] not in names:
                names[r["map"]] = r["map"].title()
                idx.setdefault(r["map"], 1000)
        slugs = sorted(counts, key=lambda s: (idx.get(s, 999), s))
        self.maps = [{"slug": s, "name": names.get(s, s), "count": counts[s]} for s in slugs]
        self.map_slug = slugs[0] if slugs else "mirage"
        self.gtype = "all"
        self.side = "all"
        self._start_photo_warm()

    def _start_photo_warm(self):
        """В фоне (без Tk) проверяем, какие фото есть у раскидок, и запоминаем
        размеры кадров: потом переключение карт не тратит время на stat и
        чтение заголовков JPEG."""
        try:
            if getattr(self, "_warm_thread", None) is not None and self._warm_thread.is_alive():
                return
            thread = threading.Thread(target=self._warm_photo_meta, name="nade-photo-warm",
                                      daemon=True)
            self._warm_thread = thread
            thread.start()
        except Exception:  # noqa: BLE001
            self._warm_thread = None

    def _warm_photo_meta(self):
        try:
            lineups = list(getattr(self, "lineups", ()) or ())
        except Exception:  # noqa: BLE001
            return
        for r in lineups:
            try:
                for path, _label in self._photo_files(r["id"]):
                    self._frame_size(path)
            except Exception:  # noqa: BLE001
                continue

    def _load_favorites(self):
        self.favorites = {}
        try:
            raw = json.loads(ncfg.FAV_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return
        if isinstance(raw, dict):
            for m, ids in raw.items():
                if isinstance(ids, list):
                    keep = {i for i in ids if i in self._by_id and self._by_id[i].get("map") == m}
                    if keep:
                        self.favorites[m] = keep

    def _save_favorites(self):
        try:
            ncfg.FAV_PATH.parent.mkdir(parents=True, exist_ok=True)
            ncfg.FAV_PATH.write_text(json.dumps(
                {m: sorted(v) for m, v in self.favorites.items() if v},
                ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass

    def _load_state(self):
        try:
            st = json.loads(Path(_state_path()).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return
        if st.get("map") in {m["slug"] for m in self.maps}:
            self.map_slug = st["map"]
        if st.get("type") in ("all",) + tuple(TYPE_ORDER):
            self.gtype = st["type"]
        if st.get("side") in ("all", "t", "ct"):
            self.side = st["side"]
        if "images" in st:
            self.images = bool(st["images"])
        if "minimap" in st:
            self.minimap = bool(st["minimap"])
        if "hide_video" in st:
            self.hide_video = bool(st["hide_video"])
        if "hide_setpos" in st:
            self.hide_setpos = bool(st["hide_setpos"])

    def _save_state(self):
        try:
            Path(_state_path()).write_text(json.dumps({
                "map": self.map_slug, "type": self.gtype, "side": self.side,
                "images": self.images, "minimap": self.minimap,
                "hide_video": self.hide_video,
                "hide_setpos": self.hide_setpos}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def _monitor_rect(self) -> tuple[int, int, int, int]:
        """(x, y, w, h) выбранного монитора в физических px; основной — запасной."""
        lay = self.cfg["layout"]
        mons = _enum_monitor_rects()
        rect = None
        if mons:
            try:
                want = int(lay.get("monitor", -1))
            except (TypeError, ValueError):
                want = -1
            if 0 <= want < len(mons):
                rect = mons[want]
            else:
                primary = next((m for m in mons if m.get("primary")), None)
                rect = primary or mons[0]
        if rect is not None:
            return rect["x"], rect["y"], rect["w"], rect["h"]
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def _apply_geometry(self):
        lay = self.cfg["layout"]
        d = getattr(self, "dpi", 1.0)
        margin = int(round(lay["margin"] * d))
        side = "left" if lay.get("side") == "left" else "right"
        self.panel_side = side
        ox, oy, sw, sh = self._monitor_rect()
        # Не даём панели стать шире/выше логического экрана (маленькие экраны с
        # масштабом 150–200 %): иначе футер и карточки уезжают за край.
        # Крупная карточка: панель не уже фото, иначе ползунок «Ширина фото»
        # упирается в ширину панели и ничего не меняет.
        want_w = int(lay["panel_width"])
        if int(lay["thumb_width"]) > 460:
            want_w = max(want_w, int(lay["thumb_width"]) + 76)
        self.panel_w = min(want_w, max(420, int((sw - 2 * margin) / d)))
        max_h = max(280, int((sh - 2 * margin) / d))
        try:
            want_h = int(lay.get("panel_height") or 0)
        except (TypeError, ValueError):
            want_h = 0
        self.panel_h = max_h if want_h <= 0 else max(280, min(want_h, max_h))
        pw, ph = int(round(self.panel_w * d)), int(round(self.panel_h * d))
        x = (ox + margin) if side == "left" else (ox + sw - pw - margin)
        y = oy + margin
        # Панель перетащили кнопкой «гребёнка» — ставим туда, где оставили.
        try:
            px, py = int(lay.get("pos_x", -1)), int(lay.get("pos_y", -1))
        except (TypeError, ValueError):
            px = py = -1
        if px >= 0 and py >= 0:
            x = ox + int(round(px * d))
            y = oy + int(round(py * d))
        # Не даём окну уехать за монитор: на высоком DPI/маленьком экране
        # правая панель могла получить отрицательный x и «не открыться».
        x = max(ox, min(x, ox + max(0, sw - pw)))
        y = max(oy, min(y, oy + max(0, sh - ph)))
        self.root.geometry(f"{pw}x{ph}+{x}+{y}")
        self.canvas.configure(width=pw, height=ph)
        try:
            alpha = self._alpha()
            self.root.attributes("-alpha", alpha)
        except Exception:  # noqa: BLE001
            pass
        cache = getattr(self, "_card_cache", None)
        if cache is not None:
            cache.clear()

    def _make_entry(self):
        self.query_var = tk.StringVar(value="")
        self.entry = tk.Entry(self.root, textvariable=self.query_var, relief="flat",
                              bg=self.cfg["theme"]["console_bg"], fg=self.cfg["theme"]["text"],
                              insertbackground=self.cfg["theme"]["accent"], font=self.f_sub, bd=0)
        self.entry.bind("<Return>", lambda e: self._close_search())
        self.entry.bind("<Escape>", lambda e: self._close_search())
        self.entry.bind("<Control-u>", lambda e: self._clear_query_from_entry())
        self.entry.bind("<Control-a>", lambda e: self._select_all_from_entry())
        self.query_var.trace_add("write", self._on_query_changed)

    def _clear_query_from_entry(self):
        self.query_var.set("")
        self.query = ""
        self.page = 0
        self.render()
        return "break"

    def _select_all_from_entry(self):
        try:
            self.entry.selection_range(0, "end")
            self.entry.icursor("end")
        except Exception:  # noqa: BLE001
            pass
        return "break"

    def _on_query_changed(self, *_a):
        if self.search_active:
            q = self.query_var.get()[:80]
            if q != self.query:
                self.query = q
                self.page = 0
                self.render()

    # ------------------------------------------------------------- Win32
    def _hwnd(self) -> int:
        if not IS_WIN:
            return 0
        try:
            wid = int(self.root.winfo_id())
            parent = _GetParent(wid)
            return int(parent or 0) or wid
        except Exception:  # noqa: BLE001
            return 0

    def _desired_through(self) -> bool:
        return not (self.mouse_mode or self.search_active
                    or getattr(self, "big_open", False)
                    or getattr(self, "_drag", None) is not None
                    or getattr(self, "_resize", None) is not None)

    def _set_click_through(self, through: bool):
        """WS_EX_TRANSPARENT (клики проходят в игру) + topmost. Не трогает окно,
        если набор флагов не изменился."""
        if not IS_WIN or getattr(self, "safe_mode", False):
            return
        desired = (bool(through), bool(self.search_active))
        if getattr(self, "_last_ex", None) == desired:
            return
        hwnd = self._hwnd()
        if not hwnd:
            return
        self._last_ex = desired
        try:
            ex = int(_GetWindowLong(hwnd, GWL_EXSTYLE)) & 0xFFFFFFFF
            # WS_EX_LAYERED не добавляем сами: его ставит Tk для -alpha. Если
            # layered-режим в системе недоступен, окно с этим флагом без
            # атрибутов становится невидимым — а для click-through он не нужен.
            base = ex | WS_EX_TOOLWINDOW
            base = (base & ~WS_EX_NOACTIVATE) if self.search_active else (base | WS_EX_NOACTIVATE)
            ex = (base | WS_EX_TRANSPARENT) if through else (base & ~WS_EX_TRANSPARENT)
            _SetWindowLong(hwnd, GWL_EXSTYLE, ex)
            # Если окно всё-таки слоистое (Tk -alpha), подстрахуем атрибуты:
            # после ручного SetWindowLong они иногда сбрасываются.
            if base & WS_EX_LAYERED:
                try:
                    alpha = int(round(255 * self._alpha()))
                    _SetLayeredWindowAttributes(hwnd, 0, alpha, LWA_ALPHA)
                except Exception:  # noqa: BLE001
                    pass
            _SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        except Exception:  # noqa: BLE001
            pass

    def _update_click_through(self):
        self._set_click_through(self._desired_through())

    def _raise_topmost(self):
        if not IS_WIN or not self.visible:
            return
        hwnd = self._hwnd()
        if not hwnd:
            return
        try:
            # Если над панелью нет ни одного окна, панель уже сверху и трогать
            # Z-порядок незачем: SetWindowPos на каждый такт заставляет DWM
            # перекомпоновывать экран поверх игры — это и давало микро-фризы.
            get_win = globals().get("_GetWindow")
            if get_win is not None and not get_win(hwnd, GW_HWNDPREV):
                return
            _SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        except Exception:  # noqa: BLE001
            pass

    def _window_visible(self) -> bool:
        if not IS_WIN:
            return False
        try:
            hwnd = self._hwnd()
            return bool(hwnd and _IsWindowVisible(hwnd))
        except Exception:  # noqa: BLE001
            return False

    def _native_show(self) -> bool:
        """Показать окно нативно, без активации и без Tk withdraw/deiconify.

        Tk на Windows ненадёжно возвращает на экран окно с overrideredirect
        после wm withdraw + wm deiconify (оверлей «скрывается, но не
        открывается» по бинду). ShowWindow(SW_SHOWNOACTIVATE) + SetWindowPos
        показывают его всегда и не забирают фокус у игры.
        """
        if not IS_WIN:
            return False
        hwnd = self._hwnd()
        if not hwnd:
            return False
        try:
            _ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            _SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                          SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
            # Страховка от «слоистого окна без атрибутов»: если после
            # скрытия/показа Tk потерял -alpha, окно было бы полностью
            # невидимым. Выставляем прозрачность заново.
            try:
                if int(_GetWindowLong(hwnd, GWL_EXSTYLE)) & WS_EX_LAYERED:
                    alpha = int(round(255 * self._alpha()))
                    _SetLayeredWindowAttributes(hwnd, 0, alpha, LWA_ALPHA)
            except Exception:  # noqa: BLE001
                pass
            return bool(_IsWindowVisible(hwnd))
        except Exception:  # noqa: BLE001
            return False

    def _alpha(self) -> float:
        lay = self.cfg.get("layout") or {}
        if getattr(self, "safe_mode", False):
            return 1.0
        try:
            return max(0.55, min(1.0, float(lay.get("opacity", 0.88)) + 0.05))
        except (TypeError, ValueError):
            return 0.93

    def _native_hide(self) -> bool:
        if not IS_WIN:
            return False
        hwnd = self._hwnd()
        if not hwnd:
            return False
        try:
            _ShowWindow(hwnd, SW_HIDE)
            return True
        except Exception:  # noqa: BLE001
            return False

    def _cursor_logical(self):
        """Позиция курсора в логических координатах окна (или None)."""
        if not IS_WIN:
            return None
        pt = wintypes.POINT()
        if not _GetCursorPos(ctypes.byref(pt)):
            return None
        try:
            ox, oy = self.root.winfo_rootx(), self.root.winfo_rooty()
        except Exception:  # noqa: BLE001
            return None
        return ((pt.x - ox) / self.dpi, (pt.y - oy) / self.dpi)

    def _poll_cursor(self):
        """В обычном режиме окно прозрачно для мыши везде, КРОМЕ интерактивных
        элементов (чипы, звёзды, поиск, кнопки): тогда клики по ним работают без
        включения режима мыши, а остальные клики уходят в игру. Заодно hover и
        периодический topmost."""
        # Действия из хука клавиатуры (другой поток) применяем только здесь,
        # в Tk-потоке: колбэк хука не вызывает Tk и возвращается мгновенно.
        q = getattr(self, "_hotkeys_q", None)
        if q is not None:
            while True:
                try:
                    item = q.get_nowait()
                except queue.Empty:
                    break
                except Exception:  # noqa: BLE001
                    break
                aid, ts = (item if isinstance(item, tuple) else (item, None))
                try:
                    self._do_action(aid)
                except Exception:  # noqa: BLE001
                    _log_error("overlay-error.log", traceback.format_exc())
                finally:
                    if ts is not None:
                        self._note_action_latency(aid, (time.perf_counter() - ts) * 1000.0)
        uq = getattr(self, "_updates_q", None)
        if uq is not None:
            while True:
                try:
                    ver = uq.get_nowait()
                except queue.Empty:
                    break
                except Exception:  # noqa: BLE001
                    break
                self.update_available = str(ver or "")
                try:
                    self.render()
                except Exception:  # noqa: BLE001
                    _log_error("overlay-error.log", traceback.format_exc())
        try:
            if IS_WIN and self.visible:
                self._ticks += 1
                if not self.mouse_mode and not self.search_active and not getattr(
                        self, "big_open", False) and getattr(self, "_drag", None) is None:
                    pos = self._cursor_logical()
                    rec = self._hit_at(pos[0], pos[1]) if pos else None
                    # Запоминаем для хука мыши: клик по кнопке интерфейса — это
                    # клик по оверлею, а не срабатывание мышиного бинда.
                    self._cursor_on_overlay = rec is not None
                    self._set_click_through(rec is None)
                    self._set_hover(rec["key"] if rec else None)
                else:
                    self._cursor_on_overlay = True
                if self._ticks % 150 == 0:
                    # Раз в ~3 с проверяем Z-порядок: лишние SetWindowPos
                    # поверх игры не нужны, если панель и так сверху.
                    self._raise_topmost()
        except Exception:  # noqa: BLE001
            pass
        finally:
            try:
                # 20 мс: действие из хука применяется почти мгновенно.
                self.root.after(20, self._poll_cursor)
            except Exception:  # noqa: BLE001
                pass

    def _activate_for_search(self):
        """Временно сделать окно активным, чтобы поле поиска реально получало ввод
        (WS_EX_NOACTIVATE снимается в _set_click_through, здесь — передний план)."""
        try:
            hwnd = self._hwnd()
            if not hwnd:
                return
            fg = _GetForegroundWindow()
            tid_fg = int(_GetWindowThreadProcessId(fg, None)) if fg else 0
            tid_me = int(kernel32.GetCurrentThreadId())
            attached = False
            if tid_fg and tid_fg != tid_me:
                attached = bool(_AttachThreadInput(tid_me, tid_fg, True))
            try:
                _BringWindowToTop(hwnd)
                _SetForegroundWindow(hwnd)
                _SetFocus(hwnd)
            finally:
                if attached:
                    _AttachThreadInput(tid_me, tid_fg, False)
        except Exception:  # noqa: BLE001
            pass

    def _install_keyboard_hook(self):
        if not IS_WIN or getattr(self, "safe_mode", False):
            return
        HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.c_void_p)]

        user32.SetWindowsHookExW.restype = ctypes.c_void_p
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        kernel32.GetModuleHandleW.restype = ctypes.c_void_p
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

        def proc(nCode, wParam, lParam):
            if nCode == 0:
                try:
                    kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    vk = int(kb.vkCode)
                    if wParam in (0x100, 0x104):
                        if vk in _WIN_VKS:
                            self._win_used = False
                        if vk not in self._pressed:
                            self._pressed.add(vk)
                            m = self._match_hotkey(vk)
                            if m:
                                aid, has_super = m
                                if has_super:
                                    # Комбинация Win+…: чтобы Windows не открыла «Пуск»
                                    # на отпускании Win, проглотим и его key-up.
                                    self._win_used = True
                                # Никаких вызовов Tk из хука: колбэк работает в
                                # отдельном потоке и обязан возвращаться мгновенно,
                                # иначе Windows по LowLevelHooksTimeout молча снимает
                                # хук и бинды перестают работать («скрылось и больше
                                # не открывается»). Действие забирает Tk-поток.
                                self._hotkeys_q.put((aid, time.perf_counter()))
                                return 1
                    elif wParam in (0x101, 0x105):
                        self._pressed.discard(vk)
                        if vk in _WIN_VKS and self._win_used:
                            self._win_used = False
                            return 1
                except Exception:  # noqa: BLE001
                    pass
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        self._hook_proc = HOOKPROC(proc)
        self._hook = user32.SetWindowsHookExW(13, self._hook_proc, kernel32.GetModuleHandleW(None), 0)
        if not self._hook:
            _log_error("overlay-error.log", f"SetWindowsHookExW failed: {ctypes.get_last_error()}")

    def _current_mods(self) -> frozenset | None:
        """Модификаторы, зажатые сейчас (из Tk- или из хук-потока)."""
        mods = set()
        try:
            if _GetAsyncKeyState(0x5B) < 0 or _GetAsyncKeyState(0x5C) < 0:
                mods.add("Super")
            if _GetAsyncKeyState(0x11) < 0:
                mods.add("Ctrl")
            if _GetAsyncKeyState(0x12) < 0:
                mods.add("Alt")
            if _GetAsyncKeyState(0x10) < 0:
                mods.add("Shift")
        except Exception:  # noqa: BLE001
            return None
        return frozenset(mods)

    def _match_hotkey(self, vk: int):
        fm = self._current_mods()
        if fm is None:
            return None
        for m, code, aid in self._hotkeys:
            if code == vk and m == fm:
                return aid, ("Super" in m)
        return None

    def _match_mouse(self, token: str):
        fm = self._current_mods()
        if fm is None:
            return None
        for m, name, aid in self._mouse_hotkeys:
            if name == token and m == fm:
                return aid, ("Super" in m)
        return None

    # wParam низкоуровневого хука мыши → кнопка бинда.
    _MOUSE_DOWN = {0x0201: "MouseLeft", 0x0204: "MouseRight", 0x0207: "MouseMiddle"}
    _MOUSE_UP = {0x0202: "MouseLeft", 0x0205: "MouseRight", 0x0208: "MouseMiddle"}
    _WM_XBUTTON_DOWN = 0x020B
    _WM_XBUTTON_UP = 0x020C
    _WM_MOUSEWHEEL = 0x020A

    def _mouse_token(self, wparam: int, mouse_data: int) -> str | None:
        """Кнопка мыши для события хука (MBUTTON/XBUTTON/колесо)."""
        if wparam in self._MOUSE_DOWN:
            return self._MOUSE_DOWN[wparam]
        if wparam == self._WM_XBUTTON_DOWN:
            hi = (int(mouse_data) >> 16) & 0xFFFF
            return {1: "Mouse4", 2: "Mouse5"}.get(hi)
        if wparam == self._WM_MOUSEWHEEL:
            delta = ctypes.c_short((int(mouse_data) >> 16) & 0xFFFF).value
            if delta > 0:
                return "WheelUp"
            if delta < 0:
                return "WheelDown"
        return None

    def _on_mouse_event(self, wparam: int, mouse_data: int) -> str | None:
        """Обработать событие мыши из хука. Возвращает действие, если сработал бинд."""
        wparam = int(wparam)
        if wparam in self._MOUSE_UP:
            self._mouse_pressed.discard(self._MOUSE_UP[wparam])
            return None
        if wparam == self._WM_XBUTTON_UP:
            hi = (int(mouse_data) >> 16) & 0xFFFF
            if hi == 1:
                self._mouse_pressed.discard("Mouse4")
            elif hi == 2:
                self._mouse_pressed.discard("Mouse5")
            return None
        token = self._mouse_token(wparam, mouse_data)
        if not token:
            return None
        # Клик по самому оверлею остаётся кликом по интерфейсу, а не биндом.
        if self.visible and getattr(self, "_cursor_on_overlay", False):
            return None
        now = time.monotonic()
        if token in ("WheelUp", "WheelDown"):
            # Колесо приходит серией — не даём одному «щелчку» сработать много раз.
            if now - self._wheel_ts < 0.08:
                return None
            self._wheel_ts = now
        else:
            if token in self._mouse_pressed:
                return None
            self._mouse_pressed.add(token)
        m = self._match_mouse(token)
        if not m:
            return None
        aid, has_super = m
        if has_super:
            self._win_used = True
        return aid

    def _install_mouse_hook(self):
        """Низкоуровневый хук мыши (WH_MOUSE_LL): бинды на кнопки мыши.

        События никогда не проглатываются — игра продолжает получать клики и
        колесо, а бинд просто срабатывает вместе с ними.
        """
        if not IS_WIN or getattr(self, "safe_mode", False):
            return
        HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        class MSLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.c_void_p)]

        user32.SetWindowsHookExW.restype = ctypes.c_void_p
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        kernel32.GetModuleHandleW.restype = ctypes.c_void_p
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

        def proc(nCode, wParam, lParam):
            if nCode == 0:
                try:
                    ms = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    aid = self._on_mouse_event(int(wParam), int(ms.mouseData))
                    if aid:
                        # Как и у клавиатуры: из хука только очередь, Tk-вызовы
                        # делает главный поток (иначе Windows снимает хук).
                        self._hotkeys_q.put((aid, time.perf_counter()))
                except Exception:  # noqa: BLE001
                    pass
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        self._mouse_hook_proc = HOOKPROC(proc)  # держим ссылку, иначе GC снимет хук
        self._mouse_hook = user32.SetWindowsHookExW(14, self._mouse_hook_proc,
                                                    kernel32.GetModuleHandleW(None), 0)
        if not self._mouse_hook:
            _log_error("overlay-error.log",
                       f"SetWindowsHookExW(WH_MOUSE_LL) failed: {ctypes.get_last_error()}")

    @staticmethod
    def _vk_for_key(key: str) -> int | None:
        k = key.upper()
        # Только латиница/цифры: ord('Ф') дал бы бессмысленный VK; не-ASCII буквы
        # не привязаны к физической клавише.
        if len(k) == 1 and (("A" <= k <= "Z") or ("0" <= k <= "9")):
            return ord(k)
        if k.startswith("F") and k[1:].isdigit() and 1 <= int(k[1:]) <= 24:
            return 0x70 + int(k[1:]) - 1
        table = {"SPACE": 0x20, "TAB": 0x09, "RETURN": 0x0D, "ENTER": 0x0D, "ESCAPE": 0x1B,
                 "ESC": 0x1B, "BACKSPACE": 0x08, "DELETE": 0x2E, "INSERT": 0x2D,
                 "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27, "HOME": 0x24,
                 "END": 0x23, "PAGE_UP": 0x21, "PAGE_DOWN": 0x22, "MINUS": 0xBD,
                 "EQUAL": 0xBB, "COMMA": 0xBC, "PERIOD": 0xBE, "SLASH": 0xBF,
                 "BACKSLASH": 0xDC, "PRINT": 0x2C, "SEMICOLON": 0xBA, "APOSTROPHE": 0xDE,
                 "GRAVE": 0xC0, "BRACKET_LEFT": 0xDB, "BRACKET_RIGHT": 0xDD,
                 "BRACKETLEFT": 0xDB, "BRACKETRIGHT": 0xDD, "PLUS": 0xBB,
                 "MENU": 0x5D, "APPS": 0x5D, "PAUSE": 0x13, "BREAK": 0x13,
                 "NUM_LOCK": 0x90, "NUMLOCK": 0x90, "CAPS_LOCK": 0x14, "CAPSLOCK": 0x14,
                 "SCROLL_LOCK": 0x91, "SCROLLLOCK": 0x91,
                 # Цифровой блок: у Windows это отдельные VK 0x60–0x6F, а не
                 # верхний ряд цифр. KP_Enter — тот же VK_RETURN, что и Enter.
                 "KP_ENTER": 0x0D, "KP_RETURN": 0x0D,
                 "KP_MULTIPLY": 0x6A, "KP_ADD": 0x6B, "KP_SEPARATOR": 0x6C,
                 "KP_SUBTRACT": 0x6D, "KP_DECIMAL": 0x6E, "KP_DIVIDE": 0x6F,
                 "KP_BEGIN": 0x0C, "CLEAR": 0x0C,
                 "KP_HOME": 0x24, "KP_END": 0x23, "KP_PRIOR": 0x21,
                 "KP_NEXT": 0x22, "KP_INSERT": 0x2D, "KP_DELETE": 0x2E,
                 # «=» на цифровом блоке Windows отдаёт как NEC '=' (0x92).
                 "KP_EQUAL": 0x92, "OEM_NEC_EQUAL": 0x92}
        for _i in range(10):
            table[f"KP_{_i}"] = 0x60 + _i
        if k in table:
            return table[k]
        if len(key) == 1 and IS_WIN:
            # Пунктуация и прочие одиночные символы — через раскладку Windows.
            try:
                fn = user32.VkKeyScanW
                fn.argtypes = [ctypes.c_wchar]
                fn.restype = ctypes.c_short
                scan = int(fn(key))
                vk = scan & 0xFF
                if vk not in (0, 0xFF):
                    return vk
            except Exception:  # noqa: BLE001
                pass
        return None

    def _build_hotkeys(self):
        out = []
        mouse = []
        kb, errors = ncfg.validate_keybinds(self.cfg["keybinds"])
        for a in ncfg.ACTIONS:
            b = kb.get(a["id"]) or a["default"]
            parts = b.split("+")
            mods = frozenset(p for p in parts[:-1] if p in ("Super", "Ctrl", "Alt", "Shift"))
            token = ncfg.mouse_button(b)
            if token:
                mouse.append((mods, token, a["id"]))
                continue
            vk = self._vk_for_key(parts[-1])
            if vk:
                out.append((mods, vk, a["id"]))
        self._hotkeys = out
        self._mouse_hotkeys = mouse

    # ------------------------------------------------------------------ IPC
    def _start_ipc(self):
        path = str(ncfg.overlay_socket_path())
        try:
            if os.path.exists(path):
                os.unlink(path)
        except OSError:
            pass
        try:
            if ncfg.ipc_uses_tcp():
                srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                except OSError:
                    pass
                srv.bind(("127.0.0.1", 0))
                port = srv.getsockname()[1]
                srv.listen(8)
                srv.settimeout(0.4)
                Path(path).write_text(str(port), encoding="ascii")
            else:
                srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                srv.bind(path)
                srv.listen(8)
                srv.settimeout(0.4)
        except Exception:  # noqa: BLE001
            self._ipc = None
            return
        self._ipc = srv

        def serve():
            while self._ipc is not None:
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:
                    conn.settimeout(1.0)
                    data = b""
                    while b"\n" not in data and len(data) < 65536:
                        ch = conn.recv(4096)
                        if not ch:
                            break
                        data += ch
                    try:
                        req = json.loads(data.decode("utf-8") or "{}")
                    except Exception as e:  # noqa: BLE001
                        resp = {"ok": False, "error": f"bad json: {e}"}
                    else:
                        resp = self._ipc_request(req)
                    conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
                except Exception as e:  # noqa: BLE001
                    try:
                        conn.sendall((json.dumps({"ok": False, "error": str(e)}) + "\n").encode("utf-8"))
                    except Exception:  # noqa: BLE001
                        pass
                finally:
                    try:
                        conn.close()
                    except Exception:  # noqa: BLE001
                        pass
            try:
                srv.close()
            except Exception:  # noqa: BLE001
                pass
            try:
                os.unlink(path)
            except OSError:
                pass
        self._ipc_thread = threading.Thread(target=serve, daemon=True, name="nade-win-ipc")
        self._ipc_thread.start()

    def _ipc_request(self, req: dict) -> dict:
        done = threading.Event()
        box = {}

        def work():
            try:
                box["resp"] = self.handle_command(req if isinstance(req, dict) else {})
            except Exception as e:  # noqa: BLE001
                box["resp"] = {"ok": False, "error": str(e)}
            finally:
                done.set()
        try:
            self.root.after(0, work)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}
        if not done.wait(2.0):
            return {"ok": False, "error": "timeout"}
        return box.get("resp", {"ok": False, "error": "no response"})

    # ------------------------------------------------------------ filtering
    def _fav_ids(self):
        return self.favorites.get(self.map_slug, set())

    def _build_counts(self) -> dict:
        """Счётчики для чипов одним проходом: раньше каждый чип перебирал всю базу."""
        table: dict = {}
        for r in self.lineups:
            m = r.get("map") or ""
            t = r.get("type") or ""
            sides = ["all"]
            if r.get("side") in ("t", "ct"):
                sides.append(r["side"])
            elif r.get("side") == "any":
                sides += ["t", "ct"]
            for sd in sides:
                for tp in ("all", t):
                    key = (m, sd, tp)
                    table[key] = table.get(key, 0) + 1
        return table

    def _count(self, map_slug=None, side="all", typ="all"):
        if getattr(self, "_counts", None) is None:
            self._counts = self._build_counts()
        return int(self._counts.get((map_slug or self.map_slug, side or "all", typ or "all"), 0))

    def _filtered(self):
        toks = [t for t in search_norm(self.query).split() if t]
        favs = self._fav_ids() if self.fav_only else None
        out = []
        for r in self.lineups:
            if r["map"] != self.map_slug:
                continue
            if self.gtype != "all" and r["type"] != self.gtype:
                continue
            if self.side != "all" and r["side"] not in (self.side, "any"):
                continue
            if favs is not None and r["id"] not in favs:
                continue
            if self.hide_video and ncfg.lineup_is_video_preview(r):
                continue
            if self.hide_setpos and ncfg.lineup_is_setpos_only(
                    r, bool(self._photo_files(r["id"]))):
                # Без setpos от такой карточки ничего не остаётся.
                continue
            if toks and not all(t in self._blob.get(r["id"], "") for t in toks):
                continue
            out.append(r)
        return out

    def _validate(self):
        for m, ids in list(self.favorites.items()):
            keep = {i for i in ids if i in self._by_id and self._by_id[i].get("map") == m}
            if keep:
                self.favorites[m] = keep
            else:
                self.favorites.pop(m, None)
        slugs = [m["slug"] for m in self.maps]
        if self.map_slug not in slugs:
            self.map_slug = slugs[0] if slugs else ""
        if self.side not in ("all", "t", "ct"):
            self.side = "all"
        if self.gtype not in ("all",) + tuple(TYPE_ORDER):
            self.gtype = "all"
        if self.gtype != "all" and self._count(self.map_slug, self.side, self.gtype) == 0:
            self.gtype = "all"

    def _kb(self, aid):
        return self.cfg["keybinds"].get(aid, ncfg.DEFAULT_BINDS.get(aid, ""))

    def _kb_short(self, aid):
        # На Windows подсказки должны показывать «Win+F1», а не «F1» (как в Sway).
        raw = self._kb(aid)
        cache = getattr(self, "_kb_short_cache", None)
        if cache is None:
            cache = self._kb_short_cache = {}
        got = cache.get(raw)
        if got is not None:
            return got
        b = ncfg.normalize_binding(raw) or raw
        b = b.replace("Super+", "Win+")
        token = ncfg.mouse_button(b)
        if token:
            parts = b.split("+")
            parts[-1] = ncfg.MOUSE_LABEL.get(token, token)
            b = "+".join(parts)
        cache[raw] = b
        return b

    def _draw_toast(self):
        """Плашка подтверждения (например, «setpos скопирован») справа под шапкой."""
        if not getattr(self, "_toast", ""):
            return
        rect = getattr(self, "_toast_rect", None) or (PAD, self._cards_top + 4.0,
                                                      self.panel_w - 2 * PAD, 22.0)
        th = self._theme()
        tw = self._ms(self.f_small, self._toast) + 20.0
        bw = min(rect[2], tw)
        x = rect[0] + rect[2] - bw
        y = rect[1]
        self._round_rect(x, y, bw, 22, 11, fill=th["card_bg"], outline=th["accent"], width=1)
        self._text(x + bw - 10, y + 11, self._toast, self.f_small, th["accent"], anchor="e")

    # ------------------------------------------------------- copy / toast
    def _copy_target(self):
        """Раскидка для копирования setpos: открытая крупно или первая на странице."""
        if self.big_open and self.big_id:
            r = self._by_id.get(self.big_id)
            if r is not None and ncfg.lineup_console(r):
                return r
        pages = getattr(self, "_pages", None) or []
        page = pages[self.page] if 0 <= self.page < len(pages) else []
        for r in page:
            if ncfg.lineup_console(r):
                return r
        return None

    def _copy_setpos(self, rid=None):
        """Положить setpos раскидки в буфер обмена и показать подсказку."""
        r = self._by_id.get(str(rid)) if rid not in (None, "") else self._copy_target()
        txt = ncfg.lineup_console(r)
        if not txt:
            return None
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(txt)
            self.root.update_idletasks()
        except Exception:  # noqa: BLE001
            _log_error("overlay-error.log", traceback.format_exc())
            return None
        self._show_toast("setpos скопирован в буфер обмена")
        return txt

    def _show_toast(self, text, ms=1800):
        """Короткое сообщение в подвале панели («setpos скопирован»)."""
        self._toast = str(text or "")
        try:
            if self._toast_job is not None:
                self.root.after_cancel(self._toast_job)
        except Exception:  # noqa: BLE001
            pass
        try:
            self._toast_job = self.root.after(int(ms), self._clear_toast)
        except Exception:  # noqa: BLE001
            self._toast_job = None

    def _clear_toast(self):
        self._toast_job = None
        if not self._toast:
            return
        self._toast = ""
        if self.visible and not getattr(self, "big_open", False):
            self.render()

    # ----------------------------------------------------------- commands
    def status(self):
        self._validate()
        flt = self._filtered()
        pages = self._paginate(flt) if not self.help_open else [[]]
        nm = next((m["name"] for m in self.maps if m["slug"] == self.map_slug), self.map_slug)
        return {"ok": True, "visible": self.visible, "map": self.map_slug, "mapName": nm,
                "type": self.gtype, "side": self.side,
                "page": (self.page + 1) if pages else 0, "pages": max(1, len(pages)),
                "total": len(flt), "onPage": len(pages[self.page]) if pages and self.page < len(pages) else 0,
                "images": self.images, "minimap": self.minimap, "mouseMode": self.mouse_mode,
                "hideVideo": self.hide_video, "hideSetpos": self.hide_setpos,
                "focusMode": self.focus_mode,
                "panelWidth": self.panel_w, "panelHeight": self.panel_h,
                "favOnly": self.fav_only, "favCount": len(self._fav_ids()),
                "favIds": sorted(self._fav_ids()), "query": self.query,
                "searchActive": self.search_active, "helpOpen": self.help_open,
                "bigOpen": self.big_open, "bigId": self.big_id,
                "bigIndex": self.big_index if self.big_open else None,
                "bigCount": len(self.big_ids) if self.big_open else None,
                "lastActionMs": (self._last_action or {}).get("ms"),
                "lastAction": (self._last_action or {}).get("aid"),
                "panelSide": "left" if self.cfg["layout"].get("side") == "left" else "right",
                "version": ncfg.APP_VERSION,
                "customCount": sum(1 for r in self.lineups if r.get("custom")),
                "lineupsTotal": self.total, "maps": [m["slug"] for m in self.maps],
                "platform": "windows" if IS_WIN else "linux"}

    def handle_command(self, req: dict) -> dict:
        cmd = str(req.get("cmd") or "").strip()
        arg = req.get("arg")
        if self.search_active and cmd not in ("status", "ping", "open_search", "close_search",
                                               "toggle_search", "set_query", "clear_search",
                                               "set_favorite"):
            self._close_search(render=False)
        if self.help_open and cmd not in ("status", "ping", "toggle_help", "open_help",
                                           "close_help", "set_help", "open_studio",
                                           "reload", "hide", "toggle", "quit"):
            self.help_open = False
        if cmd in ("status", "ping"):
            return self.status()
        if getattr(self, "big_open", False) and cmd not in ("status", "ping", "toggle_big", "open_big",
                                          "close_big", "toggle", "hide", "quit",
                                          "reload", "open_studio",
                                          "next_page", "prev_page", "copy_setpos"):
            # Любое другое действие закрывает крупный кадр и применяется как обычно.
            self.big_open = False
            self.big_id = None
            self.big_ids = []
            self.big_index = 0
        if getattr(self, "big_open", False) and cmd in ("next_page", "prev_page"):
            # Внутри крупного кадра страницы листают раскидки, а не страницы.
            self._big_step(1 if cmd == "next_page" else -1)
            return self.status()
        if cmd == "quit":
            return self._quit_command(arg)
        if cmd == "reload":
            self.reload_all()
            return self.status()
        if cmd == "open_studio":
            ok, info = ncfg.open_studio()
            if not ok:
                return {"ok": False, "error": f"не удалось открыть Studio: {info}"}
            self.render()
            return self.status()
        if cmd in ("toggle_help", "open_help", "close_help", "set_help"):
            if cmd == "toggle_help":
                self.help_open = not self.help_open
            elif cmd == "open_help":
                self.help_open = True
            elif cmd == "close_help":
                self.help_open = False
            else:
                self.help_open = str(arg or "").lower() in ("on", "1", "true", "yes", "вкл")
            if self.help_open and not self.visible:
                self._show()
            self.render()
            return self.status()
        if cmd == "toggle":
            if self.visible:
                self.hide()
            else:
                self._show()
            return self.status()
        if cmd == "show":
            self._show()
            return self.status()
        if cmd == "hide":
            self.hide()
            return self.status()
        if cmd == "next_map":
            self._step_map(1)
        elif cmd == "prev_map":
            self._step_map(-1)
        elif cmd == "set_map":
            if arg not in {m["slug"] for m in self.maps}:
                return {"ok": False, "error": f"unknown map: {arg}"}
            self.map_slug = str(arg)
            self._after_map_change()
        elif cmd == "next_type":
            self._step_type(1)
        elif cmd == "prev_type":
            self._step_type(-1)
        elif cmd == "set_type":
            if arg not in ("all",) + tuple(TYPE_ORDER):
                return {"ok": False, "error": f"unknown type: {arg}"}
            self.gtype = str(arg)
            self.page = 0
        elif cmd == "next_side":
            self._step_side(1)
        elif cmd == "set_side":
            if arg not in ("all", "t", "ct"):
                return {"ok": False, "error": "bad side"}
            self.side = str(arg)
            if self.gtype != "all" and self._count(self.map_slug, self.side, self.gtype) == 0:
                self.gtype = "all"
            self.page = 0
        elif cmd == "next_page":
            self._step_page(1)
        elif cmd == "prev_page":
            self._step_page(-1)
        elif cmd == "set_page":
            try:
                p = int(arg)
            except Exception:  # noqa: BLE001
                return {"ok": False, "error": "set_page expects int"}
            self.page = max(0, p - 1)
            self._validate()
            self.page = min(self.page, max(0, self._pages_count() - 1))
        elif cmd in ("open_search", "toggle_search"):
            self.help_open = False
            if cmd == "toggle_search" and self.search_active:
                self._close_search()
                return self.status()
            if not self.visible:
                self._show()
            self._open_search()
            return self.status()
        elif cmd == "close_search":
            self._close_search()
            return self.status()
        elif cmd == "set_query":
            self.query = str(arg or "")[:80]
            if self.search_active:
                self.query_var.set(self.query)
            self.page = 0
        elif cmd == "clear_search":
            self.query = ""
            if self.search_active:
                self.query_var.set("")
            self.page = 0
        elif cmd == "toggle_fav_only":
            self.fav_only = not self.fav_only
            self.page = 0
        elif cmd == "set_fav_only":
            val = str(arg or "").lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.fav_only = True
            elif val in ("off", "0", "false", "no", "выкл"):
                self.fav_only = False
            else:
                return {"ok": False, "error": "set_fav_only expects on|off"}
            self.page = 0
        elif cmd in ("toggle_favorite", "set_favorite"):
            rid = str(arg or "").strip()
            r = self._by_id.get(rid)
            if r is None:
                return {"ok": False, "error": f"unknown lineup id: {rid}"}
            favs = self.favorites.setdefault(r["map"], set())
            if cmd == "set_favorite":
                rv = req.get("value")
                if isinstance(rv, str):
                    rv = rv.strip().lower() in ("on", "1", "true", "yes", "вкл")
                else:
                    rv = bool(rv)
                (favs.add if rv else favs.discard)(rid)
            elif rid in favs:
                favs.discard(rid)
            else:
                favs.add(rid)
            if not favs:
                self.favorites.pop(r["map"], None)
            self._save_favorites()
        elif cmd in ("toggle_big", "open_big", "close_big"):
            if cmd == "toggle_big":
                if self.big_open:
                    self.big_open = False
                    self.big_id = None
                    self.big_ids = []
                    self.big_index = 0
                else:
                    self._open_big()
                self._validate()
                self._update_click_through()
                self.render()
                return self.status()
            if cmd == "close_big":
                self.big_open = False
                self.big_id = None
                self.big_ids = []
                self.big_index = 0
            else:
                self._open_big(str(arg) if arg not in (None, "") else None)
            self._update_click_through()
            self.render()
            return self.status()
        elif cmd == "toggle_images":
            self.images = not self.images
        elif cmd == "toggle_focus":
            self._set_focus(not self.focus_mode)
        elif cmd == "set_focus":
            val = str(arg or "").lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self._set_focus(True)
            elif val in ("off", "0", "false", "no", "выкл"):
                self._set_focus(False)
            else:
                return {"ok": False, "error": "set_focus expects on|off"}
        elif cmd == "resize_panel":
            if arg in (None, ""):
                return {"ok": True}
            w, h = self._parse_size_arg(arg)
            if w is None:
                return {"ok": False, "error": "resize_panel expects WxH"}
            self._set_panel_size(w, h)
        elif cmd == "toggle_setpos":
            self.hide_setpos = not self.hide_setpos
        elif cmd == "set_setpos":
            # on — показывать setpos, off — скрыть строку (и карточки без фото).
            val = str(arg or "").lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.hide_setpos = False
            elif val in ("off", "0", "false", "no", "выкл"):
                self.hide_setpos = True
            else:
                return {"ok": False, "error": "set_setpos expects on|off"}
        elif cmd == "copy_setpos":
            if self._copy_setpos(arg) is None:
                return {"ok": False, "error": "у раскидки нет setpos"}
        elif cmd == "toggle_video":
            self.hide_video = not self.hide_video
        elif cmd == "set_video":
            # on — показывать карточки с превью видео, off — только «откуда/куда».
            val = str(arg or "").lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.hide_video = False
            elif val in ("off", "0", "false", "no", "выкл"):
                self.hide_video = True
            else:
                return {"ok": False, "error": "set_video expects on|off"}
        elif cmd == "set_images":
            val = str(arg or "").lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.images = True
            elif val in ("off", "0", "false", "no", "выкл"):
                self.images = False
            else:
                return {"ok": False, "error": "set_images expects on|off"}
        elif cmd == "toggle_minimap":
            self.minimap = not self.minimap
        elif cmd == "set_minimap":
            val = str(arg or "").lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.minimap = True
            elif val in ("off", "0", "false", "no", "выкл"):
                self.minimap = False
            else:
                return {"ok": False, "error": "set_minimap expects on|off"}
        elif cmd == "toggle_mouse":
            self.mouse_mode = not self.mouse_mode
            self._update_click_through()
        elif cmd == "set_mouse":
            val = str(arg or "").lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.mouse_mode = True
            elif val in ("off", "0", "false", "no", "выкл"):
                self.mouse_mode = False
            else:
                return {"ok": False, "error": "set_mouse expects on|off"}
            self._update_click_through()
        else:
            return {"ok": False, "error": f"unknown command: {cmd}"}
        self._validate()
        self._save_state()
        self.render()
        return self.status()

    def _quit_command(self, arg) -> dict:
        """Выход из оверлея: «quit» — сразу, «quit» с arg=ask — по второму клику.

        arg=ask используется кнопкой в панели «?»: случайный клик не должен
        выгружать оверлей, поэтому сначала включается «взведённое» состояние
        на 5 секунд.
        """
        ask = str(arg or "").strip().lower() in ("ask", "confirm")
        if ask and not self._quit_armed:
            self._quit_armed = True
            try:
                if self._quit_timer:
                    self.root.after_cancel(self._quit_timer)
            except Exception:  # noqa: BLE001
                pass
            try:
                self._quit_timer = self.root.after(5000, self._disarm_quit)
            except Exception:  # noqa: BLE001
                self._quit_timer = None
            self.render()
            return self.status()
        self._quit_armed = False
        # Отвечаем запросившему (IPC) уже после выхода из главного цикла.
        try:
            self.root.after(60, self.quit)
        except Exception:  # noqa: BLE001
            pass
        return self.status()

    def _disarm_quit(self):
        self._quit_timer = None
        if not self._quit_armed:
            return
        self._quit_armed = False
        try:
            if self.visible:
                self.render()
        except Exception:  # noqa: BLE001
            pass

    def _show(self):
        self.visible = True
        # Сначала раскладка/прозрачность, потом показ — без мигания на старом месте.
        self._apply_geometry()
        # Показываем двумя путями сразу: если Tk не может вернуть окно на экран
        # (известная беда deiconify у overrideredirect на Windows), окно
        # показывает нативный ShowWindow; если нативный путь недоступен
        # (не Windows), остаётся обычный Tk.
        try:
            self.root.deiconify()
            self.root.lift()
        except Exception:  # noqa: BLE001
            pass
        self._native_show()
        self._last_ex = None
        # Рисуем сразу, а не через 120 мс: панель не должна «догонять» бинд.
        try:
            self.render()
        except Exception:  # noqa: BLE001
            _log_error("overlay-error.log", traceback.format_exc())
        self.root.after(50, self._update_click_through)
        self.root.after(60, self._raise_topmost)
        if IS_WIN:
            # Страховка: если окно так и не стало видимым, пробуем ещё раз и
            # пишем в журнал — по нему видно, что бинд сработал, а окно не
            # показалось.
            self.root.after(400, self._verify_shown)

    def _verify_shown(self):
        try:
            if self.visible and not self._window_visible():
                _log_startup("show: window is not visible after show, retrying")
                self._native_show()
                if not self._window_visible():
                    _log_startup("show: window is still not visible after native show")
        except Exception:  # noqa: BLE001
            pass

    def hide(self):
        self.help_open = False
        if self.search_active:
            self._close_search(render=False)
        self.visible = False
        self._cursor_on_overlay = False
        getattr(self, "_mouse_pressed", set()).clear()
        try:
            self.root.withdraw()
        except Exception:  # noqa: BLE001
            pass
        self._native_hide()

    def _after_map_change(self):
        if self.side != "all" and self._count(self.map_slug, self.side, "all") == 0:
            self.side = "all"
        if self.gtype != "all" and self._count(self.map_slug, self.side, self.gtype) == 0:
            self.gtype = "all"
        self.page = 0

    def _step_map(self, step):
        if not self.maps:
            return
        slugs = [m["slug"] for m in self.maps]
        i = slugs.index(self.map_slug) if self.map_slug in slugs else 0
        self.map_slug = slugs[(i + step) % len(slugs)]
        self._after_map_change()

    def _step_type(self, step):
        avail = ["all"] + [t for t in TYPE_ORDER if self._count(self.map_slug, self.side, t) > 0]
        if self.gtype not in avail:
            self.gtype = "all"
        i = avail.index(self.gtype)
        self.gtype = avail[(i + step) % len(avail)]
        self.page = 0

    def _step_side(self, step):
        sides = ["all", "t", "ct"]
        i = sides.index(self.side) if self.side in sides else 0
        self.side = sides[(i + step) % len(sides)]
        if self.gtype != "all" and self._count(self.map_slug, self.side, self.gtype) == 0:
            self.gtype = "all"
        self.page = 0

    def _pages_count(self):
        n = len(self._paginate(self._filtered()))
        return max(1, n)

    def _step_page(self, step):
        self._validate()
        pages = self._paginate(self._filtered())
        if pages:
            self.page = (self.page + step) % len(pages)
        else:
            self.page = 0

    def _open_search(self):
        self.help_open = False
        self.search_active = True
        try:
            if IS_WIN:
                self._prev_fg = _GetForegroundWindow() or 0
        except Exception:  # noqa: BLE001
            self._prev_fg = 0
        self._update_click_through()
        self.query_var.set(self.query)
        self.render()
        if IS_WIN:
            self._activate_for_search()
        self.entry.focus_force()
        self.entry.icursor("end")

    def _close_search(self, render=True):
        if not self.search_active:
            return
        self.search_active = False
        self.entry.place_forget()
        self._update_click_through()
        try:
            if IS_WIN and self._prev_fg:
                _SetForegroundWindow(self._prev_fg)
                self._prev_fg = 0
        except Exception:  # noqa: BLE001
            pass
        if render:
            self.render()

    def _note_action_latency(self, aid, ms: float) -> None:
        """Запоминает задержку «нажал клавишу → отрисовано» (для диагностики).

        В status() уходит lastActionMs; если действие заняло больше 300 мс,
        строка пишется в data/overlay-perf.log — по ней видно, тормозит ли
        обработка или сам хук.
        """
        self._last_action = {"aid": str(aid), "ms": round(float(ms), 1)}
        if ms <= 300.0:
            return
        try:
            log_path = ncfg.DATA_DIR / "overlay-perf.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {aid} "
                        f"{ms:.1f} ms\n")
        except Exception:  # noqa: BLE001
            pass

    def _do_action(self, aid):
        mapping = {
            "toggle": "toggle", "toggle_help": "toggle_help", "open_studio": "open_studio",
            "next_map": "next_map", "prev_map": "prev_map", "next_type": "next_type",
            "prev_type": "prev_type", "prev_page": "prev_page", "next_page": "next_page",
            "next_side": "next_side", "toggle_search": "toggle_search",
            "toggle_fav_only": "toggle_fav_only", "toggle_images": "toggle_images",
            "toggle_video": "toggle_video",
            "toggle_setpos": "toggle_setpos", "copy_setpos": "copy_setpos",
            "toggle_focus": "toggle_focus",
            "toggle_mouse": "toggle_mouse", "reload": "reload",
        }
        cmd = mapping.get(aid)
        if not cmd:
            return
        if cmd == "reload":
            self.reload_all()
            return
        self.handle_command({"cmd": cmd})

    def reload_config_only(self):
        self.cfg = ncfg.load_config()
        self.scale = float(self.cfg["layout"]["font_scale"])
        self._init_fonts()
        self._build_hotkeys()
        self._apply_geometry()
        self.canvas.configure(bg=self.cfg["theme"]["bg"])
        self.root.configure(bg=self.cfg["theme"]["bg"])
        self.entry.configure(bg=self.cfg["theme"]["console_bg"], fg=self.cfg["theme"]["text"],
                             insertbackground=self.cfg["theme"]["accent"], font=self.f_sub)

    def reload_all(self):
        keep = (self.map_slug, self.gtype, self.side, self.page)
        cache = getattr(self, "_card_cache", None)
        if cache is not None:
            cache.clear()
        old_show = self.cfg["layout"].get("show_images")
        old_mm = self.cfg["layout"].get("show_minimap")
        old_vid = self.cfg["layout"].get("hide_video_cards")
        old_sp = self.cfg["layout"].get("hide_setpos")
        mmap.reset_cache()
        for key in [k for k in self._img_cache if str(k).startswith("radar:")]:
            self._img_cache.pop(key, None)
        self.reload_config_only()
        if self.cfg["layout"].get("show_images") != old_show:
            self.images = bool(self.cfg["layout"].get("show_images", True))
        if self.cfg["layout"].get("show_minimap") != old_mm:
            self.minimap = bool(self.cfg["layout"].get("show_minimap", True))
        if self.cfg["layout"].get("hide_video_cards") != old_vid:
            self.hide_video = bool(self.cfg["layout"].get("hide_video_cards", False))
        if self.cfg["layout"].get("hide_setpos") != old_sp:
            self.hide_setpos = bool(self.cfg["layout"].get("hide_setpos", False))
        self.focus_mode = bool(self.cfg["layout"].get("focus_mode", False))
        if getattr(self, "root", None) is not None:
            self._apply_geometry()
        self._load_data()
        # _load_data сбрасывает выбор на первую карту — возвращаем текущее место,
        # чтобы Win+F8 / «reload» из Студии не выкидывал с выбранной карты и фильтров.
        if keep[0] in {m["slug"] for m in self.maps}:
            self.map_slug = keep[0]
        self.gtype, self.side = keep[1], keep[2]
        self._load_favorites()
        self._validate()
        self.page = keep[3]
        self._img_cache.clear()
        self.render()

    # ---------------------------------------------------------- rendering
    def _theme(self):
        return self.cfg["theme"]

    def _img_path(self, rid):
        return ncfg.IMG_DIR / f"{rid}.jpg"

    def _photo_files(self, rid):
        """Файлы превью: два кадра (куда / откуда) или старая склейка 16:9.

        Результат кэшируется: на каждый чип/карточку раньше приходилось по два
        stat, а на медленном диске (Windows) это заметно. Кэш сбрасывается
        в _load_data при перечитывании базы.
        """
        cache = getattr(self, "_frames_cache", None)
        if cache is None:
            cache = self._frames_cache = {}
        hit = cache.get(rid)
        if hit is not None:
            return hit
        out: list = []
        frames = ncfg.lineup_frames(rid)
        if frames:
            # Слева «откуда кидать» (с лупой «куда целиться»), справа «куда прилетит».
            out = [(frames[1], FRAME_CAPTION_FROM), (frames[0], FRAME_CAPTION_TO)]
        else:
            p = self._img_path(rid)
            if p.is_file():
                out = [(p, "")]
        cache[rid] = out
        return out

    def _frame_size(self, path):
        """(ширина, высота) кадра: читается только заголовок JPEG, с кэшем."""
        cache = getattr(self, "_frame_sizes", None)
        if cache is None:
            cache = self._frame_sizes = {}
        key = str(path)
        if key in cache:
            return cache[key]
        size = None
        if Image is not None:
            try:
                with Image.open(path) as im:
                    size = im.size
            except Exception:  # noqa: BLE001
                size = None
        cache[key] = size
        return size

    def _get_photo(self, path, w, h):
        key = f"{path}:{int(w)}x{int(h)}"
        cache = self._img_cache
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
        if Image is None or ImageTk is None:
            return None
        p = path if hasattr(path, "is_file") else Path(path)
        if not p.is_file():
            return None
        try:
            tw, th = max(1, int(w)), max(1, int(h))
            im = Image.open(p)
            # JPEG декодируется сразу в уменьшенном масштабе (1/2, 1/4, 1/8):
            # на Windows это в разы быстрее и не занимает лишнюю память.
            im.draft("RGB", (tw, th))
            im = im.convert("RGB")
            # Пока тянут угол размера, фото меняется каждый кадр — берём
            # билинейную ресемплизацию (в разы быстрее); после отпускания
            # карточка перерисовывается уже с LANCZOS.
            method = (Image.BILINEAR if getattr(self, "_resize", None) is not None
                      else Image.LANCZOS)
            if ImageOps is not None:
                # Как object-fit: cover — заполнить рамку и обрезать края:
                # при заданной вручную высоте фото не растягивается.
                im = ImageOps.fit(im, (tw, th), method=method,
                                  centering=(0.5, 0.5))
            else:
                im = im.resize((tw, th), method)
            ph = ImageTk.PhotoImage(im)
            cache[key] = ph
            while len(cache) > getattr(self, "_img_cache_max", 96):
                cache.popitem(last=False)
            return ph
        except Exception:  # noqa: BLE001
            return None

    def _get_zoom(self, path, w, h, point=None):
        """Лупа «где целиться»: квадрат вокруг прицела кадра, с LRU-кэшем."""
        size = self._frame_size(path)
        if not size:
            return None
        bx, by, side, _bh = ncfg.aim_zoom_box(size, point=point)
        key = f"zoom:{path}:{int(bx)}x{int(by)}+{int(round(side))}:{int(w)}x{int(h)}"
        cache = self._img_cache
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
        if Image is None or ImageTk is None:
            return None
        try:
            tw, th = max(1, int(w)), max(1, int(h))
            im = Image.open(path).convert("RGB")
            box = (int(bx), int(by), int(bx + side), int(by + side))
            im = im.crop(box).resize((tw, th), Image.LANCZOS)
            ph = ImageTk.PhotoImage(im)
            cache[key] = ph
            while len(cache) > getattr(self, "_img_cache_max", 96):
                cache.popitem(last=False)
            return ph
        except Exception:  # noqa: BLE001
            return None

    def _get_radar_photo(self, path, w, h):
        """Фото радара в физических пикселях, с LRU-кэшем."""
        key = f"radar:{path}:{w}x{h}"
        cache = self._img_cache
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
        if Image is None or ImageTk is None:
            return None
        try:
            im = Image.open(path)
            im.draft("RGB", (max(1, int(w)), max(1, int(h))))
            im = im.convert("RGB").resize((max(1, int(w)), max(1, int(h))), Image.LANCZOS)
            ph = ImageTk.PhotoImage(im)
            cache[key] = ph
            while len(cache) > getattr(self, "_img_cache_max", 96):
                cache.popitem(last=False)
            return ph
        except Exception:  # noqa: BLE001
            return None

    def _round_rect(self, x, y, w, h, r, fill="", outline="", width=1, tags=None):
        r = min(r, w / 2, h / 2)
        pts = [x + r, y, x + w - r, y, x + w, y, x + w, y + r, x + w, y + h - r,
               x + w, y + h, x + w - r, y + h, x + r, y + h, x, y + h, x, y + h - r,
               x, y + r, x, y, x + r, y]
        return self.canvas.create_polygon(pts, smooth=True, fill=fill, outline=outline,
                                          width=width, tags=tags or ())

    def _text(self, x, y, text, font, fill, anchor="nw", width=None, tags=None, justify="left"):
        kw = {"font": font, "fill": fill, "anchor": anchor, "tags": tags or ()}
        if justify:
            kw["justify"] = justify
        if width:
            # width у create_text — в пикселях canvas, а координаты мы масштабируем
            # целиком в конце render, поэтому ширину переноса задаём сразу в физических.
            kw["width"] = int(round(width * self.dpi))
        return self.canvas.create_text(x, y, text=text, **kw)

    def _wrap_text_lines(self, text, font, width):
        """Текст, разбитый на строки так же, как его переносит create_text.

        Ширина приводится к целым пикселям (int(round) в _text), иначе Tk переносит
        на слово раньше, чем посчитала эта функция, и вёрстка наезжает сама на
        себя — так было в панели «?» на Windows. Ширина слова берётся из кэша
        _ms: Tk-вызов measure дорогой, а слова в карточках повторяются.
        """
        if not text:
            return []
        width_px = int(round(float(width) * self.dpi))
        key = (getattr(font, "name", id(font)), width_px, str(text))
        cache = getattr(self, "_wrap_cache_lines", None)
        if cache is None:
            cache = self._wrap_cache_lines = {}
        hit = cache.get(key)
        if hit is not None:
            return hit
        max_w = max(1.0, width_px / self.dpi)
        space_w = self._ms(font, " ")
        lines: list[str] = []
        for para in str(text).split("\n"):
            words = para.split(" ")
            cur = ""
            cur_w = 0.0
            for wi, word in enumerate(words):
                ww = self._ms(font, word)
                # Tk учитывает и пробел после слова: строка впритык (ровно в
                # ширину) у него переносится, поэтому запас нужен заранее.
                trail = space_w if wi < len(words) - 1 else 0.0
                if cur and cur_w + space_w + ww + trail > max_w:
                    lines.append(cur)
                    cur, cur_w = "", 0.0
                if cur:
                    cur += " " + word
                    cur_w += space_w + ww
                else:
                    cur, cur_w = word, ww
                while cur_w + trail > max_w:
                    # Слишком длинное слово: режем по символам, как Tk.
                    cut, acc = 0, 0.0
                    for ch in cur:
                        cw = self._ms(font, ch)
                        if acc + cw > max_w and cut:
                            break
                        acc += cw
                        cut += 1
                    if cut <= 0 or cut >= len(cur):
                        break
                    lines.append(cur[:cut].rstrip())
                    rest = cur[cut:].lstrip()
                    cur, cur_w = rest, self._ms(font, rest)
            lines.append(cur)
        if len(cache) >= 40000:
            cache.clear()
        cache[key] = lines
        return lines

    def _wrap_lines(self, text, font, width):
        """Сколько строк займёт текст при переносе по словам в колонке width."""
        return len(self._wrap_text_lines(text, font, width))

    def _fit_lines(self, text, font, width, max_lines):
        """Обрезает текст с «…», чтобы он занял не больше max_lines строк
        (иначе длинное описание вылезало бы за высоту карточки)."""
        text = str(text or "")
        if max_lines <= 0 or not text:
            return ""
        if self._wrap_lines(text, font, width) <= max_lines:
            return text
        lo, hi, best = 0, len(text) - 1, "…"
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = text[:mid].rstrip() + "…"
            if self._wrap_lines(cand, font, width) <= max_lines:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        return best

    def _card_metrics(self, r):
        cache = getattr(self, "_card_cache", None)
        # Свободная высота под карточки: крупная карточка подгоняется под неё.
        avail = max(0.0, float(getattr(self, "_cards_bottom", 0.0))
                    - float(getattr(self, "_cards_top", 0.0)))
        ckey = (r.get("id"), bool(self.images), bool(getattr(self, "minimap", True)),
                self.panel_w, self.panel_h, self.dpi,
                round(float(getattr(self, "scale", 1.0)), 3),
                float(self.cfg["layout"].get("thumb_width") or 0),
                int(self.cfg["layout"].get("thumb_height") or 0), int(avail))
        if cache is not None:
            hit = cache.get(ckey)
            if hit is not None:
                return hit
        pad = 16
        cw = self.panel_w - 44 - 2 * pad
        # Фото занимает столько, сколько задано в Студии (по умолчанию 432 px),
        # но не съедает колонку с инструкцией: ей остаётся минимум 200 px вместе
        # с зазором 12 px. В панели 720 px это ровно 432 + 12 + 200.
        want_thumb = float(self.cfg["layout"]["thumb_width"])
        files = self._photo_files(r["id"])
        use_img = bool(self.images and Image is not None and ImageTk is not None and files)
        # Ползунок «Ширина фото» дальше обычных 460 px — это режим крупной
        # карточки: фото во всю ширину карточки, текст под ним, одна на экран.
        stack = bool(use_img and (want_thumb > max(460.0, cw - 212.0) + 0.5
                                  or cw < 300.0))
        # Крупная карточка: фото во всю ширину карточки (ползунок в этом режиме
        # задаёт ширину панели), иначе — обычная колонка слева.
        # На узкой панели фото делит ширину с текстом примерно поровну, но
        # тексту остаётся не меньше 150 px — иначе подписи режутся.
        col_min = min(212.0, max(150.0, cw * 0.55))
        thumb_w = (cw if stack
                   else min(want_thumb, max(120.0, cw - col_min)))
        # Высота фото: из настроек («Высота фото-подсказки», 0 — авто).
        want_thumb_h = int(self.cfg["layout"].get("thumb_height") or 0)
        thumb_h = float(want_thumb_h) if want_thumb_h > 0 else thumb_w * 9.0 / 16.0
        frames = []
        aim_pt = ncfg.lineup_aim_point(r)
        if use_img and len(files) == 2:
            sizes = [self._frame_size(p) for p, _ in files]
            if all(sizes):
                ars = [max(0.05, sw / float(sh or 1)) for sw, sh in sizes]
                total_ar = sum(ars) or 1.0
                if want_thumb_h > 0:
                    # Высота задана ползунком: кадры делят ширину по пропорциям,
                    # а лишнее по высоте обрезается при рисовании (без искажений).
                    frames = [{"path": p, "label": lab, "w": thumb_w * ar / total_ar,
                               "aim": i == 0, "point": aim_pt}
                              for i, ((p, lab), ar) in enumerate(zip(files, ars))]
                else:
                    # Пара кадров встаёт в общий бокс без полей: высота общая.
                    thumb_h = thumb_w / total_ar
                    frames = [{"path": p, "label": lab, "w": thumb_h * ar,
                               "aim": i == 0, "point": aim_pt}
                              for i, ((p, lab), ar) in enumerate(zip(files, ars))]
        title = f"{r.get('titleFrom') or ''}  →  {r.get('titleTo') or ''}".strip(" →") or "Раскидка"
        title = self._fit_lines(title, self.f_card_title, cw, 3)
        title_lines = self._wrap_lines(title, self.f_card_title, cw)
        title_h = title_lines * (self._lh(self.f_card_title) + 1)
        guide = ncfg.lineup_guide_text(r)
        console = (r.get("console") or "").strip()
        if console and not console.startswith("setpos"):
            console = ""
        if console and self.hide_setpos:
            # «setpos: выкл» — строки нет ни в карточке, ни в крупном кадре.
            console = ""
        desc = ncfg.lineup_note(r)
        col_w = cw if (not use_img or stack) else cw - thumb_w - 12
        use_mm = bool(getattr(self, "minimap", True) and mmap.has_minimap(r))
        mm_size = 0.0
        if use_mm:
            mm_size = min(136.0 if use_img else 160.0, col_w)
            if mm_size < 96.0:
                use_mm = False
                mm_size = 0.0
        lh = self._lh(self.f_small)
        cons_lines = self._wrap_lines(console, self.f_mono, col_w - 16) if console else 0
        cons_h = cons_lines * self._lh(self.f_mono) + 14 if console else 0
        guide_text = guide
        if guide and use_img:
            # Не обрезаем инструкцию под высоту фото: карточка может быть
            # немного выше, зато все шаги остаются на месте.
            max_lines = (8 if stack else max(4, int((thumb_h * 1.8) // max(1.0, lh))))
            guide_text = self._fit_lines(guide, self.f_small, col_w, max_lines)
        guide_h = self._wrap_lines(guide_text, self.f_small, col_w) * lh if guide_text else 0
        overhead = (guide_h + 4 if guide_text else 0) + (cons_h + 5 if console else 0)
        if use_mm:
            overhead += mm_size + 6
        desc_h = 0
        desc_text = ""
        if desc:
            if stack:
                max_lines = 4
            elif use_img:
                room = thumb_h - overhead
                max_lines = int(room // max(1.0, lh)) if room >= lh else 0
            else:
                max_lines = 5
            if max_lines > 0:
                desc_text = self._fit_lines("Заметка: " + desc, self.f_small, col_w, max_lines)
                if desc_text:
                    desc_h = self._wrap_lines(desc_text, self.f_small, col_w) * lh
        text_h = overhead + desc_h
        if stack:
            # Текст под фото: ширина полная, высота складывается.
            body_h = thumb_h + 8.0 + text_h
        else:
            body_h = max(thumb_h if use_img else 0.0, text_h)
        h = 11 + 21 + 6 + title_h + 7 + body_h + 11
        if use_img and avail > 60.0 and h + 4 > avail and avail - (h + 4 - body_h) >= 60.0:
            # Фото выше свободного места (ползунок «Высота фото» или авто
            # 9:16) — уменьшаем его, чтобы карточка целиком помещалась на
            # странице. В крупной карточке текст идёт за фото, в обычной —
            # колонка справа, её высота не меняется. Сравниваем с телом
            # карточки, а не с фото: иначе на широкой панели карточка
            # оставалась выше страницы и упиралась в подвал.
            fixed = h + 4 - body_h
            new_body = avail - fixed
            # В крупной карточке в теле сидят ещё подпись и setpos — их высота
            # из новой вычитается, иначе фото всё равно вылезает за панель.
            if stack:
                new_h = new_body - 8.0 - text_h
            else:
                new_h = min(thumb_h, new_body)
            new_h = max(60.0, new_h)
            if new_h < thumb_h - 0.5:
                scale = max(80.0, thumb_w * (new_h / thumb_h)) / thumb_w
                thumb_w *= scale
                thumb_h = new_h
                for fr in frames:
                    fr["w"] *= scale
                if stack:
                    h = fixed + (thumb_h + 8.0 + text_h) - 4
                else:
                    h = fixed + max(thumb_h, text_h) - 4
        m = {"height": h + 4, "use_img": use_img, "thumb_w": thumb_w, "thumb_h": thumb_h,
             "stack": stack,
             "title": title, "title_h": title_h, "guide": guide_text,
             "console": console, "desc": desc_text, "col_w": col_w, "cw": cw, "pad": pad,
             "use_mm": use_mm, "mm_size": mm_size, "frames": frames}
        if cache is not None:
            cache[ckey] = m
            # Кэш метрик ограничен: за сессию по всем картам набегает 3000+
            # записей, и старые (другие карты, прошлые размеры) только зря
            # держат память. Сначала уходят самые давние.
            if len(cache) > CARD_CACHE_MAX:
                for old in list(cache)[:len(cache) - CARD_CACHE_MAX]:
                    cache.pop(old, None)
        return m

    def _layout_for_width(self, filtered):
        """Собирает геометрию чипов, кнопок и страниц (без рисования)."""
        th, PAD = self._theme(), 22.0
        inner = self.panel_w - 2 * PAD
        hits = []
        labels = []
        # Шапка: при крупном шрифте (font_scale 1.25–1.5) заголовок, поиск и
        # подзаголовок наезжали друг на друга. Считаем строки по высоте шрифтов,
        # а поиск переносим на отдельную строку, если рядом с заголовком тесно.
        title = self.cfg["texts"]["title"]
        title_y = 12.0
        lh_title, lh_sub = self._lh(self.f_title), self._lh(self.f_sub)
        title_w = self._ms(self.f_title, title)
        search_h = 27.0
        beside = PAD + inner - 300.0 >= PAD + 14 + title_w + 34.0
        if beside:
            search_rect = (PAD + inner - 300.0, 38.5, 300.0, search_h)
            sub_y = 43.0
            row_y = 76.0
        elif PAD + inner - 250.0 >= PAD + 14 + title_w + 34.0:
            search_rect = (PAD + inner - 250.0, 38.5, 250.0, search_h)
            sub_y = 43.0
            row_y = 76.0
        else:
            sub_y = title_y + lh_title + 3.0
            search_rect = (PAD, sub_y + lh_sub + 4.0, inner, search_h)
            row_y = max(76.0, search_rect[1] + search_h + 8.0)
        # Подзаголовок не должен заезжать под поле поиска: на узкой панели
        # обрезаем его по «…» (версия стоит первой и остаётся видимой).
        if sub_y == 43.0:
            sub_max = search_rect[0] - (PAD + 14.0) - 10.0
        else:
            sub_max = inner - 28.0
        self._sub_max_w = max(80.0, sub_max)
        self._title_y = title_y
        self._sub_y = sub_y
        y = row_y
        chip_h = 25.0
        gap = 6.0
        right = PAD + inner

        def pack(items, x_start, x_right, cy):
            """Раскладка чипов по строкам (с переносом, если не влезают в ширину).
            items: (label, text, key, cmd, arg, active, accent, (tip_title, tip_hint))."""
            x = x_start
            for label, txt, key, cmd, arg, active, accent, tip in items:
                cw = self._ms(self.f_chip, txt) + 20.0
                if x + cw > x_right + 0.5 and x > x_start:
                    x = x_start
                    cy += chip_h + gap
                hits.append({"key": key, "rect": (x, cy, cw, chip_h), "label": label,
                             "text": txt, "active": active, "accent": accent, "cmd": cmd,
                             "arg": arg, "tip_title": tip[0], "tip_hint": tip[1]})
                x += cw + gap
            return cy

        # ---- карта
        labels.append(("КАРТА", PAD, y + 12.0, "w"))
        map_items = []
        for m in self.maps:
            label = m["name"]
            map_items.append((
                label, f"{label}  {m['count']}", f"map:{m['slug']}", "set_map", m["slug"],
                m["slug"] == self.map_slug, th["accent"],
                (f"Карта: {label}", "ЛКМ — выбрать карту · "
                 + self._kb_short("next_map") + " / " + self._kb_short("prev_map")),
            ))
        lbl_x = PAD + max(52.0, self._ms(self.f_small, "КАРТА") + 10.0)
        y = pack(map_items, lbl_x, right, y) + chip_h + 9.0

        # ---- типы
        labels.append(("ТИП", PAD, y + 12.0, "w"))
        type_names = {"smoke": "Дым", "flash": "Флеш", "molotov": "Молотов", "he": "ХЕ"}
        type_accent = {"smoke": "#9cc4f5", "flash": "#ffd866", "molotov": "#ff9a62", "he": "#ff6b7a"}
        type_items = []
        for key in ["all"] + TYPE_ORDER:
            cnt = self._count(self.map_slug, self.side, key)
            label = "Все" if key == "all" else type_names[key]
            accent = th["accent"] if key == "all" else type_accent[key]
            type_items.append((
                label, f"{label}  {cnt}", f"type:{key}", "set_type", key, self.gtype == key,
                accent, (f"Тип: {label}", "ЛКМ — фильтр по типу · " + self._kb_short("next_type")),
            ))
        y = pack(type_items, lbl_x, right, y) + chip_h + 8.0

        # ---- сторона + избранное; справа на строке стороны — «Найдено: N»
        found_text = f"Найдено: {len(filtered)}"
        found_w = self._ms(self.f_sub, found_text)
        side_right = right - found_w - 14.0
        labels.append(("СТОРОНА", PAD, y + 12.0, "w"))
        side_accent = {"all": th["accent"], "t": "#ffb86c", "ct": "#89b4fa"}
        side_items = []
        for key, label in (("all", "Все"), ("t", "T"), ("ct", "CT")):
            cnt = self._count(self.map_slug, key, "all")
            side_items.append((
                label, f"{label}  {cnt}", f"side:{key}", "set_side", key, self.side == key,
                side_accent[key],
                (f"Сторона: {label}", "ЛКМ — фильтр по стороне · " + self._kb_short("next_side")),
            ))
        fav_cnt = len(self._fav_ids())
        fav_label = "★ Избранное"
        side_items.append((
            fav_label, f"{fav_label}  {fav_cnt}", "fav_filter", "toggle_fav_only", None,
            self.fav_only, th["warn"],
            ("Только избранные" if not self.fav_only else "Показать все",
             "ЛКМ — фильтр по избранным ★ · " + self._kb_short("toggle_fav_only")),
        ))
        side_x = PAD + max(70.0, self._ms(self.f_small, "СТОРОНА") + 8.0)
        side_last_y = pack(side_items, side_x, side_right, y)
        self._found_pos = (right, y + chip_h / 2.0, found_text)
        y = side_last_y + chip_h + 9.0
        self._labels = labels
        self._hline_y = y
        y += 10.0
        cards_top = y
        # подвал: кнопки справа; на узкой панели переносятся на несколько строк
        fbtn_h = 24.0
        fb = [
            ("prev_page", None, "‹ Стр.", "Предыдущая страница",
             "ЛКМ — листать назад · " + self._kb_short("prev_page")),
            ("next_page", None, "Стр. ›", "Следующая страница",
             "ЛКМ — листать вперёд · " + self._kb_short("next_page")),
            ("toggle_images", None, "Фото: вкл" if self.images else "Фото: выкл",
             "Фото-подсказки: " + ("вкл" if self.images else "выкл"),
             "ЛКМ — скрыть/показать фото · " + self._kb_short("toggle_images")),
            ("toggle_video", None, "Видео: выкл" if self.hide_video else "Видео: вкл",
             "Карточки с превью видео: " + ("скрыты" if self.hide_video else "видны"),
             "ЛКМ — оставить только кадры «откуда → целиться → куда прилетит» · "
             + self._kb_short("toggle_video")),
            ("toggle_mouse", None, "Мышь: вкл" if self.mouse_mode else "Мышь: выкл",
             "Режим мыши: " + ("вкл" if self.mouse_mode else "выкл"),
             "ЛКМ — вся панель ловит мышь и колесо · " + self._kb_short("toggle_mouse")),
            ("toggle_help", None, "Помощь ?", "Все горячие клавиши",
             "ЛКМ — показать/скрыть помощь · " + self._kb_short("toggle_help")),
            ("hide", None, "Скрыть", "Скрыть панель",
             "ЛКМ — спрятать оверлей · " + self._kb_short("toggle") + " — показать"),
        ]
        gap_f = 6.0
        sized = [(cmd, arg, lbl, title, hint, self._ms(self.f_small, lbl) + 18.0)
                 for cmd, arg, lbl, title, hint in fb]
        frows: list[list] = []
        cur_row: list = []
        cur_w = 0.0
        for item in sized:
            bw = item[5]
            add = bw if not cur_row else bw + gap_f
            if cur_row and cur_w + add > inner + 0.5:
                frows.append(cur_row)
                cur_row, cur_w, add = [], 0.0, bw
            cur_row.append(item)
            cur_w += add
        if cur_row:
            frows.append(cur_row)
        footer_top = self.panel_h - 34.0 - (len(frows) - 1) * (fbtn_h + 5.0)
        self._footer_buttons = []
        for ri, row in enumerate(frows):
            row_w = sum(it[5] for it in row) + gap_f * (len(row) - 1)
            fx = right - row_w
            fy = footer_top + ri * (fbtn_h + 5.0)
            for cmd, arg, lbl, title, hint, bw in row:
                rec = {"key": f"footer:{cmd}", "rect": (fx, fy, bw, fbtn_h), "label": lbl,
                       "cmd": cmd, "arg": arg, "tip_title": title, "tip_hint": hint}
                self._footer_buttons.append(rec)
                fx += bw + gap_f
        hits.extend(self._footer_buttons)
        self._footer_top = footer_top
        # «гребёнка» (двигать панель), ? и поиск
        self._move_rect = (PAD + inner - 56.0, 14.5, 25.0, 22.0)
        hits.append({"key": "move_btn", "rect": self._move_rect, "cmd": "move_panel", "arg": None,
                     "tip_title": "Двигать панель",
                     "tip_hint": "ЛКМ и тяни — панель поедет за курсором · двойной клик — к краю"})
        self._help_rect = (PAD + inner - 25.0, 14.5, 25.0, 22.0)
        hits.append({"key": "help_btn", "rect": self._help_rect, "cmd": "toggle_help", "arg": None,
                     "tip_title": "Все горячие клавиши",
                     "tip_hint": "ЛКМ — показать/скрыть помощь · " + self._kb_short("toggle_help")})
        self._focus_rect = (PAD + inner - 87.0, 14.5, 25.0, 22.0)
        hits.append({"key": "focus_btn", "rect": self._focus_rect, "cmd": "toggle_focus",
                     "arg": None,
                     "tip_title": "Только карточки: скрыть шапку и подвал",
                     "tip_hint": "ЛКМ — останутся только подсказки; вернуть — эта же кнопка · "
                                 + self._kb_short("toggle_focus")})
        self._resize_rect = self._resize_btn_rect()
        hits.append({"key": "resize_btn", "rect": self._resize_rect, "cmd": "resize_panel",
                     "arg": None, "tip_title": "Размер панели",
                     "tip_hint": "ЛКМ и тяни — больше/меньше, уже/шире, наискосок · "
                                 "двойной клик — вернуть 720 px и высоту экрана"})
        self._search_rect = search_rect
        hits.append({"key": "search_box", "rect": self._search_rect, "cmd": "open_search", "arg": None,
                     "tip_title": "Поиск по словам",
                     "tip_hint": "ЛКМ — ввести слова · " + self._kb_short("toggle_search")})
        self._clear_rect = None
        if self.query:
            cw = 21.0
            self._clear_rect = (self._search_rect[0] + self._search_rect[2] - cw - 4.0,
                                self._search_rect[1] + 3.5, cw, 20.0)
            hits.append({"key": "search_clear", "rect": self._clear_rect, "cmd": "clear_search", "arg": None,
                         "tip_title": "Очистить поиск", "tip_hint": "ЛКМ — стереть запрос · Ctrl+U в поле ввода"})
        if self.focus_mode:
            # «Только карточки»: без шапки и подвала — подсказки на всю панель.
            cards_top = 40.0
            # Кнопка размера «↙↗» живёт внизу справа — оставляем под него полосу.
            footer_top = self.panel_h - 34.0
            self._footer_buttons = []
            self._labels = []
            self._hline_y = None
            self._found_pos = None
            self._search_rect = (0.0, 0.0, 0.0, 0.0)
            self._clear_rect = None
            self._move_rect = (PAD + inner - 56.0, 9.0, 25.0, 22.0)
            self._help_rect = None
            self._focus_rect = (PAD + inner - 25.0, 9.0, 25.0, 22.0)
            self._resize_rect = self._resize_btn_rect()
            hits = [h for h in hits if str(h.get("key", "")).startswith(("fav:", "big:"))]
            hits.append({"key": "move_btn", "rect": self._move_rect, "cmd": "move_panel",
                         "arg": None, "tip_title": "Двигать панель",
                         "tip_hint": "ЛКМ и тяни — панель поедет за курсором · двойной клик — к краю"})
            hits.append({"key": "focus_btn", "rect": self._focus_rect, "cmd": "toggle_focus",
                         "arg": None, "tip_title": "Вернуть шапку и подвал",
                         "tip_hint": "ЛКМ — карта, тип, сторона, поиск и кнопки вернутся · "
                                     + self._kb_short("toggle_focus")})
            hits.append({"key": "resize_btn", "rect": self._resize_rect, "cmd": "resize_panel",
                         "arg": None, "tip_title": "Размер панели",
                         "tip_hint": "ЛКМ и тяни — больше/меньше, уже/шире, наискосок · "
                                     "двойной клик — вернуть 720 px и высоту экрана"})
        self._cards_top = cards_top
        self._cards_bottom = footer_top - 4.0
        self._toast_rect = (PAD, cards_top + 4.0, inner, 22.0)
        # пагинация
        avail = max(80.0, self._cards_bottom - cards_top)
        pages, cur, cur_h = [], [], 0.0
        for r in filtered:
            m = self._card_metrics(r)
            r["_m"] = m
            if m.get("stack"):
                # Фото во всю ширину: карточка крупная, на экране она одна.
                if cur:
                    pages.append(cur)
                    cur, cur_h = [], 0.0
                pages.append([r])
                continue
            need = m["height"] if not cur else m["height"] + 10.0
            if cur and cur_h + need > avail:
                pages.append(cur)
                cur, cur_h, need = [], 0.0, m["height"]
            cur.append(r)
            cur_h += need
        if cur or not pages:
            pages.append(cur)
        self._pages = pages
        if self.page >= len(pages):
            self.page = max(0, len(pages) - 1)
        # звёзды и hit-ректы карточек текущей страницы
        self._page_rects = []
        cy = cards_top
        page_rows = pages[self.page] if pages and self.page < len(pages) else []
        if len(page_rows) == 1:
            m1 = page_rows[0].get("_m") or {}
            if m1.get("stack") and m1["height"] < avail:
                cy = cards_top + (avail - m1["height"]) / 2.0
        for r in page_rows:
            m = r.get("_m") or self._card_metrics(r)
            card_rect = (PAD, cy, inner, m["height"])
            fav_rect = (PAD + inner - 16.0 - 26.0, cy + 11.0, 26.0, 21.0)
            active = r["id"] in self._fav_ids()
            hits.append({"key": f"fav:{r['id']}", "rect": fav_rect, "cmd": "toggle_favorite",
                         "arg": r["id"], "tip_title": "★ В избранном" if active else "☆ В избранное",
                         "tip_hint": "ЛКМ — " + ("убрать из избранного" if active else "добавить в избранное") + " этой карты"})
            big_rect = (fav_rect[0] - 32.0, fav_rect[1], 26.0, 21.0)
            hits.append({"key": f"big:{r['id']}", "rect": big_rect, "cmd": "open_big",
                         "arg": r["id"], "tip_title": "Крупно: куда и откуда",
                         "tip_hint": "ЛКМ — оба кадра на всю панель с инструкцией и setpos"})
            self._page_rects.append((r, m, cy, card_rect, fav_rect, active))
            cy += m["height"] + 10.0
        if self.help_open:
            hcw = max(78.0, self._ms(self.f_small, "× Закрыть") + 22.0)
            hc = (PAD + inner - hcw, cards_top + 6.0, hcw, 24.0)
            hs = (PAD, self._cards_bottom - 28.0, 150.0, 24.0)
            hq = (PAD + inner - 156.0, self._cards_bottom - 28.0, 156.0, 24.0)
            self._help_close_rect = hc
            self._help_studio_rect = hs
            self._help_quit_rect = hq
            hits.append({"key": "help_close", "rect": hc, "cmd": "close_help", "arg": None,
                         "tip_title": "Закрыть помощь", "tip_hint": "ЛКМ — вернуться к карточкам"})
            hits.append({"key": "help_studio", "rect": hs, "cmd": "open_studio", "arg": None,
                         "tip_title": "Открыть Студию", "tip_hint": "ЛКМ — конструктор: бинды, тема, свои раскидки, обновления"})
            hits.append({"key": "help_quit", "rect": hq, "cmd": "quit", "arg": "ask",
                         "tip_title": "Выгрузить оверлей из памяти",
                         "tip_hint": ("Ещё раз — и процесс завершится" if getattr(self, "_quit_armed", False) else
                                      "ЛКМ — полностью закрыть оверлей: процесс завершится, бинд его не откроет; "
                                      "второй клик подтверждает")})
        self.hits = hits
        self._page_info = (len(pages), len(filtered))
        return pages

    def _resize_btn_rect(self):
        """Кнопка размера «↙↗»: тянется мышью, меняя ширину и высоту панели."""
        inner = self.panel_w - 2 * 22.0
        if self.focus_mode:
            # В «только карточки» шапки нет — угол живёт в низу панели.
            return (22.0 + inner - 34.0, self.panel_h - 30.0, 28.0, 24.0)
        return (22.0 + inner - 118.0, 14.5, 25.0, 22.0)

    def _persist_layout(self, **kw):
        """Сохраняет часть раскладки (размер панели, фокус) в config.json."""
        self.cfg.setdefault("layout", {}).update(kw)
        try:
            cfg = ncfg.load_config()
            lay = dict(cfg.get("layout") or {})
            lay.update(kw)
            cfg["layout"] = lay
            ncfg.save_config(cfg)
        except Exception:  # noqa: BLE001
            _log_error("overlay-error.log", traceback.format_exc())

    def _set_focus(self, on):
        """«Только карточки»: спрятать шапку и подвал, оставить подсказки."""
        on = bool(on)
        if on == self.focus_mode:
            return self.status()
        self.focus_mode = on
        if on:
            self.help_open = False
        self._persist_layout(focus_mode=on)
        self.hover = None
        self.render()
        return self.status()

    def _cancel_resize_jobs(self):
        """Снимает отложенные перерисовку и перенос геометрии при ресайзе."""
        for attr in ("_resize_render_job", "_resize_geo_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attr, None)
        self._resize_target = None

    def _resize_press(self, event):
        """ЛКМ по кнопке-углу: тянем размер (наискосок). Двойной — сброс."""
        import time as _time
        now = _time.monotonic()
        if now - getattr(self, "_resize_click_ts", 0.0) < 0.45:
            self._resize_click_ts = 0.0
            self._cancel_resize_jobs()
            self._resize = None
            self._persist_layout(panel_width=720, panel_height=0)
            self._apply_geometry()
            self.render()
            return
        self._resize_click_ts = now
        self._cancel_resize_jobs()
        self._resize = {"sx": int(event.x_root), "sy": int(event.y_root),
                        "w": float(self.panel_w), "h": float(self.panel_h),
                        "wx": int(self.root.winfo_x()),
                        "lw": int(self.panel_w), "lh": int(self.panel_h)}
        try:
            self.canvas.configure(cursor="bottom_right_corner")
        except Exception:  # noqa: BLE001
            pass
        self._update_click_through()

    def _resize_move(self, event):
        d = self._resize
        if d is None:
            return
        ox, oy, sw, sh = self._monitor_rect()
        dw = (int(event.x_root) - d["sx"]) / max(0.1, self.dpi)
        dh = (int(event.y_root) - d["sy"]) / max(0.1, self.dpi)
        margin = int(self.cfg["layout"].get("margin", 16))
        w = max(420.0, min(d["w"] + dw,
                           max(420.0, (sw - 2 * margin) / max(0.1, self.dpi))))
        h = max(280.0, min(d["h"] + dh,
                           max(280.0, (sh - 2 * margin) / max(0.1, self.dpi))))
        self.panel_w, self.panel_h = int(round(w)), int(round(h))
        pw, ph = int(round(self.panel_w * self.dpi)), int(round(self.panel_h * self.dpi))
        side = "left" if self.cfg["layout"].get("side") == "left" else "right"
        try:
            px = int(self.cfg["layout"].get("pos_x", -1))
        except (TypeError, ValueError):
            px = -1
        if px >= 0:
            x = d["wx"]
        elif side == "left":
            x = ox + int(round(int(self.cfg["layout"]["margin"]) * self.dpi))
        else:
            x = ox + sw - pw - int(round(int(self.cfg["layout"]["margin"]) * self.dpi))
        x = max(ox, min(x, ox + max(0, sw - pw)))
        # Геометрию окна двигаем на простое цикла событий одним пакетом:
        # на Windows каждый root.geometry() — отдельный WM-обмен, десятки
        # вызовов в секунду и давали рывки при перетаскивании.
        self._resize_target = (pw, ph, x, oy)
        if getattr(self, "_resize_geo_job", None) is None:
            self._resize_geo_job = self._after_idle(self._resize_apply_geometry)
        # Раскладку (500+ карточек, переносы текста, фото) пересобираем
        # ступенями по 8 px: между ступенями окно уже сменило размер, а
        # содержимое отстаёт максимум на 7 px и не дёргает кадр.
        step = RESIZE_LAYOUT_STEP
        lw = min(self.panel_w, max(420, self.panel_w - (self.panel_w % step)))
        lh = min(self.panel_h, max(280, self.panel_h - (self.panel_h % step)))
        if (lw, lh) != (d.get("lw"), d.get("lh")):
            d["lw"], d["lh"] = lw, lh
            if getattr(self, "_resize_render_job", None) is None:
                try:
                    self._resize_render_job = self.root.after(16, self._resize_render)
                except Exception:  # noqa: BLE001
                    self._resize_render_job = None
                    self._resize_render()

    def _after_idle(self, fn):
        """after_idle с запасным вариантом для тестовых заглушек root."""
        try:
            return self.root.after_idle(fn)
        except Exception:  # noqa: BLE001
            fn()
            return None

    def _resize_apply_geometry(self):
        self._resize_geo_job = None
        if self._resize is None:
            return
        target = getattr(self, "_resize_target", None)
        if not target:
            return
        pw, ph, x, y = target
        try:
            self.root.geometry(f"{pw}x{ph}+{x}+{y}")
            self.canvas.configure(width=pw, height=ph)
        except Exception:  # noqa: BLE001
            pass

    def _resize_render(self):
        self._resize_render_job = None
        d = self._resize
        if d is None:
            return
        # Сначала применяем последнюю геометрию окна, потом рисуем ступень.
        job = getattr(self, "_resize_geo_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:  # noqa: BLE001
                pass
            self._resize_apply_geometry()
        lw = int(d.get("lw", self.panel_w))
        lh = int(d.get("lh", self.panel_h))
        aw, ah = self.panel_w, self.panel_h
        # Кэш метрик карточек ключуется размером панели: на каждую ступень
        # ресайза старые записи уже не нужны, чистим, чтобы не копить память.
        cache = getattr(self, "_card_cache", None)
        if cache is not None:
            cache.clear()
        # render() рисует по self.panel_w/h: временно подставляем ступень
        # раскладки, окно при этом уже реального размера.
        self.panel_w, self.panel_h = lw, lh
        try:
            self.render()
        finally:
            self.panel_w, self.panel_h = aw, ah

    def _resize_end(self):
        if self._resize is None:
            return
        self._resize = None
        self._cancel_resize_jobs()
        try:
            self.canvas.configure(cursor="")
        except Exception:  # noqa: BLE001
            pass
        self._persist_layout(panel_width=int(self.panel_w), panel_height=int(self.panel_h))
        self._apply_geometry()
        self.render()
        self._update_click_through()

    def _parse_size_arg(self, arg):
        """«800x900» → (800, 900); мусор → (None, None)."""
        try:
            a, b = str(arg).lower().replace("х", "x").split("x", 1)
            return int(float(a)), int(float(b))
        except (TypeError, ValueError):
            return None, None

    def _set_panel_size(self, w, h):
        """Задать размер панели вручную (как перетаскиванием угла)."""
        ox, oy, sw, sh = self._monitor_rect()
        d = max(0.1, getattr(self, "dpi", 1.0))
        w = max(420, min(int(w), max(420, int(sw / d) - 8)))
        # h = 0 — «авто»: высота на весь монитор (как ползунок «Высота панели»).
        h_cfg = max(0, min(int(h), max(280, int(sh / d) - 8)))
        self.panel_w = w
        self.panel_h = h_cfg or max(280, int((sh - 2 * int(self.cfg["layout"].get("margin", 16))) / d))
        h = h_cfg
        self._resize = None
        self._cancel_resize_jobs()
        self._persist_layout(panel_width=w, panel_height=h)
        if getattr(self, "root", None) is not None:
            self._apply_geometry()
            pw, ph = int(round(w * d)), int(round(h * d))
            self.canvas.configure(width=pw, height=ph)
        cache = getattr(self, "_card_cache", None)
        if cache is not None:
            cache.clear()
        self.render()

    def _paginate(self, filtered):
        return self._layout_for_width(filtered)

    def _subtitle_text(self) -> str:
        """Подзаголовок шапки: база, свои раскидки и версия сборки."""
        own = sum(1 for r in self.lineups if r.get("custom"))
        # Версия — первой: подзаголовок обрезается на узкой панели, а версия
        # сборки должна оставаться видимой.
        return (f"v{ncfg.APP_VERSION} · {self.total} раскидок · {len(self.maps)} карт"
                + f" · {ncfg.SOURCES_LABEL}" + (f" · своих: {own}" if own else ""))

    def render(self):
        if not self.visible:
            return
        th = self._theme()
        self._validate()
        c = self.canvas
        c.delete("all")
        W, H, PAD = float(self.panel_w), float(self.panel_h), 22.0
        inner = W - 2 * PAD
        flt = self._filtered()
        pages = self._layout_for_width(flt)
        # панель
        c.create_rectangle(0, 0, W, H, fill=th["bg"], outline=th["panel_border"], width=1)
        if self.focus_mode:
            self._draw_focus_button(th)
            self._draw_move_button(th)
            self._draw_resize_button(th)
            if self.help_open:
                self._draw_help()
            else:
                self._draw_cards()
            if getattr(self, "big_open", False):
                self._draw_big()
                self._toast_rect = (PAD, 6.0, self.panel_w - 2 * PAD, 22.0)
                self._draw_toast()
            else:
                self._draw_toast()
                self._draw_hover_tip()
            if abs(self.dpi - 1.0) > 1e-6:
                c.scale("all", 0, 0, self.dpi, self.dpi)
            return
        c.create_rectangle(PAD, 18, PAD + 4, 60, fill=th["accent"], outline="")
        for txt, lx, ly, anch in getattr(self, "_labels", ()):
            self._text(lx, ly, txt, self.f_small, th["muted"], anchor=anch)
        title_y = getattr(self, "_title_y", 12.0)
        # страница и ? — считаем заранее: на узкой панели заголовок обрезаем,
        # иначе он наезжает на «1 / 100» (видно при 560 px и font_scale 1.25).
        pg = f"{self.page + 1} / {len(pages)}"
        pg_w = self._ms(self.f_chip, pg)
        # Кнопки шапки занимают полосу [inner-118 … inner]: счётчик и заголовок
        # обрезаем по её левому краю, иначе на 720 px «1 / 36» уходит под «▣».
        pg_right = PAD + inner - 118.0 - 12.0
        title = self._elide(self.cfg["texts"]["title"], self.f_title,
                            max(40.0, (pg_right - pg_w) - (PAD + 14)))
        self._text(PAD + 14, title_y, title, self.f_title, th["text"])
        sub = self._subtitle_text()
        self._text(PAD + 14, getattr(self, "_sub_y", 43.0),
                   self._elide(sub, self.f_sub,
                               getattr(self, "_sub_max_w", inner - 28.0)),
                   self.f_sub, th["muted"])
        if pg_right > PAD + 60.0:
            self._text(pg_right, title_y + self._lh(self.f_title) / 2.0, pg,
                       self.f_chip, th["accent"], anchor="e")
        self._draw_move_button(th)
        hx, hy, hw, hh = self._help_rect
        hov_h = self.hover == "help_btn"
        self._round_rect(hx, hy, hw, hh, 11, fill=(th["accent"] if self.help_open else ("#3a2838" if hov_h else th["chip_bg"])),
                         outline=th["accent"], width=1)
        self._text(hx + hw / 2, hy + hh / 2, "?", self.f_star,
                   ("#1c111a" if self.help_open else th["text"]), anchor="center")
        self._draw_focus_button(th)
        self._draw_resize_button(th)
        # поиск
        sx, sy, sw, sh = self._search_rect
        active = self.search_active
        self._round_rect(sx, sy, sw, sh, 8, fill=th["console_bg"],
                         outline=(th["accent"] if active else th["chip_border"]), width=2 if active else 1)
        if not active:
            qtxt = self.query or f"Поиск по словам… ({self._kb_short('toggle_search')})"
            self._text(sx + 10, sy + sh / 2, qtxt, self.f_sub,
                       th["text"] if self.query else th["dim"], anchor="w")
            if self.query and self._clear_rect:
                cx, cy, cw, ch = self._clear_rect
                self._round_rect(cx, cy, cw, ch, 5, fill=th["chip_bg"], outline="")
                self._text(cx + cw / 2, cy + ch / 2, "×", self.f_chip, th["text"], anchor="center")
        else:
            self.entry.configure(bg=th["console_bg"], fg=th["text"], font=self.f_sub)
            self.entry.place(x=int((sx + 8) * self.dpi), y=int((sy + 4) * self.dpi),
                             width=int((sw - 16) * self.dpi), height=int((sh - 8) * self.dpi))
        # чипы/кнопки hits — рисуем по типам
        for rec in self.hits:
            key = rec["key"]
            if key in ("help_btn", "move_btn", "search_box", "search_clear"):
                continue
            if (key.startswith("fav:") or key.startswith("big:")
                    or key in ("help_close", "help_studio", "help_quit")):
                continue
            if key.startswith("footer:") or "text" not in rec:
                # В «только карточки» в hits лежат только кнопки-иконки.
                continue
            x, y, w, h = rec["rect"]
            hov = self.hover == key
            accent = rec.get("accent") or th["accent"]
            if rec.get("active"):
                self._round_rect(x, y, w, h, h / 2, fill=accent, outline=("#fff0f6" if hov else accent), width=1)
                fg = "#1c111a"
            else:
                self._round_rect(x, y, w, h, h / 2, fill=("#3a2838" if hov else th["chip_bg"]),
                                 outline=(accent if hov else th["chip_border"]), width=1)
                fg = th["text"] if hov else accent
            self._text(x + w / 2, y + h / 2, rec["text"], self.f_chip, fg, anchor="center")
        # горизонтальная линия
        yline = self._hline_y
        c.create_line(PAD, yline, PAD + inner, yline, fill=th["panel_border"])
        # найдено (справа на строке «СТОРОНА», место под него зарезервировано в раскладке)
        fx_, fy_, found = self._found_pos
        self._text(fx_, fy_, found, self.f_sub, th["muted"], anchor="e")
        # карточки или помощь
        if self.help_open:
            self._draw_help()
        else:
            self._draw_cards()
        # подвал
        if self._footer_buttons:
            fy = self._footer_buttons[0]["rect"][1]
            fh = self._footer_buttons[0]["rect"][3]
            hint_col = th["dim"]
            if self.search_active:
                hint = "Enter — ок · Esc — выйти"
            elif self.query:
                hint = f"× — очистить · {self._kb_short('toggle_search')} — изменить"
            elif self.cfg["texts"].get("footer_hint"):
                hint = self.cfg["texts"]["footer_hint"]
            elif getattr(self, "update_available", ""):
                hint = (f"Есть обновление {self.update_available} — "
                        f"{self._kb_short('open_studio')}: Студия → Обновления")
            elif self.mouse_mode:
                hint = f"Мышь вкл: колесо — стр. · {self._kb_short('toggle_mouse')} — выкл"
            else:
                hint = f"ЛКМ — кнопки · {self._kb_short('toggle_mouse')} мышь · {self._kb_short('toggle_search')} поиск"
            avail_w = self._footer_buttons[0]["rect"][0] - PAD - 10.0
            if avail_w > 24.0:
                while hint and self._ms(self.f_small, hint) > avail_w:
                    hint = hint[:-2].rstrip() + "…"
                self._text(PAD, fy + fh / 2, hint, self.f_small, hint_col, anchor="w")
            for b in self._footer_buttons:
                x, y, w, h = b["rect"]
                hov = self.hover == b["key"]
                self._round_rect(x + 0.5, y + 0.5, w - 1, h - 1, 7,
                                 fill=("#3a2838" if hov else th["chip_bg"]),
                                 outline=(th["accent"] if hov else th["chip_border"]), width=1)
                self._text(x + w / 2, y + h / 2, b["label"], self.f_small,
                           th["text"] if not hov else "#fff", anchor="center")
        if getattr(self, "big_open", False):
            self._draw_big()
        else:
            self._draw_hover_tip()
        if abs(self.dpi - 1.0) > 1e-6:
            # Вся вёрстка выше — в логических пикселях (96 dpi); переносим её в
            # физические пиксели окна одним масштабированием.
            c.scale("all", 0, 0, self.dpi, self.dpi)
        if self.search_active:
            self.entry.lift()
        self._rendered = True
        self._schedule_prewarm()

    def _schedule_prewarm(self, delay: int = 250) -> None:
        """Досчитать высоты карточек в фоне: тогда переключение карт мгновенное."""
        if getattr(self, "_prewarm_job", None) is not None:
            return
        try:
            self._prewarm_job = self.root.after(delay, self._prewarm_step)
        except Exception:  # noqa: BLE001
            self._prewarm_job = None

    def _prewarm_step(self, budget: float = 0.018) -> None:
        self._prewarm_job = None
        if not self.lineups:
            return
        sig = (bool(self.images), bool(self.minimap), self.panel_w, self.dpi,
               round(float(self.scale), 3),
               float(self.cfg["layout"].get("thumb_width") or 0),
               int(self.cfg["layout"].get("thumb_height") or 0))
        if sig != getattr(self, "_prewarm_sig", None) or not hasattr(self, "_prewarm_order"):
            self._prewarm_sig = sig
            self._prewarm_i = 0
            # Сначала карта, которая открыта сейчас, потом остальные.
            self._prewarm_order = sorted(range(len(self.lineups)),
                                         key=lambda i: self.lineups[i].get("map") != self.map_slug)
        order = self._prewarm_order
        i = self._prewarm_i
        t0 = time.perf_counter()
        while i < len(order) and time.perf_counter() - t0 < budget:
            try:
                self._card_metrics(self.lineups[order[i]])
            except Exception:  # noqa: BLE001
                pass
            i += 1
        self._prewarm_i = i
        if i < len(order):
            try:
                self._prewarm_job = self.root.after(15, self._prewarm_step)
            except Exception:  # noqa: BLE001
                self._prewarm_job = None
        else:
            # Все высоты готовы — заранее декодируем фото следующей страницы.
            try:
                self.root.after(80, self._prewarm_images)
            except Exception:  # noqa: BLE001
                pass

    def _prewarm_images(self) -> None:
        """Декодировать фото соседних страниц заранее (листание без рывка)."""
        try:
            pages = getattr(self, "_pages", None) or []
        except Exception:  # noqa: BLE001
            return
        for idx in (self.page + 1, self.page - 1):
            if not (0 <= idx < len(pages)):
                continue
            for r in pages[idx][:4]:
                m = r.get("_m") or {}
                if not m.get("use_img"):
                    continue
                for fr in (m.get("frames") or []):
                    self._get_photo(fr["path"], int(round(fr["w"] * self.dpi)),
                                    int(round(m["thumb_h"] * self.dpi)))

    def _draw_cards(self):
        setpos_hits: list[dict] = []
        th = self._theme()
        c = self.canvas
        if not self._page_rects:
            tokens = [t for t in search_norm(self.query).split() if t]
            if tokens and self.fav_only:
                msg, hint = "Среди избранных ничего не найдено", f"{self._kb_short('toggle_search')} — изменить запрос · ★ — выключить фильтр"
            elif tokens:
                q = self.query.strip()[:30]
                msg, hint = f"Ничего не найдено по «{q}»", f"{self._kb_short('toggle_search')} — изменить запрос · × — очистить"
            elif self.fav_only:
                msg, hint = "На этой карте пока нет избранных", "Нажми ☆ на карточке (или включи режим мыши), чтобы добавить"
            else:
                msg, hint = "Для выбранных фильтров раскидок нет", f"Смени тип ({self._kb_short('next_type')}) или сторону ({self._kb_short('next_side')})"
            cx, cy = self.panel_w / 2, (self._cards_top + self._cards_bottom) / 2
            self._text(cx, cy - 10, msg, self.f_card_title, th["muted"], anchor="center")
            self._text(cx, cy + 14, hint, self.f_small, th["dim"], anchor="center")
            return
        base_index = sum(len(p) for p in self._pages[:self.page])
        for i, (r, m, cy, card_rect, fav_rect, active) in enumerate(self._page_rects):
            x, y, w, h = card_rect
            self._round_rect(x, y, w, h, 10, fill=th["card_bg"], outline=th["card_border"], width=1)
            tc = {"smoke": "#9cc4f5", "flash": "#ffd866", "molotov": "#ff9a62", "he": "#ff6b7a"}.get(r.get("type"), th["accent"])
            c.create_rectangle(x, y + 10, x + 3, y + h - 10, fill=tc, outline="")
            cx, cyy = x + 16, y + 11
            # пилюли: тип, сторона, бейдж
            px = cx
            for txt, col in [(TYPE_LABEL.get(r.get("type"), "?"), tc),
                             (SIDE_RU.get(r.get("side"), "T/CT"), {"t": "#ffb86c", "ct": "#89b4fa", "any": "#cba6f7"}.get(r.get("side"), "#cba6f7"))]:
                tw = self._ms(self.f_small, txt) + 16
                self._round_rect(px, cyy, tw, 19, 6, fill=col, outline=col, width=1)
                self._text(px + tw / 2, cyy + 9.5, txt, self.f_small, "#1c111a", anchor="center")
                px += tw + 5
            if r.get("community"):
                bt_variants = ("COMMUNITY · БЕЗ SETPOS · НЕ ПРОВЕРЕНО",
                               "COMMUNITY · БЕЗ SETPOS", "COMMUNITY")
                bcol = th["warn"]
            elif r.get("custom"):
                bt_variants = ("СВОЯ РАСКИДКА" + ("" if r.get("hasSetpos") else " · БЕЗ SETPOS"),
                               "СВОЯ")
                bcol = th["accent"]
            else:
                bt_variants = ()
                bcol = tc
            bt = ""
            for cand in bt_variants:
                if self._ms(self.f_small, cand) + 16 < x + w - 80 - px:
                    bt = cand
                    break
            if bt:
                tw = self._ms(self.f_small, bt) + 16
                if px + tw < x + w - 80:
                    self._round_rect(px, cyy, tw, 19, 6, fill=th["chip_bg"], outline=bcol, width=1)
                    self._text(px + tw / 2, cyy + 9.5, bt, self.f_small, bcol, anchor="center")
            # индекс и звезда
            idx_txt = f"#{base_index + i + 1}"
            fx, fy, fw, fh = fav_rect
            # Кнопка «крупно» слева от звезды: свой кадр на всю панель.
            gx, gy, gw, gh = fx - 32.0, fy, 26.0, 21.0
            ghov = self.hover == f"big:{r['id']}"
            self._round_rect(gx, gy, gw, gh, 6,
                             fill=("#3a2838" if ghov else th["card_bg"]),
                             outline=(th["accent"] if ghov else th["card_border"]), width=1)
            self._text(gx + gw / 2, gy + gh / 2, "↗", self.f_star,
                       (th["accent"] if ghov else th["muted"]), anchor="center")
            self._text(gx - 4, cyy + 9.5, idx_txt, self.f_small, th["dim"], anchor="e")
            hov = self.hover == f"fav:{r['id']}"
            self._round_rect(fx, fy, fw, fh, 6,
                             fill=(th["warn"] if active and hov else (th["chip_bg"] if hov else th["card_bg"])),
                             outline=(th["warn"] if active or hov else th["card_border"]), width=1)
            self._text(fx + fw / 2, fy + fh / 2, "★" if active else "☆", self.f_star,
                       (th["warn"] if active else (th["text"] if hov else th["muted"])), anchor="center")
            cyy += 21 + 6
            title_h = m["title_h"]
            self._text(cx, cyy, m["title"], self.f_card_title, th["text"], width=m["cw"])
            cyy += title_h + 7
            body_x = cx
            if m["use_img"]:
                tw, th_h = int(m["thumb_w"]), int(m["thumb_h"])
                # Крупная карточка: фото по центру карточки (по бокам остаются
                # поля, если высота экрана не дала развернуть его на всю ширину).
                thumb_x = (cx + max(0.0, (m["cw"] - tw) / 2.0)
                           if m.get("stack") else cx)
                frames = m.get("frames") or []
                drawn = False
                if frames:
                    # Кадры подписаны по шагам броска: 1 — откуда, 2 — лупа, 3 — куда.
                    fx = thumb_x
                    for fr in frames:
                        fw = int(round(fr["w"]))
                        photo = self._get_photo(fr["path"], int(round(fw * self.dpi)),
                                                int(round(th_h * self.dpi)))
                        if photo is not None:
                            c.create_image(fx, cyy, image=photo, anchor="nw")
                            drawn = True
                        else:
                            c.create_rectangle(fx, cyy, fx + fw, cyy + th_h,
                                               fill=th["console_bg"], outline=th["panel_border"])
                        c.create_rectangle(fx, cyy, fx + fw, cyy + th_h,
                                           outline=th["panel_border"])
                        if fr.get("label"):
                            self._frame_caption(fx, cyy, fw, fr["label"])
                        if fr.get("aim"):
                            self._draw_aim_zoom(fr["path"], fx, cyy, fw, th_h,
                                                fr.get("point"))
                        fx += fw
                if not drawn:
                    photo = self._get_photo(self._img_path(r["id"]),
                                            int(round(tw * self.dpi)), int(round(th_h * self.dpi)))
                    if photo is not None:
                        c.create_image(thumb_x, cyy, image=photo, anchor="nw")
                        c.create_rectangle(thumb_x, cyy, thumb_x + tw, cyy + th_h, outline=th["panel_border"])
                        if r.get("community"):
                            cap = FRAME_CAPTION_VIDEO
                        elif r.get("photoKind") == "aim":
                            cap = FRAME_CAPTION_AIM_VIEW
                        else:
                            cap = FRAME_CAPTION_BOTH
                        self._frame_caption(thumb_x, cyy, tw, cap)
                    else:
                        c.create_rectangle(thumb_x, cyy, thumb_x + tw, cyy + th_h,
                                           fill=th["console_bg"], outline=th["panel_border"])
                        self._text(thumb_x + tw / 2, cyy + th_h / 2, "ФОТО-ПОДСКАЗКА",
                                   self.f_small, th["dim"], anchor="center")
                        self._text(thumb_x + tw / 2, cyy + th_h / 2 + 15, "не удалось загрузить фото",
                                   self.f_small, th["dim"], anchor="center")
                if m.get("stack"):
                    # Фото во всю ширину, инструкция и setpos — под ним.
                    col_x, col_w = cx, m["cw"]
                    ty = cyy + th_h + 8
                else:
                    col_x = body_x + tw + 12
                    col_w = m["col_w"]
                    ty = cyy
            else:
                col_x, col_w = body_x, m["cw"]
                ty = cyy
            if m.get("guide"):
                self._text(col_x, ty, m["guide"], self.f_small, "#e7d4e1", width=col_w)
                ty += self._wrap_lines(m["guide"], self.f_small, col_w) * self._lh(self.f_small) + 4
            if m.get("use_mm"):
                self._draw_minimap_win(r, col_x, ty, m["mm_size"])
                ty += m["mm_size"] + 6
            if m["console"]:
                cons_lines = self._wrap_lines(m["console"], self.f_mono, col_w - 16)
                ch = cons_lines * self._lh(self.f_mono) + 14
                self._round_rect(col_x, ty, col_w, ch, 6, fill=th["console_bg"], outline=th["chip_border"], width=1)
                self._text(col_x + 8, ty + 7, m["console"], self.f_mono, "#ffe6f3", width=col_w - 16)
                setpos_hits.append({"key": f"setpos:{r['id']}", "rect": (col_x, ty, col_w, ch),
                                    "cmd": "copy_setpos", "arg": r["id"],
                                    "tip_title": "Копировать setpos",
                                    "tip_hint": "ЛКМ — скопировать строку «setpos …; setang …» "
                                                "в буфер обмена · " + self._kb_short("copy_setpos")})
                ty += ch + 5
            if m["desc"]:
                self._text(col_x, ty, m["desc"], self.f_small, "#c9b1c3", width=col_w)
        # Строки setpos попадают в привязку кликов этой же отрисовки (и не
        # дублируются, если карточки перерисовываются повторно).
        self.hits = [h for h in self.hits
                     if not str(h.get("key", "")).startswith("setpos:")] + setpos_hits

    def _open_big(self, rid: str | None = None) -> bool:
        """Открыть крупный кадр и запомнить всю текущую выборку для листания.

        Открывается переданная раскидка (кнопка ↗ на карточке), иначе та, что
        под курсором, иначе первая с кадрами. Внутри крупного кадра работают
        колесо, Win+F5/F6 и стрелки на панели: можно пролистать все раскидки
        текущего фильтра, не закрывая кадр.
        """
        ids = [r["id"] for r in self._filtered()]
        if not ids:
            return False
        if not rid:
            hv = str(getattr(self, "hover", "") or "")
            rid = hv[4:] if hv.startswith("fav:") else ""
        idx = ids.index(rid) if rid in ids else None
        if idx is None:
            idx = next((i for i, rid2 in enumerate(ids)
                        if self.images and self._photo_files(rid2)), 0)
        self.big_ids = ids
        self.big_index = idx
        self.big_id = ids[idx]
        self.big_open = True
        self._sync_page_for_big()
        return True

    def _sync_page_for_big(self) -> None:
        """Страница карточек следует за крупным кадром: после закрытия видно,
        где остановился."""
        if not self.big_id:
            return
        for i, pg in enumerate(getattr(self, "_pages", None) or []):
            if any(r.get("id") == self.big_id for r in pg):
                self.page = i
                return

    def _big_step(self, delta: int) -> bool:
        """Следующая/предыдущая раскидка внутри крупного кадра (по кругу)."""
        if not self.big_open or not self.big_ids:
            return False
        self.big_index = (self.big_index + delta) % len(self.big_ids)
        self.big_id = self.big_ids[self.big_index]
        self._sync_page_for_big()
        self.render()
        return True

    def _close_big(self) -> None:
        if not self.big_open:
            return
        self.big_open = False
        self.big_id = None
        self.big_ids = []
        self.big_index = 0
        self._update_click_through()
        self.render()

    def _draw_big(self) -> None:
        """Крупный кадр раскидки: «куда прилетает» и «откуда кидаешь» во весь оверлей."""
        r = self._by_id.get(self.big_id or "")
        if r is None:
            self.big_open = False
            return
        th = self._theme()
        c = self.canvas
        hits = getattr(self, "hits", None)
        if hits is None:
            hits = self.hits = []
        W, H, PAD = float(self.panel_w), float(self.panel_h), 22.0
        c.create_rectangle(0, 0, W, H, fill=th["bg"], outline=th["panel_border"], width=1)
        # ---- заголовок
        head_w = W - 2 * PAD - 96.0
        title = f"{r.get('titleFrom') or ''}  →  {r.get('titleTo') or ''}".strip(" →") or "Раскидка"
        self._text(PAD + 14, 16, self._fit_lines(title, self.f_title, head_w, 2),
                   self.f_title, th["text"])
        bits = [TYPE_LABEL.get(r.get("type"), ""), SIDE_RU.get(r.get("side"), ""),
                next((m["name"] for m in self.maps if m["slug"] == r.get("map")),
                     str(r.get("map") or ""))]
        self._text(PAD + 14, 44, " · ".join(b for b in bits if b), self.f_sub, th["muted"])
        frame_top = 78.0
        # ---- кнопка закрытия
        self._big_close_rect = (W - PAD - 30.0, 16.0, 30.0, 26.0)
        bx, by, bw, bh = self._big_close_rect
        hov_x = self.hover == "big_close"
        self._round_rect(bx, by, bw, bh, 7, fill=("#3a2838" if hov_x else th["chip_bg"]),
                         outline=(th["accent"] if hov_x else th["chip_border"]), width=1)
        self._text(bx + bw / 2, by + bh / 2, "×", self.f_chip, th["text"], anchor="center")
        hits.append({"key": "big_close", "rect": self._big_close_rect,
                          "cmd": "close_big", "arg": None,
                          "tip_title": "Закрыть крупный кадр",
                          "tip_hint": "ЛКМ — вернуться к карточкам"})
        # ---- размеры кадров и текста (блок центрируется по высоте панели)
        files = self._photo_files(r["id"])
        avail_w = W - 2 * PAD
        avail_h = max(80.0, (H - PAD - 44.0) - 78.0)
        lh = self._lh(self.f_small)
        guide = ncfg.lineup_guide_text(r)
        console = (r.get("console") or "").strip()
        if console and not console.startswith("setpos"):
            console = ""
        if console and self.hide_setpos:
            console = ""
        note = ncfg.lineup_note(r)
        text_room = max(0.0, avail_h - 120.0)
        guide_txt = ""
        if guide:
            guide_txt = self._fit_lines(guide, self.f_small, avail_w,
                                        max(1, min(4, int(text_room // max(1.0, lh)))))
        guide_h = (self._wrap_lines(guide_txt, self.f_small, avail_w) * lh + 8) if guide_txt else 0.0
        cons_h = (self._wrap_lines(console, self.f_mono, avail_w - 16) * self._lh(self.f_mono) + 22
                  if console else 0.0)
        note_txt = ""
        note_h = 0.0
        if note:
            note_txt = self._fit_lines("Заметка: " + note, self.f_small, avail_w,
                                       max(1, min(3, int(text_room // max(1.0, lh)))))
            note_h = self._wrap_lines(note_txt, self.f_small, avail_w) * lh + 6
        if len(files) == 2:
            sizes = [self._frame_size(p) for p, _ in files]
            ars = [max(0.05, (s[0] / float(s[1] or 1))) if s else 1.0 for s in sizes]
            fh = min(avail_h, avail_w / sum(ars))
            fw_total = fh * sum(ars)
        else:
            ars = []
            fh = min(avail_h, avail_w * 9.0 / 16.0)
            fw_total = avail_w
        text_h = (12.0 + guide_h + cons_h + note_h) if (guide_h or cons_h or note_h) else 0.0
        top = frame_top + max(0.0, (avail_h - (fh + text_h)) / 2.0)
        # ---- кадры
        if len(files) == 2:
            fx = PAD + (avail_w - fw_total) / 2.0
            for i, ((path, label), ar) in enumerate(zip(files, ars)):
                fw = fh * ar
                photo = self._get_photo(path, int(round(fw * self.dpi)), int(round(fh * self.dpi)))
                if photo is not None:
                    c.create_image(fx, top, image=photo, anchor="nw")
                else:
                    c.create_rectangle(fx, top, fx + fw, top + fh,
                                       fill=th["console_bg"], outline=th["panel_border"])
                c.create_rectangle(fx, top, fx + fw, top + fh, outline=th["panel_border"])
                if label:
                    self._frame_caption(fx, top, fw, label, self.f_card_title)
                if i == 0:
                    self._draw_aim_zoom(path, fx, top, fw, fh,
                                        ncfg.lineup_aim_point(r))
                fx += fw
        else:
            fx = PAD + (avail_w - fw_total) / 2.0
            photo = self._get_photo(self._img_path(r["id"]), int(round(fw_total * self.dpi)),
                                    int(round(fh * self.dpi)))
            if photo is not None:
                c.create_image(fx, top, image=photo, anchor="nw")
            c.create_rectangle(fx, top, fx + fw_total, top + fh, outline=th["panel_border"])
            if r.get("community"):
                self._frame_caption(fx, top, fw_total, FRAME_CAPTION_VIDEO, self.f_card_title)
            elif r.get("photoKind") == "aim":
                self._frame_caption(fx, top, fw_total, FRAME_CAPTION_AIM_VIEW,
                                    self.f_card_title)
            else:
                self._frame_caption(fx, top, fw_total, FRAME_CAPTION_BOTH,
                                    self.f_card_title)
        # ---- текст под кадрами
        ty = top + fh + 12.0
        if guide_txt:
            self._text(PAD, ty, guide_txt, self.f_small, "#e7d4e1", width=avail_w)
            ty += guide_h
        if console:
            self._round_rect(PAD, ty, avail_w, cons_h - 8, 6, fill=th["console_bg"],
                             outline=th["chip_border"], width=1)
            self._text(PAD + 8, ty + 7, console, self.f_mono, "#ffe6f3", width=avail_w - 16)
            hits.append({"key": f"setpos:{r['id']}", "rect": (PAD, ty, avail_w, cons_h - 8),
                         "cmd": "copy_setpos", "arg": r["id"],
                         "tip_title": "Копировать setpos",
                         "tip_hint": "ЛКМ — скопировать строку «setpos …; setang …» · "
                                     + self._kb_short("copy_setpos")})
            ty += cons_h
        if note_txt:
            self._text(PAD, ty, note_txt, self.f_small, "#c9b1c3", width=avail_w)
        # ---- нижняя строка: листание раскидок, счётчик и подсказка
        ids = getattr(self, "big_ids", None) or []
        n = len(ids)
        idx = getattr(self, "big_index", 0)
        by = H - PAD - 26.0
        self._big_prev_rect = (PAD, by, 30.0, 24.0)
        self._big_next_rect = (PAD + 36.0, by, 30.0, 24.0)
        for key, rect, label in (("big_prev", self._big_prev_rect, "‹"),
                                 ("big_next", self._big_next_rect, "›")):
            x, y, w, h = rect
            hov = self.hover == key
            self._round_rect(x + 0.5, y + 0.5, w - 1, h - 1, 7,
                             fill=("#3a2838" if hov else th["chip_bg"]),
                             outline=(th["accent"] if hov else th["chip_border"]), width=1)
            self._text(x + w / 2, y + h / 2, label, self.f_star,
                       ("#fff" if hov else th["text"]), anchor="center")
        px = PAD + 74.0
        if n > 1:
            cnt = f"{idx + 1} / {n}"
            self._text(px, by + 12.0, cnt, self.f_chip, th["accent"], anchor="w")
            px += self._ms(self.f_chip, cnt) + 14.0
        hint = (f"Колесо / {self._kb_short('prev_page')}–{self._kb_short('next_page')} — "
                f"листать · ЛКМ мимо кнопок — закрыть")
        avail_w = W - PAD - px
        while hint and self._ms(self.f_small, hint) > avail_w:
            hint = hint[:-2].rstrip() + "…"
        self._text(px, by + 12.0, hint, self.f_small, th["dim"], anchor="w")
        for i, (key, rect) in enumerate((("big_prev", self._big_prev_rect),
                                         ("big_next", self._big_next_rect))):
            hits.append({"key": key, "rect": rect,
                              "cmd": "next_page" if key == "big_next" else "prev_page", "arg": None,
                              "tip_title": "Следующая раскидка" if key == "big_next" else "Предыдущая раскидка",
                              "tip_hint": "ЛКМ · колесо · " + self._kb_short("next_page" if key == "big_next" else "prev_page")})

    def _frame_tag(self, x, y, text):
        """Подпись кадра («КУДА» / «ОТКУДА») поверх картинки."""
        th = self._theme()
        w = self._ms(self.f_small, text) + 10
        self._round_rect(x, y, w, 15, 4, fill=th["console_bg"], outline=th["panel_border"], width=1)
        self._text(x + w / 2, y + 7.5, text, self.f_small, th["muted"], anchor="center")

    def _caption_label(self, variants, w, font=None):
        """Самый длинный вариант подписи, который влезает в полосу ширины w."""
        font = font or self.f_small
        if isinstance(variants, str):
            return variants
        for txt in variants:
            if self._ms(font, txt) + 14.0 <= w:
                return txt
        return variants[0]

    def _frame_caption(self, x, y, w, variants, font=None):
        """Тёмная полоса-подпись во всю ширину кадра — как шаг на примерах.

        Акцентная линия сверху, белый текст шага; длинная подпись сокращается
        («3 · КУДА ПРИЛЕТИТ» → «3 · КУДА» → «КУДА»), чтобы не обрезалась.
        """
        th = self._theme()
        font = font or self.f_small
        if w < 26:
            return
        text = self._caption_label(variants, w, font)
        band = self._lh(font) + 9.0
        c = self.canvas
        c.create_rectangle(x, y, x + w, y + band, fill="#170e14", outline="")
        c.create_rectangle(x, y, x + w, y + 2.0, fill=th["accent"], outline="")
        c.create_rectangle(x, y + band - 1.0, x + w, y + band, fill=th["card_border"], outline="")
        self._text(x + 7.0, y + band / 2.0, text, font, "#ffeaf5", anchor="w")

    def _draw_aim_zoom(self, path, fx, fy, fw, fh, point=None):
        """Лупа «2 · куда целиться» в углу кадра «откуда кидать».

        Сайты-справочники показывают прицел отдельным шагом; здесь он врезан
        в кадр — видно и откуда стоишь, и во что целишься.
        """
        size = min(float(fw), float(fh)) * 0.46
        if size < 44.0:
            # Меньшая врезка только мешает: на узкой карточке лупу не рисуем.
            return
        th = self._theme()
        zx = fx + fw - size - 5.0
        zy = fy + fh - size - 5.0
        photo = self._get_zoom(path, max(1, int(round(size * self.dpi))),
                               max(1, int(round(size * self.dpi))), point)
        c = self.canvas
        if photo is None:
            self._round_rect(zx, zy, size, size, 6, fill=th["console_bg"],
                             outline=th["accent"], width=1)
            return
        c.create_image(zx, zy, image=photo, anchor="nw")
        # Прицел: крест с тёмной обводкой, чтобы читался на любом фоне.
        cx, cy = zx + size / 2.0, zy + size / 2.0
        arm = max(5.0, size * 0.13)
        for col, lw in (("#0c0810", 3.4), (th["accent"], 1.4)):
            c.create_line(cx - arm, cy, cx + arm, cy,
                          fill=col, width=max(1, int(round(lw * self.dpi))))
            c.create_line(cx, cy - arm, cx, cy + arm,
                          fill=col, width=max(1, int(round(lw * self.dpi))))
        self._round_rect(zx + 0.5, zy + 0.5, size - 1.0, size - 1.0, 6,
                         outline=th["accent"], width=1)
        self._frame_caption(zx, zy, size, FRAME_CAPTION_AIM)

    def _draw_minimap_win(self, r, x, y, size):
        pts = mmap.points(r)
        if pts is None:
            return
        info = mmap.radar_for(str(r.get("map") or ""), pts["level"])
        if info is None:
            return
        c = self.canvas
        bx, by, bw, bh = mmap.fit_box(info["width"], info["height"], size)
        box = (x + bx, y + by, bw, bh)
        photo = self._get_radar_photo(str(info["path"]),
                                      int(round(bw * self.dpi)),
                                      int(round(bh * self.dpi)))
        if photo is not None:
            c.create_image(box[0], box[1], image=photo, anchor="nw")
        c.create_rectangle(box[0], box[1], box[0] + bw, box[1] + bh,
                           outline=self._theme()["panel_border"])
        src = mmap.to_pixels(pts["from"], box) if pts["from"] else None
        dst = mmap.to_pixels(pts["to"], box) if pts["to"] else None
        lw = max(1, int(round(2 * self.dpi)))
        if src and dst:
            c.create_line(src[0], src[1], dst[0], dst[1],
                          fill="#0c0810", width=max(2, int(round(5 * self.dpi))))
            c.create_line(src[0], src[1], dst[0], dst[1],
                          fill=self._theme()["accent"], width=lw)
            ang = math.atan2(dst[1] - src[1], dst[0] - src[0])
            tip = (dst[0] - math.cos(ang) * 7.0, dst[1] - math.sin(ang) * 7.0)
            for side in (-0.55, 0.55):
                a2 = ang + math.pi + side
                c.create_line(tip[0], tip[1],
                              tip[0] + math.cos(a2) * 7.0,
                              tip[1] + math.sin(a2) * 7.0,
                              fill=self._theme()["accent"], width=lw)
        for b in pts["bounces"]:
            px, py = mmap.to_pixels(b, box)
            c.create_oval(px - 2.6, py - 2.6, px + 2.6, py + 2.6,
                          fill="#ffbe6b", outline="")
        if src:
            c.create_oval(src[0] - 6.5, src[1] - 6.5, src[0] + 6.5, src[1] + 6.5,
                          fill="#0c0810", outline="")
            c.create_oval(src[0] - 4.4, src[1] - 4.4, src[0] + 4.4, src[1] + 4.4,
                          fill="#7ee0ff", outline="")
        if dst:
            c.create_oval(dst[0] - 7.0, dst[1] - 7.0, dst[0] + 7.0, dst[1] + 7.0,
                          fill="#0c0810", outline="")
            c.create_oval(dst[0] - 4.6, dst[1] - 4.6, dst[0] + 4.6, dst[1] + 4.6,
                          outline=self._theme()["accent"], width=lw)
        label = "НИЗ" if int(pts["level"]) > 1 else "2D"
        tw = self._ms(self.f_small, label) + 10
        th = self._lh(self.f_small) + 2
        self._round_rect(box[0] + 5.0, box[1] + 5.0, tw, th, 4,
                         fill="#0c0810", outline="")
        self._text(box[0] + 10.0, box[1] + 6.0, label, self.f_small, "#ffe6f3")

    def _draw_help(self):
        """Панель «?»: все бинды и кнопки.

        Высота каждой строки считается по уже перенесённым строкам текста, а не
        оценкой: Tk на Windows переносил иначе, и подписи наезжали на подсказки.
        Если подсказки не влезают, они отключаются; заметки внизу и кнопки
        «Студия»/«Выгрузить» всегда остаются на месте.
        """
        th = self._theme()
        PAD = 22.0
        inner = self.panel_w - 2 * PAD
        top, bottom = self._cards_top, self._cards_bottom
        avail = bottom - top

        # Фон панели: текст не должен читаться поверх игры/видео.
        self._round_rect(PAD - 6, top - 4, inner + 12, avail + 8, 10,
                         fill=th["card_bg"], outline=th["panel_border"])
        title_y = top + 6
        self._text(PAD + 2, title_y, "Все горячие клавиши", self.f_card_title, th["accent"])
        # Подзаголовок — сразу под заголовком: при крупном шрифте фиксированный
        # отступ 26 px наезжал на заголовок.
        sub_y = title_y + self._lh(self.f_card_title) + 2
        sub = "Бинды меняются в Студии: «Открыть Студию» ниже или " + self._kb_short("open_studio")
        hcw = self._help_close_rect[2] if getattr(self, "_help_close_rect", None) else 78.0
        sub_lines = self._wrap_text_lines(sub, self.f_small, inner - hcw - 12.0)
        for i, line in enumerate(sub_lines):
            self._text(PAD + 2, sub_y + i * self._lh(self.f_small), line,
                       self.f_small, th["muted"])
        hx, hy, hw, hh = self._help_close_rect
        self._round_rect(hx, hy, hw, hh, 7, fill=th["chip_bg"], outline=th["chip_border"])
        self._text(hx + hw / 2, hy + hh / 2, "× Закрыть", self.f_small, th["text"], anchor="center")

        lh_label = self._lh(self.f_help)
        lh_hint = self._lh(self.f_small)
        # Колонка биндов — по самой длинной комбинации, чтобы подписи вставали
        # ровно друг под другом.
        bw = max(self._ms(self.f_chip, self._kb_short(a["id"])) for a in ncfg.ACTIONS) + 14
        bw = min(max(64.0, bw), inner * 0.42)
        tx = PAD + bw + 12
        tw = max(80.0, inner - bw - 14)

        def build_rows(show_hints, gap=6.0):
            rows = []
            y = 0.0
            for a in ncfg.ACTIONS:
                label_lines = self._wrap_text_lines(a["label"], self.f_help, tw)
                hint_lines = (self._wrap_text_lines(a["hint"], self.f_small, tw)
                              if show_hints and a.get("hint") else [])
                row_h = max(20.0, len(label_lines) * lh_label) + gap
                if hint_lines:
                    row_h += len(hint_lines) * lh_hint + 2.0
                rows.append({"a": a, "label": label_lines, "hint": hint_lines,
                             "row_h": row_h, "y": y})
                y += row_h
            return rows, y

        # Заметки внизу: рисуем построчно, высота известна заранее.
        notes: list[str] = []
        if getattr(self, "update_available", ""):
            notes.append("Доступно обновление " + self.update_available +
                         " — кнопка «Открыть Студию», вкладка «Обновления».")
        notes += [
            "Мышь не нужна для биндов: клик работают чипы, ★, поле поиска и кнопки; "
            "наведи курсор — появится подсказка.",
            "Режим мыши (" + self._kb_short("toggle_mouse") + "): вся панель ловит мышь "
            "и колесо; выкл — клики проходят в игру.",
            "Двигать панель — «гребёнка» в шапке (рядом с «?»): ЛКМ и тяни в любое "
            "место экрана, двойной клик — вернуть к краю.",
            "Выгрузить оверлей — кнопка справа внизу: второй клик подтверждает; "
            "запустить снова — ярлык или ./run.sh start.",
        ]
        list_y = sub_y + len(sub_lines) * lh_hint + 10

        def wrap_notes(items):
            lines: list[str] = []
            for ln in items:
                lines.extend(self._wrap_text_lines(ln, self.f_small, inner - 6))
            return lines

        # Подбираем самый подробный вариант, который влезает: подсказки с
        # полными заметками → сжатые отступы → короткие заметки → без заметок
        # → без подсказок. Так на крупном шрифте список не обрывается и не
        # оставляет полпанели пустыми.
        rows: list[dict] = []
        note_lines: list[str] = []
        notes_h = 0.0
        chosen = None
        for show_hints in (True, False):
            for nkey in ("all", "short", "none"):
                items = notes if nkey == "all" else (notes[:2] if nkey == "short" else [])
                lines = wrap_notes(items)
                nh = (len(lines) * lh_hint + (len(lines) - 1) * 3.0) if lines else 0.0
                for gap in (6.0, 4.0):
                    cand_rows, cand_end = build_rows(show_hints, gap)
                    if list_y + cand_end <= bottom - 38.0 - nh - 10.0:
                        chosen = (cand_rows, lines, nh, gap)
                        break
                if chosen:
                    break
            if chosen:
                break
        if chosen is None:
            cand_rows, _end = build_rows(False, 4.0)
            chosen = (cand_rows, wrap_notes(notes[:2]), 0.0, 4.0)
        rows, note_lines, notes_h = chosen[:3]
        list_bottom = bottom - 38.0 - notes_h - 10.0
        y = list_y
        for row in rows:
            if y + row["row_h"] > list_bottom:
                break
            hov = self.hover == row["a"]["id"]
            self._round_rect(PAD, y + 1, bw - 6, 18, 5,
                             fill=("#3a2838" if hov else th["chip_bg"]),
                             outline=(th["accent"] if hov else th["chip_border"]))
            self._text(PAD + (bw - 6) / 2, y + 10, self._kb_short(row["a"]["id"]),
                       self.f_small, th["accent"], anchor="center")
            ty = y
            for line in row["label"]:
                self._text(tx, ty, line, self.f_help, th["text"])
                ty += lh_label
            for line in row["hint"]:
                self._text(tx, ty + 1, line, self.f_small, th["dim"])
                ty += lh_hint
            y += row["row_h"]

        # Заметки прижимаем к кнопкам внизу: иначе на узкой/крупной панели
        # между списком биндов и подвалом оставалась пустая дыра.
        ly = max(y + 4.0, self._cards_bottom - 40.0 - notes_h)
        self.canvas.create_line(PAD, ly, PAD + inner, ly, fill=th["panel_border"])
        ly += 8
        for line in note_lines:
            self._text(PAD + 2, ly, line, self.f_small, th["muted"])
            ly += lh_hint + 3

        sx, sy, sw, sh = self._help_studio_rect
        self._round_rect(sx, sy, sw, sh, 7, fill=th["chip_bg"], outline=th["chip_border"])
        self._text(sx + sw / 2, sy + sh / 2, "Открыть Студию", self.f_small, th["text"], anchor="center")
        self._draw_help_quit(th)

    def _draw_help_quit(self, th):
        """Кнопка «выгрузить оверлей»: второй клик подтверждает выход."""
        qx, qy, qw, qh = self._help_quit_rect
        hov = self.hover == "help_quit"
        armed = self._quit_armed
        if armed:
            fill, outline, tcol = "#8f2130", "#ff6b7a", "#ffe6ea"
            label = "Точно выйти? Ещё раз"
        elif hov:
            fill, outline, tcol = th["chip_bg"], th["accent"], "#fff"
            label = "Выгрузить оверлей"
        else:
            fill, outline, tcol = th["chip_bg"], "#8c3b46", "#ffb3bd"
            label = "Выгрузить оверлей"
        self._round_rect(qx + 0.5, qy + 0.5, qw - 1, qh - 1, 7, fill=fill, outline=outline, width=1)
        self._text(qx + qw / 2, qy + qh / 2, label, self.f_small, tcol, anchor="center")

    def _draw_focus_button(self, th):
        """«▣»: спрятать шапку и подвал — остаются только карточки."""
        fx, fy, fw, fh = self._focus_rect
        hov = self.hover == "focus_btn"
        active = bool(self.focus_mode)
        self._round_rect(fx, fy, fw, fh, fh / 2,
                         fill=(th["accent"] if active else ("#3a2838" if hov else th["chip_bg"])),
                         outline=(th["accent"] if (hov or active) else th["chip_border"]), width=1)
        fg = "#1c111a" if active else (th["text"] if hov else th["accent"])
        cx, cy = fx + fw / 2.0, fy + fh / 2.0
        self.canvas.create_rectangle(cx - 5.5, cy - 4.0, cx + 5.5, cy + 4.0,
                                     outline=fg, width=1)
        self.canvas.create_line(cx - 4.0, cy + 3.0, cx - 1.0, cy - 0.5,
                                cx + 1.5, cy + 3.0, fill=fg, width=1)

    def _draw_resize_button(self, th):
        """Кнопка размера: диагональная стрелка ↙↗ (тянуть наискосок)."""
        if not getattr(self, "_resize_rect", None):
            return
        rx, ry, rw, rh = self._resize_rect
        hov = self.hover == "resize_btn"
        dragging = getattr(self, "_resize", None) is not None
        self._round_rect(rx, ry, rw, rh, 5 if dragging else rh / 2,
                         fill=(th["accent"] if dragging else ("#3a2838" if hov else th["chip_bg"])),
                         outline=(th["accent"] if (hov or dragging) else th["chip_border"]), width=1)
        fg = "#1c111a" if dragging else (th["text"] if hov else th["accent"])
        cx, cy = rx + rw / 2.0, ry + rh / 2.0
        r = 4.4
        arm = 3.0
        # линия из нижнего левого угла в верхний правый + два наконечника
        self.canvas.create_line(cx - r, cy + r, cx + r, cy - r,
                                fill=fg, width=1.5)
        self.canvas.create_line(cx + r - arm, cy - r, cx + r, cy - r,
                                cx + r, cy - r + arm, fill=fg, width=1.5)
        self.canvas.create_line(cx - r + arm, cy + r, cx - r, cy + r,
                                cx - r, cy + r - arm, fill=fg, width=1.5)

    def _draw_move_button(self, th):
        """Кнопка-«гребёнка»: тянется мышью, панель едет за курсором."""
        mx, my, mw, mh = self._move_rect
        hov = self.hover == "move_btn"
        dragging = self._drag is not None
        self._round_rect(mx, my, mw, mh, mh / 2,
                         fill=(th["accent"] if dragging else ("#3a2838" if hov else th["chip_bg"])),
                         outline=(th["accent"] if (hov or dragging) else th["chip_border"]), width=1)
        fg = "#1c111a" if dragging else (th["text"] if hov else th["accent"])
        cx, cy = mx + mw / 2.0, my + mh / 2.0
        for dx in (-3.5, 3.5):
            for dy in (-4.5, 0.0, 4.5):
                self.canvas.create_oval(cx + dx - 1.3, cy + dy - 1.3,
                                        cx + dx + 1.3, cy + dy + 1.3,
                                        fill=fg, outline="", width=0)

    def _draw_hover_tip(self):
        self.canvas.delete("tip")
        if not self.hover:
            return
        rec = next((h for h in self.hits if h["key"] == self.hover), None)
        if not rec or not rec.get("tip_title"):
            return
        th = self._theme()
        title = rec["tip_title"]
        hint = rec.get("tip_hint") or ""
        tw = max(self._ms(self.f_chip, title), self._ms(self.f_small, hint) if hint else 0) + 22
        bw = min(self.panel_w - 20, max(140, tw))
        bh = 20 + (30 if hint else 0)
        x, y, w, h = rec["rect"]
        bx = max(10, min(x + w / 2 - bw / 2, self.panel_w - bw - 10))
        if y + h / 2 > self.panel_h / 2:
            by = y - bh - 8
        else:
            by = y + h + 8
        by = max(8, min(by, self.panel_h - bh - 8))
        self._round_rect(bx, by, bw, bh, 8, fill="#100a13", outline=th["accent"], width=1, tags=("tip",))
        self._text(bx + 11, by + 6, title, self.f_chip, th["text"], tags=("tip",))
        if hint:
            self._text(bx + 11, by + 23, hint, self.f_small, th["muted"], width=bw - 20, tags=("tip",))

    # ------------------------------------------------- перемещение панели
    def _move_press(self, event):
        """ЛКМ по «гребёнке»: начинаем тащить панель за курсором."""
        self._drag = {"sx": int(event.x_root), "sy": int(event.y_root),
                      "wx": int(self.root.winfo_x()), "wy": int(self.root.winfo_y())}
        self._drag_pos = (self._drag["wx"], self._drag["wy"])
        self._drag_target = None
        if getattr(self, "_drag_geo_job", None) is not None:
            try:
                self.root.after_cancel(self._drag_geo_job)
            except Exception:  # noqa: BLE001
                pass
            self._drag_geo_job = None
        try:
            self.canvas.configure(cursor="fleur")
        except Exception:  # noqa: BLE001
            pass
        self._update_click_through()

    def _drag_apply_geometry(self):
        self._drag_geo_job = None
        if self._drag is None:
            return
        target = getattr(self, "_drag_target", None)
        if not target:
            return
        try:
            self.root.geometry(f"+{target[0]}+{target[1]}")
        except Exception:  # noqa: BLE001
            pass

    def _on_drag_move(self, event):
        if getattr(self, "_resize", None) is not None:
            self._resize_move(event)
            return
        d = self._drag
        if d is None:
            return
        x = d["wx"] + (int(event.x_root) - d["sx"])
        y = d["wy"] + (int(event.y_root) - d["sy"])
        ox, oy, sw, sh = self._monitor_rect()
        pw = int(round(self.panel_w * self.dpi))
        ph = int(round(self.panel_h * self.dpi))
        x = max(ox, min(x, ox + max(0, sw - pw)))
        y = max(oy, min(y, oy + max(0, sh - ph)))
        self._drag_pos = (x, y)
        # Пачку motion-событий применяем одним root.geometry() на простое.
        self._drag_target = (x, y)
        if getattr(self, "_drag_geo_job", None) is None:
            self._drag_geo_job = self._after_idle(self._drag_apply_geometry)

    def _on_drag_end(self, _event):
        if getattr(self, "_resize", None) is not None:
            self._resize_end()
            return
        if self._drag is None:
            return
        job = getattr(self, "_drag_geo_job", None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:  # noqa: BLE001
                pass
            self._drag_geo_job = None
        pos = self._drag_pos or (self.root.winfo_x(), self.root.winfo_y())
        self._drag_target = None
        self._drag = None
        try:
            self.root.geometry(f"+{pos[0]}+{pos[1]}")
        except Exception:  # noqa: BLE001
            pass
        try:
            self.canvas.configure(cursor="")
        except Exception:  # noqa: BLE001
            pass
        ox, oy, _sw, _sh = self._monitor_rect()
        self._persist_pos(round((pos[0] - ox) / self.dpi), round((pos[1] - oy) / self.dpi))
        self._update_click_through()

    def _on_double_click(self, event):
        rec = self._hit_at(event.x / self.dpi, event.y / self.dpi)
        if rec and rec.get("cmd") == "resize_panel":
            self._resize_click_ts = 1e9
            self._resize_press(event)
            self._resize_click_ts = 0.0
            self._resize = None
            return
        if rec and rec.get("cmd") == "move_panel":
            self._drag = None
            self._drag_target = None
            if getattr(self, "_drag_geo_job", None) is not None:
                try:
                    self.root.after_cancel(self._drag_geo_job)
                except Exception:  # noqa: BLE001
                    pass
                self._drag_geo_job = None
            try:
                self.canvas.configure(cursor="")
            except Exception:  # noqa: BLE001
                pass
            self._persist_pos(-1, -1)
            self._apply_geometry()
            self.render()

    def _persist_pos(self, px: int, py: int) -> None:
        """Запоминает позицию панели в config.json (-1 — вернуть к краю)."""
        self.cfg["layout"]["pos_x"], self.cfg["layout"]["pos_y"] = int(px), int(py)
        try:
            cfg = ncfg.load_config()
            lay = dict(cfg.get("layout") or {})
            lay["pos_x"], lay["pos_y"] = int(px), int(py)
            cfg["layout"] = lay
            ncfg.save_config(cfg)
        except Exception:  # noqa: BLE001
            _log_error("overlay-error.log", traceback.format_exc())

    # --------------------------------------------------------------- events
    def _bind_events(self):
        c = self.canvas
        c.bind("<Button-1>", self._on_click)
        c.bind("<B1-Motion>", self._on_drag_move)
        c.bind("<ButtonRelease-1>", self._on_drag_end)
        c.bind("<Double-Button-1>", self._on_double_click)
        c.bind("<Motion>", self._on_motion)
        c.bind("<Leave>", lambda e: self._set_hover(None))
        c.bind("<MouseWheel>", self._on_wheel)
        c.bind("<Button-4>", lambda e: (self.mouse_mode or self.big_open)
               and self.handle_command({"cmd": "prev_page"}))
        c.bind("<Button-5>", lambda e: (self.mouse_mode or self.big_open)
               and self.handle_command({"cmd": "next_page"}))
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.bind("<Map>", lambda e: self.root.after(30, self._on_map))

    def _on_map(self):
        self._last_ex = None
        # После показа окно могло оказаться не там, где просили (менеджер окон
        # ставит панель по-своему): повторяем геометрию уже на экране, иначе
        # перетащенная позиция терялась до следующего скрытия/показа.
        try:
            self._apply_geometry()
        except Exception:  # noqa: BLE001
            _log_error("overlay-error.log", traceback.format_exc())
        self._update_click_through()

    def _on_wheel(self, event):
        if getattr(self, "big_open", False):
            self.handle_command({"cmd": "next_page" if event.delta < 0 else "prev_page"})
            return "break"
        if not self.mouse_mode or self.search_active:
            return
        do = self.handle_command({"cmd": "next_page" if event.delta < 0 else "prev_page"})
        return "break"

    def _hit_at(self, x, y):
        for rec in reversed(self.hits):
            rx, ry, rw, rh = rec["rect"]
            if rx <= x <= rx + rw and ry <= y <= ry + rh:
                return rec
        return None

    def _set_hover(self, key):
        if key == self.hover:
            return
        self.hover = key
        try:
            self.canvas.configure(cursor="hand2" if key else "")
        except Exception:  # noqa: BLE001
            pass
        if self._hover_fast():
            return
        self.render()

    def _hover_fast(self) -> bool:
        """Подсветка кнопки под курсором без полной перерисовки панели.

        Полный render() на каждое движение курсора — самая дорогая операция на
        Windows. Здесь поверх уже нарисованного рисуем только рамку и подсказку.
        Возвращает False, если нужна обычная перерисовка.
        """
        if not self.visible or getattr(self, "big_open", False) or self.help_open:
            return False
        if not getattr(self, "hits", None) or getattr(self, "_rendered", None) is None:
            return False
        c = self.canvas
        try:
            c.delete("hoverhl")
            c.delete("tip")
            rec = next((h for h in self.hits if h["key"] == self.hover), None)
            if rec is None:
                return True
            th = self._theme()
            x, y, w, h = rec["rect"]
            self._round_rect(x + 0.5, y + 0.5, w - 1, h - 1, min(h / 2.0, 12.0),
                             fill="", outline=th["accent"], width=2, tags=("hoverhl",))
            self._draw_hover_tip()
            # render() в конце масштабирует всё в физические пиксели, а мы рисуем
            # поверх уже готовой картинки — масштабируем только новые элементы.
            if abs(self.dpi - 1.0) > 1e-6:
                c.scale("hoverhl", 0, 0, self.dpi, self.dpi)
                c.scale("tip", 0, 0, self.dpi, self.dpi)
        except Exception:  # noqa: BLE001
            return False
        return True

    def _on_motion(self, event):
        if not self.visible:
            return
        rec = self._hit_at(event.x / self.dpi, event.y / self.dpi)
        self._set_hover(rec["key"] if rec else None)

    def _on_click(self, event):
        if not self.visible:
            return
        # Клик приходит только когда окно не прозрачно (режим мыши, поиск или
        # курсор над интерактивным элементом — см. _poll_cursor), поэтому
        # отдельная проверка mouse_mode здесь не нужна.
        if getattr(self, "big_open", False):
            # Крупный кадр: стрелки/крестик листают и закрывают, клик мимо —
            # возвращает карточки.
            rec = self._hit_at(event.x / self.dpi, event.y / self.dpi)
            if rec and rec.get("cmd") in ("next_page", "prev_page"):
                self.handle_command({"cmd": rec["cmd"]})
                return
            if rec and rec.get("cmd") == "close_big" and rec.get("key") == "big_close":
                self.handle_command({"cmd": "close_big"})
                return
            self._close_big()
            return
        rec = self._hit_at(event.x / self.dpi, event.y / self.dpi)
        if not rec:
            return
        cmd, arg = rec["cmd"], rec.get("arg")
        if cmd == "move_panel":
            self._move_press(event)
            return
        if cmd == "resize_panel":
            self._resize_press(event)
            return
        if cmd == "open_studio":
            self.handle_command({"cmd": "open_studio"})
            return
        self.handle_command({"cmd": cmd, "arg": arg} if arg is not None else {"cmd": cmd})

    def quit(self):
        """Полностью выгрузить оверлей: хуки, IPC-сокет и процесс."""
        try:
            self._ipc_close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if IS_WIN:
                for attr in ("_hook", "_mouse_hook"):
                    handle = getattr(self, attr, None)
                    if handle:
                        _UnhookWindowsHookEx(handle)
                        setattr(self, attr, None)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def _ipc_close(self):
        """Закрыть IPC и удалить файл порта/сокета, чтобы оверлей считался выгруженным."""
        srv = getattr(self, "_ipc", None)
        self._ipc = None
        try:
            if srv is not None:
                srv.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            p = Path(str(ncfg.overlay_socket_path()))
            if p.exists():
                p.unlink()
        except Exception:  # noqa: BLE001
            pass

    def run(self):
        self.root.mainloop()


def _safe_launch() -> bool:
    """Запустить оверлей в безопасном режиме отдельным процессом."""
    try:
        if getattr(sys, "frozen", False):
            # Единая сборка: тот же exe, только оверлей и только безопасный режим.
            cmd = [sys.executable, "--overlay", "--safe"]
        else:
            cmd = [ncfg.python_executable(), str(Path(__file__).resolve()), "--safe"]
        subprocess.Popen(cmd, cwd=str(BASE_DIR))
        return True
    except Exception:  # noqa: BLE001
        _log_error("overlay-error.log", traceback.format_exc())
        return False


def main() -> int:
    if "--version" in sys.argv[1:]:
        try:
            print(f"CS2 Nade Sheet {ncfg.APP_VERSION}")
        except Exception:  # noqa: BLE001
            pass
        return 0
    if not IS_WIN:
        print("overlay_win.py — версия для Windows. На Linux запусти overlay.py.", file=sys.stderr)
        return 2
    if tk is None:
        msg = "Не найден tkinter (установи Python для Windows с официального сайта)."
        try:
            print(msg, file=sys.stderr)
        except Exception:  # noqa: BLE001
            pass
        ncfg.show_fatal_error("CS2 Nade Sheet — оверлей", msg)
        return 2

    safe = "--safe" in sys.argv[1:] or os.environ.get("NADE_SHEET_SAFE") == "1"
    _log_startup(
        f"start v{ncfg.APP_VERSION} argv={sys.argv[1:]} safe={safe} "
        f"frozen={getattr(sys, 'frozen', False)} base={BASE_DIR} "
        f"data={ncfg.DATA_DIR} radars={mmap.RADAR_DIR} {_foreground_window_info()}")

    if "--selftest" in sys.argv[1:]:
        # Проверка, что Tk и данные реально работают в этой сборке (для CI):
        # ловит и «Tk не стартует», и неверные пути к радарам/базе в .exe.
        try:
            root = tk.Tk()
            root.withdraw()
            root.update_idletasks()
            root.destroy()
        except Exception:  # noqa: BLE001
            tb = traceback.format_exc()
            _log_error("overlay-error.log", "selftest: tk failed:\n" + tb)
            _log_startup("selftest failed: tk")
            return 3
        idx = mmap.radar_index()
        if not idx:
            _log_error("overlay-error.log",
                       f"selftest: radar index пуст ({mmap.INDEX_PATH})")
            _log_startup(f"selftest failed: radars={mmap.INDEX_PATH}")
            return 4
        missing = [slug for slug in idx if mmap.radar_for(slug, 1) is None]
        if missing:
            _log_error("overlay-error.log",
                       f"selftest: нет файлов радаров для {missing} в {mmap.RADAR_DIR}")
            _log_startup(f"selftest failed: radar files {missing}")
            return 5
        if not (ncfg.DATA_DIR / "lineups.json").is_file():
            _log_error("overlay-error.log",
                       f"selftest: нет базы {ncfg.DATA_DIR / 'lineups.json'}")
            _log_startup("selftest failed: lineups.json")
            return 6
        _log_startup(f"selftest ok radars={len(idx)} data={ncfg.DATA_DIR}")
        return 0

    try:
        # Защита от второго экземпляра: если оверлей уже запущен, не запускаем
        # второй, а показываем существующий (или просто выходим при --hidden).
        # В безопасном режиме проверку пропускаем: это диагностический запуск.
        if not safe:
            existing = ncfg.overlay_request(
                {"cmd": "ping" if "--hidden" in sys.argv[1:] else "show"}, timeout=0.5)
            if existing.get("ok"):
                _log_startup("existing instance responded; exit")
                return 0
        ov = WinOverlay()
        _log_startup(f"init ok safe={ov.safe_mode} dpi={ov.dpi} "
                     f"panel={ov.panel_w}x{ov.panel_h} total={ov.total}")
        ov.run()
    except Exception:  # noqa: BLE001
        tb = traceback.format_exc()
        _log_error("overlay-error.log", tb)
        _log_startup("crash: " + (tb.strip().splitlines()[-1][:200] if tb.strip() else "?"))
        if not safe and _safe_launch():
            # Обычный режим упал — пробуем безопасный (обычное окно, без
            # 2D/фото/click-through/хука клавиатуры), не показывая ошибку.
            return 0
        ncfg.show_fatal_error(
            "CS2 Nade Sheet — оверлей не запустился",
            "Подробности в файлах overlay-error.log и overlay-startup.log рядом с приложением.\n\n"
            + (tb.strip().splitlines()[-1][:300] if tb.strip() else "неизвестная ошибка"))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
