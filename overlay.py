#!/usr/bin/env python3
"""CS2 Nade Sheet — прозрачный click-through оверлей-шпаргалка (GTK3 + gtk-layer-shell).

Слой overlay, Wayland, не забирает фокус и не перехватывает мышь/клавиатуру.
Управление — через Unix-сокет (см. nade_sheet_ctl / run.sh).
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import weakref
from collections import OrderedDict

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import (  # noqa: E402
    Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell, Pango, PangoCairo,
)

import cairo  # noqa: E402

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
import minimap as mmap  # noqa: E402
import nade_config as ncfg  # noqa: E402
import updater  # noqa: E402

DATA_PATH = os.environ.get("NADE_SHEET_DATA", os.path.join(BASE_DIR, "data", "lineups.json"))
IMG_DIR = os.environ.get("NADE_SHEET_IMG", os.path.join(BASE_DIR, "data", "img"))
FAV_PATH = os.environ.get("NADE_SHEET_FAV", os.path.join(BASE_DIR, "data", "favorites.json"))
RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
SOCK_PATH = os.path.join(RUNTIME_DIR, "cs2-nade-sheet.sock")
STATE_PATH = os.path.join(RUNTIME_DIR, "cs2-nade-sheet.state.json")

MARGIN = 16
PANEL_WIDTH = 720
# 0 — авто (по высоте монитора); иначе высота панели в px.
PANEL_H_CFG = 0
PAD_X = 22
CARD_GAP = 10
CARD_PAD_X = 16
CARD_TOP_PAD = 11
CARD_BOTTOM_PAD = 11
THUMB_W = 432.0
THUMB_H = 167.0  # 16:9
# Высота фото из настроек: 0 — авто по пропорциям кадра, иначе заданная
# высота в px (фото заполняет рамку с обрезкой краёв, без искажений).
THUMB_H_CFG = 0
THUMB_GAP = 12.0


def frame_widths(width: float, frames) -> list[float]:
    """Ширины кадров «куда / откуда» в сумме ровно width, по их пропорциям."""
    ars = [max(0.05, float(ar)) for _path, ar in frames]
    total = sum(ars) or 1.0
    return [width * ar / total for ar in ars]

# Палитра в тон SwayFX (Pick-me Pink), но с тёмной подложкой для читаемости поверх игры.
ACCENT = "#ff85a2"
BG = "#150e17"
PANEL_BORDER = "#5a3c53"
TEXT = "#fce8f2"
MUTED = "#b89aa8"
DIM = "#8f7488"
CARD_BG = "#1d141f"
CARD_BORDER = "#3d2b3a"
CONSOLE_BG = "#0c0810"
CONSOLE_BORDER = "#33232f"
CHIP_BG = "#2b1e29"
CHIP_BORDER = "#4a3545"
WARN = "#f9e2af"

TYPE_COLORS = {
    "smoke": "#9cc4f5",
    "flash": "#ffd866",
    "molotov": "#ff9a62",
    "he": "#ff6b7a",
}
TYPE_ORDER = ["smoke", "flash", "molotov", "he"]
TYPE_LABEL = {"smoke": "ДЫМ", "flash": "ФЛЕШ", "molotov": "МОЛОТОВ", "he": "ХЕ"}
TYPE_FULL = {"all": "Все", "smoke": "Дым", "flash": "Флеш", "molotov": "Молотов", "he": "ХЕ"}
SIDE_COLORS = {"t": "#ffb86c", "ct": "#89b4fa", "any": "#cba6f7", "all": ACCENT}
SIDE_LABEL = {"t": "T", "ct": "CT", "any": "T/CT"}

FONT_TITLE = "Noto Sans Bold 15"
FONT_SUB = "Noto Sans 9.5"
FONT_CAPS = "Noto Sans Bold 8.5"
FONT_CHIP = "Noto Sans Bold 9.5"
FONT_MAP_CHIP = "Noto Sans Bold 10"
FONT_PILL = "Noto Sans Bold 8.5"
FONT_BADGE = "Noto Sans Bold 8.0"
FONT_CARD_TITLE = "Noto Sans Bold 13"
FONT_META = "Noto Sans 9.4"
FONT_DESC = "Noto Sans 9.5"
FONT_CONSOLE = "JetBrainsMono Nerd Font 9.8"
FONT_MONO_SMALL = "JetBrainsMono Nerd Font Bold 9.5"
FONT_PAGE = "JetBrainsMono Nerd Font Bold 12"
FONT_FOOTER = "Noto Sans 8.5"
FONT_FOOTER_BTN = "Noto Sans Bold 8.5"
FONT_TAG = "Noto Sans Bold 7.4"
FONT_SEARCH = "Noto Sans 9.5"
FONT_STAR = "Noto Sans Bold 13"
FONT_STAR_SMALL = "Noto Sans Bold 11"
FONT_BIG_CAPTION = "Noto Sans Bold 10.5"
SEARCH_W_MAX = 300.0
# Полоса кнопок шапки (уголок размера, «только карточки», «двигать», «?»):
# 4 кнопки по 25 px с зазором 6 px. Счётчик страниц и заголовок обрезаются
# по её левому краю.
HEADER_BTN_CLUSTER = 4 * 25.0 + 3 * 6.0

# Подписи кадров как на сайтах-справочниках (см. примеры в Download): тёмная
# полоса во всю ширину кадра с акцентной линией сверху. Первый вариант — полный,
# остальные короче — берётся первый, который влезает в кадр.
FRAME_CAPTION_FROM = (ncfg.FRAME_LABEL_FROM, "1 · ОТКУДА", "ОТКУДА")
FRAME_CAPTION_TO = (ncfg.FRAME_LABEL_TO, "3 · КУДА", "КУДА")
FRAME_CAPTION_AIM = (ncfg.FRAME_LABEL_AIM, "2")
FRAME_CAPTION_VIDEO = ("КАДР ИЗ ВИДЕО", "ВИДЕО")
FRAME_CAPTION_BOTH = ("ОТКУДА КИДАТЬ → КУДА ПАДАЕТ", "ОТКУДА → КУДА")
# Одиночный кадр-прицел из справочников (cs2util без обложки).
FRAME_CAPTION_AIM_VIEW = ("2 · ЦЕЛИМСЯ", "ЦЕЛИМСЯ", "ПРИЦЕЛ")

# Кэш Pango-раскладок: строки повторяются между карточками и фильтрами.
# Ограничен, чтобы ресайз ширины не копил в памяти тысячи вариантов. В 6000
# помещаются раскладки всех карт сразу (~5.5 тыс.): повторный заход на карту
# не перемеряет текст заново (13 карт: 0.2 с вместо 0.7 с, +9 МБ памяти).
LAYOUT_CACHE_MAX = 6000
# Размер раскладки считается один раз (ключ — сам объект раскладки).
_PIXEL_SIZE_CACHE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def log(msg: str) -> None:
    print(f"[nade-sheet] {msg}", file=sys.stderr, flush=True)


def rgba(hex_color: str, alpha: float = 1.0):
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0,
            int(h[4:6], 16) / 255.0, float(alpha))


def set_color(cr, hex_color: str, alpha: float = 1.0) -> None:
    r, g, b, _ = rgba(hex_color, 1.0)
    cr.set_source_rgba(r, g, b, alpha)


def rounded_rect(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def technique_label(v: str) -> str:
    return {
        "left": "ЛКМ",
        "right": "ПКМ",
        "both": "ЛКМ+ПКМ",
        "left_jump": "Прыжок + ЛКМ",
        "right_jump": "Прыжок + ПКМ",
        "both_jump": "Прыжок + ЛКМ+ПКМ",
        "jump": "Прыжок",
    }.get(v or "", v or "")


def movement_label(v: str) -> str:
    return {
        "stationary": "стоя",
        "crouched_stationary": "стоя в приседе",
        "walking": "шагом",
        "crouched_walking": "шагом в приседе",
        "running": "бегом",
    }.get(v or "", v or "")


def precision_label(v: str) -> str:
    return {
        "loose": "свободно",
        "precise": "точно",
        "very_precise": "очень точно",
    }.get(v or "", v or "")


SEARCH_ALIASES = {
    "smoke": "smoke дым дымовая дымка смок",
    "flash": "flash флеш флешка вспышка",
    "molotov": "molotov молотов молотовка коктейль поджог",
    "he": "he хе граната осколочная фраг",
    "t": "t terrorist террор террорист атака",
    "ct": "ct counter спецназ контра защита",
}

_SEARCH_RE = re.compile(r"[^\w]+", re.UNICODE)


def search_norm(text: str) -> str:
    text = (text or "").replace("ё", "е").replace("Ё", "Е").lower()
    return " ".join(_SEARCH_RE.sub(" ", text).split())


_JPEG_SOF = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_UNSET = object()


def jpeg_size(path: str) -> tuple[int, int] | None:
    """Ширина×высота JPEG по заголовку (SOF), без декодирования картинки.

    GdkPixbuf.get_file_info читал заголовок примерно 7 мс на файл — на первой
    смене карты это 0.7 с лага. Здесь только чтение первых байт и разбор
    маркеров: в десятки раз быстрее.
    """
    try:
        with open(path, "rb") as f:
            data = f.read(4096)
            if len(data) < 4 or data[:2] != b"\xff\xd8":
                return None
            i = 2
            for _ in range(4096):
                while i + 1 < len(data) and data[i] != 0xFF:
                    i += 1
                if i + 1 >= len(data):
                    data += f.read(65536)
                    if i + 1 >= len(data):
                        return None
                    continue
                marker = data[i + 1]
                if marker == 0xFF:
                    i += 1
                    continue
                if marker == 0xD8 or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                if marker == 0xD9:
                    return None
                if i + 4 > len(data):
                    data += f.read(65536)
                    if i + 4 > len(data):
                        return None
                seg = int.from_bytes(data[i + 2:i + 4], "big")
                if marker in _JPEG_SOF:
                    if i + 9 > len(data):
                        data += f.read(65536)
                    if i + 9 > len(data):
                        return None
                    h = int.from_bytes(data[i + 5:i + 7], "big")
                    w = int.from_bytes(data[i + 7:i + 9], "big")
                    return (w, h) if w and h else None
                i += 2 + seg
            return None
    except OSError:
        return None


def _clipboard_set(text: str) -> bool:
    """Положить текст в буфер обмена.

    На Wayland панель живёт без клавиатурного фокуса, и композитор не даёт
    ей владеть буфером (gtk_clipboard_store молча ничего не делает) — поэтому
    сначала пробуем wl-copy, а Gtk.Clipboard оставляем запасным путём
    (X11, XWayland, поиск с клавиатурой).
    """
    if not text:
        return False
    exe = None
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("SWAYSOCK"):
        exe = shutil.which("wl-copy")
    if exe:
        try:
            proc = subprocess.run([exe], input=text.encode("utf-8"),
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=4, check=False)
            if proc.returncode == 0:
                return True
        except Exception as e:  # noqa: BLE001
            log(f"wl-copy error: {e!r}")
    try:
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        cb.set_text(text, -1)
        cb.store()
        return True
    except Exception as e:  # noqa: BLE001
        log(f"clipboard error: {e!r}")
        return False


IMG_STEP = 32.0


def _bucket(v: float) -> int:
    """Размер поверхности с шагом IMG_STEP px (вверх), минимум один шаг."""
    return max(int(IMG_STEP), int(math.ceil(float(v) / IMG_STEP) * IMG_STEP))


class ImageStore:
    """LRU-кэш превью-подсказок (data/img/<id>.jpg или пара <id>_land/_stand) → surface."""

    def __init__(self, img_dir: str, max_items: int = 64):
        self.img_dir = img_dir
        self.max_items = max_items
        self._surf: OrderedDict[str, object] = OrderedDict()
        self._full: OrderedDict[str, object] = OrderedDict()
        self._missing: set[str] = set()
        self._files_cache: dict[str, list[str]] = {}
        self._sizes_cache: dict[str, list[tuple[int, int]]] = {}
        self._path_sizes: dict[str, tuple[int, int] | None] = {}

    def path(self, rid: str) -> str:
        return os.path.join(self.img_dir, f"{rid}.jpg")

    def files(self, rid: str) -> list[str]:
        """Файлы превью: два кадра (куда/откуда) или старая склейка 16:9."""
        hit = self._files_cache.get(rid)
        if hit is not None:
            return hit
        frames = ncfg.lineup_frames(rid)
        if frames:
            out = [str(p) for p in frames]
        else:
            p = self.path(rid)
            out = [p] if os.path.exists(p) else []
        self._files_cache[rid] = out
        return out

    def natural_size(self, path: str) -> tuple[int, int] | None:
        """Размер файла по заголовку JPEG (с кэшем): нужен для обрезки фото."""
        sz = self._path_sizes.get(path, _UNSET)
        if sz is _UNSET:
            sz = jpeg_size(path)
            self._path_sizes[path] = sz
        return sz

    def sizes(self, rid: str) -> list[tuple[int, int]]:
        hit = self._sizes_cache.get(rid)
        if hit is not None:
            return hit
        out = []
        for f in self.files(rid):
            sz = self.natural_size(f)
            if not sz:
                return []
            out.append(sz)
        self._sizes_cache[rid] = out
        return out

    def warm_meta(self, rids) -> None:
        """Фоном заполняет размеры кадров всех раскидок: первая смена карты
        больше не ждёт диск (было ~0.7 с на Linux, до 1.0 с под Wine)."""
        ids = [rid for rid in rids if rid]
        if not ids:
            return
        already = getattr(self, "_warm_thread", None)
        if already is not None and already.is_alive():
            return

        def run():
            for rid in ids:
                try:
                    self.files(rid)
                    self.sizes(rid)
                except Exception:  # noqa: BLE001
                    continue

        thread = threading.Thread(target=run, name="nade-img-meta", daemon=True)
        self._warm_thread = thread
        thread.start()

    def has(self, rid: str) -> bool:
        return rid not in self._missing and bool(self.files(rid))

    def get(self, rid: str, w: float | None = None, h: float | None = None):
        """Surface превью. Если заданы w/h — сразу уменьшает до размера карточки,
        чтобы не держать в памяти полноразмерные копии."""
        files = self.files(rid)
        if not files:
            return None
        return self.get_file(files[0], w, h)

    def get_file(self, path: str, w: float | None = None, h: float | None = None):
        """Surface конкретного файла (кадр раскидки) с LRU-кэшем.

        Размеры округляются вверх до шага STEP px: при перетаскивании размера
        панели ширина фото меняется каждый пиксель, и декодировать JPEG заново
        на каждый кадр — это и было «лагает, пока тянешь». При попадании в
        соседнюю ступеньку поверхность переиспользуется, cairo сам
        растягивает её до рамки.
        """
        hit = self._cached(path, w, h)
        if hit is not None or path in self._missing:
            return hit
        if w is not None and h is not None:
            tw, th = _bucket(w), _bucket(h)
            key = f"{path}:{tw}x{th}"
        else:
            key = path
        try:
            if w is not None and h is not None:
                # new_from_file_at_scale декодирует сразу в нужный размер:
                # без полноразмерного буфера и ручного scale_simple.
                # Декодируем в размер, который накрывает рамку целиком, сохраняя
                # пропорции: если высота фото задана вручную, лишнее обрезается
                # при рисовании — без растягивания и без мыла от апскейла.
                nat = self.natural_size(path)
                if nat and nat[0] > 0 and nat[1] > 0:
                    k = max(tw / nat[0], th / nat[1])
                    tw = max(1, int(math.ceil(nat[0] * k)))
                    th = max(1, int(math.ceil(nat[1] * k)))
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, tw, th, True)
            else:
                pix = GdkPixbuf.Pixbuf.new_from_file(path)
            surf = Gdk.cairo_surface_create_from_pixbuf(pix, 0, None)
        except Exception:  # noqa: BLE001
            self._missing.add(path)
            return None
        self._surf[key] = surf
        while len(self._surf) > self.max_items:
            self._surf.popitem(last=False)
        return surf

    def _cached(self, path: str, w: float | None = None, h: float | None = None):
        """Уже декодированная поверхность из кэша (без диска) или None."""
        if w is not None and h is not None:
            tw, th = _bucket(w), _bucket(h)
            key = f"{path}:{tw}x{th}"
        else:
            tw = th = 0
            key = path
        if key in self._surf:
            self._surf.move_to_end(key)
            return self._surf[key]
        if w is not None and h is not None:
            # Соседняя ступенька того же файла (в 0.75–1.6 раза крупнее):
            # на перетаскивании этого достаточно, а декодировать не нужно.
            for k in reversed(self._surf):
                if not k.startswith(path + ":"):
                    continue
                try:
                    kw, kh = k.rsplit(":", 1)[1].split("x")
                    kw, kh = int(kw), int(kh)
                except (ValueError, IndexError):
                    continue
                if 0.75 * tw <= kw <= 1.6 * tw and 0.75 * th <= kh <= 1.6 * th:
                    self._surf.move_to_end(k)
                    return self._surf[k]
        return None

    def peek_file(self, path: str, w: float | None = None, h: float | None = None):
        """Кадр без декодирования: пока фон грузит превью, честно ждём его."""
        return self._cached(path, w, h)

    def peek(self, rid: str, w: float | None = None, h: float | None = None):
        files = self.files(rid)
        if not files:
            return None
        return self._cached(files[0], w, h)

    def peek_full(self, path: str):
        surf = self._full.get(path)
        if surf is not None:
            self._full.move_to_end(path)
        return surf

    def get_full(self, path: str):
        """Полный кадр для лупы «куда целиться»: маленький отдельный кэш.

        Карточка декодирует кадр уже под свой размер, но лупа показывает
        маленькую область крупно — из уменьшенной копии она была бы мыльной.
        Кадры-подсказки небольшие (317×540), поэтому полный буфер дешёвый.
        """
        if path in self._full:
            self._full.move_to_end(path)
            return self._full[path]
        if path in self._missing:
            return None
        try:
            pix = GdkPixbuf.Pixbuf.new_from_file(path)
            surf = Gdk.cairo_surface_create_from_pixbuf(pix, 0, None)
        except Exception:  # noqa: BLE001
            self._missing.add(path)
            return None
        self._full[path] = surf
        while len(self._full) > 12:
            self._full.popitem(last=False)
        return surf


class NadeOverlay:
    def __init__(self, hidden: bool = False, monitor_index: int | None = None,
                 images: bool = True):
        self.hidden = hidden
        self.monitor_index = monitor_index
        self.visible = not hidden
        self.images = True
        self.minimap = True
        # «Видео: выкл» — скрыть community-карточки, где есть только кадр из
        # видео (без «откуда / целиться / куда прилетит»).
        self.hide_video = False
        # «setpos: выкл» — не показывать строку setpos; карточки без фото,
        # где кроме setpos ничего нет, из выдачи убираются.
        self.hide_setpos = False
        # Всплывающее сообщение в подвале («setpos скопирован»).
        self._toast = ""
        self._toast_token = 0
        # Прямоугольник строки setpos в крупном кадре (ЛКМ — копия).
        self._big_console_rect = None
        # «Только карточки»: без шапки (карта/тип/сторона/поиск) и подвала —
        # на экране остаются сами подсказки. Сохраняется в config.json.
        self.focus_mode = False
        # Угол «тянуть размер»: None — не тянем.
        self._resize: dict | None = None
        # Снимок кадра на время перетаскивания угла (рисуется масштабом,
        # чтобы не пересобирать сотни карточек на каждый пиксель).
        self._resize_surface = None
        self._resize_click_ts = 0.0
        self.mouse_mode = False
        self.fav_only = False
        self.search_active = False
        self.query = ""
        self.favorites: dict[str, set[str]] = {}
        self._search_cache: dict[str, str] = {}
        self._by_id: dict[str, dict] = {}
        self.dirty = True
        self.chrome = None
        self.pages = []
        self.filtered = []
        self.partials = {}
        # Постраничная сборка: генератор страниц и признак «все посчитаны».
        self._pag_gen = None
        self._pag_token = 0
        self._pag_done = True
        self._pag_scheduled = False
        self.srv = None
        self.watch_id = None
        self._prefetch_token = 0
        # True, пока фон декодирует превью: отрисовка не ждёт диск и не
        # замораживает окно, а фото проявляются по мере готовности.
        self._prefetch_pending = False
        self._tag_cache: dict[str, object] = {}
        self._radar_cache: OrderedDict[str, object] = OrderedDict()
        self._hit_rects: list[dict] = []
        # Перетаскивание панели кнопкой «гребёнка» в шапке: None — не тащим.
        self._drag: dict | None = None
        self._move_click_ts = 0.0
        self._hover_key: str | None = None
        self._cursor_pointer = None
        self._cursor_default = None
        self.help_open = False
        self.big_open = False
        self.big_id = None
        self.big_ids: list[str] = []
        self.big_index = 0
        self._quit_armed = False
        self.update_available = ""
        self._title_text = "CS2 · ШПАРГАЛКА ПО РАСКИДКАМ"
        self._cli_monitor = monitor_index
        self.panel_side = "right"
        self._custom_footer = ""
        self.font_scale = 1.0
        self.opacity = 0.88
        self.cfg = ncfg.load_config()
        self._apply_config_values()
        self.imgstore = ImageStore(IMG_DIR)

        self._load_data()
        self._load_favorites()

        # Восстанавливаем выбранную карту/фильтры (но не видимость).
        self.map_slug = self.maps[0]["slug"] if self.maps else "mirage"
        self.gtype = "all"
        self.side = "all"
        self.page = 0
        self._load_state()
        if not self.cfg["layout"].get("show_images", True):
            self.images = False
        if not images:
            self.images = False

        # Определяем монитор и размер панели.
        display = Gdk.Display.get_default()
        if display is None:
            raise RuntimeError("Нет GDK display (нужен Wayland-сеанс)")
        monitor = self._resolve_monitor(display)
        self.monitor = monitor
        geom = monitor.get_geometry()
        self._monitor_geom = geom
        # В режиме крупной карточки панель расширяется под ширину фото:
        # иначе ползунок «Ширина фото» упирался бы в ширину панели.
        want_w = PANEL_WIDTH
        if THUMB_W > 460.0 and not self._panel_manual():
            want_w = max(want_w, int(THUMB_W) + 76)
        self.panel_w = min(want_w, max(420, geom.width - 2 * MARGIN))
        self.panel_h = self._fit_panel_h(PANEL_H_CFG, geom)
        self.inner_w = self.panel_w - 2 * PAD_X
        log(f"monitor={monitor.get_model() or '?'} geom={geom.width}x{geom.height} "
            f"panel={self.panel_w}x{self.panel_h} side={self.panel_side}")

        self._init_wl_helper()
        self._build_window()

    # ------------------------------------------------------------------ config
    def _apply_config_values(self) -> None:
        """Переносит тему/раскладку/тексты из config.json в глобальные параметры рендера."""
        global ACCENT, BG, PANEL_BORDER, TEXT, MUTED, DIM, CARD_BG, CARD_BORDER
        global CONSOLE_BG, CONSOLE_BORDER, CHIP_BG, CHIP_BORDER, WARN
        global MARGIN, PANEL_WIDTH, PANEL_H_CFG, CARD_GAP, THUMB_W, THUMB_H, THUMB_H_CFG
        cfg = self.cfg
        th = cfg["theme"]
        ACCENT = th["accent"]
        BG = th["bg"]
        PANEL_BORDER = th["panel_border"]
        TEXT = th["text"]
        MUTED = th["muted"]
        DIM = th["dim"]
        CARD_BG = th["card_bg"]
        CARD_BORDER = th["card_border"]
        CONSOLE_BG = th["console_bg"]
        CONSOLE_BORDER = th["chip_border"]
        CHIP_BG = th["chip_bg"]
        CHIP_BORDER = th["chip_border"]
        WARN = th["warn"]
        lay = cfg["layout"]
        MARGIN = int(lay["margin"])
        PANEL_WIDTH = int(lay["panel_width"])
        PANEL_H_CFG = int(lay.get("panel_height") or 0)
        CARD_GAP = int(lay["card_gap"])
        THUMB_W = float(lay["thumb_width"])
        THUMB_H = THUMB_W * 9.0 / 16.0
        THUMB_H_CFG = int(lay.get("thumb_height") or 0)
        self.font_scale = float(lay["font_scale"])
        self.opacity = float(lay["opacity"])
        self.minimap = bool(lay.get("show_minimap", True))
        self.hide_video = bool(lay.get("hide_video_cards", False))
        self.hide_setpos = bool(lay.get("hide_setpos", False))
        self.focus_mode = bool(lay.get("focus_mode", False))
        self.panel_side = "left" if lay.get("side") == "left" else "right"
        self._title_text = cfg["texts"]["title"]
        self._custom_footer = cfg["texts"]["footer_hint"]
        self._kb_map = {}
        for a in ncfg.ACTIONS:
            self._kb_map[a["id"]] = cfg["keybinds"].get(a["id"], a["default"])

    def _resolve_monitor(self, display):
        monitor = None
        idx = self._cli_monitor
        if idx is None:
            try:
                pref = int(self.cfg["layout"].get("monitor", -1))
            except (TypeError, ValueError):
                pref = -1
            idx = pref if pref >= 0 else None
        if idx is not None:
            try:
                monitor = display.get_monitor(int(idx))
            except Exception:  # noqa: BLE001
                monitor = None
        if monitor is None:
            monitor = display.get_primary_monitor() or display.get_monitor(0)
        return monitor

    def _panel_manual(self) -> bool:
        """Ширину панели задали вручную (уголок, Студия) — не расширяем её сами."""
        try:
            return bool((self.cfg.get("layout") or {}).get("panel_manual"))
        except Exception:  # noqa: BLE001
            return False

    def _apply_panel_geometry(self) -> None:
        geom = getattr(self, "_monitor_geom", None)
        if geom is None:
            return
        # В режиме крупной карточки панель расширяется под ширину фото:
        # иначе ползунок «Ширина фото» упирался бы в ширину панели. Но если
        # ширину задали вручную (уголок или Студия), не подрастаем у неё за спиной.
        want_w = PANEL_WIDTH
        if THUMB_W > 460.0 and not self._panel_manual():
            want_w = max(want_w, int(THUMB_W) + 76)
        self.panel_w = min(want_w, max(420, geom.width - 2 * MARGIN))
        self.panel_h = self._fit_panel_h(PANEL_H_CFG, geom)
        self.inner_w = self.panel_w - 2 * PAD_X
        self._place_panel(self._current_panel_pos())
        self.win.set_size_request(self.panel_w, self.panel_h)

    def _parse_size_arg(self, arg):
        """«800x900» → (800, 900); мусор → (None, None)."""
        try:
            a, b = str(arg).lower().replace("х", "x").split("x", 1)
            return int(float(a)), int(float(b))
        except (TypeError, ValueError):
            return None, None

    def _set_panel_size(self, w: int, h: int) -> None:
        """Задать размер панели вручную (как перетаскиванием угла)."""
        global PANEL_WIDTH, PANEL_H_CFG
        geom = getattr(self, "_monitor_geom", None)
        max_w = max(420, (geom.width if geom is not None else 1920) - 2 * MARGIN)
        max_h = max(280, (geom.height if geom is not None else 1080) - 2 * MARGIN)
        w = max(420, min(int(w), max_w))
        # h = 0 — «авто»: высота на весь монитор (как ползунок «Высота панели»).
        h_cfg = max(0, min(int(h), max_h))
        self.panel_w = w
        self.panel_h = self._fit_panel_h(h_cfg, geom) if geom is not None else (h_cfg or max_h)
        h = h_cfg
        self.inner_w = w - 2 * PAD_X
        self._resize = None
        self._resize_surface = None
        self._persist_layout(panel_width=w, panel_height=h, panel_manual=True)
        self.cfg.setdefault("layout", {})["panel_width"] = w
        self.cfg["layout"]["panel_height"] = h
        self.cfg["layout"]["panel_manual"] = True
        PANEL_WIDTH, PANEL_H_CFG = w, h
        self.chrome = None
        self.invalidate()
        self.ensure_rebuilt()
        if geom is not None:
            self._place_panel(self._current_panel_pos())
        if getattr(self, "win", None) is not None:
            self.win.set_size_request(self.panel_w, self.panel_h)
            self.win.queue_draw()
        log(f"panel set to {w}x{h}")

    def _fit_panel_h(self, want, geom) -> int:
        """Высота панели: 0 — авто (весь монитор с отступами), иначе по ползунку."""
        max_h = max(280, geom.height - 2 * MARGIN)
        try:
            want = int(want or 0)
        except (TypeError, ValueError):
            want = 0
        if want <= 0:
            return max_h
        return max(280, min(want, max_h))

    def _current_panel_pos(self) -> tuple[int, int]:
        """Где панель сейчас: из конфига (её перетащили) или у края с отступом."""
        lay = self.cfg.get("layout") or {}
        try:
            px, py = int(lay.get("pos_x", -1)), int(lay.get("pos_y", -1))
        except (TypeError, ValueError):
            px = py = -1
        geom = getattr(self, "_monitor_geom", None)
        if px >= 0 and py >= 0 and geom is not None:
            return (max(0, min(px, max(0, geom.width - self.panel_w))),
                    max(0, min(py, max(0, geom.height - self.panel_h))))
        if geom is None:
            return 0, 0
        x = MARGIN if self.panel_side == "left" else geom.width - self.panel_w - MARGIN
        return max(0, x), MARGIN

    def _place_panel(self, pos: tuple[int, int]) -> None:
        """Ставит панель в точку (логические px от угла монитора) через margins.

        Якоря и правый/нижний отступы выставляются один раз: раньше на каждое
        движение мыши отправлялось 6 set_anchor и 4 set_margin, композитор
        пересобирал слой и панель при перетаскивании дёргалась. Теперь меняем
        только изменившийся отступ.
        """
        try:
            x, y = int(pos[0]), int(pos[1])
            if not getattr(self, "_place_ready", False):
                edges = (GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT,
                         GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM)
                for edge in edges:
                    GtkLayerShell.set_anchor(self.win, edge, False)
                GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.TOP, True)
                GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.LEFT, True)
                GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.RIGHT, 0)
                GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.BOTTOM, 0)
                GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.TOP, y)
                GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.LEFT, x)
                self._place_ready = True
                self._placed_xy = (x, y)
                return
            old = getattr(self, "_placed_xy", None)
            if old == (x, y):
                return
            if old is None or old[0] != x:
                GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.LEFT, x)
            if old is None or old[1] != y:
                GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.TOP, y)
            self._placed_xy = (x, y)
        except Exception as e:  # noqa: BLE001
            log(f"place panel error: {e!r}")

    def _kb(self, action_id: str) -> str:
        """Текущая привязка действия (например, 'Super+F10')."""
        return self._kb_map.get(action_id, ncfg.DEFAULT_BINDS.get(action_id, ""))

    def _kb_short(self, action_id: str) -> str:
        return ncfg.short_binding(self._kb(action_id))

    def _reload_config(self, show_images: bool | None = None) -> bool:
        """Перечитывает data/config.json и применяет тему/бинды/раскладку без перезапуска."""
        old_w, old_h = self.panel_w, self.panel_h
        self.cfg = ncfg.load_config()
        self._apply_config_values()
        if show_images is not None:
            self._custom_images_pref = bool(show_images)
        # Монитор мог измениться в Studio → Оформление.
        try:
            display = Gdk.Display.get_default()
            if display is not None:
                mon = self._resolve_monitor(display)
                if mon is not None and mon is not getattr(self, "monitor", None):
                    was_visible = self.visible
                    self.monitor = mon
                    self._monitor_geom = mon.get_geometry()
                    try:
                        # GtkLayerShell.set_monitor надёжно срабатывает только до
                        # map поверхности, поэтому для смены монитора на лету
                        # пересоздаём отображение окна.
                        if was_visible:
                            self.win.hide()
                        GtkLayerShell.set_monitor(self.win, mon)
                        if was_visible:
                            self.win.show_all()
                            GLib.idle_add(self._after_show)
                    except Exception:  # noqa: BLE001
                        pass
        except Exception:  # noqa: BLE001
            pass
        self._apply_panel_geometry()
        changed = (old_w, old_h) != (self.panel_w, self.panel_h)
        # Подписи/звёзды кэшируются раскладками Pango, а они зависят от font_scale.
        self._tag_cache = {}
        if changed:
            self.partials = {}
            self.chrome = None
            self.dirty = True
        return changed

    # ------------------------------------------------------------------ data
    def _load_data(self) -> None:
        try:
            with open(DATA_PATH, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception as e:  # noqa: BLE001
            log(f"Не удалось прочитать {DATA_PATH}: {e}")
            raw = {"meta": {}, "lineups": []}
        self.meta = raw.get("meta") or {}
        self.lineups = list(raw.get("lineups") or [])
        # Пользовательские раскидки из Студии (data/custom_lineups.json).
        try:
            custom = ncfg.load_custom_lineups()
        except Exception as e:  # noqa: BLE001
            log(f"custom_lineups error: {e!r}")
            custom = []
        base_ids = {r.get("id") for r in self.lineups}
        for r in custom:
            if r.get("id") in base_ids:
                r = dict(r)
                r["id"] = r["id"] + "_c"
            self.lineups.append(r)
        for r in self.lineups:
            desc = r.get("description")
            if isinstance(desc, str) and desc.strip() in ("$undefined", "undefined", "null"):
                r["description"] = ""
        self._by_id = {r["id"]: r for r in self.lineups}
        self._search_cache = {r["id"]: self._build_search_blob(r) for r in self.lineups}
        self.total = len(self.lineups)
        self.with_setpos = sum(1 for r in self.lineups if r.get("hasSetpos"))
        orders = [m["slug"] for m in (self.meta.get("maps") or [])]
        order_idx = {s: i for i, s in enumerate(orders)}
        counts = {}
        for r in self.lineups:
            counts[r["map"]] = counts.get(r["map"], 0) + 1
        names = {m["slug"]: m["name"] for m in (self.meta.get("maps") or [])}
        custom_names = {"custom": "Свои раскидки"}
        for r in custom:
            if r.get("map") not in order_idx and r.get("map") not in names:
                custom_names.setdefault(r.get("map"), r.get("map", "").title() or "Своя карта")
        for slug_c, nm in custom_names.items():
            if slug_c in counts and slug_c not in order_idx:
                order_idx[slug_c] = 1000
                names[slug_c] = nm
        slugs = sorted(counts, key=lambda s: (order_idx.get(s, 999), s))
        self.maps = [{"slug": s, "name": names.get(s, s.title()), "count": counts[s]}
                     for s in slugs]
        # Фоном кэшируем размеры кадров: первая карта открывается без лага.
        self._warm_img_meta()

    def _warm_img_meta(self) -> None:
        try:
            GLib.timeout_add(400, self._start_img_meta_warm)
        except Exception:  # noqa: BLE001
            self._start_img_meta_warm()

    def _start_img_meta_warm(self):
        try:
            rids = [r.get("id") for r in self.lineups]
            self.imgstore.warm_meta(rids)
        except Exception:  # noqa: BLE001
            pass
        return False

    @staticmethod
    def _build_search_blob(r: dict) -> str:
        """Нормализованный текст раскидки для поиска по словам."""
        typ = r.get("type") or ""
        side = r.get("side") or ""
        parts = [
            r.get("titleFrom") or "", r.get("titleTo") or "",
            r.get("description") or "", r.get("slug") or "",
            r.get("author") or "", r.get("source") or "",
            typ, TYPE_FULL.get(typ, ""), TYPE_LABEL.get(typ, ""),
            side, SIDE_LABEL.get(side, ""),
            r.get("technique") or "", technique_label(r.get("technique") or ""),
            r.get("movement") or "", movement_label(r.get("movement") or ""),
            r.get("precision") or "", precision_label(r.get("precision") or ""),
            SEARCH_ALIASES.get(typ, ""), SEARCH_ALIASES.get(side, ""),
        ]
        return " ".join(search_norm(str(p)) for p in parts if p)

    def _favs_for_map(self, map_slug: str | None = None) -> set[str]:
        return self.favorites.get(map_slug or self.map_slug, set())

    def _load_favorites(self) -> None:
        self.favorites = {}
        try:
            with open(FAV_PATH, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:  # noqa: BLE001
            return
        if isinstance(raw, dict):
            for m, ids in raw.items():
                if isinstance(ids, list):
                    self.favorites[str(m)] = {str(i) for i in ids
                                              if isinstance(i, str) and i in self._by_id}
        elif isinstance(raw, list):
            for i in raw:
                r = self._by_id.get(i) if isinstance(i, str) else None
                if r is not None:
                    self.favorites.setdefault(r["map"], set()).add(i)
        self.favorites = {m: ids for m, ids in self.favorites.items() if ids}

    def _save_favorites(self) -> None:
        data = {m: sorted(ids) for m, ids in sorted(self.favorites.items()) if ids}
        try:
            os.makedirs(os.path.dirname(FAV_PATH), exist_ok=True)
            tmp = FAV_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp, FAV_PATH)
        except Exception as e:  # noqa: BLE001
            log(f"Не удалось сохранить избранное {FAV_PATH}: {e!r}")

    def _validate_favorites(self) -> None:
        bad_maps = []
        for m, ids in list(self.favorites.items()):
            keep = {i for i in ids if i in self._by_id and self._by_id[i].get("map") == m}
            if keep:
                self.favorites[m] = keep
            else:
                bad_maps.append(m)
        for m in bad_maps:
            self.favorites.pop(m, None)

    def _load_state(self) -> None:
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                st = json.load(f)
        except Exception:  # noqa: BLE001
            return
        if st.get("map") in {m["slug"] for m in self.maps}:
            self.map_slug = st["map"]
        t = st.get("type", "all")
        if t in ("all",) + tuple(TYPE_ORDER):
            self.gtype = t
        s = st.get("side", "all")
        if s in ("all", "t", "ct"):
            self.side = s
        if "images" in st:
            self.images = bool(st["images"])
        if "minimap" in st:
            self.minimap = bool(st["minimap"])
        if "hide_video" in st:
            self.hide_video = bool(st["hide_video"])
        if "hide_setpos" in st:
            self.hide_setpos = bool(st["hide_setpos"])

    def _save_state(self) -> None:
        try:
            with open(STATE_PATH, "w", encoding="utf-8") as f:
                json.dump({"map": self.map_slug, "type": self.gtype, "side": self.side,
                           "images": self.images, "minimap": self.minimap,
                           "hide_video": self.hide_video,
                           "hide_setpos": self.hide_setpos}, f)
        except Exception:  # noqa: BLE001
            pass

    # --------------------------------------------------------- copy / toast
    def _copy_target(self) -> dict | None:
        """Раскидка для копирования setpos: открытая крупно или первая на странице."""
        if self.big_open and self.big_id:
            r = self._by_id.get(self.big_id)
            if r is not None and ncfg.lineup_console(r):
                return r
        page = (self.pages[self.page] if self.pages and 0 <= self.page < len(self.pages)
                else [])
        for part in page:
            r = part["entry"]
            if ncfg.lineup_console(r):
                return r
        return None

    def _copy_setpos(self, rid: str | None = None) -> str | None:
        """Положить setpos раскидки в буфер обмена и показать подсказку."""
        r = self._by_id.get(str(rid)) if rid not in (None, "") else self._copy_target()
        txt = ncfg.lineup_console(r)
        if not txt:
            return None
        if not _clipboard_set(txt):
            return None
        self._show_toast("setpos скопирован в буфер обмена")
        return txt

    def _draw_toast(self, cr, x0: float, inner: float, top: float) -> None:
        """Плашка подтверждения (например, «setpos скопирован») справа под шапкой."""
        if not self._toast:
            return
        lay = self._layout(self._toast, FONT_FOOTER)
        tw, th = self._pixel_size(lay)
        bw = min(inner, tw + 20.0)
        bx = x0 + inner - bw
        by = top + 4.0
        rounded_rect(cr, bx, by, bw, 22.0, 11.0)
        set_color(cr, CARD_BG, 0.97)
        cr.fill_preserve()
        set_color(cr, ACCENT, 0.85)
        cr.set_line_width(1.0)
        cr.stroke()
        cr.save()
        rounded_rect(cr, bx + 1.0, by + 1.0, max(1.0, bw - 2.0), 20.0, 10.0)
        cr.clip()
        self._draw_layout(cr, lay, bx + 10.0, by + (22.0 - th) / 2.0, ACCENT)
        cr.restore()

    def _show_toast(self, text: str, seconds: float = 1.8) -> None:
        """Короткое сообщение в подвале панели («setpos скопирован»)."""
        self._toast = str(text or "")
        self._toast_token += 1
        token = self._toast_token

        def clear() -> bool:
            if token == self._toast_token:
                self._toast = ""
                if self.visible:
                    self.win.queue_draw()
            return False

        GLib.timeout_add(int(max(0.4, seconds) * 1000), clear)
        if self.visible:
            self.win.queue_draw()

    def _validate_state(self) -> None:
        self._validate_favorites()
        slugs = [m["slug"] for m in self.maps]
        if self.map_slug not in slugs:
            self.map_slug = slugs[0] if slugs else ""
        if self.side not in ("all", "t", "ct"):
            self.side = "all"
        if self.gtype not in ("all",) + tuple(TYPE_ORDER):
            self.gtype = "all"
        if self.gtype != "all" and self._count(self.map_slug, self.side, self.gtype) == 0:
            self.gtype = "all"

    def _count(self, map_slug: str, side: str, typ: str = "all") -> int:
        n = 0
        for r in self.lineups:
            if r["map"] != map_slug:
                continue
            if typ != "all" and r["type"] != typ:
                continue
            if side != "all" and r["side"] not in (side, "any"):
                continue
            n += 1
        return n

    def _query_tokens(self) -> list[str]:
        return [t for t in search_norm(self.query).split() if t]

    def _apply_filter(self) -> list:
        favs = self._favs_for_map()
        tokens = self._query_tokens()
        out = []
        for r in self.lineups:
            if r["map"] != self.map_slug:
                continue
            if self.gtype != "all" and r["type"] != self.gtype:
                continue
            if self.side != "all" and r["side"] not in (self.side, "any"):
                continue
            if self.fav_only and r["id"] not in favs:
                continue
            if self.hide_video and ncfg.lineup_is_video_preview(r):
                continue
            if self.hide_setpos and ncfg.lineup_is_setpos_only(
                    r, self.imgstore.has(r["id"])):
                # Без setpos от такой карточки ничего не остаётся.
                continue
            if tokens:
                blob = self._search_cache.get(r["id"], "")
                if not all(tok in blob for tok in tokens):
                    continue
            out.append(r)
        return out

    # --------------------------------------------------------------- window
    def _build_window(self) -> None:
        self.win = Gtk.Window()
        self.win.set_title("CS2 Nade Sheet")
        self.win.set_decorated(False)
        self.win.set_resizable(False)
        self.win.set_app_paintable(True)
        self.win.set_skip_taskbar_hint(True)
        self.win.set_skip_pager_hint(True)
        try:
            self.win.set_accept_focus(False)
            self.win.set_focus_on_map(False)
        except Exception:  # noqa: BLE001
            pass
        screen = self.win.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.win.set_visual(visual)
        self.win.override_background_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(0, 0, 0, 0))

        GtkLayerShell.init_for_window(self.win)
        GtkLayerShell.set_namespace(self.win, "cs2-nade-sheet")
        GtkLayerShell.set_layer(self.win, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_keyboard_mode(self.win, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_exclusive_zone(self.win, -1)
        if self.monitor is not None:
            GtkLayerShell.set_monitor(self.win, self.monitor)
        for edge in (GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT,
                     GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM):
            GtkLayerShell.set_anchor(self.win, edge, False)
        GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.TOP, True)
        self._apply_panel_geometry()
        self.win.set_size_request(self.panel_w, self.panel_h)

        self.win.connect("draw", self._on_draw)
        self.win.connect("realize", self._on_realize)
        self.win.connect("delete-event", lambda *_: False)

        # Мышь работает только над кнопками (чипы + кнопки подвала):
        # input region = объединение их прямоугольников, всё остальное
        # click-through. Клавиатурный фокус не забирается (keyboard_mode=NONE).
        self.win.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
        )
        self.win.set_can_focus(True)
        self.win.add_events(Gdk.EventMask.KEY_PRESS_MASK)
        self.win.connect("button-press-event", self._on_button_press)
        self.win.connect("motion-notify-event", self._on_motion)
        self.win.connect("leave-notify-event", self._on_leave)
        self.win.connect("button-release-event", self._on_button_release)
        self.win.connect("scroll-event", self._on_scroll)
        self.win.connect("key-press-event", self._on_key_press)

    # --- Wayland input region: click-through + кликабельные кнопки -------
    # Gdk.Window.set_pass_through(True) в GTK 3.24.52 на Wayland выставляет
    # set_input_region(nil), а nil по протоколу = вся поверхность. Поэтому
    # создаём wl_region напрямую через libwayland-client
    # (wl_proxy_marshal_flags): либо пустой (всё click-through), либо
    # состоящий только из прямоугольников кнопок.
    def _init_wl_helper(self) -> None:
        self._wl_ok = False
        self._wl_logged = False
        self._wl_warned = False
        try:
            c = ctypes
            self._libgdk = c.CDLL("libgdk-3.so.0")
            self._libwl = c.CDLL("libwayland-client.so.0")
            self._libgdk.gdk_wayland_window_get_wl_surface.argtypes = [c.c_void_p]
            self._libgdk.gdk_wayland_window_get_wl_surface.restype = c.c_void_p
            self._libgdk.gdk_wayland_display_get_wl_compositor.argtypes = [c.c_void_p]
            self._libgdk.gdk_wayland_display_get_wl_compositor.restype = c.c_void_p
            self._libgdk.gdk_wayland_display_get_wl_display.argtypes = [c.c_void_p]
            self._libgdk.gdk_wayland_display_get_wl_display.restype = c.c_void_p
            # Вариадик-функция: типы аргументов выставляем при каждом вызове,
            # argtypes не фиксируем, иначе нельзя передать и указатели, и int.
            self._libwl.wl_proxy_marshal_flags.restype = c.c_void_p
            self._libwl.wl_proxy_get_version.argtypes = [c.c_void_p]
            self._libwl.wl_proxy_get_version.restype = c.c_uint32
            self._libwl.wl_display_flush.argtypes = [c.c_void_p]
            self._libwl.wl_display_flush.restype = c.c_int
            self._wl_region_iface = c.addressof(
                c.c_char.in_dll(self._libwl, "wl_region_interface"))
            self._wl_ok = True
        except Exception as e:  # noqa: BLE001
            log(f"Wayland helper init error: {e!r}")

    def _set_input_region(self, rects: list | None = None,
                          commit: bool = False) -> bool:
        if not self._wl_ok:
            return False
        try:
            c = ctypes
            gw = self.win.get_window()
            if gw is None:
                return False
            gdisplay = self.win.get_display() or Gdk.Display.get_default()
            if gdisplay is None:
                return False
            gdkwin = hash(gw) & 0xFFFFFFFFFFFFFFFF
            gd = hash(gdisplay) & 0xFFFFFFFFFFFFFFFF
            surface = self._libgdk.gdk_wayland_window_get_wl_surface(c.c_void_p(gdkwin))
            comp = self._libgdk.gdk_wayland_display_get_wl_compositor(c.c_void_p(gd))
            disp = self._libgdk.gdk_wayland_display_get_wl_display(c.c_void_p(gd))
            if not surface or not comp:
                return False
            mf = self._libwl.wl_proxy_marshal_flags
            comp_ver = self._libwl.wl_proxy_get_version(c.c_void_p(comp))
            surf_ver = self._libwl.wl_proxy_get_version(c.c_void_p(surface))
            # wl_compositor.create_region (opcode 1) -> новый wl_region
            region = mf(c.c_void_p(comp), c.c_uint32(1),
                        c.c_void_p(self._wl_region_iface),
                        c.c_uint32(comp_ver), c.c_uint32(0), c.c_void_p(0))
            if not region:
                return False
            reg_ver = self._libwl.wl_proxy_get_version(c.c_void_p(region))
            if rects:
                for rc in rects:
                    if isinstance(rc, dict):
                        rc = rc["rect"]
                    x = max(0, int(math.floor(rc[0])) - 1)
                    y = max(0, int(math.floor(rc[1])) - 1)
                    x2 = min(self.panel_w, int(math.ceil(rc[0] + rc[2])) + 1)
                    y2 = min(self.panel_h, int(math.ceil(rc[1] + rc[3])) + 1)
                    rw, rh = x2 - x, y2 - y
                    if rw <= 0 or rh <= 0:
                        continue
                    # wl_region.add (opcode 1, signature iiii)
                    mf(c.c_void_p(region), c.c_uint32(1), c.c_void_p(0),
                       c.c_uint32(reg_ver), c.c_uint32(0),
                       c.c_int(x), c.c_int(y), c.c_int(rw), c.c_int(rh))
            # wl_surface.set_input_region (opcode 5)
            mf(c.c_void_p(surface), c.c_uint32(5), c.c_void_p(0),
               c.c_uint32(surf_ver), c.c_uint32(0), c.c_void_p(region))
            # wl_region.destroy (opcode 0, WL_MARSHAL_FLAG_DESTROY=1)
            mf(c.c_void_p(region), c.c_uint32(0), c.c_void_p(0),
               c.c_uint32(reg_ver), c.c_uint32(1))
            if commit:
                # wl_surface.commit (opcode 6), без нового буфера
                mf(c.c_void_p(surface), c.c_uint32(6), c.c_void_p(0),
                   c.c_uint32(surf_ver), c.c_uint32(0))
                if disp:
                    self._libwl.wl_display_flush(c.c_void_p(disp))
            if not self._wl_logged:
                log(f"wl input_region: surface={surface:#x} "
                    f"buttons={len(rects or [])} mouse_mode={self.mouse_mode} "
                    f"region={region:#x}")
                self._wl_logged = True
            return True
        except Exception as e:  # noqa: BLE001
            if not self._wl_warned:
                log(f"input_region error: {e!r}")
                self._wl_warned = True
            return False

    def _on_realize(self, *_args) -> None:
        self._apply_pass_through()
        GLib.idle_add(self._after_show)

    def _after_show(self) -> bool:
        self._apply_pass_through()
        self.win.queue_draw()
        # GDK может перезаписать input region при первом коммите кадра —
        # повторяем установку пустого региона после отрисовки.
        GLib.timeout_add(120, self._reapply_input_region)
        GLib.timeout_add(400, self._reapply_input_region)
        return False

    def _input_rects(self) -> list:
        """Input region: кнопки (обычный режим) или вся панель (режим мыши/крупный кадр)."""
        if self.mouse_mode or self.big_open or self._drag is not None \
                or self._resize is not None:
            return [{"rect": (0.0, 0.0, float(self.panel_w), float(self.panel_h))}]
        return self._hit_rects

    def _reapply_input_region(self) -> bool:
        if self.visible:
            self._set_input_region(self._input_rects(), commit=True)
        return False

    def _apply_pass_through(self) -> None:
        """Input region = только кнопки: остальное click-through."""
        try:
            gw = self.win.get_window()
            if gw is not None:
                gw.set_pass_through(True)
                log(f"gdk pass_through={gw.get_pass_through()} input_only={gw.is_input_only()}")
        except Exception as e:  # noqa: BLE001
            log(f"set_pass_through error: {e!r}")
        self._set_input_region(self._input_rects(), commit=True)

    # ------------------------------------------------------ mouse / hover
    @staticmethod
    def _hit_test(rects: list[dict], x: float, y: float) -> dict | None:
        for it in rects:
            rx, ry, rw, rh = it["rect"]
            if rx <= x <= rx + rw and ry <= y <= ry + rh:
                return it
        return None

    def _set_cursor(self, pointer: bool) -> None:
        try:
            gw = self.win.get_window()
            if gw is None:
                return
            display = self.win.get_display() or Gdk.Display.get_default()
            if display is None:
                return
            if pointer:
                if self._cursor_pointer is None:
                    self._cursor_pointer = Gdk.Cursor.new_from_name(display, "pointer")
                gw.set_cursor(self._cursor_pointer)
            else:
                if self._cursor_default is None:
                    self._cursor_default = Gdk.Cursor.new_from_name(display, "default")
                gw.set_cursor(self._cursor_default)
        except Exception:  # noqa: BLE001
            pass

    def _set_hover(self, key: str | None) -> None:
        if key == self._hover_key:
            return
        self._hover_key = key
        self._set_cursor(bool(key))
        if self.visible:
            self.win.queue_draw()

    def _on_motion(self, _widget, event) -> bool:
        if self._resize is not None:
            return self._resize_motion(event)
        if self._drag is not None:
            return self._drag_motion(event)
        if self.visible:
            if self.big_open:
                # В крупном кадре подсвечиваем только строку setpos (клик = копия).
                crect = getattr(self, "_big_console_rect", None)
                key = None
                if crect and crect[0] <= event.x <= crect[0] + crect[2] \
                        and crect[1] <= event.y <= crect[1] + crect[3]:
                    key = "big_setpos"
                self._set_hover(key)
                return False
            it = self._hit_test(self._hit_rects, event.x, event.y)
            self._set_hover(it["key"] if it else None)
        return False

    def _on_leave(self, _widget, _event) -> bool:
        self._set_hover(None)
        return False

    # ------------------------------------------------- перемещение панели
    def _move_press(self, event) -> None:
        """ЛКМ по «гребёнке» — тащим; второй клик подряд — вернуть панель к краю."""
        import time as _time
        now = _time.monotonic()
        if now - self._move_click_ts < 0.45:
            self._move_click_ts = 0.0
            self._save_panel_pos(-1, -1)
            self._apply_panel_geometry()
            self.win.queue_draw()
            return
        self._move_click_ts = now
        x, y = self._current_panel_pos()
        self._drag = {"px": float(event.x_root), "py": float(event.y_root),
                      "x": float(x), "y": float(y), "cur": (int(x), int(y)),
                      "want": (int(x), int(y)), "applied": (int(x), int(y)),
                      "sched": False}
        # Пока тащим, вся панель ловит мышь: иначе движение за пределами кнопки
        # не дойдёт до оверлея.
        self._set_input_region(self._input_rects(), commit=True)
        self._set_hover(None)
        try:
            display = self.win.get_display() or Gdk.Display.get_default()
            if display is not None:
                gw = self.win.get_window()
                if gw is not None:
                    gw.set_cursor(Gdk.Cursor.new_from_name(display, "grabbing"))
        except Exception:  # noqa: BLE001
            pass
        log(f"panel drag start at {x},{y}")

    def _drag_motion(self, event) -> bool:
        d = self._drag
        if not d:
            return False
        geom = getattr(self, "_monitor_geom", None)
        x = int(round(d["x"] + (float(event.x_root) - d["px"])))
        y = int(round(d["y"] + (float(event.y_root) - d["py"])))
        if geom is not None:
            x = max(0, min(x, max(0, geom.width - self.panel_w)))
            y = max(0, min(y, max(0, geom.height - self.panel_h)))
        d["cur"] = (x, y)
        # Несколько событий движения, пришедших до следующего простоя цикла
        # событий, применяем одним переносом: без лишних configure-кадров.
        if d.get("want") != (x, y):
            d["want"] = (x, y)
            if not d.get("sched"):
                d["sched"] = True
                GLib.idle_add(self._drag_apply)
        return True

    def _drag_apply(self) -> bool:
        d = self._drag
        if not d:
            return False
        d["sched"] = False
        want = d.get("want")
        if want is not None and want != d.get("applied"):
            d["applied"] = want
            self._place_panel(want)
        return False

    def _on_button_release(self, _widget, event) -> bool:
        if self._resize is not None:
            return self._resize_end()
        d = self._drag
        if d is None:
            return False
        want = d.get("want")
        if want is not None and want != d.get("applied"):
            d["applied"] = want
            self._place_panel(want)
        self._drag = None
        self._set_cursor(False)
        x, y = d.get("cur") or self._current_panel_pos()
        self._save_panel_pos(x, y)
        self._set_input_region(self._input_rects(), commit=True)
        log(f"panel drag end at {x},{y}")
        return True

    def _save_panel_pos(self, x: int, y: int) -> None:
        """Запоминает позицию панели в config.json (-1 — вернуть к краю)."""
        try:
            cfg = ncfg.load_config()
            lay = dict(cfg.get("layout") or {})
            lay["pos_x"], lay["pos_y"] = int(x), int(y)
            cfg["layout"] = lay
            self.cfg = ncfg.save_config(cfg)
        except Exception as e:  # noqa: BLE001
            log(f"save panel pos error: {e!r}")

    # ----------------------------------------------------- размер и фокус
    def _persist_layout(self, **kw) -> None:
        """Сохраняет часть раскладки (размер панели, фокус) в config.json."""
        try:
            cfg = ncfg.load_config()
            lay = dict(cfg.get("layout") or {})
            lay.update(kw)
            cfg["layout"] = lay
            self.cfg = ncfg.save_config(cfg)
        except Exception as e:  # noqa: BLE001
            log(f"save layout error: {e!r}")

    def _set_focus(self, on: bool) -> dict:
        """«Только карточки»: спрятать шапку и подвал, оставить подсказки."""
        on = bool(on)
        if on == self.focus_mode:
            return self.status()
        self.focus_mode = on
        if on and self.help_open:
            # В «только карточки» панели «?» нет — закрываем её.
            self.help_open = False
        self._persist_layout(focus_mode=on)
        self.chrome = None
        self._hit_rects = []
        self.invalidate()
        self.ensure_rebuilt()
        if self.visible:
            self._set_input_region(self._input_rects(), commit=True)
            self.win.queue_draw()
        if not on:
            # Возвращаем мышь кнопкам панели.
            self._rebuild_hit_rects()
            if self.visible:
                self._set_input_region(self._input_rects(), commit=True)
        log(f"focus_mode={on}")
        return self.status()

    def _resize_press(self, event) -> None:
        """ЛКМ по кнопке-углу: тянем размер (наискосок). Двойной — сброс."""
        import time as _time
        now = _time.monotonic()
        if now - self._resize_click_ts < 0.45:
            # Двойной клик — вернуть размер по умолчанию (ширина 720, высота авто).
            self._resize_click_ts = 0.0
            self._resize_surface = None
            global PANEL_WIDTH, PANEL_H_CFG
            self._persist_layout(panel_width=720, panel_height=0, panel_manual=False)
            self.cfg.setdefault("layout", {})["panel_width"] = 720
            self.cfg["layout"]["panel_height"] = 0
            self.cfg["layout"]["panel_manual"] = False
            PANEL_WIDTH, PANEL_H_CFG = 720, 0
            self._apply_panel_geometry()
            self.chrome = None
            self.invalidate()
            self.ensure_rebuilt()
            if self.visible:
                self.win.queue_draw()
            return
        self._resize_click_ts = now
        # Снимок текущего кадра (векторная запись Cairo): пока тянем угол,
        # рисуем его масштабом под новый размер — это доли миллисекунды на
        # кадр вместо пересборки всех карточек и текстов.
        self._resize_surface = self._capture_resize_surface()
        px, py = self._current_panel_pos()
        self._resize = {"px": float(event.x_root), "py": float(event.y_root),
                        "w": float(self.panel_w), "h": float(self.panel_h),
                        "pos": (int(px), int(py)),
                        "lw": float(self.panel_w), "lh": float(self.panel_h),
                        "sched": False}
        if self.monitor is not None:
            self._set_input_region(
                [{"rect": (0.0, 0.0, float(self.panel_w), float(self.panel_h))}],
                commit=True)
        self._set_hover(None)
        try:
            display = self.win.get_display() or Gdk.Display.get_default()
            if display is not None:
                gw = self.win.get_window()
                if gw is not None:
                    gw.set_cursor(Gdk.Cursor.new_from_name(display, "nwse-resize"))
        except Exception:  # noqa: BLE001
            pass

    def _capture_resize_surface(self):
        """Записывает текущий кадр панели в Cairo RecordingSurface."""
        try:
            if self.chrome is None:
                self.ensure_rebuilt()
            if self.chrome is None:
                return None
            lw, lh = float(self.panel_w), float(self.panel_h)
            if lw <= 0.0 or lh <= 0.0:
                return None
            surf = cairo.RecordingSurface(cairo.CONTENT_COLOR_ALPHA,
                                          cairo.Rectangle(0.0, 0.0, lw, lh))
            self._draw_panel(cairo.Context(surf))
            return surf
        except Exception as e:  # noqa: BLE001
            log(f"resize snapshot error: {e!r}")
            return None

    def _resize_motion(self, event) -> bool:
        d = self._resize
        if not d:
            return False
        geom = getattr(self, "_monitor_geom", None)
        if geom is None:
            return False
        w = d["w"] + (float(event.x_root) - d["px"])
        h = d["h"] + (float(event.y_root) - d["py"])
        w = max(420.0, min(w, max(420.0, geom.width - 2.0 * MARGIN)))
        h = max(280.0, min(h, max(280.0, geom.height - 2.0 * MARGIN)))
        new_w, new_h = int(round(w)), int(round(h))
        if (new_w, new_h) == (self.panel_w, self.panel_h):
            return True
        self.panel_w = new_w
        self.panel_h = new_h
        self.inner_w = self.panel_w - 2 * PAD_X
        # Геометрию окна и перерисовку применяем одним пакетом на цикл
        # событий: поток motion-событий не плодит лишние configure-кадры.
        if not d.get("sched"):
            d["sched"] = True
            GLib.idle_add(self._resize_apply)
        return True

    def _resize_apply(self) -> bool:
        d = self._resize
        if not d:
            return False
        d["sched"] = False
        if getattr(self, "win", None) is not None:
            self.win.set_size_request(self.panel_w, self.panel_h)
            self._place_panel(self._current_panel_pos())
            if self.visible:
                self.win.queue_draw()
        return False

    def _resize_end(self) -> bool:
        if self._resize is None:
            return False
        global PANEL_WIDTH, PANEL_H_CFG
        self._resize = None
        self._resize_surface = None
        self._set_cursor(False)
        self._persist_layout(panel_width=int(self.panel_w), panel_height=int(self.panel_h))
        self.cfg.setdefault("layout", {})["panel_width"] = int(self.panel_w)
        self.cfg["layout"]["panel_height"] = int(self.panel_h)
        PANEL_WIDTH, PANEL_H_CFG = int(self.panel_w), int(self.panel_h)
        # Финальная точная раскладка под итоговый размер (один раз, а не
        # на каждый пиксель перетаскивания).
        if getattr(self, "win", None) is not None:
            self.win.set_size_request(self.panel_w, self.panel_h)
            self._place_panel(self._current_panel_pos())
        self.chrome = None
        self.invalidate()
        self.ensure_rebuilt()
        self._set_input_region(self._input_rects(), commit=True)
        if self.visible:
            self.win.queue_draw()
        log(f"panel resized to {self.panel_w}x{self.panel_h}")
        return True

    # ----------------------------------------------------- search / keyboard
    def _set_search_active(self, active: bool) -> None:
        """Включает/выключает ввод текста поиска (клавиатура только на время поиска)."""
        if active == self.search_active:
            return
        self.search_active = bool(active)
        try:
            if active:
                self.win.set_accept_focus(True)
                self.win.set_focus_on_map(True)
                GtkLayerShell.set_keyboard_mode(self.win, GtkLayerShell.KeyboardMode.EXCLUSIVE)
                try:
                    self.win.grab_focus()
                except Exception:  # noqa: BLE001
                    pass
            else:
                GtkLayerShell.set_keyboard_mode(self.win, GtkLayerShell.KeyboardMode.NONE)
                self.win.set_accept_focus(False)
                self.win.set_focus_on_map(False)
        except Exception as e:  # noqa: BLE001
            log(f"keyboard_mode error: {e!r}")
        if self.visible:
            self.win.queue_draw()

    def _apply_query_text(self, query: str) -> None:
        query = query[:80]
        if query == self.query:
            return
        self.query = query
        self.page = 0
        self.invalidate()

    def _binding_matches_event(self, action_id: str, event) -> bool:
        """Совпадает ли нажатие с текущим биндом действия (нужно, пока клавиатура
        в EXCLUSIVE-режиме поиска и бинды Sway не срабатывают)."""
        b = ncfg.normalize_binding(self._kb(action_id))
        if not b:
            return False
        parts = b.split("+")
        key = parts[-1].lower()
        mods = set(parts[:-1])
        try:
            name = (Gdk.keyval_name(int(event.keyval)) or "").lower()
        except Exception:  # noqa: BLE001
            return False
        if name != key:
            return False
        st = event.state
        want = set()
        if st & Gdk.ModifierType.CONTROL_MASK:
            want.add("Ctrl")
        if st & Gdk.ModifierType.MOD1_MASK:
            want.add("Alt")
        if st & Gdk.ModifierType.SHIFT_MASK:
            want.add("Shift")
        super_mask = int(getattr(Gdk.ModifierType, "SUPER_MASK", 0))
        mod4_mask = int(getattr(Gdk.ModifierType, "MOD4_MASK", 0))
        if (super_mask and st & super_mask) or (mod4_mask and st & mod4_mask):
            want.add("Super")
        return want == mods

    def _on_key_press(self, _widget, event) -> bool:
        if not self.search_active or not self.visible:
            return False
        try:
            kv = int(event.keyval)
            name = Gdk.keyval_name(kv) or ""
            ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
            # Пока идёт ввод, клавиатура у оверлея (keyboard_mode=EXCLUSIVE), поэтому
            # бинд Sway «поиск»/«показать-скрыть» сюда не доходит — обрабатываем сами.
            if self._binding_matches_event("toggle_search", event):
                self._set_search_active(False)
                self.win.queue_draw()
                return True
            if self._binding_matches_event("toggle", event):
                self.handle_command({"cmd": "toggle"})
                return True
            if name in ("Escape", "Return", "KP_Enter"):
                self._set_search_active(False)
                return True
            if name in ("BackSpace", "Delete"):
                if self.query:
                    self._apply_query_text(self.query[:-1])
                return True
            if ctrl and name.lower() == "u":
                self._apply_query_text("")
                return True
            if ctrl or bool(event.state & Gdk.ModifierType.MOD1_MASK):
                return True
            ch = event.string or ""
            if ch:
                ch = "".join(c for c in ch if c.isprintable() and c not in "\r\n\t")
                if ch:
                    self._apply_query_text(self.query + ch)
                    return True
                return True
        except Exception as e:  # noqa: BLE001
            log(f"key-press error: {e!r}")
        return True

    def _on_scroll(self, _widget, event) -> bool:
        if not self.visible:
            return False
        cmd = None
        try:
            if event.direction == Gdk.ScrollDirection.UP:
                cmd = "prev_page"
            elif event.direction == Gdk.ScrollDirection.DOWN:
                cmd = "next_page"
            elif event.direction == Gdk.ScrollDirection.SMOOTH:
                ok, _dx, dy = event.get_scroll_deltas()
                if ok:
                    if dy < 0:
                        cmd = "prev_page"
                    elif dy > 0:
                        cmd = "next_page"
        except Exception:  # noqa: BLE001
            return False
        if cmd is None:
            return False
        try:
            self.handle_command({"cmd": cmd})
        except Exception as e:  # noqa: BLE001
            log(f"scroll {cmd} error: {e!r}")
        return True

    def _on_button_press(self, _widget, event) -> bool:
        if not self.visible or event.button != 1:
            return False
        self.ensure_rebuilt()
        if self.big_open:
            # Крупный кадр: стрелки листают раскидки, клик мимо — закрыть.
            for key, rect in (("big_prev", getattr(self, "_big_prev_rect", None)),
                              ("big_next", getattr(self, "_big_next_rect", None))):
                if rect and rect[0] <= event.x <= rect[0] + rect[2] \
                        and rect[1] <= event.y <= rect[1] + rect[3]:
                    self.handle_command({"cmd": "prev_page" if key == "big_prev" else "next_page"})
                    return True
            crect = getattr(self, "_big_console_rect", None)
            if crect and crect[0] <= event.x <= crect[0] + crect[2] \
                    and crect[1] <= event.y <= crect[1] + crect[3]:
                # Клик по строке setpos в крупном кадре — копия команды.
                self.handle_command({"cmd": "copy_setpos", "arg": self.big_id})
                return True
            self.handle_command({"cmd": "close_big"})
            return True
        it = self._hit_test(self._hit_rects, event.x, event.y)
        if it is None:
            return False
        if it.get("cmd") == "move_panel":
            self._move_press(event)
            return True
        if it.get("cmd") == "resize_panel":
            self._resize_press(event)
            return True
        cmd, arg = str(it["cmd"]), it.get("arg")
        log(f"click {cmd}({arg}) at {event.x:.0f},{event.y:.0f}")
        req: dict = {"cmd": cmd}
        if arg is not None:
            req["arg"] = arg
        try:
            resp = self.handle_command(req)
            if not resp.get("ok"):
                log(f"click {cmd}({arg}) failed: {resp.get('error')}")
            if cmd in ("hide", "toggle"):
                self._set_hover(None)
        except Exception as e:  # noqa: BLE001
            log(f"click {cmd}({arg}) error: {e!r}")
        return True

    # ------------------------------------------------------------- helpers
    def _layout(self, text: str, font: str, width: float | None = None,
                markup: bool = False, wrap: bool = True):
        """Pango-раскладка с кэшем.

        Одна и та же строка (шаги броска, чипы «ДЫМ»/«T», заголовки) встречается
        в сотнях карточек, и каждый раз Pango заново переносит и замеряет текст —
        именно это давало сотни миллисекунд на смену фильтра. Раскладка
        неизменяема после создания, поэтому её можно переиспользовать: повторная
        сборка списка (поиск, тип, сторона, возврат на карту) идёт в разы быстрее.
        """
        text = str(text)
        if abs(self.font_scale - 1.0) > 0.001:
            m = re.match(r"^(.*?)(\d+(?:\.\d+)?)\s*$", font)
            if m:
                font = f"{m.group(1)}{max(6.5, float(m.group(2)) * self.font_scale):.2f}"
        cache = getattr(self, "_lay_cache", None)
        if cache is None:
            cache = self._lay_cache = OrderedDict()
        key = (text, font, width, bool(markup), bool(wrap))
        hit = cache.get(key)
        if hit is not None:
            cache.move_to_end(key)
            return hit
        lay = self.win.create_pango_layout("")
        lay.set_font_description(Pango.FontDescription.from_string(font))
        if markup:
            lay.set_markup(text, -1)
        else:
            lay.set_text(text, -1)
        if width is not None:
            lay.set_width(int(width * Pango.SCALE))
            lay.set_wrap(Pango.WrapMode.WORD_CHAR if wrap else Pango.WrapMode.NO_WRAP)
        cache[key] = lay
        if len(cache) > LAYOUT_CACHE_MAX:
            # Кэш ограничен: при ресайзе ширины появляются десятки тысяч новых
            # ключей, держать их все в памяти незачем.
            for _ in range(len(cache) - LAYOUT_CACHE_MAX):
                cache.popitem(last=False)
        return lay

    def _subtitle_text(self) -> str:
        """Подзаголовок шапки: версия сборки, база, карты, источник.

        Версия стоит первой: на узкой панели строка обрезается по «…», и
        версия сборки должна оставаться видимой.
        """
        return (f"v{ncfg.APP_VERSION} · {self.total} раскидок · "
                f"{self.with_setpos} с setpos · {len(self.maps)} карт · "
                f"{ncfg.SOURCES_LABEL}")

    def _elide_text(self, txt: str, font, max_w: float) -> str:
        """Обрезать строку по «…», чтобы она влезла в max_w (шапка панели).

        Заголовок и подзаголовок на узкой панели с крупным шрифтом иначе
        наезжают на счётчик страниц и поле поиска.
        """
        cache = getattr(self, "_elide_cache", None)
        if cache is None:
            cache = self._elide_cache = {}

        def tw(cand: str) -> float:
            return self._pixel_size(self._layout(cand, font))[0]

        key = (id(font), txt, int(max_w))
        hit = cache.get(key)
        if hit is not None:
            return hit
        if tw(txt) <= max_w:
            cache[key] = txt
            return txt
        lo, hi, best = 0, len(txt) - 1, "…"
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = txt[:mid].rstrip() + "…"
            if tw(cand) <= max_w:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        if len(cache) > 64:
            cache.clear()
        cache[key] = best
        return best

    @staticmethod
    def _pixel_size(lay) -> tuple[int, int]:
        """Размер раскладки в пикселях (с кэшем).

        get_pixel_size() заново разбивает текст на строки и считает extents;
        из-за этого при сборке сотен карточек набегали сотни миллисекунд.
        Раскладки из _layout живут в кэше, поэтому слабый словарь не растёт.
        """
        try:
            hit = _PIXEL_SIZE_CACHE.get(lay)
        except TypeError:
            hit = None
        if hit is not None:
            return hit
        w, h = lay.get_pixel_size()
        size = (int(w), int(h))
        try:
            _PIXEL_SIZE_CACHE[lay] = size
        except TypeError:
            pass
        return size

    def _draw_layout(self, cr, lay, x: float, y: float, color: str,
                     alpha: float = 1.0) -> None:
        set_color(cr, color, alpha)
        cr.move_to(x, y)
        PangoCairo.show_layout(cr, lay)

    # ------------------------------------------------------------- socket
    def _start_server(self) -> None:
        try:
            os.unlink(SOCK_PATH)
        except FileNotFoundError:
            pass
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(SOCK_PATH)
        try:
            os.chmod(SOCK_PATH, 0o600)
        except Exception:  # noqa: BLE001
            pass
        self.srv.listen(16)
        self.srv.setblocking(False)
        self.watch_id = GLib.io_add_watch(
            self.srv.fileno(),
            GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR,
            self._on_accept,
        )

    def _on_accept(self, _fd, _condition) -> bool:
        if self.srv is None:
            return False
        try:
            conn, _ = self.srv.accept()
        except BlockingIOError:
            return True
        except OSError:
            return False
        try:
            conn.settimeout(1.0)
            data = b""
            while b"\n" not in data and len(data) < 65536:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                data += chunk
            try:
                req = json.loads(data.decode("utf-8") or "{}")
            except Exception as e:  # noqa: BLE001
                resp = {"ok": False, "error": f"bad json: {e}"}
            else:
                resp = self.handle_command(req)
            conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
        except Exception as e:  # noqa: BLE001
            log(f"socket error: {e!r}")
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        return True

    # ------------------------------------------------------------- commands
    def status(self) -> dict:
        self.ensure_rebuilt()
        nm = next((m["name"] for m in self.maps if m["slug"] == self.map_slug), self.map_slug)
        pages = len(self.pages)
        cur_page = self.pages[self.page] if pages and 0 <= self.page < pages else []
        return {
            "ok": True,
            "visible": self.visible,
            "map": self.map_slug,
            "mapName": nm,
            "type": self.gtype,
            "side": self.side,
            "page": (self.page + 1) if pages else 0,
            "pages": pages,
            "total": len(self.filtered),
            "onPage": len(cur_page),
            "withSetpos": self.with_setpos,
            "images": self.images,
            "minimap": self.minimap,
            "hideVideo": self.hide_video,
            "hideSetpos": self.hide_setpos,
            "focusMode": self.focus_mode,
            "panelWidth": self.panel_w,
            "panelHeight": self.panel_h,
            "mouseMode": self.mouse_mode,
            "favOnly": self.fav_only,
            "favCount": len(self._favs_for_map()),
            "favIds": sorted(self._favs_for_map()),
            "query": self.query,
            "searchActive": self.search_active,
            "helpOpen": self.help_open,
            "bigOpen": self.big_open, "bigId": self.big_id,
            "bigIndex": self.big_index if self.big_open else None,
            "bigCount": len(self.big_ids) if self.big_open else None,
            "panelSide": self.panel_side,
            "version": ncfg.APP_VERSION,
            "customCount": sum(1 for r in self.lineups if r.get("custom")),
            "lineupsTotal": self.total,
            "maps": [m["slug"] for m in self.maps],
            "socket": SOCK_PATH,
        }

    def handle_command(self, req: dict) -> dict:
        if not isinstance(req, dict):
            return {"ok": False, "error": "request must be an object"}
        cmd = str(req.get("cmd") or "").strip()
        arg = req.get("arg")

        if self.search_active and cmd not in (
                "status", "ping", "open_search", "close_search",
                "toggle_search", "set_query", "clear_search", "set_favorite"):
            self._set_search_active(False)
        if self.help_open and cmd not in (
                "status", "ping", "toggle_help", "open_help", "close_help",
                "open_studio", "reload", "hide", "toggle", "quit"):
            self.help_open = False
            self.invalidate()
        if self.big_open and cmd not in (
                "status", "ping", "toggle_big", "open_big", "close_big",
                "hide", "toggle", "quit", "reload", "open_studio",
                "next_page", "prev_page", "copy_setpos"):
            # Любое другое действие закрывает крупный кадр и работает как обычно.
            self.big_open = False
            self.big_id = None
            self.big_ids = []
            self.big_index = 0
            self.invalidate()
        if self.big_open and cmd in ("next_page", "prev_page"):
            # Внутри крупного кадра страницы листают раскидки, а не страницы.
            self._big_step(1 if cmd == "next_page" else -1)
            return self.status()

        if cmd in ("status", "ping"):
            return self.status()
        if cmd == "quit":
            return self._quit_command(arg)
        if cmd == "reload":
            old_show = self.cfg["layout"].get("show_images")
            old_mm = self.cfg["layout"].get("show_minimap")
            old_vid = self.cfg["layout"].get("hide_video_cards")
            old_sp = self.cfg["layout"].get("hide_setpos")
            mmap.reset_cache()
            self._radar_cache.clear()
            self._reload_config()
            if self.cfg["layout"].get("show_images") != old_show:
                self.images = bool(self.cfg["layout"].get("show_images", True))
            if self.cfg["layout"].get("show_minimap") != old_mm:
                self.minimap = bool(self.cfg["layout"].get("show_minimap", True))
            if self.cfg["layout"].get("hide_video_cards") != old_vid:
                self.hide_video = bool(self.cfg["layout"].get("hide_video_cards", False))
            if self.cfg["layout"].get("hide_setpos") != old_sp:
                self.hide_setpos = bool(self.cfg["layout"].get("hide_setpos", False))
            self._apply_panel_geometry()
            if self.visible:
                self.invalidate()
            self._load_data()
            self._load_favorites()
            self._validate_favorites()
            self._validate_state()
            self.partials = {}
            self.imgstore = ImageStore(IMG_DIR)
            self._warm_img_meta()
            self._tag_cache = {}
            self.chrome = None
            self.invalidate()
            self._set_input_region(self._input_rects(), commit=True)
            return self.status()
        if cmd == "open_studio":
            ok, info = ncfg.open_studio()
            if not ok:
                return {"ok": False, "error": f"не удалось открыть Студию: {info}"}
            return self.status()
        if cmd in ("toggle_help", "open_help", "close_help", "set_help"):
            if cmd == "toggle_help":
                self.help_open = not self.help_open
            elif cmd == "open_help":
                self.help_open = True
            elif cmd == "close_help":
                self.help_open = False
            else:
                val = str(arg or "").strip().lower()
                if val in ("on", "1", "true", "yes", "вкл"):
                    self.help_open = True
                elif val in ("off", "0", "false", "no", "выкл"):
                    self.help_open = False
                else:
                    return {"ok": False, "error": "set_help expects on|off"}
            if self.help_open and not self.visible:
                self.visible = True
                self.win.show_all()
                GLib.idle_add(self._after_show)
            self.invalidate()
            self._set_input_region(self._input_rects(), commit=True)
            return self.status()
        if cmd == "toggle":
            self.visible = not self.visible
            if self.visible:
                self.win.show_all()
                GLib.idle_add(self._after_show)
            else:
                self.help_open = False
                self._set_search_active(False)
                self._clear_hover()
                self.win.hide()
                self.invalidate()
            return self.status()
        if cmd == "show":
            self.visible = True
            self.win.show_all()
            GLib.idle_add(self._after_show)
            return self.status()
        if cmd == "hide":
            self.help_open = False
            self._set_search_active(False)
            self.visible = False
            self._clear_hover()
            self.win.hide()
            self.invalidate()
            return self.status()
        if cmd == "next_map":
            self._step_map(+1)
        elif cmd == "prev_map":
            self._step_map(-1)
        elif cmd == "set_map":
            if arg not in {m["slug"] for m in self.maps}:
                return {"ok": False, "error": f"unknown map: {arg}"}
            self.map_slug = str(arg)
            self._after_map_change()
        elif cmd == "next_type":
            self._step_type(+1)
        elif cmd == "prev_type":
            self._step_type(-1)
        elif cmd == "set_type":
            if arg not in ("all",) + tuple(TYPE_ORDER):
                return {"ok": False, "error": f"unknown type: {arg}"}
            self.gtype = str(arg)
            self.page = 0
        elif cmd == "next_side":
            self._step_side(+1)
        elif cmd == "set_side":
            if arg not in ("all", "t", "ct"):
                return {"ok": False, "error": f"unknown side: {arg}"}
            self.side = str(arg)
            if self.gtype != "all" and self._count(self.map_slug, self.side, self.gtype) == 0:
                self.gtype = "all"
            self.page = 0
        elif cmd == "next_page":
            self._step_page(+1)
        elif cmd == "prev_page":
            self._step_page(-1)
        elif cmd == "set_page":
            try:
                p = int(arg)
            except Exception:  # noqa: BLE001
                return {"ok": False, "error": "set_page expects int"}
            self.ensure_rebuilt()
            self._ensure_pages_upto(p - 1)
            self.page = max(0, min(len(self.pages) - 1, p - 1))
            self._schedule_prefetch()
        elif cmd in ("open_search", "toggle_search"):
            self.help_open = False
            if cmd == "toggle_search" and self.search_active:
                self._set_search_active(False)
                self.invalidate()
                return self.status()
            if not self.visible:
                self.visible = True
                self.win.show_all()
                GLib.idle_add(self._after_show)
            self._set_search_active(True)
            self.invalidate()
        elif cmd == "close_search":
            self._set_search_active(False)
        elif cmd == "set_query":
            self.query = str(arg or "")[:80]
            self.page = 0
        elif cmd == "clear_search":
            self.query = ""
            self.page = 0
        elif cmd == "toggle_fav_only":
            self.fav_only = not self.fav_only
            self.page = 0
        elif cmd == "set_fav_only":
            val = str(arg or "").strip().lower()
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
                if rv:
                    favs.add(rid)
                else:
                    favs.discard(rid)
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
            elif cmd == "close_big":
                self.big_open = False
                self.big_id = None
                self.big_ids = []
                self.big_index = 0
            else:
                self._open_big(str(arg) if arg not in (None, "") else None)
            if self.big_open and not self.visible:
                self.visible = True
                self.win.show_all()
                GLib.idle_add(self._after_show)
            self.invalidate()
            self.win.queue_draw()
            return self.status()
        elif cmd == "toggle_images":
            self.images = not self.images
        elif cmd == "set_images":
            val = str(arg or "").strip().lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.images = True
            elif val in ("off", "0", "false", "no", "выкл"):
                self.images = False
            else:
                return {"ok": False, "error": "set_images expects on|off"}
        elif cmd == "toggle_focus":
            self._set_focus(not self.focus_mode)
        elif cmd == "set_focus":
            val = str(arg or "").strip().lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self._set_focus(True)
            elif val in ("off", "0", "false", "no", "выкл"):
                self._set_focus(False)
            else:
                return {"ok": False, "error": "set_focus expects on|off"}
        elif cmd == "resize_panel":
            # Без аргумента это кнопка-угол (размер меняется перетаскиванием),
            # с аргументом «800x900» — задать размер точно (Студия, скрипты).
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
            val = str(arg or "").strip().lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.hide_setpos = False
            elif val in ("off", "0", "false", "no", "выкл"):
                self.hide_setpos = True
            else:
                return {"ok": False, "error": "set_setpos expects on|off"}
        elif cmd == "copy_setpos":
            txt = self._copy_setpos(arg)
            if txt is None:
                return {"ok": False, "error": "у раскидки нет setpos"}
        elif cmd == "toggle_video":
            self.hide_video = not self.hide_video
        elif cmd == "set_video":
            # on — показывать карточки с превью видео, off — только «откуда/куда».
            val = str(arg or "").strip().lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.hide_video = False
            elif val in ("off", "0", "false", "no", "выкл"):
                self.hide_video = True
            else:
                return {"ok": False, "error": "set_video expects on|off"}
        elif cmd == "toggle_minimap":
            self.minimap = not self.minimap
        elif cmd == "set_minimap":
            val = str(arg or "").strip().lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.minimap = True
            elif val in ("off", "0", "false", "no", "выкл"):
                self.minimap = False
            else:
                return {"ok": False, "error": "set_minimap expects on|off"}
        elif cmd == "toggle_mouse":
            self.mouse_mode = not self.mouse_mode
        elif cmd == "set_mouse":
            val = str(arg or "").strip().lower()
            if val in ("on", "1", "true", "yes", "вкл"):
                self.mouse_mode = True
            elif val in ("off", "0", "false", "no", "выкл"):
                self.mouse_mode = False
            else:
                return {"ok": False, "error": "set_mouse expects on|off"}
        else:
            return {"ok": False, "error": f"unknown command: {cmd}"}

        self._validate_state()
        if cmd in ("next_page", "prev_page", "set_page"):
            # Листание страниц не меняет ни фильтр, ни карточки: пересобирать
            # всю карту (до 500 карточек) на каждый шаг колеса незачем.
            # Координаты карточек и областей нажатий обновит отрисовка —
            # она замечает смену страницы сама.
            self.win.queue_draw()
            return self.status()
        self.invalidate()
        self._save_state()
        st = self.status()
        self.win.queue_draw()
        if cmd in ("toggle_mouse", "set_mouse"):
            self._set_input_region(self._input_rects(), commit=True)
        return st

    def _after_map_change(self) -> None:
        if self.side != "all" and self._count(self.map_slug, self.side, "all") == 0:
            self.side = "all"
        if self.gtype != "all" and self._count(self.map_slug, self.side, self.gtype) == 0:
            self.gtype = "all"
        self.page = 0

    def _step_map(self, step: int) -> None:
        if not self.maps:
            return
        slugs = [m["slug"] for m in self.maps]
        try:
            i = slugs.index(self.map_slug)
        except ValueError:
            i = 0
        self.map_slug = slugs[(i + step) % len(slugs)]
        self._after_map_change()

    def _step_type(self, step: int) -> None:
        avail = ["all"] + [t for t in TYPE_ORDER
                           if self._count(self.map_slug, self.side, t) > 0]
        if self.gtype not in avail:
            self.gtype = "all"
        i = avail.index(self.gtype)
        self.gtype = avail[(i + step) % len(avail)]
        self.page = 0

    def _step_side(self, step: int) -> None:
        sides = ["all", "t", "ct"]
        i = sides.index(self.side) if self.side in sides else 0
        self.side = sides[(i + step) % len(sides)]
        if self.gtype != "all" and self._count(self.map_slug, self.side, self.gtype) == 0:
            self.gtype = "all"
        self.page = 0

    def _step_page(self, step: int) -> None:
        self.ensure_rebuilt()
        if not self.pages:
            self.page = 0
            return
        if step < 0:
            # Назад с первой страницы — нужен хвост списка целиком.
            self._ensure_pages_all()
        else:
            self._ensure_pages_upto(self.page + 1)
        self.page = (self.page + step) % len(self.pages)
        # Следующие страницы декодируются фоном, пока видна эта.
        self._schedule_prefetch()

    # ------------------------------------------------------------ pagination
    def _build_chrome(self) -> None:
        x0 = float(PAD_X)
        inner = float(self.inner_w)
        chip_h = 26.0
        gap = 6.0
        row_gap = 6.0

        divider1 = 72.0
        map_label_y = divider1 + 10.0
        y = map_label_y + 18.0

        # --- чипы карт
        map_chips = []
        x = x0
        row_y = y
        for m in self.maps:
            active = m["slug"] == self.map_slug
            sub = "#3a1f2a" if active else "#bfa3b7"
            name = GLib.markup_escape_text(m["name"])
            markup = f'{name} <span foreground="{sub}" size="smaller">{m["count"]}</span>'
            lay = self._layout(markup, FONT_MAP_CHIP, markup=True)
            tw, _th = self._pixel_size(lay)
            cw = tw + 20.0
            if x + cw > x0 + inner + 0.5:
                x = x0
                row_y += chip_h + row_gap
            map_chips.append({
                "slug": m["slug"], "key": f"map:{m['slug']}", "name": m["name"],
                "rect": (x, row_y, cw, chip_h), "layout": lay,
                "active": active,
            })
            x += cw + gap
        y = row_y + chip_h + 10.0

        map_label = self._layout("КАРТА", FONT_CAPS)
        map_hint = self._layout(f"{self._kb_short('next_map')} / "
                                f"{self._kb_short('prev_map')}", "Noto Sans 8.0")
        hint_w, _ = self._pixel_size(map_hint)

        # --- строка типов: подпись слева, чипы после неё; на узкой панели
        # чипы переносятся на следующую строку, а не уезжают за край.
        type_label = self._layout("ТИП", FONT_CAPS)
        tl_w, tl_h = self._pixel_size(type_label)
        type_chip_h = 25.0
        type_row_y = y
        row_inner_h = chip_h
        x = x0 + tl_w + 10.0
        row_right = x0 + inner
        type_chips = []
        for key in ["all"] + TYPE_ORDER:
            cnt = self._count(self.map_slug, self.side, key)
            active = key == self.gtype
            sub = "#3a1f2a" if active else "#bfa3b7"
            label = TYPE_FULL[key]
            markup = f'{label} <span foreground="{sub}" size="smaller">{cnt}</span>'
            lay = self._layout(markup, FONT_CHIP, markup=True)
            tw, _th = self._pixel_size(lay)
            cw = tw + 20.0
            if x + cw > row_right + 0.5 and x > x0 + tl_w + 10.5:
                x = x0 + tl_w + 10.0
                type_row_y += type_chip_h + row_gap
            type_chips.append({
                "key": f"type:{key}", "type_key": key, "label": label,
                "rect": (x, type_row_y, cw, type_chip_h), "layout": lay,
                "active": active, "count": cnt,
            })
            x += cw + gap
        y = type_row_y + type_chip_h + 8.0

        # --- строка стороны (на узкой панели — с переносом)
        side_label = self._layout("СТОРОНА", FONT_CAPS)
        sl_w, sl_h = self._pixel_size(side_label)
        side_chip_h = 24.0
        side_row_y = y
        side_left = x0 + sl_w + 10.0
        x = side_left
        side_chips = []
        sides = [("all", "Все", self._count(self.map_slug, "all", "all")),
                 ("t", "T", self._count(self.map_slug, "t", "all")),
                 ("ct", "CT", self._count(self.map_slug, "ct", "all"))]
        for key, label, cnt in sides:
            active = key == self.side
            sub = "#3a1f2a" if active else "#bfa3b7"
            markup = f'{label} <span foreground="{sub}" size="smaller">{cnt}</span>'
            lay = self._layout(markup, FONT_CHIP, markup=True)
            tw, _th = self._pixel_size(lay)
            cw = tw + 20.0
            if x + cw > row_right + 0.5 and x > side_left + 0.5:
                x = side_left
                side_row_y += side_chip_h + row_gap
            side_chips.append({
                "key": f"side:{key}", "side_key": key, "label": label,
                "rect": (x, side_row_y, cw, side_chip_h), "layout": lay,
                "active": active, "count": cnt,
            })
            x += cw + gap
        # --- фильтр «только избранное»: в той же строке, что и сторона,
        # а если не влезает — отдельной строкой под ней.
        fav_cnt = len(self._favs_for_map())
        fav_label = f"★ Избранное {fav_cnt}"
        fav_lay = self._layout(fav_label, FONT_CHIP)
        fav_tw, _fav_th = self._pixel_size(fav_lay)
        fav_x = x + 4.0
        fav_y = side_row_y
        if fav_x + fav_tw + 20.0 > row_right + 0.5:
            fav_x = side_left
            fav_y = side_row_y + side_chip_h + row_gap
        fav_chip = {
            "key": "fav_filter",
            "rect": (fav_x, fav_y, fav_tw + 20.0, side_chip_h),
            "layout": fav_lay, "active": self.fav_only, "count": fav_cnt,
        }
        y = fav_y + side_chip_h + 9.0

        divider2 = y
        cards_top = divider2 + 10.0

        # --- кнопки управления мышью в подвале
        fbtn_h = 24.0
        fbtn_y = self.panel_h - 34.0
        fbtn_gap = 6.0
        fbtn_specs = [
            ("prev_page", None, "‹ Стр."),
            ("next_page", None, "Стр. ›"),
            ("toggle_images", None, "Фото: вкл" if self.images else "Фото: выкл"),
            ("toggle_video", None, "Видео: выкл" if self.hide_video else "Видео: вкл"),
            ("toggle_mouse", None, "Мышь: вкл" if self.mouse_mode else "Мышь: выкл"),
            ("reload", None, "Обновить"),
            ("hide", None, "Скрыть"),
        ]
        fbtn_tips = {
            "prev_page": ("Предыдущая страница",
                          f"ЛКМ — листать назад · {self._kb('prev_page')} · колесо мыши вверх"),
            "next_page": ("Следующая страница",
                          f"ЛКМ — листать вперёд · {self._kb('next_page')} · колесо мыши вниз"),
            "toggle_images": ("Фото-подсказки: вкл" if self.images else "Фото-подсказки: выкл",
                              "ЛКМ — скрыть/показать фото «куда падает / откуда кидать» · "
                              + self._kb("toggle_images")),
            "toggle_video": ("Карточки с превью видео: скрыты" if self.hide_video
                             else "Карточки с превью видео: видны",
                             "ЛКМ — оставить только раскидки с кадрами «откуда → целиться → "
                             "куда прилетит», без community-стоп-кадров · "
                             + self._kb("toggle_video")),
            "toggle_mouse": ("Режим мыши: вкл" if self.mouse_mode else "Режим мыши: выкл",
                             f"ЛКМ или {self._kb('toggle_mouse')} — переключить: вкл — вся панель "
                             "ловит мышь и колесо, выкл — клики вне кнопок проходят в игру"),
            "reload": ("Обновить базу",
                       "ЛКМ — перечитать data/lineups.json и картинки · " + self._kb("reload")),
            "hide": ("Скрыть панель",
                     f"ЛКМ — спрятать оверлей · {self._kb('toggle')} — показать/скрыть"),
        }
        # На узкой панели полные подписи не помещаются — подвал переходит на
        # короткие («Фото», «Видео», «⇄») и совсем короткие («Ф», «В»).
        compact_specs = [("prev_page", None, "‹"), ("next_page", None, "›"),
                         ("toggle_images", None, "Фото" if self.images else "Фото ✕"),
                         ("toggle_video", None, "Видео" if not self.hide_video else "Видео ✕"),
                         ("toggle_mouse", None, "Мышь" if self.mouse_mode else "Мышь ✕"),
                         ("reload", None, "⇄"), ("hide", None, "Скрыть")]
        tiny_specs = [("prev_page", None, "‹"), ("next_page", None, "›"),
                      ("toggle_images", None, "Ф" if self.images else "ф"),
                      ("toggle_video", None, "В" if not self.hide_video else "в"),
                      ("toggle_mouse", None, "М" if self.mouse_mode else "м"),
                      ("reload", None, "⇄"), ("hide", None, "×")]

        def _lays(specs):
            out = []
            for fcmd, farg, flabel in specs:
                flay = self._layout(flabel, FONT_FOOTER_BTN)
                ftw, _fth = self._pixel_size(flay)
                out.append((fcmd, farg, flabel, flay, ftw + 18.0))
            return out

        row_w = inner - 8.0

        def _fits(lays) -> bool:
            return sum(it[4] for it in lays) + fbtn_gap * (len(lays) - 1) <= row_w

        def _rows(lays, limit: float = row_w):
            """Разложить кнопки подвала по строкам: на узкой панели — в два ряда."""
            rows, cur, cur_w = [], [], 0.0
            for it in lays:
                add = it[4] if not cur else it[4] + fbtn_gap
                if cur and cur_w + add > limit:
                    rows.append(cur)
                    cur, cur_w, add = [], 0.0, it[4]
                cur.append(it)
                cur_w += add
            if cur:
                rows.append(cur)
            return rows

        def _balanced(lays, n_rows: int):
            """Два ряда примерно одной ширины (а не 6 кнопок и одна)."""
            total = sum(it[4] for it in lays) + fbtn_gap * (len(lays) - 1)
            limit = total / n_rows + fbtn_gap * 2.0
            return _rows(lays, min(row_w, max(limit, max(it[4] for it in lays))))

        fbtn_rows = []
        for specs in (fbtn_specs, compact_specs, tiny_specs):
            lays = _lays(specs)
            if _fits(lays):
                fbtn_rows = [lays]
                break
        if not fbtn_rows:
            # Совсем узко: короткие подписи в два ровных ряда.
            fbtn_rows = _balanced(_lays(compact_specs), 2)
            if len(fbtn_rows) > 2:
                fbtn_rows = _balanced(_lays(tiny_specs), 2)
        n_rows = max(1, len(fbtn_rows))
        fbtn_y = self.panel_h - 10.0 - fbtn_h - (n_rows - 1) * (fbtn_h + 5.0)
        footer_buttons = []
        for ri, row in enumerate(fbtn_rows):
            row_w = sum(it[4] for it in row) + fbtn_gap * (len(row) - 1)
            fx = x0 + max(0.0, inner - row_w)
            ry = fbtn_y + ri * (fbtn_h + 5.0)
            for fcmd, farg, flabel, flay, fbw in row:
                ftitle, fhint = fbtn_tips.get(fcmd, (flabel, ""))
                footer_buttons.append({
                    "key": f"btn:{fcmd}", "rect": (fx, ry, fbw, fbtn_h),
                    "layout": flay, "cmd": fcmd, "arg": farg, "label": flabel,
                    "tip_title": ftitle, "tip_hint": fhint,
                })
                fx += fbw + fbtn_gap
        # Карточки не заезжают под подвал (он может быть в два ряда).
        cards_bottom = fbtn_y - 6.0

        # --- поле поиска в шапке (справа от подзаголовка)
        sub_txt = self._subtitle_text()
        # Подзаголовок не должен заезжать под поле поиска: справа всегда
        # оставляем минимум 200 px, лишнее обрезаем по «…».
        sub_txt = self._elide_text(sub_txt, FONT_SUB, max(120.0, inner - 226.0))
        sub_lay = self._layout(sub_txt, FONT_SUB)
        sub_w, _sub_h = self._pixel_size(sub_lay)
        search_w = max(200.0, min(SEARCH_W_MAX, inner - sub_w - 26.0))
        search_rect = (x0 + inner - search_w, 38.5, search_w, 27.0)
        search_clear = None
        if self.query:
            search_clear = (search_rect[0] + search_w - 25.0, 42.0, 21.0, 20.0)
        if self.query:
            search_lay = self._layout(self.query, FONT_SEARCH)
        else:
            search_lay = self._layout(
                f"Поиск по словам… ({self._kb('toggle_search')})",
                FONT_SEARCH)

        help_btn = {
            "key": "help_btn",
            "rect": (x0 + inner - 25.0, 14.5, 25.0, 22.0),
            "layout": self._layout("?", "Noto Sans Bold 13"),
        }
        move_btn = {
            "key": "move_btn",
            "rect": (x0 + inner - 56.0, 14.5, 25.0, 22.0),
        }
        help_close = {
            "key": "help_close",
            "rect": (x0 + inner - 82.0, cards_top + 6.0, 78.0, 24.0),
            "layout": self._layout("× Закрыть", FONT_FOOTER_BTN),
        }
        help_studio = {
            "key": "help_studio",
            "rect": (x0, cards_bottom - 28.0, 150.0, 24.0),
            "layout": self._layout("Открыть Студию", FONT_FOOTER_BTN),
        }
        help_quit = {
            "key": "help_quit",
            "rect": (x0 + inner - 156.0, cards_bottom - 28.0, 156.0, 24.0),
            "layout": self._layout("Выгрузить оверлей", FONT_FOOTER_BTN),
        }

        self.chrome = {
            "divider1": divider1,
            "map_label": {"layout": map_label, "pos": (x0, map_label_y)},
            "map_hint": {"layout": map_hint, "pos": (x0 + inner - hint_w, map_label_y + 1.0)},
            "map_chips": map_chips,
            "type_label": {"layout": type_label,
                           "pos": (x0, type_row_y + (row_inner_h - tl_h) / 2.0)},
            "type_chips": type_chips,
            "side_label": {"layout": side_label,
                           "pos": (x0, side_row_y + (side_chip_h - sl_h) / 2.0)},
            "side_chips": side_chips,
            "side_hint": {"pos": (x0 + inner, side_row_y)},
            "fav_filter_chip": fav_chip,
            "search_rect": search_rect,
            "search_clear": search_clear,
            "search_layout": search_lay,
            "sub_layout": sub_lay,
            "divider2": divider2,
            "cards_top": cards_top,
            "cards_bottom": cards_bottom,
            "footer_buttons": footer_buttons,
            "help_btn": help_btn,
            "move_btn": move_btn,
            "help_close": help_close,
            "help_studio": help_studio,
            "help_quit": help_quit,
            "focus_btn": {
                "key": "focus_btn",
                "rect": (x0 + inner - 87.0, 14.5, 25.0, 22.0),
            },
            "resize_btn": {
                "key": "resize_btn",
                "rect": self._resize_btn_rect(),
            },
        }
        if self.focus_mode:
            self._apply_focus_chrome()

    def _resize_btn_rect(self) -> tuple[float, float, float, float]:
        """Кнопка размера «↙↗»: тянется мышью, меняя ширину и высоту панели."""
        inner = float(self.inner_w)
        if self.focus_mode:
            # В «только карточки» шапки нет — угол живёт в низу панели.
            return (PAD_X + inner - 34.0, self.panel_h - 30.0, 28.0, 24.0)
        return (PAD_X + inner - 118.0, 14.5, 25.0, 22.0)

    def _apply_focus_chrome(self) -> None:
        """«Только карточки»: убираем шапку/подвал из раскладки и попаданий."""
        ch = self.chrome
        if ch is None:
            return
        x0 = float(PAD_X)
        inner = float(self.inner_w)
        for key in ("map_chips", "type_chips", "side_chips"):
            ch[key] = []
        ch["fav_filter_chip"] = None
        ch["search_rect"] = None
        ch["search_clear"] = None
        ch["footer_buttons"] = []
        ch["help_btn"] = None
        ch["move_btn"] = {"key": "move_btn",
                          "rect": (x0 + inner - 56.0, 9.0, 25.0, 22.0)}
        ch["focus_btn"] = {"key": "focus_btn",
                           "rect": (x0 + inner - 25.0, 9.0, 25.0, 22.0)}
        ch["resize_btn"] = {"key": "resize_btn", "rect": self._resize_btn_rect()}
        ch["cards_top"] = 40.0
        # Кнопка размера «↙↗» живёт внизу справа: карточки не заезжают под него.
        ch["cards_bottom"] = self.panel_h - 40.0

    def _rebuild_hit_rects(self) -> None:
        """Прямоугольники кликабельных элементов + подсказки (tooltips)."""
        if self.chrome is None:
            self._hit_rects = []
            return
        ch = self.chrome
        items: list[dict] = []
        for c in ch.get("map_chips", []):
            items.append({
                "key": c["key"], "rect": c["rect"],
                "cmd": "set_map", "arg": c["slug"],
                "tip_title": f"Карта: {c.get('name', c['slug'])}",
                "tip_hint": f"ЛКМ — выбрать карту · {self._kb('next_map')} / "
                            f"{self._kb_short('prev_map')} — листать карты",
            })
        for c in ch.get("type_chips", []):
            items.append({
                "key": c["key"], "rect": c["rect"],
                "cmd": "set_type", "arg": c["type_key"],
                "tip_title": f"Тип: {c.get('label', c['type_key'])}",
                "tip_hint": f"ЛКМ — фильтр по типу · {self._kb('next_type')} — следующий тип "
                            f"({self._kb('prev_type')} — назад)",
            })
        for c in ch.get("side_chips", []):
            items.append({
                "key": c["key"], "rect": c["rect"],
                "cmd": "set_side", "arg": c["side_key"],
                "tip_title": f"Сторона: {c.get('label', c['side_key'])}",
                "tip_hint": f"ЛКМ — фильтр по стороне · {self._kb('next_side')} — переключить",
            })
        fc = ch.get("fav_filter_chip")
        if fc is not None:
            items.append({
                "key": "fav_filter", "rect": fc["rect"],
                "cmd": "toggle_fav_only", "arg": None,
                "tip_title": ("Только избранные" if not self.fav_only
                              else "Показать все раскидки"),
                "tip_hint": f"ЛКМ или {self._kb('toggle_fav_only')} — фильтр по избранным ★ "
                            "на этой карте",
            })
        sc = ch.get("search_clear")
        if sc is not None:
            items.append({
                "key": "search_clear", "rect": sc,
                "cmd": "clear_search", "arg": None,
                "tip_title": "Очистить поиск",
                "tip_hint": "ЛКМ — стереть запрос · Ctrl+U в поле ввода",
            })
        sr = ch.get("search_rect")
        if sr is not None:
            items.append({
                "key": "search_box", "rect": sr,
                "cmd": "open_search", "arg": None,
                "tip_title": "Поиск по словам",
                "tip_hint": f"ЛКМ или {self._kb('toggle_search')} — ввести слова "
                            "(название, место, описание, тип); Enter/Esc — вернуться в игру",
            })
        fb = ch.get("focus_btn")
        if fb is not None:
            items.append({
                "key": "focus_btn", "rect": fb["rect"], "cmd": "toggle_focus", "arg": None,
                "tip_title": ("Вернуть шапку и подвал" if self.focus_mode
                              else "Только карточки: скрыть шапку и подвал"),
                "tip_hint": ("ЛКМ — карта, тип, сторона, поиск и кнопки вернутся · "
                             if self.focus_mode else
                             "ЛКМ — останутся только подсказки; вернуть — эта же кнопка · ")
                            + self._kb("toggle_focus"),
            })
        rb = ch.get("resize_btn")
        if rb is not None:
            items.append({
                "key": "resize_btn", "rect": rb["rect"], "cmd": "resize_panel", "arg": None,
                "tip_title": "Размер панели",
                "tip_hint": "ЛКМ и тяни — больше/меньше, уже/шире, наискосок · "
                            "двойной клик — вернуть 720 px и высоту экрана",
            })
        mb = ch.get("move_btn")
        if mb is not None:
            items.append({
                "key": "move_btn", "rect": mb["rect"], "cmd": "move_panel", "arg": None,
                "tip_title": "Двигать панель",
                "tip_hint": "ЛКМ и тяни — панель поедет за курсором · второй клик — к краю",
            })
        hb = ch.get("help_btn")
        if hb is not None:
            items.append({
                "key": "help_btn", "rect": hb["rect"],
                "cmd": "toggle_help", "arg": None,
                "tip_title": ("Скрыть помощь" if self.help_open
                              else "Все горячие клавиши"),
                "tip_hint": "ЛКМ — показать/скрыть список всех биндов и подсказок · "
                            + self._kb("toggle_help"),
            })
        if self.help_open:
            hc = ch.get("help_close")
            if hc is not None:
                items.append({
                    "key": "help_close", "rect": hc["rect"],
                    "cmd": "close_help", "arg": None,
                    "tip_title": "Закрыть помощь",
                    "tip_hint": "ЛКМ — вернуться к карточкам · «?» тоже закрывает",
                })
            hs = ch.get("help_studio")
            if hs is not None:
                items.append({
                    "key": "help_studio", "rect": hs["rect"],
                    "cmd": "open_studio", "arg": None,
                    "tip_title": "Открыть Студию (конструктор)",
                    "tip_hint": "ЛКМ — открыть приложение: бинды, тема, свои раскидки, "
                                "обновления · " + self._kb("open_studio"),
                })
            hq = ch.get("help_quit")
            if hq is not None:
                items.append({
                    "key": "help_quit", "rect": hq["rect"],
                    "cmd": "quit", "arg": "ask",
                    "tip_title": "Выгрузить оверлей из памяти",
                    "tip_hint": ("Ещё раз — и процесс завершится" if self._quit_armed else
                                 "ЛКМ — полностью закрыть оверлей: процесс завершится; "
                                 "второй клик подтверждает. Запустить снова — ./run.sh start"),
                })
        # Звёздочки избранного на карточках текущей страницы.
        if not self.help_open and self.pages and 0 <= self.page < len(self.pages):
            for part in self.pages[self.page]:
                rect = part.get("fav_rect")
                if rect is None:
                    continue
                r = part["entry"]
                rid = r["id"]
                active = rid in self._favs_for_map(r.get("map"))
                big_rect = part.get("big_rect")
                if big_rect is not None:
                    items.append({
                        "key": f"big:{rid}", "rect": big_rect,
                        "cmd": "open_big", "arg": rid,
                        "tip_title": "Крупно: куда прилетает и откуда кидаешь",
                        "tip_hint": "ЛКМ — оба кадра на всю панель с инструкцией и setpos",
                    })
                items.append({
                    "key": f"fav:{rid}", "rect": rect,
                    "cmd": "toggle_favorite", "arg": rid,
                    "tip_title": ("★ В избранном" if active
                                  else "☆ Добавить в избранное"),
                    "tip_hint": ("ЛКМ — убрать из избранного этой карты"
                                 if active else
                                 "ЛКМ — сохранить в избранное этой карты")
                                + " · фильтр ★ в строке СТОРОНА",
                })
                crect = part.get("console_rect")
                if crect is not None and ncfg.lineup_console(r):
                    items.append({
                        "key": f"setpos:{rid}", "rect": crect,
                        "cmd": "copy_setpos", "arg": rid,
                        "tip_title": "Копировать setpos",
                        "tip_hint": "ЛКМ — скопировать строку «setpos …; setang …» "
                                    "в буфер обмена · " + self._kb("copy_setpos"),
                    })
        for b in ch.get("footer_buttons", []):
            items.append({
                "key": b["key"], "rect": b["rect"],
                "cmd": b["cmd"], "arg": b["arg"],
                "tip_title": b.get("tip_title", b.get("label", "")),
                "tip_hint": b.get("tip_hint", ""),
            })
        self._hit_rects = items

    def _layout_clamped(self, text: str, font: str, width: float, max_h: float):
        """Pango-раскладка с обрезкой и многоточием, чтобы влезть в max_h."""
        if max_h < 10.0 or not text:
            return None
        lay = self._layout(text, font, width=width)
        _w, th = self._pixel_size(lay)
        if th <= max_h:
            return lay
        lo, hi = 1, len(text) - 1
        best = None
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = self._layout(text[:mid].rstrip() + "…", font, width=width)
            _cw, ch = self._pixel_size(cand)
            if ch <= max_h:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        if best is None:
            cand = self._layout("▸ …", font, width=width)
            if self._pixel_size(cand)[1] <= max_h:
                best = cand
        return best

    def _build_card(self, r: dict, idx: int) -> dict:
        content_w = self.inner_w - 2 * CARD_PAD_X
        parts: dict = {"entry": r, "index": None, "title": None, "meta": None,
                       "console": None, "desc": None, "badge": None,
                       "thumb": None, "col": None}
        h = CARD_TOP_PAD + 21.0

        typ = r.get("type") or "smoke"
        tc = TYPE_COLORS.get(typ, ACCENT)
        type_lay = self._layout(TYPE_LABEL.get(typ, typ.upper()), FONT_PILL)
        tw, _ = self._pixel_size(type_lay)
        parts["type_pill"] = {"layout": type_lay, "w": tw + 18.0, "h": 21.0,
                              "bg": tc, "border": tc, "text": tc}

        sc = SIDE_COLORS.get(r.get("side") or "any", SIDE_COLORS["any"])
        side_txt = SIDE_LABEL.get(r.get("side") or "any", "T/CT")
        side_lay = self._layout(side_txt, FONT_PILL)
        sw, _ = self._pixel_size(side_lay)
        parts["side_pill"] = {"layout": side_lay, "w": sw + 16.0, "h": 21.0,
                              "bg": sc, "border": sc, "text": sc}

        idx_lay = self._layout(f"#{idx}", FONT_MONO_SMALL)
        iw, ih = self._pixel_size(idx_lay)
        parts["index"] = {"layout": idx_lay, "w": iw, "h": ih}
        # Бейдж не должен наезжать на «↗» и «☆» справа: берём самый длинный
        # вариант, который влезает (узкая панель — только «COMMUNITY»).
        badge_max = (content_w - parts["type_pill"]["w"] - parts["side_pill"]["w"]
                     - 12.0 - 78.0)
        if r.get("community"):
            variants = ("COMMUNITY · БЕЗ SETPOS · НЕ ПРОВЕРЕНО В ИГРЕ",
                        "COMMUNITY · БЕЗ SETPOS", "COMMUNITY")
            color = WARN
        elif r.get("custom"):
            variants = ("СВОЯ РАСКИДКА" + ("" if r.get("hasSetpos") else " · БЕЗ SETPOS"),
                        "СВОЯ")
            color = ACCENT
        else:
            variants = ()
            color = ACCENT
        for txt in variants:
            badge_lay = self._layout(txt, FONT_BADGE)
            bw, _ = self._pixel_size(badge_lay)
            if bw + 16.0 <= badge_max or txt == variants[-1]:
                parts["badge"] = {"layout": badge_lay, "w": bw + 16.0, "h": 21.0,
                                  "bg": color, "border": color, "text": color}
                break
        if parts["badge"] is not None and parts["badge"]["w"] > badge_max + 40.0:
            parts["badge"] = None

        # Заголовок "Откуда → Куда"
        src = (r.get("titleFrom") or "").strip().rstrip(".")
        dst = (r.get("titleTo") or "").strip().rstrip(".")
        if src and dst:
            title = f"{src}  →  {dst}"
        else:
            title = dst or src or "Раскидка"
        t_lay = self._layout(title, FONT_CARD_TITLE, width=content_w)
        parts["title"] = t_lay
        _tw, th = self._pixel_size(t_lay)
        h += 6.0 + th
        use_img = self.images and self.imgstore.has(r["id"])
        # Фото занимает столько, сколько задано в Студии (по умолчанию 432 px),
        # но не съедает колонку с инструкцией: ей остаётся минимум 200 px вместе
        # с зазором 12 px. В панели 720 px это ровно 432 + 12 + 200.
        # Ползунок «Ширина фото» дальше обычных 460 px — крупная карточка:
        # фото во всю ширину, текст под ним, одна на экран.
        stack = bool(use_img and (THUMB_W > max(460.0, content_w - 212.0) + 0.5
                                  or content_w < 300.0))
        # Крупная карточка: фото занимает всю ширину карточки (ползунок в этом
        # режиме задаёт ширину панели), иначе — обычная колонка слева.
        # На узкой панели фото делит ширину с текстом примерно поровну, но
        # тексту остаётся не меньше 150 px — иначе подписи режутся.
        col_min = min(212.0, max(150.0, content_w * 0.55))
        thumb_w = (content_w if stack
                   else min(THUMB_W, max(120.0, content_w - col_min)))
        frames: list[tuple[str, float]] = []
        # Высота фото: из настроек («Высота фото-подсказки», 0 — авто).
        thumb_h = float(THUMB_H_CFG) if THUMB_H_CFG > 0 else thumb_w * 9.0 / 16.0
        if use_img:
            files = self.imgstore.files(r["id"])
            if len(files) == 2:
                szs = self.imgstore.sizes(r["id"])
                if len(szs) == 2 and all(sz[1] for sz in szs):
                    # Слева «откуда кидать» (с прицелом и лупой «куда целиться»),
                    # справа «куда прилетит» — как шаги 1 → 2 → 3.
                    files = [files[1], files[0]]
                    szs = [szs[1], szs[0]]
                    ars = [sz[0] / float(sz[1]) for sz in szs]
                    if THUMB_H_CFG <= 0:
                        # Авто: общая высота по ширине и пропорциям двух кадров.
                        thumb_h = thumb_w / sum(ars)
                    # При заданной высоте кадры делят ширину по пропорциям,
                    # а не растягиваются: фото не «плющится».
                    frames = list(zip(files, ars))
                    parts["aim"] = True
        col_w = content_w if (not use_img or stack) else content_w - thumb_w - THUMB_GAP
        # 2D-схема: только если есть радар и координаты броска.
        use_mm = bool(self.minimap and mmap.has_minimap(r))
        mm_size = 0.0
        if use_mm:
            mm_size = min(136.0 if use_img else 160.0, col_w)
            if mm_size < 96.0:
                use_mm = False
                mm_size = 0.0

        # Короткая подсказка только про бросок: движение + кнопка/прыжок.
        guide_txt = ncfg.lineup_guide_text(r)
        guide_lay = self._layout(guide_txt, FONT_DESC, width=col_w) if guide_txt else None
        gh = 0.0
        if guide_lay is not None:
            _gw, gh = self._pixel_size(guide_lay)

        # Консоль (setpos/setang) — отдельной строкой, её удобно копировать.
        console = (r.get("console") or "").strip()
        c_lay = None
        ch = 0.0
        if not (console and console.startswith("setpos")):
            console = ""
        if console and self.hide_setpos:
            # «setpos: выкл» — строки нет ни в обычной, ни в крупной карточке.
            console = ""
        if console:
            c_lay = self._layout(console, FONT_CONSOLE,
                                 width=col_w - (16.0 if use_img else 20.0))
            _cw, ch = self._pixel_size(c_lay)

        # Заметка автора — только если это осмысленный текст, а не «$undefined».
        note = ncfg.lineup_note(r)
        if note and len(note) > 320 and not use_img:
            note = note[:317].rstrip() + "…"

        if use_img:
            # Картинка-подсказка слева, текст в колонке справа.
            col_items = []
            yy = thumb_h + 8.0 if stack else 0.0
            if guide_txt:
                # Не обрезаем инструкцию: карточка может быть выше картинки,
                # зато все 4 шага остаются читаемыми.
                # Под фото места много: разрешаем до 6 строк (≈20 px строка).
                g_lay = self._layout_clamped(guide_txt, FONT_DESC, col_w,
                                             120.0 if stack else thumb_h * 1.8)
                if g_lay is not None:
                    _gw, gh2 = self._pixel_size(g_lay)
                    col_items.append({"kind": "guide", "layout": g_lay, "y": yy,
                                      "h": float(gh2)})
                    yy += gh2 + 5.0
            if use_mm:
                col_items.append({"kind": "minimap", "y": yy, "size": mm_size,
                                  "h": mm_size + 6.0})
                yy += mm_size + 6.0
            if c_lay is not None:
                box_h = ch + 12.0
                col_items.append({"kind": "console", "layout": c_lay, "y": yy,
                                  "h": box_h, "box_h": box_h})
                # Прямоугольник строки: ЛКМ по нему копирует setpos.
                parts["console_pos"] = (
                    CARD_PAD_X + (0.0 if stack else thumb_w + THUMB_GAP),
                    h + 7.0 + yy, col_w, box_h)
                yy += box_h + 5.0
            if note:
                avail = 100.0 if stack else (thumb_h - yy)
                if avail > 12.0:
                    d_lay = self._layout_clamped("Заметка: " + note, FONT_DESC, col_w, avail)
                    if d_lay is not None:
                        _dw, dh = self._pixel_size(d_lay)
                        col_items.append({"kind": "desc", "layout": d_lay, "y": yy,
                                          "h": float(dh)})
                        yy += dh
            parts["thumb"] = {
                "rid": r["id"], "w": thumb_w, "h": thumb_h,
                "community": bool(r.get("community")), "frames": frames,
                "aim": bool(parts.pop("aim", False)),
                "aim_point": ncfg.lineup_aim_point(r),
                "kind": str(r.get("photoKind") or ""),
            }
            parts["col"] = {"x": 0.0 if stack else thumb_w + THUMB_GAP,
                            "w": col_w, "items": col_items}
            parts["stack"] = stack
            h += 7.0 + max(thumb_h, yy)
        else:
            # Без фото: шаги броска, схема и setpos идут друг за другом.
            # cy повторяет арифметику отрисовки — по нему считается
            # прямоугольник строки setpos (ЛКМ по ней копирует команду).
            cy = h
            if guide_lay is not None:
                parts["guide"] = guide_lay
                cy += 4.0 + gh
            if use_mm:
                parts["minimap"] = {"size": mm_size}
                cy += 6.0 + mm_size
            if c_lay is not None:
                parts["console"] = c_lay
                parts["console_h"] = ch + 14.0
                cy += 7.0
                parts["console_pos"] = (CARD_PAD_X, cy, content_w, parts["console_h"])
                cy += parts["console_h"]
            if note:
                d_lay = self._layout("Заметка: " + note, FONT_DESC, width=content_w)
                parts["desc"] = d_lay
                _dw, dh = self._pixel_size(d_lay)
                cy += 6.0 + dh
            h = cy
        h += CARD_BOTTOM_PAD
        if parts.get("thumb") is not None:
            # Не даём карточке вылезти за панель: если фото выше свободного
            # места (ползунок «Высота фото» или авто 9:16), уменьшаем его,
            # чтобы карточка целиком помещалась на странице. В крупной
            # карточке текст едет за фото, в обычной колонка справа на месте.
            avail = 0.0
            if self.chrome is not None:
                avail = self.chrome["cards_bottom"] - self.chrome["cards_top"]
            body = thumb_h if stack else max(thumb_h, yy)
            fixed = h - body
            if avail > 60.0 and h > avail and avail - fixed >= 60.0:
                # Сравниваем с телом карточки, а не с фото: иначе при широкой
                # панели карточка оставалась выше страницы и подвал обрезал её.
                new_body = avail - fixed
                new_h = new_body if stack else min(thumb_h, new_body)
                if new_h < thumb_h - 0.5:
                    dy = new_h - thumb_h
                    thumb_w = max(80.0, thumb_w * (new_h / thumb_h))
                    thumb_h = new_h
                    parts["thumb"]["w"] = thumb_w
                    parts["thumb"]["h"] = thumb_h
                    for item in (parts["col"] or {}).get("items", []):
                        if stack:
                            item["y"] += dy
                    h = fixed + (thumb_h if stack else max(thumb_h, yy))
        parts["height"] = h
        return parts

    def ensure_rebuilt(self) -> None:
        if not self.dirty and self.chrome is not None:
            return
        self._validate_state()
        if self.chrome is None:
            self._build_chrome()
        self.filtered = self._apply_filter()
        self.partials = {}
        self.pages = []
        self._pag_token = getattr(self, "_pag_token", 0) + 1
        self._pag_gen = self._paginate_gen()
        self._pag_done = False
        # Первую страницу (её и видно) собираем сразу, остальные карточки
        # досчитываются в простое: смена карты открывается за считанные
        # миллисекунды, а не подвешивает окно на четверть секунды.
        while not self._pag_done and len(self.pages) <= self.page:
            self._pag_step_once()
        if self.page >= len(self.pages):
            self.page = max(0, len(self.pages) - 1)
        # Координаты карточек текущей страницы: по ним рисуются карточка,
        # звёздочка и кнопка «крупно». Их надо пересчитывать при каждой смене
        # страницы, иначе кнопки остаются на местах прошлой страницы (или их
        # вовсе нет — у карточки не было fav_rect).
        self._place_page_cards()
        self._rebuild_hit_rects()
        self.dirty = False
        # В фоне подгружаем картинки текущей и пары следующих страниц: листание
        # колесом тогда не упирается в декодирование JPEG на каждом шаге.
        self._schedule_prefetch()
        self._schedule_pagination()

    def _paginate_gen(self):
        """Страницы по одной: карточка строится только когда до неё дошло."""
        avail = self.chrome["cards_bottom"] - self.chrome["cards_top"]
        cur: list = []
        cur_h = 0.0
        yielded = 0
        for i, r in enumerate(self.filtered, 1):
            part = self.partials.get(r["id"])
            if part is None:
                part = self.partials[r["id"]] = self._build_card(r, i)
            if part.get("stack") and part.get("thumb"):
                # Крупная карточка занимает экран одна.
                if cur:
                    yielded += 1
                    yield cur
                    cur, cur_h = [], 0.0
                yielded += 1
                yield [part]
                continue
            need = part["height"] if not cur else part["height"] + CARD_GAP
            if cur and cur_h + need > avail:
                yielded += 1
                yield cur
                cur = []
                cur_h = 0.0
                need = part["height"]
            cur.append(part)
            cur_h += need
        if cur or not yielded:
            yield cur

    def _pag_step_once(self) -> bool:
        """Досчитать одну страницу. False — страницы кончились."""
        gen = getattr(self, "_pag_gen", None)
        if gen is None or self._pag_done:
            return False
        try:
            self.pages.append(next(gen))
        except StopIteration:
            self._pag_done = True
            self._pag_gen = None
            if not self.pages:
                self.pages.append([])
            return False
        return True

    def pagination_done(self) -> bool:
        """Все страницы посчитаны (пока нет — в шапке «…» вместо числа)."""
        return bool(getattr(self, "_pag_done", True)) or self.chrome is None

    def _ensure_pages_upto(self, idx: int) -> None:
        n = 0
        while not self._pag_done and len(self.pages) <= idx and n < 200000:
            self._pag_step_once()
            n += 1

    def _ensure_pages_all(self) -> None:
        n = 0
        while not self._pag_done and n < 200000:
            self._pag_step_once()
            n += 1

    def _schedule_pagination(self) -> None:
        if getattr(self, "_pag_done", True) or getattr(self, "_pag_scheduled", False):
            return
        self._pag_scheduled = True
        GLib.idle_add(self._paginate_step, getattr(self, "_pag_token", 0))

    def _paginate_step(self, token: int) -> bool:
        # Короткие куски в простое: окно остаётся отзывчивым, а страницы
        # доcчитываются, пока игрок смотрит первую.
        if token != getattr(self, "_pag_token", -1) or getattr(self, "_pag_done", True):
            self._pag_scheduled = False
            # Пересборка пошла дальше — расписание своё, текущее снимаем.
            if not getattr(self, "_pag_done", True):
                self._schedule_pagination()
            return False
        t0 = time.perf_counter()
        while not self._pag_done and (time.perf_counter() - t0) < 0.006:
            self._pag_step_once()
        if self._pag_done:
            self._pag_scheduled = False
            # Вся выборка известна — крупный кадр снова может держать свою
            # страницу в поле зрения.
            if self.big_open:
                self._sync_page_for_big()
            if self.visible:
                self.win.queue_draw()
            return False
        GLib.idle_add(self._paginate_step, token)
        return False

    def _schedule_prefetch(self, ahead: int = 3) -> None:
        """Поставить в очередь декодирование кадров текущей и следующих страниц."""
        self._prefetch_token += 1
        token = self._prefetch_token
        # Пока тянут угол размера, превью не подгружаем: декодирование
        # следующей страницы только тормозило перетаскивание.
        if not self.images or self._resize is not None or not self.pages:
            return
        queue = []
        for pi in range(self.page, min(len(self.pages), self.page + ahead)):
            current = pi == self.page
            for part in self.pages[pi]:
                thumb = part.get("thumb") or {}
                if not thumb:
                    continue
                rid = thumb.get("rid") or part["entry"]["id"]
                if not self.imgstore.has(rid):
                    continue
                frames = thumb.get("frames") or []
                if frames:
                    for (path, _ar), fw in zip(frames, frame_widths(thumb["w"], frames)):
                        queue.append(("file", path, rid, fw, thumb["h"], current))
                    if thumb.get("aim"):
                        # Лупа «куда целиться» берёт полный кадр: декодируем его
                        # фоном, а не в момент отрисовки страницы.
                        queue.append(("full", frames[0][0], rid, 0.0, 0.0, current))
                else:
                    queue.append(("single", "", rid, thumb.get("w", THUMB_W),
                                  thumb.get("h", THUMB_H), current))
        if queue:
            # Радары 2D-схемы — первыми: они нужны уже на первом кадре, а
            # декодирование 1024×1024 занимает десятки миллисекунд.
            radar_queue: list = []
            if self.pages and 0 <= self.page < len(self.pages):
                self._queue_radars(self.pages[self.page], radar_queue)
            if radar_queue:
                queue = radar_queue + queue
            self._prefetch_pending = True
            GLib.idle_add(self._prefetch_images, token, queue)

    def _queue_radars(self, parts, queue: list) -> None:
        """Поставить в очередь радары карточек страницы (2D-схемы)."""
        if not getattr(self, "minimap", True):
            return
        for part in parts:
            r = part.get("entry") or {}
            if not r:
                continue
            sizes = []
            for item in ((part.get("col") or {}).get("items") or []):
                if item.get("kind") == "minimap" and item.get("size"):
                    sizes.append(float(item["size"]))
            mm = part.get("minimap")
            if isinstance(mm, dict) and mm.get("size"):
                sizes.append(float(mm["size"]))
            if not sizes:
                continue
            pts = mmap.points(r)
            if pts is None:
                continue
            info = mmap.radar_for(str(r.get("map") or ""), pts["level"])
            if info is None:
                continue
            for size in sizes:
                _bx, _by, bw, bh = mmap.fit_box(int(info["width"]), int(info["height"]), size)
                queue.append(("radar", str(info["path"]), "", bw, bh, True))

    def _place_page_cards(self) -> bool:
        """Разложить карточки текущей страницы: y карточки, звезда и «крупно».

        Вызывается и при сборке, и перед каждой отрисовкой: страница могла
        смениться клавишей, колесом или из Студии, а координаты кнопок должны
        совпадать с нарисованными карточками. Возвращает True, если страница
        сменилась с прошлой раскладки (тогда надо пересобрать области нажатий).
        """
        if self.chrome is None or not self.pages:
            return False
        prev_page = getattr(self, "_placed_page", None)
        self._placed_page = self.page
        cur_page = self.pages[self.page] if 0 <= self.page < len(self.pages) else []
        avail = self.chrome["cards_bottom"] - self.chrome["cards_top"]
        y_card = self.chrome["cards_top"]
        if len(cur_page) == 1 and cur_page[0].get("stack") and cur_page[0]["height"] < avail:
            # Крупная карточка одна — по центру свободного места.
            y_card += (avail - cur_page[0]["height"]) / 2.0
        star_x = (PAD_X + CARD_PAD_X + (self.inner_w - 2 * CARD_PAD_X) - 26.0)
        for part in cur_page:
            part["card_y"] = y_card
            part["fav_rect"] = (float(star_x), y_card + CARD_TOP_PAD, 26.0, 21.0)
            part["big_rect"] = (float(star_x) - 32.0, y_card + CARD_TOP_PAD, 26.0, 21.0)
            cpos = part.get("console_pos")
            if cpos is not None:
                part["console_rect"] = (PAD_X + float(cpos[0]), y_card + float(cpos[1]),
                                        float(cpos[2]), float(cpos[3]))
            else:
                part.pop("console_rect", None)
            y_card += part["height"] + CARD_GAP
        return prev_page != self.page

    def _prefetch_images(self, token: int, queue: list) -> bool:
        # По одному кадру за проход: декодирование JPEG — самая долгая операция
        # в приложении, и нажатие клавиши не должно ждать пачку картинок.
        if token != self._prefetch_token or not self.images:
            return False
        if queue:
            kind, path, rid, w, h, current = queue.pop(0)
            if kind == "radar":
                self._radar_surface(path, w, h)
            elif kind == "full":
                self.imgstore.get_full(path)
            elif kind == "single":
                self.imgstore.get(rid, w, h)
            else:
                self.imgstore.get_file(path, w, h)
            if current and self.visible:
                # Кадр текущей страницы — сразу на экран: фото проявляются по
                # мере декодирования, а не все разом через пару сотен мс.
                self.win.queue_draw()
        if queue:
            GLib.idle_add(self._prefetch_images, token, queue)
        else:
            self._prefetch_pending = False
            if self.visible:
                self.win.queue_draw()
        return False

    def invalidate(self) -> None:
        self.dirty = True
        self.chrome = None
        self._clear_hover()
        self.win.queue_draw()

    def _clear_hover(self) -> None:
        if self._hover_key is not None:
            self._hover_key = None
            self._set_cursor(False)

    # ---------------------------------------------------------------- draw
    def _on_draw(self, _widget, cr):
        self.ensure_rebuilt()
        # Полностью прозрачная подложка окна.
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        if self.big_open:
            # Крупный кадр рисуется вместо всей панели (чипы, карточки, подвал).
            self._draw_big(cr)
            # Подтверждение копирования (ЛКМ по строке setpos) видно и здесь.
            self._draw_toast(cr, float(PAD_X), float(self.inner_w), 6.0)
            return
        surf = self._resize_surface if self._resize is not None else None
        if surf is not None and self.chrome is not None:
            # Пока тянут угол — масштабируем записанный кадр: ни карточек,
            # ни Pango-раскладок, ни картинок на каждый пиксель.
            d = self._resize
            lw = max(1.0, float(d.get("lw", self.panel_w)))
            lh = max(1.0, float(d.get("lh", self.panel_h)))
            sx = max(0.01, float(self.panel_w) / lw)
            sy = max(0.01, float(self.panel_h) / lh)
            cr.save()
            cr.scale(sx, sy)
            cr.set_source_surface(surf, 0.0, 0.0)
            cr.get_source().set_filter(cairo.FILTER_GOOD)
            cr.paint()
            cr.restore()
            # Кнопка-уголок остаётся подсвеченной, чтобы было видно, что тянем.
            cr.save()
            cr.scale(sx, sy)
            self._draw_resize_button(cr)
            cr.restore()
            self._set_input_region(self._input_rects(), commit=False)
            return True
        self._draw_panel(cr)
        # Input region: только кнопки (или вся панель в режиме мыши);
        # попадает в тот же коммит wl_surface, что и кадр.
        self._set_input_region(self._input_rects(), commit=False)
        return True

    def _draw_panel(self, cr):
        """Рисует панель целиком (шапка/подвал, карточки или подсказки)."""
        w, h = float(self.panel_w), float(self.panel_h)
        rounded_rect(cr, 0.5, 0.5, w - 1.0, h - 1.0, 16.0)
        set_color(cr, BG, self.opacity)
        cr.fill_preserve()
        set_color(cr, PANEL_BORDER, 0.9)
        cr.set_line_width(1.0)
        cr.stroke()

        chrome = self.chrome
        x0 = float(PAD_X)
        inner = float(self.inner_w)

        npages = len(self.pages)
        if self.focus_mode:
            # «Только карточки»: вместо шапки — лишь кнопки «вернуть панель»
            # и «двигать», внизу справа — угол размера.
            self._draw_focus_button(cr)
            self._draw_move_button(cr)
            self._draw_resize_button(cr)
        else:
            self._draw_header(cr, chrome, x0, inner, npages)

        # ---- карточки
        if self.help_open:
            self._draw_help_panel(cr)
            page_parts = []
        else:
            page_parts = self.pages[self.page] if npages and self.page < npages else []
        if self._place_page_cards():
            # Страница сменилась — обновляем области нажатий (звёздочка, «крупно»).
            self._rebuild_hit_rects()
        y = chrome["cards_top"]
        for part in page_parts:
            # y из раскладки страницы, а не накопленный: крупная карточка
            # центрируется, и кнопки должны стоять на ней же.
            y = part.get("card_y", y)
            self._draw_card(cr, part, x0, y, inner)
            y += part["height"] + CARD_GAP
        if not page_parts and not self.help_open:
            if self._query_tokens() and self.fav_only:
                msg = "Среди избранных ничего не найдено"
                hint_txt = (f"{self._kb('toggle_search')} — изменить запрос · "
                            f"★ — выключить фильтр избранного")
            elif self._query_tokens():
                q_show = self.query.strip()
                if len(q_show) > 28:
                    q_show = q_show[:27] + "…"
                msg = f"Ничего не найдено по «{q_show}»"
                hint_txt = (f"{self._kb('toggle_search')} — изменить запрос · "
                            f"× — очистить поиск")
            elif self.fav_only:
                msg = "На этой карте пока нет избранных"
                hint_txt = "Нажми ☆ на карточке, чтобы добавить раскидку в избранное"
            else:
                msg = "Для выбранных фильтров раскидок нет"
                hint_txt = (f"Смени тип ({self._kb('next_type')}) "
                            f"или сторону ({self._kb('next_side')})")
            empty = self._layout(msg, "Noto Sans Bold 12")
            ew, eh = self._pixel_size(empty)
            self._draw_layout(cr, empty, x0 + (inner - ew) / 2.0,
                              chrome["cards_top"] + 80.0, MUTED)
            hint = self._layout(hint_txt, FONT_SUB)
            hw, hh = self._pixel_size(hint)
            self._draw_layout(cr, hint, x0 + (inner - hw) / 2.0,
                              chrome["cards_top"] + 80.0 + eh + 10.0, DIM)

        # ---- подвал: подсказка слева, кнопки управления мышью справа
        if self.focus_mode:
            # «Только карточки»: подвала нет — только подсказки по кнопкам
            # и короткое подтверждение действий.
            self._draw_toast(cr, x0, inner, chrome["cards_top"])
            self._draw_tooltip(cr)
            return
        hint_col = DIM
        if self.search_active:
            hint = "Enter — ок · Esc — выйти"
        elif self.query:
            hint = f"× — очистить · {self._kb_short('toggle_search')} — изменить"
        elif self.update_available:
            hint = (f"Есть обновление {self.update_available} — "
                    f"{self._kb_short('open_studio')}: Студия → Обновления")
        elif self._custom_footer:
            hint = self._custom_footer
        elif self.mouse_mode:
            hint = (f"Мышь вкл: колесо — стр. · "
                    f"{self._kb_short('toggle_mouse')} — выкл")
        else:
            hint = (f"ЛКМ — кнопки · {self._kb_short('toggle_mouse')} мышь · "
                    f"{self._kb_short('toggle_search')} поиск")
        fbtns = chrome.get("footer_buttons") or []
        hlay = self._layout(hint, FONT_FOOTER)
        _hw, hh = self._pixel_size(hlay)
        if fbtns:
            avail_hint_w = max(60.0, fbtns[0]["rect"][0] - x0 - 10.0)
            if _hw > avail_hint_w:
                clamped = self._layout_clamped(hint, FONT_FOOTER, avail_hint_w, 20.0)
                if clamped is not None:
                    hlay = clamped
                    _hw, hh = self._pixel_size(hlay)
            fy = fbtns[0]["rect"][1]
            fbh = fbtns[0]["rect"][3]
            # Совсем узкая панель: вместо обрывка «ЛКМ —» подсказку не рисуем.
            if avail_hint_w >= 90.0:
                cr.save()
                cr.rectangle(x0, fy, avail_hint_w, fbh)
                cr.clip()
                self._draw_layout(cr, hlay, x0, fy + (fbh - hh) / 2.0, hint_col)
                cr.restore()
                self._draw_toast(cr, x0, inner, chrome["cards_top"])
            for b in fbtns:
                self._draw_footer_button(cr, b)
        else:
            self._draw_layout(cr, hlay, x0, h - 27.0, hint_col)
        # Всплывающая подсказка по наведённой кнопке/чипу.
        self._draw_tooltip(cr)

    def _draw_header(self, cr, chrome: dict, x0: float, inner: float,
                     npages: int) -> None:
        """Шапка: заголовок, поиск, строки карт/типов/сторон и счётчик."""
        # ---- заголовок
        rounded_rect(cr, x0, 18.0, 4.0, 42.0, 2.0)
        set_color(cr, ACCENT, 1.0)
        cr.fill()
        # Пока страницы досчитываются в простое, вместо общего числа — «…»:
        # счётчик не должен «прыгать» и врать о страницах.
        total_txt = str(npages) if self.pagination_done() else "…"
        pg_txt = f"{self.page + 1} / {total_txt}" if npages else "0 / 0"
        pg_lay = self._layout(pg_txt, FONT_PAGE)
        pw, _ph = self._pixel_size(pg_lay)
        # Кнопки шапки живут в полосе [inner-118 … inner]. Счётчик страниц и
        # заголовок обрезаем по её левому краю, иначе на узкой панели «1 / 14»
        # наезжает на «▣», а название — на счётчик.
        btn_left = max(0.0, inner - HEADER_BTN_CLUSTER)
        pg_x = btn_left - 12.0 - pw
        title_max = max(40.0, pg_x - 14.0 - 10.0)
        title_txt = self._elide_text(self._title_text, FONT_TITLE, title_max)
        title = self._layout(title_txt, FONT_TITLE)
        self._draw_layout(cr, title, x0 + 14.0, 17.0, TEXT)
        if pg_x > 60.0:
            self._draw_layout(cr, pg_lay, x0 + pg_x, 18.0, ACCENT)
        self._draw_layout(cr, chrome["sub_layout"], x0 + 14.0, 45.0, MUTED)
        self._draw_move_button(cr)
        self._draw_help_button(cr)
        self._draw_focus_button(cr)
        self._draw_resize_button(cr)
        self._draw_search_box(cr)

        # разделитель 1
        self._hline(cr, x0, x0 + inner, chrome["divider1"], PANEL_BORDER, 0.55)

        # ---- строка карты
        self._draw_layout(cr, chrome["map_label"]["layout"], *chrome["map_label"]["pos"], MUTED)
        self._draw_layout(cr, chrome["map_hint"]["layout"], *chrome["map_hint"]["pos"], DIM)
        for chip in chrome["map_chips"]:
            self._draw_chip(cr, chip, ACCENT, CHIP_BG, CHIP_BORDER)

        # ---- строка типов
        self._draw_layout(cr, chrome["type_label"]["layout"], *chrome["type_label"]["pos"], MUTED)
        for chip in chrome["type_chips"]:
            key = chip["type_key"]
            accent = ACCENT if key == "all" else TYPE_COLORS[key]
            inactive_txt = TEXT if key == "all" else TYPE_COLORS[key]
            self._draw_chip(cr, chip, accent, CHIP_BG, CHIP_BORDER,
                            inactive_txt=inactive_txt, inactive_border=accent)

        # ---- строка стороны
        self._draw_layout(cr, chrome["side_label"]["layout"], *chrome["side_label"]["pos"], MUTED)
        for chip in chrome["side_chips"]:
            key = chip["side_key"]
            accent = SIDE_COLORS[key]
            inactive_txt = accent if key != "all" else TEXT
            self._draw_chip(cr, chip, accent, CHIP_BG, CHIP_BORDER,
                            inactive_txt=inactive_txt, inactive_border=accent)
        fav_chip = chrome.get("fav_filter_chip")
        if fav_chip is not None:
            self._draw_chip(cr, fav_chip, WARN, CHIP_BG, CHIP_BORDER,
                            inactive_txt=WARN, inactive_border=WARN)

        found = f"Найдено: {len(self.filtered)}"
        flay = self._layout(found, FONT_SUB)
        fw, fh = self._pixel_size(flay)
        side_row_y = chrome["side_chips"][0]["rect"][1] if chrome["side_chips"] else 0
        # Справа от чипа «Избранное» на узкой панели места нет — тогда счётчик
        # найденного не рисуем, чтобы он не наезжал на чип.
        fav_right = x0
        if fav_chip is not None:
            fr = fav_chip["rect"]
            fav_right = float(fr[0]) + float(fr[2])
        if x0 + inner - fw >= fav_right + 8.0:
            self._draw_layout(cr, flay, x0 + inner - fw,
                              side_row_y + (24.0 - fh) / 2.0, MUTED)

        # разделитель 2
        self._hline(cr, x0, x0 + inner, chrome["divider2"], PANEL_BORDER, 0.55)

    def _hline(self, cr, x1: float, x2: float, y: float, color: str, alpha: float) -> None:
        set_color(cr, color, alpha)
        cr.set_line_width(1.0)
        cr.move_to(x1, y + 0.5)
        cr.line_to(x2, y + 0.5)
        cr.stroke()

    def _draw_chip(self, cr, chip: dict, accent: str, bg: str, border: str,
                   inactive_txt: str | None = None,
                   inactive_border: str | None = None) -> None:
        x, y, w, h = chip["rect"]
        r = h / 2.0
        hovered = bool(chip.get("key") and chip.get("key") == self._hover_key)
        if chip["active"]:
            rounded_rect(cr, x, y, w, h, r)
            set_color(cr, accent, 1.0)
            cr.fill()
            tcolor = "#1c111a"
            if hovered:
                rounded_rect(cr, x - 2.0, y - 2.0, w + 4.0, h + 4.0, r + 2.0)
                set_color(cr, "#fff0f6", 0.9)
                cr.set_line_width(1.2)
                cr.stroke()
        else:
            rounded_rect(cr, x, y, w, h, r)
            set_color(cr, "#3a2838" if hovered else bg, 0.98 if hovered else 0.95)
            cr.fill_preserve()
            set_color(cr, inactive_border or border, 0.95 if hovered else 0.55)
            cr.set_line_width(1.2 if hovered else 1.0)
            cr.stroke()
            tcolor = "#ffffff" if hovered else (inactive_txt or TEXT)
        lay = chip["layout"]
        tw, th = self._pixel_size(lay)
        self._draw_layout(cr, lay, x + (w - tw) / 2.0, y + (h - th) / 2.0, tcolor)

    def _draw_footer_button(self, cr, btn: dict) -> None:
        x, y, w, h = btn["rect"]
        hovered = btn.get("key") == self._hover_key
        rounded_rect(cr, x, y, w, h, 7.0)
        if hovered:
            set_color(cr, ACCENT, 1.0)
            cr.fill()
            tcolor = "#1c111a"
        else:
            set_color(cr, CHIP_BG, 0.96)
            cr.fill_preserve()
            set_color(cr, CHIP_BORDER, 0.7)
            cr.set_line_width(1.0)
            cr.stroke()
            tcolor = TEXT
        lay = btn["layout"]
        tw, th = self._pixel_size(lay)
        self._draw_layout(cr, lay, x + (w - tw) / 2.0, y + (h - th) / 2.0, tcolor)
        if btn.get("cmd") == "toggle_mouse" and self.mouse_mode and not hovered:
            rounded_rect(cr, x + 0.5, y + 0.5, w - 1.0, h - 1.0, 7.0)
            set_color(cr, ACCENT, 0.9)
            cr.set_line_width(1.2)
            cr.stroke()

    def _draw_tooltip(self, cr) -> None:
        if not self._hover_key:
            return
        item = next((it for it in self._hit_rects if it["key"] == self._hover_key), None)
        if item is None or not item.get("tip_title"):
            return
        x, y, w, h = item["rect"]
        title_lay = self._layout(item["tip_title"], "Noto Sans Bold 10")
        tw, th = self._pixel_size(title_lay)
        hint = item.get("tip_hint") or ""
        hint_lay = None
        hw = hh = 0
        if hint:
            hint_lay = self._layout(hint, "Noto Sans 8.8", width=330.0)
            hw, hh = self._pixel_size(hint_lay)
        bw = max(tw, hw, 120.0) + 22.0
        bh = th + ((4.0 + hh) if hh else 0.0) + 14.0
        bx = min(max(x + w / 2.0 - bw / 2.0, 10.0), self.panel_w - bw - 10.0)
        if y + h / 2.0 > self.panel_h / 2.0:
            by = y - bh - 8.0
            if by < 8.0:
                by = y + h + 8.0
        else:
            by = y + h + 8.0
            if by + bh > self.panel_h - 8.0:
                by = y - bh - 8.0
        rounded_rect(cr, bx, by, bw, bh, 8.0)
        set_color(cr, "#100a13", 0.97)
        cr.fill_preserve()
        set_color(cr, ACCENT, 0.85)
        cr.set_line_width(1.1)
        cr.stroke()
        self._draw_layout(cr, title_lay, bx + 11.0, by + 7.0, TEXT)
        if hint_lay is not None:
            self._draw_layout(cr, hint_lay, bx + 11.0, by + 7.0 + th + 4.0, MUTED)

    def _draw_pill(self, cr, x: float, y: float, pill: dict) -> None:
        w, h = pill["w"], pill["h"]
        rounded_rect(cr, x, y, w, h, 7.0)
        set_color(cr, pill["bg"], 0.16)
        cr.fill_preserve()
        set_color(cr, pill["border"], 0.55)
        cr.set_line_width(1.0)
        cr.stroke()
        lay = pill["layout"]
        tw, th = self._pixel_size(lay)
        self._draw_layout(cr, lay, x + (w - tw) / 2.0, y + (h - th) / 2.0, pill["text"])

    def _draw_help_button(self, cr) -> None:
        hb = self.chrome.get("help_btn") if self.chrome else None
        if hb is None:
            return
        x, y, w, h = hb["rect"]
        hovered = self._hover_key == "help_btn"
        active = self.help_open
        rounded_rect(cr, x, y, w, h, h / 2.0)
        if active:
            set_color(cr, ACCENT, 1.0)
            cr.fill()
            tcolor = "#1c111a"
        else:
            set_color(cr, "#3a2838" if hovered else CHIP_BG, 0.98)
            cr.fill_preserve()
            set_color(cr, ACCENT if hovered else CHIP_BORDER, 0.95 if hovered else 0.8)
            cr.set_line_width(1.1)
            cr.stroke()
            tcolor = TEXT if hovered else ACCENT
        lay = hb["layout"]
        tw, th = self._pixel_size(lay)
        self._draw_layout(cr, lay, x + (w - tw) / 2.0, y + (h - th) / 2.0, tcolor)

    def _draw_focus_button(self, cr) -> None:
        """«▣»: спрятать шапку и подвал (остаются только карточки)."""
        fb = self.chrome.get("focus_btn") if self.chrome else None
        if fb is None:
            return
        x, y, w, h = fb["rect"]
        hovered = self._hover_key == "focus_btn"
        active = self.focus_mode
        rounded_rect(cr, x, y, w, h, h / 2.0)
        if active:
            set_color(cr, ACCENT, 1.0)
            cr.fill()
            tcolor = "#1c111a"
        else:
            set_color(cr, "#3a2838" if hovered else CHIP_BG, 0.98)
            cr.fill_preserve()
            set_color(cr, ACCENT if hovered else CHIP_BORDER, 0.95 if hovered else 0.8)
            cr.set_line_width(1.1)
            cr.stroke()
            tcolor = TEXT if hovered else ACCENT
        # иконка: рамка с «фото» внутри
        ix, iy = x + w / 2.0, y + h / 2.0
        set_color(cr, tcolor, 0.95)
        cr.set_line_width(1.3)
        cr.rectangle(ix - 5.5, iy - 4.0, 11.0, 8.0)
        cr.stroke()
        cr.move_to(ix - 4.0, iy + 3.0)
        cr.line_to(ix - 1.0, iy - 0.5)
        cr.line_to(ix + 1.5, iy + 3.0)
        cr.stroke()

    def _draw_resize_button(self, cr) -> None:
        """Кнопка размера: диагональная стрелка ↙↗ (тянуть наискосок)."""
        rb = self.chrome.get("resize_btn") if self.chrome else None
        if rb is None:
            return
        x, y, w, h = rb["rect"]
        hovered = self._hover_key == "resize_btn"
        dragging = self._resize is not None
        rounded_rect(cr, x, y, w, h, 5.0 if self._resize is not None else h / 2.0)
        if dragging:
            set_color(cr, ACCENT, 1.0)
            cr.fill()
            fg = "#1c111a"
        else:
            set_color(cr, "#3a2838" if hovered else CHIP_BG, 0.98)
            cr.fill_preserve()
            set_color(cr, ACCENT if hovered else CHIP_BORDER, 0.95 if hovered else 0.8)
            cr.set_line_width(1.1)
            cr.stroke()
            fg = TEXT if hovered else ACCENT
        # Понятная двунаправленная диагональная стрелка: линия из нижнего
        # левого угла в верхний правый и два наконечника.
        cx, cy = x + w / 2.0, y + h / 2.0
        r = 4.4
        arm = 3.0
        cr.save()
        set_color(cr, fg, 0.95)
        cr.set_line_width(1.45)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.move_to(cx - r, cy + r)
        cr.line_to(cx + r, cy - r)
        cr.stroke()
        # наконечник вверху справа
        cr.move_to(cx + r - arm, cy - r)
        cr.line_to(cx + r, cy - r)
        cr.line_to(cx + r, cy - r + arm)
        cr.stroke()
        # наконечник внизу слева
        cr.move_to(cx - r + arm, cy + r)
        cr.line_to(cx - r, cy + r)
        cr.line_to(cx - r, cy + r - arm)
        cr.stroke()
        cr.restore()

    def _draw_move_button(self, cr) -> None:
        mb = self.chrome.get("move_btn") if self.chrome else None
        if mb is None:
            return
        x, y, w, h = mb["rect"]
        hovered = self._hover_key == "move_btn"
        dragging = self._drag is not None
        rounded_rect(cr, x, y, w, h, h / 2.0)
        if dragging:
            set_color(cr, ACCENT, 1.0)
            cr.fill()
            fg = "#1c111a"
        else:
            set_color(cr, "#3a2838" if hovered else CHIP_BG, 0.98)
            cr.fill_preserve()
            set_color(cr, ACCENT if hovered else CHIP_BORDER, 0.95 if hovered else 0.8)
            cr.set_line_width(1.1)
            cr.stroke()
            fg = TEXT if hovered else ACCENT
        # «гребёнка»: две колонки по три точки
        set_color(cr, fg, 0.95)
        cx, cy = x + w / 2.0, y + h / 2.0
        for dx in (-3.5, 3.5):
            for dy in (-5.0, 0.0, 5.0):
                cr.arc(cx + dx, cy + dy, 1.35, 0.0, 6.283185307)
                cr.fill()

    def _open_big(self, rid: str | None = None) -> bool:
        """Крупный кадр: переданная раскидка (кнопка ↗), иначе под курсором,
        иначе первая с фото.

        Запоминается вся текущая выборка: внутри крупного кадра колесо,
        Super+F5/F6 и стрелки листают раскидки, не закрывая кадр.
        """
        ids = [r["id"] for r in (self.filtered or [])]
        if not ids:
            return False
        if not rid:
            hv = str(getattr(self, "_hover_key", "") or "")
            rid = hv[4:] if hv.startswith("fav:") else ""
        idx = ids.index(rid) if rid in ids else None
        if idx is None:
            idx = next((i for i, rid2 in enumerate(ids)
                        if self.images and self.imgstore.files(rid2)), 0)
        self.big_ids = ids
        self.big_index = idx
        self.big_id = ids[idx]
        self.big_open = True
        self._sync_page_for_big()
        return True

    def _sync_page_for_big(self) -> None:
        """Страница карточек следует за крупным кадром."""
        if not self.big_id:
            return
        for i, pg in enumerate(self.pages or []):
            if any(part["entry"]["id"] == self.big_id for part in pg):
                self.page = i
                return

    def _big_step(self, delta: int) -> bool:
        """Следующая/предыдущая раскидка внутри крупного кадра (по кругу)."""
        if not self.big_open or not self.big_ids:
            return False
        self.big_index = (self.big_index + delta) % len(self.big_ids)
        self.big_id = self.big_ids[self.big_index]
        self._sync_page_for_big()
        self.invalidate()
        self.win.queue_draw()
        return True

    def _draw_big(self, cr) -> None:
        """Крупный кадр раскидки: «куда прилетает» и «откуда кидаешь» во весь оверлей."""
        r = self._by_id.get(self.big_id or "")
        if r is None:
            self.big_open = False
            return
        w_panel, h_panel = float(self.panel_w), float(self.panel_h)
        x0 = float(PAD_X)
        inner = float(self.inner_w)
        rounded_rect(cr, 0.5, 0.5, w_panel - 1.0, h_panel - 1.0, 16.0)
        set_color(cr, BG, self.opacity)
        cr.fill_preserve()
        set_color(cr, PANEL_BORDER, 0.9)
        cr.set_line_width(1.0)
        cr.stroke()
        # заголовок
        title = f"{(r.get('titleFrom') or '').strip()}  →  {(r.get('titleTo') or '').strip()}"
        title = title.strip(" →") or "Раскидка"
        t_lay = self._layout_clamped(title, FONT_TITLE, inner - 90.0, 56.0) or self._layout(title, FONT_TITLE)
        self._draw_layout(cr, t_lay, x0 + 14.0, 14.0, TEXT)
        bits = [TYPE_LABEL.get(r.get("type"), ""), SIDE_LABEL.get(r.get("side"), ""),
                next((m["name"] for m in self.maps if m["slug"] == r.get("map")),
                     str(r.get("map") or ""))]
        sub_lay = self._layout(" · ".join(b for b in bits if b), FONT_SUB)
        self._draw_layout(cr, sub_lay, x0 + 14.0, 46.0, MUTED)
        base_top = 80.0
        # кадры
        files = self.imgstore.files(r["id"])
        szs = self.imgstore.sizes(r["id"])
        top = base_top
        bottom = h_panel - 56.0
        if len(files) == 2 and len(szs) == 2 and all(sz[1] for sz in szs):
            # «Откуда кидать» слева (с лупой «куда целиться»), «куда прилетит» справа.
            files = [files[1], files[0]]
            szs = [szs[1], szs[0]]
            ars = [sz[0] / float(sz[1]) for sz in szs]
            fh = min(bottom - top, inner / sum(ars))
            # Блок (кадры + подписи под ними) по центру свободного места.
            top = base_top + max(0.0, (bottom - base_top - (fh + 96.0)) / 2.0)
            fx = x0 + (inner - fh * sum(ars)) / 2.0
            for i, (path, ar, label) in enumerate(zip(
                    files, ars, (FRAME_CAPTION_FROM, FRAME_CAPTION_TO))):
                fw = fh * ar
                # Полный кадр уже в кэше после фоновой подгрузки — из него же
                # берёт лупа; иначе декодируем под размер кадра.
                # Крупный кадр открывают нажатием: здесь можно и декодировать
                # сразу (полный кадр обычно уже в кэше после фоновой загрузки).
                surf = self.imgstore.get_full(path) or self.imgstore.get_file(path, fw, fh)
                rounded_rect(cr, fx, top, fw, fh, 8.0)
                cr.save()
                cr.clip()
                if surf is not None:
                    # Внутренний save/restore: подпись кадра рисуется уже в
                    # координатах панели, а не в масштабе картинки (иначе на
                    # не-16:9 кадрах она уезжала за край и пропадала).
                    cr.save()
                    cr.translate(fx, top)
                    cr.scale(fw / float(surf.get_width() or 1), fh / float(surf.get_height() or 1))
                    cr.set_source_surface(surf, 0.0, 0.0)
                    cr.get_source().set_filter(cairo.FILTER_GOOD)
                    cr.paint()
                    cr.restore()
                self._draw_frame_caption(cr, label, fx, top, fw, FONT_BIG_CAPTION)
                cr.restore()
                rounded_rect(cr, fx + 0.5, top + 0.5, fw - 1.0, fh - 1.0, 8.0)
                set_color(cr, PANEL_BORDER, 0.85)
                cr.set_line_width(1.0)
                cr.stroke()
                if i == 0:
                    # В крупном кадре полный кадр уже загружен выше, поэтому
                    # лупа берётся из кэша, а не рисуется пустой.
                    self._draw_aim_zoom(cr, path, fx, top, fw, fh,
                                        ncfg.lineup_aim_point(r), blocking=True)
                fx += fw
            # текст под кадрами: куда кидать и setpos
            ty = top + fh + 14.0
            guide = ncfg.lineup_guide_text(r)
            if guide and ty < bottom:
                g_lay = self._layout_clamped(guide, FONT_DESC, inner,
                                             max(20.0, bottom - ty - 40.0))
                if g_lay is not None:
                    _gw, gh = self._pixel_size(g_lay)
                    self._draw_layout(cr, g_lay, x0, ty, "#e7d4e1")
                    ty += gh + 10.0
            console = (r.get("console") or "").strip()
            if console and not console.startswith("setpos"):
                console = ""
            self._big_console_rect = None
            if console and self.hide_setpos:
                console = ""
            if console and ty + 30.0 < bottom:
                c_lay = self._layout_clamped(console, FONT_CONSOLE, inner - 16.0,
                                             max(20.0, bottom - ty - 10.0))
                if c_lay is not None:
                    _cw, chh = self._pixel_size(c_lay)
                    rounded_rect(cr, x0, ty, inner, chh + 12.0, 6.0)
                    set_color(cr, CONSOLE_BG, 0.95)
                    cr.fill_preserve()
                    set_color(cr, CHIP_BORDER, 0.9)
                    cr.set_line_width(1.0)
                    cr.stroke()
                    self._draw_layout(cr, c_lay, x0 + 8.0, ty + 6.0, "#ffe6f3")
                    # ЛКМ по строке — скопировать setpos.
                    self._big_console_rect = (x0, ty, inner, chh + 12.0)
                    if self._hover_key == "big_setpos":
                        rounded_rect(cr, x0 + 0.5, ty + 0.5, inner - 1.0, chh + 11.0, 6.0)
                        set_color(cr, ACCENT, 0.9)
                        cr.set_line_width(1.2)
                        cr.stroke()
        else:
            surf = self.imgstore.get(r["id"], inner, inner * 9.0 / 16.0)
            if surf is not None:
                fh = inner * 9.0 / 16.0
                top = base_top + max(0.0, (bottom - base_top - (fh + 96.0)) / 2.0)
                cr.save()
                rounded_rect(cr, x0, top, inner, fh, 8.0)
                cr.clip()
                cr.save()
                cr.translate(x0, top)
                cr.scale(inner / float(surf.get_width() or 1), fh / float(surf.get_height() or 1))
                cr.set_source_surface(surf, 0.0, 0.0)
                cr.get_source().set_filter(cairo.FILTER_GOOD)
                cr.paint()
                cr.restore()
                if r.get("community"):
                    cap = FRAME_CAPTION_VIDEO
                elif r.get("photoKind") == "aim":
                    cap = FRAME_CAPTION_AIM_VIEW
                else:
                    cap = FRAME_CAPTION_BOTH
                self._draw_frame_caption(cr, cap, x0, top, inner, FONT_BIG_CAPTION)
                cr.restore()
        # нижняя строка: стрелки листания, счётчик и подсказка
        ids = self.big_ids or []
        n = len(ids)
        by = h_panel - 40.0
        self._big_prev_rect = (x0, by, 30.0, 24.0)
        self._big_next_rect = (x0 + 36.0, by, 30.0, 24.0)
        for key, rect, label in (("big_prev", self._big_prev_rect, "‹"),
                                 ("big_next", self._big_next_rect, "›")):
            x, y, w, h = rect
            hov = self._hover_key == key
            rounded_rect(cr, x + 0.5, y + 0.5, w - 1.0, h - 1.0, 7.0)
            set_color(cr, "#3a2838" if hov else CHIP_BG, 1.0)
            cr.fill_preserve()
            set_color(cr, ACCENT if hov else CHIP_BORDER, 0.9)
            cr.set_line_width(1.0)
            cr.stroke()
            llay = self._layout(label, "Noto Sans Bold 13")
            _lw, lhh = self._pixel_size(llay)
            self._draw_layout(cr, llay, x + (w - _lw) / 2.0, y + (h - lhh) / 2.0,
                              "#fff" if hov else TEXT)
        px = x0 + 74.0
        if n > 1:
            cnt_lay = self._layout(f"{self.big_index + 1} / {n}", FONT_CHIP)
            _cw2, chh2 = self._pixel_size(cnt_lay)
            self._draw_layout(cr, cnt_lay, px, by + (24.0 - chh2) / 2.0, ACCENT)
            px += _cw2 + 14.0
        hint = (f"Колесо / {self._kb('prev_page')}–{self._kb('next_page')} — листать · "
                f"ЛКМ мимо кнопок — закрыть")
        hint_lay = self._layout(hint, FONT_SUB, width=max(60.0, x0 + inner - px))
        _hw2, hh3 = self._pixel_size(hint_lay)
        self._draw_layout(cr, hint_lay, px, by + (24.0 - hh3) / 2.0, DIM)

    def _draw_help_panel(self, cr) -> None:
        """Панель «?»: все горячие клавиши и подсказки по управлению."""
        chrome = self.chrome
        x0 = float(PAD_X)
        inner = float(self.inner_w)
        top = chrome["cards_top"]
        bottom = chrome["cards_bottom"]
        avail = max(240.0, bottom - top)
        compact = avail < 620.0

        # Фон: без него текст читается поверх игры/видео и выглядит «съехавшим».
        rounded_rect(cr, x0 - 6.0, top - 4.0, inner + 12.0, avail + 8.0, 10.0)
        set_color(cr, CARD_BG, 0.97)
        cr.fill_preserve()
        set_color(cr, PANEL_BORDER, 0.9)
        cr.set_line_width(1.0)
        cr.stroke()

        head_lay = self._layout("Все горячие клавиши", "Noto Sans Bold 13")
        self._draw_layout(cr, head_lay, x0 + 2.0, top + 7.0, ACCENT)
        sub = ("Бинды меняются в Студии: «Открыть Студию» ниже или "
               + self._kb("open_studio"))
        sub_lay = self._layout(sub, "Noto Sans 8.5", width=max(120.0, inner - 100.0))
        _sw, sub_h = self._pixel_size(sub_lay)
        self._draw_layout(cr, sub_lay, x0 + 2.0, top + 26.0, MUTED)
        hc = chrome.get("help_close")
        if hc is not None:
            self._draw_footer_button(cr, {
                "key": hc["key"], "rect": hc["rect"], "layout": hc["layout"],
                "cmd": "close_help", "arg": None, "label": "Закрыть",
            })

        # Одна колонка: подписи и подсказки получают всю ширину и не наезжают
        # на соседнюю колонку при переносе строк. Если все 16 действий с
        # подсказками не влезают (узкий/низкий экран), сначала ужимаются
        # шрифты и отступы, и только потом убираются подсказки — последние
        # бинды никогда не обрезаются.
        bind_font = "JetBrainsMono Nerd Font Bold 8.6"
        list_y = top + 26.0 + sub_h + 10.0
        list_bottom = bottom - (86.0 if compact else 98.0)

        def build_rows(show_hints: bool, label_font: str, hint_font: str,
                       gap: float) -> tuple[list[dict], float]:
            rows: list[dict] = []
            ry = list_y
            for a in ncfg.ACTIONS:
                bind_txt = self._kb(a["id"])
                blay = self._layout(bind_txt, bind_font)
                bw, _bh = self._pixel_size(blay)
                chip_w = min(bw + 10.0, inner * 0.38)
                tx = x0 + chip_w + 10.0
                tw_avail = max(60.0, inner - chip_w - 12.0)
                llay = self._layout(a["label"], label_font, width=tw_avail)
                _lw, lh = self._pixel_size(llay)
                hlay = None
                hh = 0.0
                if show_hints and a.get("hint"):
                    hlay = self._layout(a["hint"], hint_font, width=tw_avail)
                    _hw, hh = self._pixel_size(hlay)
                row_h = max(20.0, lh + (hh + 2.0 if hlay is not None else 0.0)) + gap
                rows.append({"blay": blay, "chip_w": chip_w, "tx": tx, "llay": llay,
                             "lh": lh, "hlay": hlay, "row_h": row_h})
                ry += row_h
            return rows, ry

        variants = [
            (not compact, "Noto Sans 8.6" if compact else "Noto Sans Bold 9.2", "Noto Sans 7.9", 5.0),
            (True, "Noto Sans 9.0", "Noto Sans 7.6", 3.0),
            (True, "Noto Sans 8.6", "Noto Sans 7.4", 2.0),
            (False, "Noto Sans 8.6", "Noto Sans 7.4", 2.0),
        ]
        # Небольшой запас: у cairo строка с выносными элементами чуть выше
        # расчётной, иначе последняя подсказка наезжает на разделитель.
        limit = list_bottom - 40.0
        rows, end_y = build_rows(*variants[0])
        for variant in variants[1:]:
            if end_y <= limit:
                break
            rows, end_y = build_rows(*variant)
        ry = list_y
        for row in rows:
            if ry + row["row_h"] > list_bottom:
                break
            rounded_rect(cr, x0, ry + 2.0, row["chip_w"], 18.0, 5.0)
            set_color(cr, CHIP_BG, 0.95)
            cr.fill_preserve()
            set_color(cr, CHIP_BORDER, 0.8)
            cr.set_line_width(1.0)
            cr.stroke()
            cr.save()
            cr.rectangle(x0 + 2.0, ry + 2.0, row["chip_w"] - 4.0, 18.0)
            cr.clip()
            self._draw_layout(cr, row["blay"], x0 + 5.0, ry + 4.0, ACCENT)
            cr.restore()
            self._draw_layout(cr, row["llay"], row["tx"], ry + 2.0, TEXT)
            if row["hlay"] is not None:
                self._draw_layout(cr, row["hlay"], row["tx"], ry + 2.0 + row["lh"] + 2.0, DIM)
            ry += row["row_h"]

        # нижний блок: мышь/кнопки
        ly = ry + 4.0
        self._hline(cr, x0, x0 + inner, ly, PANEL_BORDER, 0.5)
        ly += 7.0
        lines = [
            "Мышь: клик по чипам, звёздам ☆/★, полю поиска, кнопкам подвала; наведи — появится подсказка.",
            f"Режим мыши ({self._kb_short('toggle_mouse')}): вся панель ловит мышь и колесо; выкл — клики вне кнопок идут в игру.",
            "Двигать панель — «гребёнка» в шапке (рядом с «?»): ЛКМ и тяни, двойной клик — вернуть к краю.",
            f"Поиск ({self._kb_short('toggle_search')}): слова через пробел; Enter/Esc — вернуться в игру. "
            f"Избранное — {self._kb_short('toggle_fav_only')} или ★ на карточке.",
        ]
        for ln in lines:
            lay = self._layout(ln, "Noto Sans 8.2", width=inner)
            _lw, lh = self._pixel_size(lay)
            if ly + lh > bottom - 34.0:
                break
            self._draw_layout(cr, lay, x0 + 2.0, ly, MUTED)
            ly += lh + 3.0
        hs = chrome.get("help_studio")
        if hs is not None:
            self._draw_footer_button(cr, {
                "key": hs["key"], "rect": hs["rect"], "layout": hs["layout"],
                "cmd": "open_studio", "arg": None, "label": "Открыть Студию",
            })
        hq = chrome.get("help_quit")
        if hq is not None:
            self._draw_help_quit(cr, hq)
            note = "Конструктор: бинды · тема · свои раскидки · обновления"
            nlay = self._layout(note, "Noto Sans 8.4")
            nw, nh = self._pixel_size(nlay)
            ny = hq["rect"][1] - nh - 3.0
            if ny > ly:
                self._draw_layout(cr, nlay, x0 + inner - nw, ny, DIM)

    def _draw_help_quit(self, cr, hq: dict) -> None:
        """Кнопка «выгрузить оверлей»: второй клик подтверждает выход."""
        x, y, w, h = hq["rect"]
        hovered = self._hover_key == "help_quit"
        armed = self._quit_armed
        rounded_rect(cr, x, y, w, h, 7.0)
        if armed:
            set_color(cr, "#b3261e" if hovered else "#8f2130", 1.0)
            cr.fill()
            tcolor = "#ffe6ea"
            lay = self._layout("Точно выйти? Ещё раз", FONT_FOOTER_BTN)
        elif hovered:
            set_color(cr, ACCENT, 1.0)
            cr.fill()
            tcolor = "#1c111a"
            lay = hq["layout"]
        else:
            set_color(cr, CHIP_BG, 0.96)
            cr.fill_preserve()
            set_color(cr, "#8c3b46", 0.9)
            cr.set_line_width(1.0)
            cr.stroke()
            tcolor = "#ffb3bd"
            lay = hq["layout"]
        tw, th = self._pixel_size(lay)
        self._draw_layout(cr, lay, x + (w - tw) / 2.0, y + (h - th) / 2.0, tcolor)

    def _draw_search_box(self, cr) -> None:
        chrome = self.chrome
        sr = chrome.get("search_rect")
        if sr is None:
            return
        x, y, w, h = sr
        hovered = self._hover_key == "search_box"
        active = self.search_active
        rounded_rect(cr, x, y, w, h, 8.0)
        set_color(cr, CONSOLE_BG, 0.92)
        cr.fill_preserve()
        set_color(cr, ACCENT if active else (PANEL_BORDER if hovered else CHIP_BORDER),
                  0.95 if active else (0.9 if hovered else 0.75))
        cr.set_line_width(1.4 if active else 1.0)
        cr.stroke()
        has_query = bool(self.query)
        lay = chrome["search_layout"]
        sx = x + 10.0
        avail_w = w - 18.0 - (24.0 if has_query else 0.0)
        cr.save()
        cr.rectangle(x + 3.0, y + 2.0, max(1.0, avail_w + 2.0), h - 4.0)
        cr.clip()
        self._draw_layout(cr, lay, sx, y + (h - self._pixel_size(lay)[1]) / 2.0,
                          TEXT if has_query else DIM)
        if active:
            tw, _th = self._pixel_size(lay) if has_query else (0, 0)
            cx = sx + min(float(tw) + 1.5, max(1.0, avail_w - 6.0))
            set_color(cr, ACCENT, 1.0)
            cr.set_line_width(1.4)
            cr.move_to(cx, y + 6.0)
            cr.line_to(cx, y + h - 6.0)
            cr.stroke()
        cr.restore()
        sc = chrome.get("search_clear")
        if sc is not None:
            bx, by, bw, bh = sc
            chov = self._hover_key == "search_clear"
            rounded_rect(cr, bx, by, bw, bh, 5.0)
            set_color(cr, "#3a2838" if chov else CHIP_BG, 0.95)
            cr.fill()
            set_color(cr, TEXT if chov else MUTED, 0.95)
            cr.set_line_width(1.5)
            cx0, cy0 = bx + bw / 2.0, by + bh / 2.0
            cr.move_to(cx0 - 4.0, cy0 - 4.0)
            cr.line_to(cx0 + 4.0, cy0 + 4.0)
            cr.move_to(cx0 + 4.0, cy0 - 4.0)
            cr.line_to(cx0 - 4.0, cy0 + 4.0)
            cr.stroke()

    def _draw_fav_button(self, cr, rid: str, rect) -> None:
        x, y, w, h = rect
        active = rid in self._favs_for_map()
        hovered = self._hover_key == f"fav:{rid}"
        key = "star_on" if active else "star_off"
        lay = self._tag_cache.get(key)
        if lay is None:
            lay = self._layout("★" if active else "☆", FONT_STAR)
            self._tag_cache[key] = lay
        rounded_rect(cr, x, y, w, h, 6.0)
        if active:
            set_color(cr, WARN, 0.26 if hovered else 0.15)
            cr.fill_preserve()
            set_color(cr, WARN, 0.95 if hovered else 0.75)
            cr.set_line_width(1.2)
            cr.stroke()
        elif hovered:
            set_color(cr, CHIP_BG, 0.98)
            cr.fill_preserve()
            set_color(cr, WARN, 0.8)
            cr.set_line_width(1.1)
            cr.stroke()
        tw, th = self._pixel_size(lay)
        color = WARN if active else (TEXT if hovered else MUTED)
        self._draw_layout(cr, lay, x + (w - tw) / 2.0, y + (h - th) / 2.0, color)
        # В обычном состоянии рамка не заливается — путь кнопки всё равно надо
        # убрать из контекста: иначе следующий fill() закрасит им область звезды
        # (на карточках без фото звезда становилась тёмной).
        cr.new_path()

    def _draw_big_button(self, cr, rid: str, rect) -> None:
        """Кнопка «крупно» (↗) на карточке: оба кадра на всю панель."""
        x, y, w, h = rect
        hovered = self._hover_key == f"big:{rid}"
        rounded_rect(cr, x, y, w, h, 6.0)
        set_color(cr, "#3a2838" if hovered else CARD_BG, 1.0)
        cr.fill_preserve()
        set_color(cr, ACCENT if hovered else CARD_BORDER, 0.95 if hovered else 1.0)
        cr.set_line_width(1.0)
        cr.stroke()
        lay = self._tag_cache.get("open_big")
        if lay is None:
            lay = self._layout("↗", FONT_STAR)
            self._tag_cache["open_big"] = lay
        tw, th = self._pixel_size(lay)
        self._draw_layout(cr, lay, x + (w - tw) / 2.0, y + (h - th) / 2.0,
                          ACCENT if hovered else MUTED)

    def _draw_card(self, cr, part: dict, x: float, y: float, w: float) -> None:
        r = part["entry"]
        h = part["height"]
        typ = r.get("type") or "smoke"
        tc = TYPE_COLORS.get(typ, ACCENT)

        rounded_rect(cr, x, y, w, h, 10.0)
        set_color(cr, CARD_BG, 0.94)
        cr.fill_preserve()
        set_color(cr, CARD_BORDER, 0.95)
        cr.set_line_width(1.0)
        cr.stroke()
        # цветная полоска типа гранаты
        rounded_rect(cr, x + 0.0, y + 10.0, 3.0, h - 20.0, 1.5)
        set_color(cr, tc, 0.95)
        cr.fill()

        cx = x + CARD_PAD_X
        cy = y + CARD_TOP_PAD
        cw = w - 2 * CARD_PAD_X

        # верхняя строка: пилюли + индекс
        px = cx
        self._draw_pill(cr, px, cy, part["type_pill"])
        px += part["type_pill"]["w"] + 6.0
        self._draw_pill(cr, px, cy, part["side_pill"])
        px += part["side_pill"]["w"] + 6.0
        if part.get("badge"):
            self._draw_pill(cr, px, cy, part["badge"])
        idx = part["index"]
        fav_rect = part.get("fav_rect")
        big_rect = part.get("big_rect")
        if fav_rect is not None:
            left = (big_rect[0] if big_rect is not None else fav_rect[0]) - 4.0 - idx["w"]
            self._draw_layout(cr, idx["layout"], left,
                              cy + (21.0 - idx["h"]) / 2.0, DIM)
            if big_rect is not None:
                self._draw_big_button(cr, part["entry"]["id"], big_rect)
            self._draw_fav_button(cr, part["entry"]["id"], fav_rect)
        else:
            self._draw_layout(cr, idx["layout"], cx + cw - idx["w"],
                              cy + (21.0 - idx["h"]) / 2.0, DIM)
        cy += 21.0

        if part.get("title") is not None:
            cy += 6.0
            self._draw_layout(cr, part["title"], cx, cy, TEXT)
            _tw, th = self._pixel_size(part["title"])
            cy += th
        if part.get("thumb") is not None:
            cy += 7.0
            # Крупная карточка: фото по центру (если по высоте оно не смогло
            # занять всю ширину, поля остаются с двух сторон, а не справа).
            thumb_x = cx
            if part.get("stack") and part.get("col") is not None:
                thumb_x = cx + max(0.0, (part["col"]["w"] - part["thumb"]["w"]) / 2.0)
            self._draw_thumb(cr, part["thumb"], thumb_x, cy)
            col = part["col"]
            col_x = cx + col["x"]
            for item in col["items"]:
                iy = cy + item["y"]
                if item["kind"] == "guide":
                    self._draw_layout(cr, item["layout"], col_x, iy, "#e7d4e1")
                elif item["kind"] == "minimap":
                    self._draw_minimap(cr, r, col_x, iy, item["size"])
                elif item["kind"] == "meta":
                    self._draw_layout(cr, item["layout"], col_x, iy, MUTED)
                elif item["kind"] == "console":
                    rounded_rect(cr, col_x, iy, col["w"], item["h"], 6.0)
                    set_color(cr, CONSOLE_BG, 0.86)
                    cr.fill_preserve()
                    set_color(cr, CONSOLE_BORDER, 0.9)
                    cr.set_line_width(1.0)
                    cr.stroke()
                    self._draw_layout(cr, item["layout"], col_x + 8.0, iy + 6.0,
                                      "#ffe6f3")
                elif item["kind"] == "desc":
                    self._draw_layout(cr, item["layout"], col_x, iy, "#c9b1c3")
            return
        if part.get("guide") is not None:
            cy += 4.0
            self._draw_layout(cr, part["guide"], cx, cy, "#e7d4e1")
            _gw, gh = self._pixel_size(part["guide"])
            cy += gh
        if part.get("minimap") is not None:
            cy += 6.0
            self._draw_minimap(cr, r, cx, cy, part["minimap"]["size"])
            cy += part["minimap"]["size"]
        if part.get("meta") is not None:
            cy += 3.0
            self._draw_layout(cr, part["meta"], cx, cy, MUTED)
            _mw, mh = self._pixel_size(part["meta"])
            cy += mh
        if part.get("console") is not None:
            cy += 7.0
            bh = part["console_h"]
            rounded_rect(cr, cx, cy, cw, bh, 6.0)
            set_color(cr, CONSOLE_BG, 0.86)
            cr.fill_preserve()
            set_color(cr, CONSOLE_BORDER, 0.9)
            cr.set_line_width(1.0)
            cr.stroke()
            self._draw_layout(cr, part["console"], cx + 10.0, cy + 7.0, "#ffe6f3")
            cy += bh
        if part.get("desc") is not None:
            cy += 6.0
            self._draw_layout(cr, part["desc"], cx, cy, "#c9b1c3")

    @staticmethod
    def _paint_cover(cr, surf, x: float, y: float, w: float, h: float) -> None:
        """Заполнить рамку фото с обрезкой краёв (как object-fit: cover).

        Высота фото может не совпадать с пропорциями кадра — тогда лишнее
        обрезается по центру, а картинка не растягивается.
        """
        sw, sh = float(surf.get_width()), float(surf.get_height())
        if sw <= 0 or sh <= 0:
            return
        k = max(w / sw, h / sh)
        cr.translate(x + (w - sw * k) / 2.0, y + (h - sh * k) / 2.0)
        cr.scale(k, k)
        cr.set_source_surface(surf, 0.0, 0.0)
        cr.get_source().set_filter(cairo.FILTER_GOOD)
        cr.paint()

    def _thumb_surface(self, path: str, w: float, h: float):
        """Кадр карточки: во время фоновой подгрузки диск не ждём."""
        if getattr(self, "_prefetch_pending", False):
            return self.imgstore.peek_file(path, w, h)
        return self.imgstore.get_file(path, w, h)

    def _single_surface(self, rid: str, w: float, h: float):
        if getattr(self, "_prefetch_pending", False):
            return self.imgstore.peek(rid, w, h)
        return self.imgstore.get(rid, w, h)

    def _draw_thumb(self, cr, thumb: dict, x: float, y: float) -> None:
        w, h = thumb["w"], thumb["h"]
        frames = thumb.get("frames") or []
        if frames:
            widths = frame_widths(w, frames)
            fx = x
            for i, ((path, _ar), fw) in enumerate(zip(frames, widths)):
                surf = self._thumb_surface(path, fw, h)
                rounded_rect(cr, fx, y, fw, h, 7.0)
                cr.save()
                cr.clip()
                if surf is not None:
                    cr.save()
                    self._paint_cover(cr, surf, fx, y, fw, h)
                    cr.restore()
                else:
                    set_color(cr, CONSOLE_BG, 0.92)
                    cr.paint()
                # Кадры подписаны по шагам броска: 1 — откуда, 2 — лупа, 3 — куда.
                self._draw_frame_caption(
                    cr, FRAME_CAPTION_FROM if i == 0 else FRAME_CAPTION_TO,
                    fx, y, fw)
                cr.restore()
                rounded_rect(cr, fx + 0.5, y + 0.5, fw - 1.0, h - 1.0, 7.0)
                set_color(cr, PANEL_BORDER, 0.85)
                cr.set_line_width(1.0)
                cr.stroke()
                if i == 0 and thumb.get("aim"):
                    self._draw_aim_zoom(cr, path, fx, y, fw, h,
                                        thumb.get("aim_point"))
                fx += fw
            return
        surf = self._single_surface(thumb["rid"], w, h)
        rounded_rect(cr, x, y, w, h, 7.0)
        cr.save()
        cr.clip()
        if surf is not None:
            cr.save()
            self._paint_cover(cr, surf, x, y, w, h)
            cr.restore()
        else:
            set_color(cr, CONSOLE_BG, 0.92)
            cr.paint()
        # Одиночный кадр: community — стоп-кадр видео, «aim» — вид с прицелом,
        # остальное (обложка-склейка справочника) — сразу «откуда → куда».
        if thumb.get("community"):
            cap = FRAME_CAPTION_VIDEO
        elif thumb.get("kind") == "aim":
            cap = FRAME_CAPTION_AIM_VIEW
        else:
            cap = FRAME_CAPTION_BOTH
        self._draw_frame_caption(cr, cap, x, y, w)
        cr.restore()
        rounded_rect(cr, x + 0.5, y + 0.5, w - 1.0, h - 1.0, 7.0)
        set_color(cr, PANEL_BORDER, 0.85)
        cr.set_line_width(1.0)
        cr.stroke()

    def _draw_aim_zoom(self, cr, path: str, fx: float, fy: float,
                       fw: float, fh: float, point=None,
                       blocking: bool = False) -> None:
        """Лупа «2 · куда целиться»: прицел кадра крупным планом в его углу.

        Сайты-справочники показывают прицел отдельным шагом; здесь он врезан
        в кадр «откуда кидать» — видно и откуда стоишь, и во что целишься.

        Полный кадр для лупы весит в разы больше превью, поэтому в карточке он
        не декодируется в момент отрисовки: пока фон его не загрузил, врезка
        просто не рисуется (появится на следующем кадре). blocking=True — для
        крупного кадра, который открыли явным нажатием.
        """
        size = min(fw, fh) * 0.46
        if size < 44.0:
            # Меньшая врезка только мешает: на узкой карточке лупу не рисуем.
            return
        surf = self.imgstore.peek_full(path)
        if surf is None:
            if not blocking:
                return
            surf = self.imgstore.get_full(path)
        if surf is None:
            return
        nat = self.imgstore.natural_size(path) or (
            surf.get_width(), surf.get_height())
        bx, by, bw, _bh = ncfg.aim_zoom_box(nat, point=point)
        zx = fx + fw - size - 5.0
        zy = fy + fh - size - 5.0
        k = size / bw
        cr.save()
        rounded_rect(cr, zx, zy, size, size, 6.0)
        cr.clip()
        set_color(cr, CONSOLE_BG, 0.95)
        cr.paint()
        cr.translate(zx - bx * k, zy - by * k)
        cr.scale(k, k)
        cr.set_source_surface(surf, 0.0, 0.0)
        cr.get_source().set_filter(cairo.FILTER_GOOD)
        cr.paint()
        cr.restore()
        # Прицел: крест с тёмной обводкой, чтобы читался на любом фоне.
        cx, cy = zx + size / 2.0, zy + size / 2.0
        arm = max(5.0, size * 0.13)
        for col, lw in (("#0c0810", 3.4), (ACCENT, 1.4)):
            cr.set_line_width(lw)
            set_color(cr, col, 0.92)
            cr.move_to(cx - arm, cy)
            cr.line_to(cx + arm, cy)
            cr.move_to(cx, cy - arm)
            cr.line_to(cx, cy + arm)
            cr.stroke()
        rounded_rect(cr, zx + 0.5, zy + 0.5, size - 1.0, size - 1.0, 6.0)
        set_color(cr, ACCENT, 0.8)
        cr.set_line_width(1.2)
        cr.stroke()
        cr.save()
        rounded_rect(cr, zx, zy, size, size, 6.0)
        cr.clip()
        self._draw_frame_caption(cr, FRAME_CAPTION_AIM, zx, zy, size)
        cr.restore()

    def _radar_surface(self, path: str, w: float, h: float, blocking: bool = True):
        """Радар, уменьшенный до размера схемы: не держим в памяти 1024×1024.

        blocking=False — только кэш: пока фон декодирует схему, первый кадр
        рисуется без неё (появится через десятки миллисекунд).
        """
        key = f"{path}:{int(w)}x{int(h)}"
        surf = self._radar_cache.get(key)
        if surf is not None:
            self._radar_cache.move_to_end(key)
            return surf
        if not blocking:
            return None
        try:
            tw, th = max(1, int(round(w))), max(1, int(round(h)))
            pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), tw, th, False)
            surf = Gdk.cairo_surface_create_from_pixbuf(pix, 0, None)
        except Exception:  # noqa: BLE001
            return None
        self._radar_cache[key] = surf
        while len(self._radar_cache) > 24:
            self._radar_cache.popitem(last=False)
        return surf

    def _draw_minimap(self, cr, lineup: dict, x: float, y: float, size: float) -> None:
        """Радар карты с точкой старта, целью и линией броска (0…1000 → пиксели)."""
        pts = mmap.points(lineup)
        if pts is None:
            return
        info = mmap.radar_for(str(lineup.get("map") or ""), pts["level"])
        if info is None:
            return
        bx, by, bw, bh = mmap.fit_box(int(info["width"]), int(info["height"]), size)
        box = (x + bx, y + by, bw, bh)
        surf = self._radar_surface(str(info["path"]), bw, bh,
                                   blocking=not getattr(self, "_prefetch_pending", False))
        if surf is None:
            return

        # Радар со скруглением и лёгким затемнением, чтобы точки читались.
        cr.save()
        rounded_rect(cr, box[0], box[1], bw, bh, 7.0)
        cr.clip()
        cr.set_source_surface(surf, box[0], box[1])
        cr.get_source().set_filter(cairo.FILTER_GOOD)
        cr.paint()
        cr.restore()
        rounded_rect(cr, box[0], box[1], bw, bh, 7.0)
        cr.set_source_rgba(0.05, 0.03, 0.07, 0.10)
        cr.fill_preserve()
        set_color(cr, PANEL_BORDER, 0.9)
        cr.set_line_width(1.0)
        cr.stroke()

        src = mmap.to_pixels(pts["from"], box) if pts["from"] else None
        dst = mmap.to_pixels(pts["to"], box) if pts["to"] else None
        if src and dst:
            set_color(cr, "#0c0810", 0.65)
            cr.set_line_width(5.0)
            cr.move_to(*src)
            cr.line_to(*dst)
            cr.stroke()
            set_color(cr, ACCENT, 0.95)
            cr.set_line_width(2.0)
            cr.move_to(*src)
            cr.line_to(*dst)
            cr.stroke()
            # Маленькая стрелка у цели.
            ang = math.atan2(dst[1] - src[1], dst[0] - src[0])
            tip = (dst[0] - math.cos(ang) * 7.0, dst[1] - math.sin(ang) * 7.0)
            for side in (-0.55, 0.55):
                a2 = ang + math.pi + side
                cr.move_to(*tip)
                cr.line_to(tip[0] + math.cos(a2) * 7.0, tip[1] + math.sin(a2) * 7.0)
            cr.stroke()
        for b in pts["bounces"]:
            px, py = mmap.to_pixels(b, box)
            set_color(cr, "#ffbe6b", 0.95)
            cr.arc(px, py, 2.6, 0, 2 * math.pi)
            cr.fill()
        if src:
            set_color(cr, "#0c0810", 0.85)
            cr.arc(src[0], src[1], 6.5, 0, 2 * math.pi)
            cr.fill()
            set_color(cr, "#7ee0ff", 1.0)
            cr.arc(src[0], src[1], 4.4, 0, 2 * math.pi)
            cr.fill()
        if dst:
            set_color(cr, "#0c0810", 0.85)
            cr.arc(dst[0], dst[1], 7.0, 0, 2 * math.pi)
            cr.fill()
            set_color(cr, ACCENT, 0.95)
            cr.set_line_width(2.4)
            cr.arc(dst[0], dst[1], 4.6, 0, 2 * math.pi)
            cr.stroke()

        label = "НИЗ" if int(pts["level"]) > 1 else "2D"
        lay = self._tag_cache.get(f"mm:{label}")
        if lay is None:
            lay = self._layout(label, FONT_TAG)
            self._tag_cache[f"mm:{label}"] = lay
        tw, th = self._pixel_size(lay)
        rounded_rect(cr, box[0] + 5.0, box[1] + 5.0, tw + 10.0, th + 4.0, 4.0)
        set_color(cr, "#0c0810", 0.74)
        cr.fill()
        self._draw_layout(cr, lay, box[0] + 10.0, box[1] + 7.0, "#ffe6f3")

    def _draw_frame_caption(self, cr, variants, x: float, y: float,
                            w: float, font: str = FONT_TAG) -> float:
        """Тёмная полоса-подпись во всю ширину кадра — как шаг на примерах.

        Возвращает высоту полосы. Берём самый длинный вариант подписи, который
        влезает по ширине, иначе режем полный по краю кадра.
        """
        if w < 24.0:
            return 0.0
        lay = None
        th = 0.0
        for txt in variants:
            cand = self._layout(txt, font)
            tw, cth = self._pixel_size(cand)
            lay, th = cand, cth
            if tw + 14.0 <= w:
                break
        band = th + 9.0
        cr.save()
        cr.rectangle(x, y, w, band + 1.0)
        cr.clip()
        # Тёмная полоса как на кадрах справочников: почти чёрная, без оттенка.
        set_color(cr, "#17171b", 0.88)
        cr.paint()
        set_color(cr, ACCENT, 0.92)
        cr.rectangle(x, y, w, 2.0)
        cr.fill()
        self._draw_layout(cr, lay, x + 7.0, y + 4.5, "#ffeaf5")
        cr.restore()
        return band

    # -------------------------------------------------------------- signals
    def _check_updates_async(self) -> bool:
        """Один фоновый вопрос «есть ли новая версия» — окно не блокирует."""
        cfg = self.cfg.get("updater") or {}

        def worker() -> None:
            try:
                if not cfg.get("auto_check", True):
                    return
                chk = updater.check_for_update(
                    cfg.get("manifest_url") or ncfg.DEFAULT_MANIFEST_URL,
                    channel=cfg.get("channel") or "stable",
                    public_key=cfg.get("public_key") or ncfg.DEFAULT_PUBLIC_KEY)
                if chk.get("available"):
                    GLib.idle_add(self._set_update_available, str(chk.get("latest") or ""))
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=worker, daemon=True, name="nade-update-check").start()
        return False

    def _set_update_available(self, ver: str) -> bool:
        self.update_available = ver
        if self.visible:
            self.invalidate()
        return False

    def _quit(self, *_args) -> bool:
        self._cleanup()
        Gtk.main_quit()
        return False

    def _quit_command(self, arg) -> dict:
        """Выход из оверлея: «quit» — сразу, «quit» с arg=ask — по второму клику.

        Кнопка «Выгрузить оверлей» в панели «?» сначала взводит подтверждение,
        чтобы случайный клик не убил оверлей.
        """
        ask = str(arg or "").strip().lower() in ("ask", "confirm")
        if ask and not self._quit_armed:
            self._quit_armed = True
            GLib.timeout_add(5000, self._disarm_quit)
            if self.visible:
                self.invalidate()
            return self.status()
        self._quit_armed = False
        # Отвечаем запросившему (IPC) уже после выхода из главного цикла.
        GLib.timeout_add(80, self._quit)
        return self.status()

    def _disarm_quit(self) -> bool:
        if self._quit_armed:
            self._quit_armed = False
            if self.visible:
                self.invalidate()
        return False

    def _reload(self, *_args) -> bool:
        try:
            self.handle_command({"cmd": "reload"})
        except Exception as e:  # noqa: BLE001
            log(f"reload error: {e!r}")
        return True

    def _toggle_signal(self, *_args) -> bool:
        try:
            self.handle_command({"cmd": "toggle"})
        except Exception as e:  # noqa: BLE001
            log(f"toggle signal error: {e!r}")
        return True

    def _cleanup(self) -> None:
        try:
            if self.srv is not None:
                if self.watch_id is not None:
                    GLib.source_remove(self.watch_id)
                    self.watch_id = None
                self.srv.close()
                self.srv = None
        except Exception:  # noqa: BLE001
            pass
        try:
            os.unlink(SOCK_PATH)
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001
            pass

    def run(self) -> int:
        # Проверяем, что сокет не занят другим экземпляром.
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        probe.settimeout(0.3)
        try:
            probe.connect(SOCK_PATH)
            probe.close()
            log("Другой экземпляр оверлея уже слушает сокет — выходим.")
            return 2
        except Exception:  # noqa: BLE001
            probe.close()

        self._start_server()
        if os.environ.get("NADE_SHEET_NO_AUTOCHECK") != "1":
            GLib.timeout_add_seconds(4, self._check_updates_async)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, self._quit)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self._quit)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGHUP, self._reload)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self._toggle_signal)

        self.ensure_rebuilt()
        if self.visible:
            self.win.show_all()
            GLib.idle_add(self._after_show)
        log(f"socket={SOCK_PATH} data={DATA_PATH} lineups={self.total}")
        Gtk.main()
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="CS2 Nade Sheet overlay")
    ap.add_argument("--hidden", action="store_true", help="запустить скрытым")
    ap.add_argument("--monitor", type=int, default=None, help="индекс монитора GDK")
    ap.add_argument("--no-images", action="store_true",
                    help="запустить без фото-подсказок")
    ap.add_argument("--version", action="version",
                    version=f"CS2 Nade Sheet {ncfg.APP_VERSION}")
    args = ap.parse_args()
    # Если оверлей уже запущен — не создаём второй экземпляр, а просто
    # показываем его (или проверяем доступность при --hidden).
    existing = ncfg.overlay_request({"cmd": "ping" if args.hidden else "show"}, timeout=0.5)
    if existing.get("ok"):
        log("Оверлей уже запущен — команда отправлена существующему экземпляру.")
        return 0
    ov = NadeOverlay(hidden=args.hidden, monitor_index=args.monitor,
                     images=not args.no_images)
    return ov.run()


if __name__ == "__main__":
    raise SystemExit(main())
