# CS2 Nade Sheet — единая конфигурация для Linux/Windows и приложения-Студии.
from __future__ import annotations

import copy
import html as htmlmod
import io
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path


def _base_dir() -> Path:
    env = os.environ.get("NADE_SHEET_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parent


BASE_DIR = _base_dir()
DATA_DIR = Path(os.environ.get("NADE_SHEET_DATA_DIR") or (BASE_DIR / "data"))
IMG_DIR = Path(os.environ.get("NADE_SHEET_IMG") or (DATA_DIR / "img"))
DATA_PATH = Path(os.environ.get("NADE_SHEET_DATA") or (DATA_DIR / "lineups.json"))
FAV_PATH = Path(os.environ.get("NADE_SHEET_FAV") or (DATA_DIR / "favorites.json"))
CONFIG_PATH = Path(os.environ.get("NADE_SHEET_CONFIG") or (DATA_DIR / "config.json"))
CUSTOM_PATH = Path(os.environ.get("NADE_SHEET_CUSTOM") or (DATA_DIR / "custom_lineups.json"))
VERSION_PATH = BASE_DIR / "VERSION"
APP_NAME = "CS2 Nade Sheet"
APP_ID = "cs2-nade-sheet"

TYPE_ORDER = ["smoke", "flash", "molotov", "he"]
# Источники базы в подзаголовке шапки: csnades.gg и справочники, с которых
# раскидки забраны в 2.15.0.
SOURCES_LABEL = "csnades.gg · cs2util · раскидки-гранат.рф"

TYPE_LABEL = {"smoke": "Дым", "flash": "Флеш", "molotov": "Молотов", "he": "ХЕ"}
TYPE_BADGE = {"smoke": "ДЫМ", "flash": "ФЛЕШ", "molotov": "МОЛОТОВ", "he": "ХЕ"}
SIDE_LABEL = {"t": "T", "ct": "CT", "any": "T/CT"}
SIDE_VALUES = ["t", "ct", "any"]

# Действия оверлея, для которых можно переназначить клавиши.
ACTIONS = [
    {"id": "toggle", "group": "Основное", "label": "Показать / скрыть оверлей",
     "default": "Super+F1", "cmd": "toggle",
     "hint": "Скрывает или показывает панель поверх игры"},
    {"id": "toggle_help", "group": "Основное", "label": "Показать / скрыть помощь (все бинды)",
     "default": "Super+Shift+F1", "cmd": "toggle-help",
     "hint": "Окно со списком всех горячих клавиш и кнопок"},
    {"id": "open_studio", "group": "Основное", "label": "Открыть конструктор (Студию)",
     "default": "Super+Shift+F2", "cmd": "studio",
     "hint": "Редактор биндов, внешнего вида и своих раскидок"},
    {"id": "next_map", "group": "Навигация", "label": "Следующая карта",
     "default": "Super+F2", "cmd": "next-map", "hint": "Листать карты по кругу"},
    {"id": "prev_map", "group": "Навигация", "label": "Предыдущая карта",
     "default": "Super+F3", "cmd": "prev-map", "hint": "Листать карты назад"},
    {"id": "next_type", "group": "Навигация", "label": "Следующий тип гранаты",
     "default": "Super+F4", "cmd": "next-type", "hint": "Все → Дым → Флеш → Молотов → ХЕ"},
    {"id": "prev_type", "group": "Навигация", "label": "Предыдущий тип гранаты",
     "default": "Super+Shift+F4", "cmd": "prev-type", "hint": "Тип гранаты назад"},
    {"id": "prev_page", "group": "Навигация", "label": "Предыдущая страница",
     "default": "Super+F5", "cmd": "prev-page", "hint": "Листать карточки назад"},
    {"id": "next_page", "group": "Навигация", "label": "Следующая страница",
     "default": "Super+F6", "cmd": "next-page", "hint": "Листать карточки вперёд"},
    {"id": "next_side", "group": "Навигация", "label": "Сторона: Все → T → CT",
     "default": "Super+F7", "cmd": "next-side", "hint": "Фильтр по стороне"},
    {"id": "toggle_search", "group": "Поиск и избранное", "label": "Поиск по словам (ввод / выход)",
     "default": "Super+F11", "cmd": "toggle-search",
     "hint": "Пока идёт ввод, клавиатура у оверлея; Enter/Esc возвращают её игре"},
    {"id": "toggle_fav_only", "group": "Поиск и избранное", "label": "Только избранные на карте",
     "default": "Super+F12", "cmd": "toggle-fav-only",
     "hint": "Звёздочка ☆/★ на карточке добавляет раскидку в избранное"},
    {"id": "toggle_images", "group": "Оформление и сервис", "label": "Фото-подсказки вкл / выкл",
     "default": "Super+F9", "cmd": "toggle-images",
     "hint": "Текстовый компактный режим без картинок"},
    {"id": "toggle_video", "group": "Оформление и сервис",
     "label": "Карточки с превью видео вкл / выкл",
     "default": "Super+Shift+F9", "cmd": "toggle-video",
     "hint": "Вкл — показывать community-карточки с кадром из видео; выкл — только «откуда → куда»"},
    {"id": "toggle_setpos", "group": "Оформление и сервис",
     "label": "setpos на карточках вкл / выкл",
     "default": "Super+Shift+F8", "cmd": "toggle-setpos",
     "hint": "Выкл — строка setpos скрыта, а карточки без фото убираются; "
             "ЛКМ по строке setpos — скопировать команду"},
    {"id": "copy_setpos", "group": "Поиск и избранное",
     "label": "Скопировать setpos раскидки",
     "default": "Super+Shift+C", "cmd": "copy-setpos",
     "hint": "Копирует setpos открытой крупной раскидки или первой карточки "
             "страницы (та же команда — ЛКМ по строке setpos)"},
    {"id": "toggle_focus", "group": "Оформление и сервис",
     "label": "Только карточки (скрыть шапку и подвал)",
     "default": "Super+Shift+F10", "cmd": "toggle-focus",
     "hint": "Вкл — на экране остаются только подсказки; выкл — карта, тип, сторона, поиск и кнопки"},
    {"id": "toggle_mouse", "group": "Оформление и сервис", "label": "Режим мыши вкл / выкл",
     "default": "Super+F10", "cmd": "toggle-mouse",
     "hint": "Вкл — вся панель ловит мышь и колесо; выкл — только кнопки"},
    {"id": "reload", "group": "Оформление и сервис", "label": "Обновить базу, картинки, конфиг",
     "default": "Super+F8", "cmd": "reload",
     "hint": "Перечитать lineups.json, свои раскидки и настройки"},
]
ACTION_BY_ID = {a["id"]: a for a in ACTIONS}
DEFAULT_BINDS = {a["id"]: a["default"] for a in ACTIONS}

DEFAULT_THEME = {
    "accent": "#ff85a2",
    "bg": "#150e17",
    "panel_border": "#5a3c53",
    "text": "#fce8f2",
    "muted": "#b89aa8",
    "dim": "#8f7488",
    "card_bg": "#1d141f",
    "card_border": "#3d2b3a",
    "console_bg": "#0c0810",
    "chip_bg": "#2b1e29",
    "chip_border": "#4a3545",
    "warn": "#f9e2af",
}

DEFAULT_LAYOUT = {
    "panel_width": 720,
    # 0 — авто (по высоте монитора); иначе высота панели в px.
    "panel_height": 0,
    # Ширину панели задали вручную (уголок «наискосок» или Студия): тогда
    # панель не расширяется сама под крупную карточку.
    "panel_manual": False,
    # «Только карточки»: без шапки и подвала, одни подсказки.
    "focus_mode": False,
    "margin": 16,
    "opacity": 0.88,
    "font_scale": 1.0,
    "card_gap": 10,
    "thumb_width": 432,
    # Высота фото-подсказки (и карточки) в px. 0 — авто: по ширине фото
    # (9:16, а для пары кадров — по их пропорциям). Если задать вручную,
    # фото заполняет рамку с обрезкой краёв, без искажений.
    "thumb_height": 0,
    "show_images": True,
    "show_minimap": True,
    # Скрывать карточки, у которых есть только кадр из видео (community), без
    # пары «откуда кидать / куда целиться / куда прилетит».
    "hide_video_cards": False,
    # Скрыть строку setpos на карточках (ЛКМ по строке — скопировать). Карточки,
    # где кроме setpos нет ни фото, ни своей заметки, при этом не показываются.
    "hide_setpos": False,
    "side": "right",
    "monitor": -1,
    # Куда пользователь перетащил панель кнопкой «✥» (логические px от левого
    # верхнего угла монитора). -1 — автоматически: у края с отступом.
    "pos_x": -1,
    "pos_y": -1,
}

DEFAULT_TEXTS = {
    "title": "CS2 · ШПАРГАЛКА ПО РАСКИДКАМ",
    "footer_hint": "",
}

GITHUB_REPO = "justkysdude/cs2-nade-sheet"
DEFAULT_MANIFEST_URL = (
    f"https://github.com/{GITHUB_REPO}/releases/latest/download/update-manifest.json")
# Публичный Ed25519-ключ релизов (тот же, что в nade_sheet_public_key.txt).
DEFAULT_PUBLIC_KEY = "6e443eef3ac002dd6e2dd8a0edbfb067f7e18a6abf1acd7734de51b8f2f4e24e"

DEFAULT_UPDATER = {
    "manifest_url": DEFAULT_MANIFEST_URL,
    "auto_check": True,
    "channel": "stable",
    "public_key": DEFAULT_PUBLIC_KEY,
}

# Настройки самой Studio (язык интерфейса, тема, поведение при запуске).
DEFAULT_STUDIO = {
    "lang": "ru",
    "theme": "dark",
    "start_tab": "binds",
    "open_browser": True,
    # Пусто — копии кладутся рядом с приложением; можно указать свою папку.
    "backup_dir": "",
    # Перед обновлением старая папка приложения сохраняется целиком:
    # update_backup выключает это совсем, update_backup_mode выбирает место
    # ("nearby" — рядом с приложением, "custom" — backup_dir, "ask" — спросить).
    "update_backup": True,
    "update_backup_mode": "nearby",
}

BACKUP_MODES = ("nearby", "custom", "ask")

DEFAULT_CONFIG = {
    "version": 2,
    "keybinds": DEFAULT_BINDS,
    "theme": DEFAULT_THEME,
    "layout": DEFAULT_LAYOUT,
    "texts": DEFAULT_TEXTS,
    "updater": DEFAULT_UPDATER,
    "studio": DEFAULT_STUDIO,
}


def is_dev_machine() -> bool:
    """Машина разработчика: только там Studio показывает блок публикации релизов."""
    env = os.environ.get("NADE_SHEET_DEV", "").strip()
    if env == "1":
        return True
    if env == "0":
        return False
    if os.name == "nt":
        return False
    try:
        return Path.home().name == "pisya_popa123"
    except Exception:  # noqa: BLE001
        return False


def read_version() -> str:
    env = os.environ.get("NADE_SHEET_VERSION")
    if env:
        return env.strip()
    try:
        v = VERSION_PATH.read_text(encoding="utf-8").strip()
        if v:
            return v
    except OSError:
        pass
    return "0.0.0"


APP_VERSION = read_version()

# ---- Человеческие подсказки к раскидкам (общие для Linux/Windows/Studio) ----
TECH_ACTION = {
    "left": "нажми ЛКМ",
    "right": "нажми ПКМ",
    "both": "нажми ЛКМ+ПКМ",
    "left_jump": "прыгни и нажми ЛКМ",
    "right_jump": "прыгни и нажми ПКМ",
    "both_jump": "прыгни и нажми ЛКМ+ПКМ",
    "jump": "прыгни",
}
MOVE_HOW = {
    "stationary": "с места",
    "crouched_stationary": "из приседа",
    "walking": "на ходу",
    "crouched_walking": "на ходу в приседе",
    "running": "на бегу",
}
def lineup_throw(r: dict) -> str:
    """«Стоя на месте: прыгни и нажми ЛКМ» — без английских терминов."""
    move = MOVE_HOW.get(str(r.get("movement") or ""), "")
    act = TECH_ACTION.get(str(r.get("technique") or ""), "")
    if move and act:
        return f"{move}: {act}"
    return move or act


def lineup_guide(r: dict) -> list[str]:
    """Короткая подсказка только про бросок: движение + кнопка/прыжок.

    Куда встать и куда кидать уже видно в заголовке карточки и на фото,
    поэтому дублировать это текстом не нужно.
    """
    throw = lineup_throw(r)
    if not throw:
        return []
    return [throw[:1].upper() + throw[1:] + "."]


def lineup_guide_text(r: dict, numbered: bool = False) -> str:
    steps = lineup_guide(r)
    if numbered:
        return "\n".join(f"{i}. {t}" for i, t in enumerate(steps, 1))
    return "\n".join(steps)


def lineup_note(r: dict) -> str:
    """Описание автора, очищенное от мусора вроде «$undefined»."""
    desc = " ".join(str(r.get("description") or "").split())
    if desc.lower() in ("", "$undefined", "undefined", "null", "none", "-"):
        return ""
    if len(desc) < 4:
        return ""
    return desc


def lineup_console(r: dict | None) -> str:
    """Консольная строка раскидки (setpos …; setang …) или пустая строка."""
    if not r:
        return ""
    txt = " ".join(str(r.get("console") or "").split())
    return txt if txt.lower().startswith("setpos") else ""


def lineup_is_setpos_only(r: dict, has_photo: bool) -> bool:
    """Карточка без фото, у которой остаётся только setpos.

    У справочников (cs2util и др.) раскидки без картинки — это заголовок,
    автоподсказка о броске и строка setpos. Если setpos скрыт, такая карточка
    ничего не показывает, поэтому её не выводим. Свои раскидки не трогаем.
    """
    if has_photo or r.get("custom"):
        return False
    return bool(lineup_console(r))


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def valid_color(v, fallback: str) -> str:
    s = str(v or "").strip()
    return s if _HEX_RE.match(s) else fallback


def clamp(v, lo, hi, fallback):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return fallback
    return max(lo, min(hi, x))


def normalize_config(cfg: dict) -> dict:
    c = _deep_merge(DEFAULT_CONFIG, cfg if isinstance(cfg, dict) else {})
    # keybinds
    kb = {}
    for a in ACTIONS:
        val = normalize_binding(c.get("keybinds", {}).get(a["id"], a["default"]))
        if not val:
            val = a["default"]
        kb[a["id"]] = val
    c["keybinds"] = kb
    # theme
    th = c.get("theme") or {}
    th2 = {}
    for k, dv in DEFAULT_THEME.items():
        th2[k] = valid_color(th.get(k), dv)
    c["theme"] = th2
    # layout
    lay = dict(c.get("layout") or {})
    # 2.10.1: ширина фото-подсказки по умолчанию выросла 296 → 432 px.
    # Конфиги, где осталось старое значение по умолчанию, переводим на новое;
    # собственные значения пользователя (кроме 296) не трогаем.
    if int(c.get("version") or 1) < 2 and lay.get("thumb_width") in (None, 296):
        lay["thumb_width"] = 432
    c["layout"] = {
        "panel_width": int(clamp(lay.get("panel_width"), 420, 1600, 720)),
        # Высота панели в px (0 — авто: по высоте монитора с отступами).
        # Тянешь угол «наискосок» в оверлее — сохраняется сюда.
        "panel_height": int(clamp(lay.get("panel_height"), 0, 2400, 0)),
        "panel_manual": bool(lay.get("panel_manual", False)),
        # «Только карточки»: спрятать шапку (карта/тип/сторона/поиск) и
        # подвал — на экране остаются лишь сами подсказки.
        "focus_mode": bool(lay.get("focus_mode", False)),
        "margin": int(clamp(lay.get("margin"), 0, 120, 16)),
        "opacity": round(clamp(lay.get("opacity"), 0.35, 1.0, 0.88), 2),
        "font_scale": round(clamp(lay.get("font_scale"), 0.75, 1.5, 1.0), 2),
        "card_gap": int(clamp(lay.get("card_gap"), 4, 24, 10)),
        # До 1400 px: дальше обычных 460 — режим крупной карточки (фото во всю
        # ширину, текст под ним, одна на экране).
        "thumb_width": int(clamp(lay.get("thumb_width"), 180, 1400, 432)),
        # 0 — авто (9:16 по ширине), иначе фиксированная высота фото в px.
        "thumb_height": int(clamp(lay.get("thumb_height"), 0, 1000, 0)),
        "show_images": bool(lay.get("show_images", True)),
        "show_minimap": bool(lay.get("show_minimap", True)),
        "hide_video_cards": bool(lay.get("hide_video_cards", False)),
        "hide_setpos": bool(lay.get("hide_setpos", False)),
        "side": "left" if str(lay.get("side") or "right").strip().lower() == "left" else "right",
        "monitor": int(clamp(lay.get("monitor"), -1, 7, -1)),
        "pos_x": int(clamp(lay.get("pos_x"), -1, 20000, -1)),
        "pos_y": int(clamp(lay.get("pos_y"), -1, 20000, -1)),
    }
    # texts
    tx = c.get("texts") or {}
    c["texts"] = {
        "title": str(tx.get("title") or DEFAULT_TEXTS["title"])[:120],
        "footer_hint": str(tx.get("footer_hint") or "")[:120],
    }
    # updater
    up = c.get("updater") or {}
    c["updater"] = {
        "manifest_url": str(up.get("manifest_url") or DEFAULT_MANIFEST_URL).strip()[:500]
                        or DEFAULT_MANIFEST_URL,
        "auto_check": bool(up.get("auto_check", True)),
        "channel": str(up.get("channel") or "stable").strip()[:40] or "stable",
        "public_key": str(up.get("public_key") or DEFAULT_PUBLIC_KEY).strip()[:200]
                      or DEFAULT_PUBLIC_KEY,
    }
    # studio
    st = c.get("studio") or {}
    lang = str(st.get("lang") or DEFAULT_STUDIO["lang"]).strip().lower()
    theme = str(st.get("theme") or DEFAULT_STUDIO["theme"]).strip().lower()
    start_tab = str(st.get("start_tab") or DEFAULT_STUDIO["start_tab"]).strip().lower()
    c["studio"] = {
        "lang": "en" if lang == "en" else "ru",
        "theme": theme if theme in ("dark", "light") else "dark",
        "start_tab": start_tab if start_tab in (
            "binds", "look", "custom", "profile", "updates", "settings", "help") else "binds",
        "open_browser": bool(st.get("open_browser", True)),
        "backup_dir": str(st.get("backup_dir") or "").strip()[:400],
        "update_backup": bool(st.get("update_backup", True)),
        "update_backup_mode": (str(st.get("update_backup_mode") or "nearby").strip().lower()
                               if str(st.get("update_backup_mode") or "nearby").strip().lower() in BACKUP_MODES
                               else "nearby"),
    }
    # Старые конфиги (<=2.1.x) содержали блок авторежима GSI — убираем его,
    # чтобы в файле не оставалось мёртвых настроек и токена.
    c.pop("gsi", None)
    c["version"] = 2
    return c


def show_fatal_error(title: str, text: str) -> None:
    """Показать ошибку запуска там, где нет консоли (Windows .exe/pythonw)."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(text)[:4000], str(title)[:120], 0x10)
    except Exception:  # noqa: BLE001
        pass


def load_config() -> dict:
    raw = {}
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = {}
    except Exception:
        # Битый JSON не должен молча стирать настройки: сохраняем копию рядом.
        try:
            bad = CONFIG_PATH.with_name(
                CONFIG_PATH.name + ".bad-" + time.strftime("%Y%m%d-%H%M%S"))
            shutil.copy2(CONFIG_PATH, bad)
        except Exception:  # noqa: BLE001
            pass
        raw = {}
    return normalize_config(raw)


def save_config(cfg: dict) -> dict:
    cfg = normalize_config(cfg)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(CONFIG_PATH.suffix + ".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)
    return cfg


# -------------------------------------------------------------- keybindings
_MOD_ORDER = ["Super", "Ctrl", "Alt", "Shift"]
_MOD_ALIASES = {
    "super": "Super", "mod4": "Super", "mod": "Super", "win": "Super", "windows": "Super",
    "cmd": "Super", "meta": "Super", "$mod": "Super",
    "ctrl": "Ctrl", "control": "Ctrl", "ctl": "Ctrl",
    "alt": "Alt", "mod1": "Alt", "option": "Alt",
    "shift": "Shift",
}
# Кнопки мыши: одно имя в конфиге, Studio, Sway и Windows-оверлее.
# Mouse4/Mouse5 — боковые кнопки (как в играх), WheelUp/WheelDown — колесо.
_MOUSE_ALIASES = {
    "mouseleft": "MouseLeft", "lmb": "MouseLeft", "mouse1": "MouseLeft",
    "btn1": "MouseLeft", "button1": "MouseLeft",
    "mousemiddle": "MouseMiddle", "mmb": "MouseMiddle", "mouse2": "MouseMiddle",
    "btn2": "MouseMiddle", "button2": "MouseMiddle",
    "mouseright": "MouseRight", "rmb": "MouseRight", "mouse3": "MouseRight",
    "btn3": "MouseRight", "button3": "MouseRight",
    "mouse4": "Mouse4", "xbutton1": "Mouse4", "mouseback": "Mouse4",
    "btn8": "Mouse4", "button8": "Mouse4",
    "mouse5": "Mouse5", "xbutton2": "Mouse5", "mouseforward": "Mouse5",
    "btn9": "Mouse5", "button9": "Mouse5",
    "wheelup": "WheelUp", "scrollup": "WheelUp", "button4": "WheelUp",
    "wheeldown": "WheelDown", "scrolldown": "WheelDown", "button5": "WheelDown",
}
MOUSE_KEYS = ("MouseLeft", "MouseRight", "MouseMiddle", "Mouse4", "Mouse5",
              "WheelUp", "WheelDown")
# Как та же кнопка называется в Sway (номера кнопок X11).
MOUSE_SWAY = {
    "MouseLeft": "button1", "MouseMiddle": "button2", "MouseRight": "button3",
    "WheelUp": "button4", "WheelDown": "button5", "Mouse4": "button8", "Mouse5": "button9",
}
# Короткие подписи для оверлея: «Win+ЛКМ», «M4» и т. п.
MOUSE_LABEL = {
    "MouseLeft": "ЛКМ", "MouseRight": "ПКМ", "MouseMiddle": "СКМ",
    "Mouse4": "M4", "Mouse5": "M5", "WheelUp": "Колесо↑", "WheelDown": "Колесо↓",
}

# Имена клавиш: те же, что понимают и Sway (xkb keysym), и оверлей в Windows.
# Одно имя на клавишу — иначе «KP_1» из Студии превращался бы в «Kp_1» и
# переставал срабатывать.
_KEY_ALIASES = {
    "escape": "Escape", "esc": "Escape", "return": "Return", "enter": "Return",
    "space": "Space", "tab": "Tab", "backspace": "BackSpace", "delete": "Delete",
    "insert": "Insert", "home": "Home", "end": "End", "page_up": "Page_Up",
    "page_down": "Page_Down", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "prior": "Page_Up", "next": "Page_Down",
    "print": "Print", "printscreen": "Print", "print_screen": "Print", "sysrq": "Print",
    "pause": "Pause", "break": "Pause", "menu": "Menu", "apps": "Menu", "contextmenu": "Menu",
    "numlock": "Num_Lock", "num_lock": "Num_Lock",
    "capslock": "Caps_Lock", "caps_lock": "Caps_Lock",
    "scrolllock": "Scroll_Lock", "scroll_lock": "Scroll_Lock",
    "minus": "minus", "equal": "equal", "comma": "comma", "period": "period",
    "slash": "slash", "backslash": "backslash",
    # «+» на верхнем ряду — это Shift+=, отдельного имени у клавиши нет:
    # оставляем keysym «plus» (его знают и Sway, и GTK, и Windows VK 0xBB).
    "plus": "plus", "+": "plus",
    "semicolon": "semicolon", "apostrophe": "apostrophe", "quote": "apostrophe",
    "grave": "grave", "backquote": "grave",
    "bracketleft": "bracketleft", "bracketright": "bracketright",
    # Сам символ тоже годится: впиши «Super+[» — сохранится «Super+bracketleft».
    "-": "minus", "=": "equal", ",": "comma", ".": "period", "/": "slash",
    "\\": "backslash", ";": "semicolon", "'": "apostrophe", "`": "grave",
    "[": "bracketleft", "]": "bracketright",
    # Цифровой блок (numpad). KP_Enter — клавиша Enter на нумпаде (VK_RETURN,
    # он же extended): в Windows она отдельной клавиши не имеет.
}
for _n in range(10):
    _KEY_ALIASES[f"kp_{_n}"] = f"KP_{_n}"
    _KEY_ALIASES[f"numpad{_n}"] = f"KP_{_n}"
    _KEY_ALIASES[f"num{_n}"] = f"KP_{_n}"
_KEY_ALIASES.update({
    "kp_enter": "KP_Enter", "kp_return": "KP_Enter", "numpadenter": "KP_Enter",
    "kp_add": "KP_Add", "kp_plus": "KP_Add", "numpadadd": "KP_Add",
    "kp_subtract": "KP_Subtract", "kp_minus": "KP_Subtract", "numpadsubtract": "KP_Subtract",
    "kp_multiply": "KP_Multiply", "kp_asterisk": "KP_Multiply", "numpadmultiply": "KP_Multiply",
    "kp_divide": "KP_Divide", "kp_slash": "KP_Divide", "numpaddivide": "KP_Divide",
    "kp_decimal": "KP_Decimal", "kp_period": "KP_Decimal", "numpaddecimal": "KP_Decimal",
    "kp_separator": "KP_Separator", "kp_comma": "KP_Separator", "numpadcomma": "KP_Separator",
    "kp_equal": "KP_Equal", "numpadequal": "KP_Equal",
    "kp_begin": "KP_Begin",
})

# Подписи клавиш для панели «?» и подсказок: «Num1» понятнее, чем «KP_1».
KEY_LABEL = {
    "KP_Enter": "Num Enter", "KP_Add": "Num +", "KP_Subtract": "Num −",
    "KP_Multiply": "Num ×", "KP_Divide": "Num ÷", "KP_Decimal": "Num .",
    "KP_Separator": "Num ,", "KP_Equal": "Num =", "KP_Begin": "Num 5",
    "Return": "Enter", "BackSpace": "BackSpace", "Page_Up": "PgUp",
    "Page_Down": "PgDn", "Escape": "Esc", "Print": "PrintScreen", "Menu": "Menu",
    "Num_Lock": "NumLock", "Caps_Lock": "CapsLock", "Scroll_Lock": "ScrollLock",
    "bracketleft": "[", "bracketright": "]", "semicolon": ";", "apostrophe": "'",
    "grave": "`", "minus": "-", "equal": "=", "comma": ",", "period": ".",
    "plus": "+",
    "slash": "/", "backslash": "\\",
}
for _n in range(10):
    KEY_LABEL[f"KP_{_n}"] = f"Num{_n}"


def normalize_binding(text) -> str | None:
    """Приводит 'mod4+shift+f1' → 'Super+Shift+F1'. Возвращает None если бинд невалиден."""
    s = str(text or "").strip()
    if not s:
        return None
    # «+» — это сама клавиша, а не разделитель: «Super++» и «+» иначе
    # разваливались на пустые части и бинд терялся.
    if s == "+":
        s = "plus"
    elif s.endswith("++"):
        s = s[:-2] + "+plus"
    parts = [p.strip() for p in s.split("+") if p.strip()]
    if not parts:
        return None
    key = parts[-1]
    mods = parts[:-1]
    kl = key.lower()
    if kl in _MOUSE_ALIASES:
        key = _MOUSE_ALIASES[kl]
    elif kl.startswith(("mouse", "button", "btn", "wheel", "scroll", "xbutton")):
        # Похоже на кнопку мыши, но такой кнопки нет (например Mouse99) —
        # молча делать из этого клавишу нельзя.
        return None
    elif kl in _KEY_ALIASES:
        # Имена клавиш (в том числе «[», «kp_1», «prior») — до общего правила,
        # иначе одиночный символ превратился бы в «[» вместо bracketleft, а
        # KP_1 — в «Kp_1» и перестал срабатывать.
        key = _KEY_ALIASES[kl]
    elif len(key) == 1:
        key = key.upper()
    elif re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", kl):
        key = kl.upper()
    elif re.fullmatch(r"[A-Za-z0-9_]+", key):
        key = key.capitalize() if len(key) > 1 and kl not in ("xf86audioraisevolume",) else key
        if kl.startswith("xf86"):
            key = kl[:1] + kl[1:]
    canon_mods = []
    for m in mods:
        cm = _MOD_ALIASES.get(m.lower())
        if cm is None:
            return None
        if cm not in canon_mods:
            canon_mods.append(cm)
    canon_mods.sort(key=lambda m: _MOD_ORDER.index(m))
    if not re.fullmatch(r"[^\s+]+", key):
        return None
    return "+".join(canon_mods + [key])


def mouse_button(binding) -> str | None:
    """Кнопка мыши из бинда: 'Super+Mouse4' → 'Mouse4'; иначе None."""
    parts = [p for p in str(binding or "").split("+") if p.strip()]
    if not parts:
        return None
    return _MOUSE_ALIASES.get(parts[-1].strip().lower())


def is_mouse_binding(binding) -> bool:
    return mouse_button(binding) is not None


def binding_mods(binding) -> list[str]:
    """Модификаторы бинда в каноническом виде (Super/Ctrl/Alt/Shift)."""
    norm = normalize_binding(binding) or ""
    return [p for p in norm.split("+")[:-1] if p]


def validate_keybinds(kb: dict) -> tuple[dict, list[str]]:
    errors = []
    out = {}
    seen: dict[str, str] = {}
    for a in ACTIONS:
        aid = a["id"]
        raw = kb.get(aid, a["default"])
        norm = normalize_binding(raw)
        if not norm:
            errors.append(f"{a['label']}: неверный бинд «{raw}» (пример: Super+Shift+F1)")
            norm = a["default"]
        low = norm.lower()
        if low in seen:
            errors.append(f"Бинд {norm} назначен дважды: {seen[low]} и {a['label']}")
        else:
            seen[low] = a["label"]
        out[aid] = norm
    return out, errors


def sway_binding(binding: str) -> str:
    b = normalize_binding(binding) or ""
    parts = b.split("+")
    if not parts:
        return b
    mods = []
    for m in parts[:-1]:
        mods.append("Mod4" if m == "Super" else ("Control" if m == "Ctrl" else m))
    key = MOUSE_SWAY.get(parts[-1], parts[-1])
    return "+".join(mods + [key])


def short_binding(binding: str) -> str:
    b = normalize_binding(binding) or str(binding)
    b = b.replace("Super+", "")
    parts = b.split("+")
    parts[-1] = MOUSE_LABEL.get(parts[-1]) or KEY_LABEL.get(parts[-1], parts[-1])
    return "+".join(parts)


def render_sway_conf(cfg: dict | None = None, run_script: str | None = None) -> str:
    cfg = normalize_config(cfg or load_config())
    rs = run_script or str((BASE_DIR / "run.sh").resolve())
    kb, errors = validate_keybinds(cfg["keybinds"])
    if errors:
        raise ValueError("; ".join(errors))
    lines = [
        "# CS2 Nade Sheet — сгенерировано приложением (Студия → Бинды).",
        "# Ручные правки будут перезаписаны при сохранении биндов в Студии.",
        "# Управление: см. кнопку ? в оверлее или %s toggle-help." % rs,
    ]
    for a in ACTIONS:
        raw = kb[a["id"]]
        btn = mouse_button(raw)
        if btn:
            # В Sway бинд кнопки мыши забирает её у всех приложений, поэтому
            # без модификатора кнопку не назначаем (иначе в игре не работает
            # стрельба/голос). На Windows такие бинды работают без ограничений.
            if not binding_mods(raw):
                lines.append(
                    f"# {a['label']}\n"
                    f"# кнопка мыши без модификатора в Sway забирает её у игры — "
                    f"назначь, например, Super+{MOUSE_LABEL.get(btn, btn)}"
                )
                continue
            lines.append(
                f"# {a['label']}\n"
                f"bindsym {sway_binding(raw)} exec {rs} {a['cmd']}"
            )
            continue
        b = sway_binding(raw)
        lines.append(
            f"# {a['label']}\n"
            f"bindsym --to-code {b} exec {rs} {a['cmd']}"
        )
    return "\n".join(lines) + "\n"


def _sway_dir() -> Path:
    cfg_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return cfg_home / "sway"


def default_sway_conf_path() -> Path:
    return _sway_dir() / "nade-sheet.conf"


def default_sway_config_path() -> Path:
    return _sway_dir() / "config"


def ensure_sway_include(config_path: str | Path | None = None,
                        conf_path: str | Path | None = None) -> dict:
    """Один раз добавляет в конец ~/.config/sway/config строку include для
    nade-sheet.conf, если её там ещё нет. Перед правкой — резервная копия
    config.bak-nade-sheet (создаётся один раз, не перезаписывается)."""
    conf_p = Path(conf_path).expanduser() if conf_path else default_sway_conf_path()
    cfg_p = Path(config_path).expanduser() if config_path else default_sway_config_path()
    try:
        text = cfg_p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"ok": False, "changed": False, "path": str(cfg_p),
                "error": "конфиг Sway не найден"}
    except OSError as e:
        return {"ok": False, "changed": False, "path": str(cfg_p), "error": str(e)}
    try:
        conf_res = conf_p.resolve()
    except OSError:
        conf_res = conf_p
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("#") or not s.startswith("include "):
            continue
        target = s[len("include "):].strip().strip('"\'')
        try:
            t_res = Path(target).expanduser().resolve()
        except OSError:
            continue
        if t_res == conf_res:
            return {"ok": True, "changed": False, "path": str(cfg_p), "backup": None}
    backup = cfg_p.with_name(cfg_p.name + ".bak-nade-sheet")
    backup_path = None
    try:
        if not backup.exists():
            shutil.copy2(cfg_p, backup)
        backup_path = str(backup)
        sep = "" if (not text or text.endswith("\n")) else "\n"
        new_text = (text + sep
                    + "\n# CS2 Nade Sheet overlay (шпаргалка по раскидкам)\n"
                    + f"include {conf_p}\n")
        tmp = cfg_p.with_name(cfg_p.name + ".tmp-nade-sheet")
        tmp.write_text(new_text, encoding="utf-8")
        try:
            os.chmod(tmp, cfg_p.stat().st_mode & 0o777)
        except OSError:
            pass
        os.replace(tmp, cfg_p)
    except OSError as e:
        return {"ok": False, "changed": False, "path": str(cfg_p),
                "backup": backup_path, "error": str(e)}
    return {"ok": True, "changed": True, "path": str(cfg_p), "backup": backup_path}


def write_sway_conf(cfg: dict | None = None, path: str | Path | None = None,
                    run_script: str | None = None) -> dict:
    p = Path(path).expanduser() if path else default_sway_conf_path()
    text = render_sway_conf(cfg, run_script)
    p.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if p.exists():
        backup = p.with_name(p.name + ".bak")
        try:
            shutil.copy2(p, backup)
        except OSError:
            backup = None
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    return {"path": str(p), "backup": str(backup) if backup else None, "chars": len(text)}


def reload_sway(swaymsg: str | None = None) -> tuple[bool, str]:
    exe = swaymsg or shutil.which("swaymsg")
    if not exe:
        return False, "swaymsg не найден (это не Sway/Wayland?)"
    env = os.environ.copy()
    if not env.get("SWAYSOCK"):
        sock = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "sway-ipc.%d.%d.sock" % (
            os.getuid(), 0)
        # Точное имя сокола обычно содержит PID Sway; если SWAYSOCK не задан,
        # пробуем найти подходящий сокет в runtime-каталоге.
        runtime = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
        cands = sorted(runtime.glob("sway-ipc.*.sock")) if runtime.exists() else []
        if cands:
            env["SWAYSOCK"] = str(cands[0])
    try:
        r = subprocess.run([exe, "reload"], env=env, capture_output=True, text=True, timeout=10)
        if r.returncode == 0:
            return True, "swaymsg reload выполнен"
        return False, (r.stderr or r.stdout or f"код {r.returncode}").strip()
    except Exception as e:  # noqa: BLE001
        return False, f"swaymsg reload: {e!r}"


def read_sway_bindings(max_depth: int = 3) -> list[dict]:
    """Читает bindsym/bindcode из ~/.config/sway/config и include-файлов.
    Собственный nade-sheet.conf пропускается, чтобы не считать конфликтом сам проект."""
    root = default_sway_config_path()
    try:
        own_res = default_sway_conf_path().resolve()
    except OSError:
        own_res = default_sway_conf_path()
    out: list[dict] = []
    seen: set[str] = set()
    variables: dict[str, str] = {}
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        path, depth = stack.pop()
        try:
            res = path.resolve()
        except OSError:
            res = path
        if res == own_res or str(res) in seen:
            continue
        seen.add(str(res))
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, raw in enumerate(text.splitlines(), 1):
            s = raw.strip()
            if not s or s.startswith("#"):
                continue
            try:
                toks = shlex.split(s, comments=True)
            except ValueError:
                toks = s.split()
            if not toks:
                continue
            if toks[0] == "set" and len(toks) >= 3 and toks[1].startswith("$"):
                variables[toks[1]] = toks[2]
                continue
            if toks[0] == "include" and len(toks) >= 2 and depth < max_depth:
                target = toks[1]
                target = re.sub(r"\$([A-Za-z0-9_]+)",
                                lambda m: variables.get("$" + m.group(1), m.group(0)), target)
                tp = Path(target).expanduser()
                if not tp.is_absolute():
                    tp = path.parent / tp
                stack.append((tp, depth + 1))
                continue
            if toks[0] not in ("bindsym", "bindcode"):
                continue
            rest = [t for t in toks[1:] if not t.startswith("--")]
            if len(rest) < 2:
                continue
            combo = re.sub(r"\$([A-Za-z0-9_]+)",
                           lambda m: variables.get("$" + m.group(1), m.group(0)), rest[0])
            out.append({"combo": combo, "command": " ".join(rest[1:]),
                        "path": str(path), "line": lineno})
    return out


def sway_conflicts(bindings: dict | None = None) -> list[dict]:
    """Возвращает бинды CS2 Nade Sheet, которые уже заняты в конфиге Sway."""
    if os.name == "nt" or os.environ.get("NADE_SHEET_SKIP_SWAY") == "1":
        return []
    kb = bindings or load_config().get("keybinds") or {}
    by_norm: dict[str, str] = {}
    for aid, val in kb.items():
        norm = normalize_binding(val)
        if norm and aid in ACTION_BY_ID:
            by_norm[norm.lower()] = aid
    if not by_norm:
        return []
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for ent in read_sway_bindings():
        norm = normalize_binding(ent.get("combo") or "")
        if not norm:
            continue
        aid = by_norm.get(norm.lower())
        if not aid:
            continue
        key = (aid, ent["combo"])
        if key in seen:
            continue
        seen.add(key)
        a = ACTION_BY_ID[aid]
        out.append({
            "action": aid,
            "label": a["label"],
            "binding": norm,
            "combo": ent["combo"],
            "path": ent["path"],
            "line": ent["line"],
            "command": ent["command"],
        })
    return out


# --------------------------------------------------------- profile export/import
PROFILE_VERSION = 1
PROFILE_MAX_BYTES = 256 * 1024 * 1024
PROFILE_MAX_FILE = 25 * 1024 * 1024
PROFILE_MAX_ENTRIES = 4000


def _write_json_atomic(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_json_soft(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _known_map_by_id(extra_customs: list[dict] | None = None) -> dict[str, str]:
    out: dict[str, str] = {}
    raw = _read_json_soft(DATA_PATH, {})
    for r in (raw.get("lineups") if isinstance(raw, dict) else []) or []:
        if isinstance(r, dict) and r.get("id") and r.get("map"):
            out[str(r["id"])] = str(r["map"])
    for r in load_custom_lineups():
        out[r["id"]] = r["map"]
    for r in (extra_customs or []):
        out[r["id"]] = r["map"]
    return out


def _normalize_fav_map(raw, map_by_id: dict[str, str] | None = None) -> dict[str, list[str]]:
    out: dict[str, set[str]] = {}
    if isinstance(raw, dict):
        for m, ids in raw.items():
            if not isinstance(ids, list):
                continue
            ms = str(m)[:60]
            for i in ids:
                if not isinstance(i, str):
                    continue
                if map_by_id is not None and i not in map_by_id:
                    continue
                if map_by_id is not None and map_by_id.get(i) != ms:
                    continue
                out.setdefault(ms, set()).add(i)
    elif isinstance(raw, list) and map_by_id is not None:
        for i in raw:
            if isinstance(i, str) and i in map_by_id:
                out.setdefault(map_by_id[i], set()).add(i)
    return {m: sorted(ids)[:5000] for m, ids in out.items() if ids}


def build_profile_zip() -> bytes:
    """Собирает профиль (настройки, избранное, свои раскидки и их картинки) в zip."""
    cfg = load_config()
    favs = _read_json_soft(FAV_PATH, {})
    customs = load_custom_lineups()
    images: list[str] = []
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        profile = {
            "format": "cs2-nade-sheet-profile",
            "version": PROFILE_VERSION,
            "appVersion": APP_VERSION,
            "exportedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "config": cfg,
            "favorites": favs,
            "custom_lineups": customs,
        }
        zf.writestr("profile.json", json.dumps(profile, ensure_ascii=False, indent=2) + "\n")
        for r in customs:
            rid = r.get("id") or ""
            if not re.fullmatch(r"custom_[A-Za-z0-9_-]+", rid):
                continue
            img = custom_image_path(rid)
            try:
                if img.is_file():
                    zf.write(img, f"img/{rid}.jpg")
                    images.append(rid)
            except OSError:
                pass
    return buf.getvalue()


def _backup_user_data(tag: str = "import") -> str | None:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = DATA_DIR / f"backup-{tag}-{stamp}"
    n = 1
    while dst.exists():
        n += 1
        dst = DATA_DIR / f"backup-{tag}-{stamp}-{n}"
    copied = 0
    try:
        dst.mkdir(parents=True, exist_ok=True)
        for src in (CONFIG_PATH, FAV_PATH, CUSTOM_PATH):
            if src.is_file():
                shutil.copy2(src, dst / src.name)
                copied += 1
        if IMG_DIR.is_dir():
            img_dst = dst / "img"
            for p in IMG_DIR.glob("custom_*"):
                if p.is_file():
                    img_dst.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, img_dst / p.name)
                    copied += 1
    except OSError:
        return None
    return str(dst) if copied else None


def import_profile_bytes(data: bytes, mode: str = "merge") -> dict:
    """Импортирует zip профиля. mode: 'merge' (добавить к текущему) или 'replace'."""
    mode = "replace" if str(mode or "").strip().lower() == "replace" else "merge"
    if not isinstance(data, (bytes, bytearray)) or not data:
        return {"ok": False, "error": "пустой файл профиля"}
    if len(data) > PROFILE_MAX_BYTES:
        return {"ok": False, "error": "файл профиля больше 256 МБ"}
    notes: list[str] = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return {"ok": False, "error": "это не zip-архив профиля CS2 Nade Sheet"}
    with zf:
        infos = zf.infolist()
        if len(infos) > PROFILE_MAX_ENTRIES:
            return {"ok": False, "error": "слишком много файлов в архиве"}
        total = 0
        for inf in infos:
            name = inf.filename
            if name.startswith("/") or "\\" in name or ".." in name.split("/"):
                return {"ok": False, "error": f"недопустимый путь в архиве: {name}"}
            if inf.file_size > PROFILE_MAX_FILE:
                return {"ok": False, "error": f"файл слишком большой: {name}"}
            total += inf.file_size
            if total > PROFILE_MAX_BYTES:
                return {"ok": False, "error": "распакованный профиль больше 256 МБ"}
        try:
            profile = json.loads(zf.read("profile.json").decode("utf-8"))
        except Exception:  # noqa: BLE001
            return {"ok": False, "error": "в архиве нет profile.json"}
        if not isinstance(profile, dict) or profile.get("format") != "cs2-nade-sheet-profile":
            return {"ok": False, "error": "архив не является профилем CS2 Nade Sheet"}
        if int(profile.get("version") or 0) > PROFILE_VERSION:
            return {"ok": False, "error": "профиль создан более новой версией приложения"}

        incoming_cfg = normalize_config(profile.get("config") if isinstance(profile.get("config"), dict) else {})
        incoming_customs: list[dict] = []
        used: set[str] = set()
        raw_customs = profile.get("custom_lineups")
        if isinstance(raw_customs, dict):
            raw_customs = raw_customs.get("lineups")
        if isinstance(raw_customs, list):
            for it in raw_customs[:2000]:
                if not isinstance(it, dict):
                    continue
                r = normalize_custom_lineup(it, it)
                if r["id"] in used:
                    r["id"] = "custom_" + uuid.uuid4().hex[:12]
                used.add(r["id"])
                incoming_customs.append(r)
        incoming_ids = {r["id"] for r in incoming_customs}
        map_by_id = _known_map_by_id(incoming_customs)
        incoming_favs = _normalize_fav_map(profile.get("favorites"), map_by_id)

        images: dict[str, bytes] = {}
        for inf in infos:
            if not inf.filename.startswith("img/"):
                continue
            m = re.fullmatch(r"img/(custom_[A-Za-z0-9_-]+)\.(jpg|jpeg|png|webp|gif)", inf.filename, re.I)
            if not m or m.group(1) not in incoming_ids:
                continue
            try:
                images[m.group(1)] = zf.read(inf)
            except Exception:  # noqa: BLE001
                notes.append(f"не удалось прочитать картинку {inf.filename}")

    backup = _backup_user_data("import")
    if backup:
        notes.append(f"Резервная копия текущих данных: {backup}")

    # Настройки
    if mode == "replace":
        save_config(incoming_cfg)
    # Избранное
    cur_favs = _normalize_fav_map(_read_json_soft(FAV_PATH, {}))
    if mode == "replace":
        new_favs = incoming_favs
    else:
        merged = {m: set(ids) for m, ids in cur_favs.items()}
        for m, ids in incoming_favs.items():
            merged.setdefault(m, set()).update(ids)
        new_favs = {m: sorted(ids) for m, ids in merged.items() if ids}
    _write_json_atomic(FAV_PATH, new_favs)

    # Свои раскидки
    if mode == "replace":
        new_customs = incoming_customs
    else:
        by_id = {r["id"]: r for r in load_custom_lineups()}
        order = [r["id"] for r in load_custom_lineups()]
        for r in incoming_customs:
            if r["id"] not in by_id:
                order.append(r["id"])
            by_id[r["id"]] = r
        new_customs = [by_id[i] for i in order if i in by_id]
    save_custom_lineups(new_customs)

    # Картинки
    if mode == "replace":
        keep_ids = {r["id"] for r in new_customs}
        try:
            for p in IMG_DIR.glob("custom_*"):
                if p.is_file() and p.stem not in keep_ids:
                    p.unlink()
        except OSError:
            pass
    saved_images = 0
    tmp_dir = Path(os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir())
    for rid, raw in images.items():
        try:
            tmp_dir.mkdir(parents=True, exist_ok=True)
            tmp = tmp_dir / f"{rid}_profile_{secrets_token()}.bin"
            tmp.write_bytes(raw)
            import_custom_image(str(tmp), rid)
            try:
                tmp.unlink()
            except OSError:
                pass
            saved_images += 1
        except Exception as e:  # noqa: BLE001
            notes.append(f"картинка {rid} не импортирована: {e}")

    return {
        "ok": True,
        "mode": mode,
        "config": mode == "replace",
        "favorites": sum(len(v) for v in new_favs.values()),
        "customCount": len(new_customs),
        "images": saved_images,
        "backup": backup,
        "notes": notes,
    }


def secrets_token() -> str:
    import secrets
    return secrets.token_hex(4)


# ---------------------------------------------------------- custom lineups
def _parse_console(console: str) -> tuple[str, str]:
    pos = ang = ""
    for part in (console or "").split(";"):
        part = part.strip()
        if part.lower().startswith("setpos "):
            pos = part[7:].strip()
        elif part.lower().startswith("setang "):
            ang = part[7:].strip()
    return pos, ang


def _slugify(s: str) -> str:
    s = (s or "").strip().lower().replace("→", " ").replace("-", " ")
    s = re.sub(r"[^\w]+", "-", s, flags=re.UNICODE).strip("-")
    return s[:60] or "custom"


def normalize_custom_lineup(data: dict, existing: dict | None = None) -> dict:
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    r = dict(existing or {})
    r.update(data or {})
    rid = str(r.get("id") or "").strip()
    if not rid or not re.fullmatch(r"custom_[A-Za-z0-9_-]+", rid):
        rid = "custom_" + uuid.uuid4().hex[:12]
    typ = str(r.get("type") or "smoke").strip().lower()
    if typ not in TYPE_ORDER:
        typ = "smoke"
    side = str(r.get("side") or "any").strip().lower()
    if side not in SIDE_VALUES:
        side = "any"
    con = str(r.get("console") or "").strip()
    if con and not re.match(r"^(setpos\s+[-0-9.]+\s+[-0-9.]+\s+[-0-9.]+)(\s*;\s*setang\s+[-0-9.]+\s+[-0-9.]+\s+[-0-9.]+)?\s*$", con, re.I):
        # оставляем как описание/примечание, но не даём сломать card render
        con = con[:500]
    pos, ang = _parse_console(con)
    has_pos = bool(pos and ang)
    src_f = str(r.get("titleFrom") or "").strip()[:120]
    tgt = str(r.get("titleTo") or "").strip()[:120]
    out = {
        "id": rid,
        "source": "custom",
        "sourceUrl": str(r.get("sourceUrl") or "").strip()[:500],
        "community": False,
        "custom": True,
        "map": str(r.get("map") or "mirage").strip().lower(),
        "type": typ,
        "side": side,
        "titleFrom": src_f,
        "titleTo": tgt,
        "technique": str(r.get("technique") or "left").strip()[:40],
        "movement": str(r.get("movement") or "stationary").strip()[:40],
        "precision": str(r.get("precision") or "precise").strip()[:40],
        "airTime": r.get("airTime") if isinstance(r.get("airTime"), (int, float)) else 0,
        "description": str(r.get("description") or "").strip()[:4000],
        "console": con,
        "setpos": pos,
        "setang": ang,
        "hasSetpos": has_pos,
        "slug": _slugify(str(r.get("slug") or f"{tgt or 'custom'}-from-{src_f or 'custom'}")),
        "video": str(r.get("video") or "").strip()[:500],
        "youtube": str(r.get("youtube") or "").strip()[:80],
        "author": str(r.get("author") or "").strip()[:120],
        "createdAt": r.get("createdAt") or now,
        "updatedAt": now,
    }
    for k in ("imageFile", "imageName"):
        if r.get(k):
            out[k] = str(r[k])[:200]
    return out


# ---------------------------------------------------------- импорт по ссылке
CSNADES_HOSTS = {"csnades.gg", "www.csnades.gg"}
CSNADES_TYPE_PLURAL = {
    "smoke": "smokes", "flash": "flashbangs",
    "molotov": "molotovs", "he": "hegrenades",
}
CSNADES_TYPE_NORM = {
    "smoke": "smoke", "flashbang": "flash", "flash": "flash",
    "molotov": "molotov", "he": "he", "hegrenade": "he",
}
CSNADES_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def parse_csnades_url(url: str) -> dict:
    """Разбирает ссылку csnades.gg. Возвращает kind/map/type/slug/plural."""
    raw = str(url or "").strip()
    if not raw:
        raise ValueError("вставь ссылку на раскидку csnades.gg")
    u = urllib.parse.urlsplit(raw)
    if u.scheme != "https":
        raise ValueError("нужна ссылка https://csnades.gg/…")
    if (u.hostname or "").lower() not in CSNADES_HOSTS:
        raise ValueError("поддерживаются только ссылки csnades.gg")
    path = u.path.rstrip("/")
    m = re.fullmatch(
        r"/([a-z0-9_]+)/community/(smokes|flashbangs|molotovs|hegrenades)/([^/]+)",
        path)
    kind = "community"
    if not m:
        m = re.fullmatch(
            r"/([a-z0-9_]+)/(smokes|flashbangs|molotovs|hegrenades)/([^/]+)",
            path)
        kind = "official"
    if not m:
        raise ValueError("не похоже на ссылку раскидки csnades.gg")
    return {"kind": kind, "map": m.group(1), "plural": m.group(2),
            "type": CSNADES_TYPE_NORM.get(m.group(2), "smoke"),
            "slug": urllib.parse.unquote(m.group(3))}


def _http_get(url: str, timeout: float = 15.0, max_bytes: int = 12 * 1024 * 1024) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": CSNADES_UA,
        "Accept": "text/html,application/json,image/*;q=0.8,*/*;q=0.5",
        "Accept-Language": "en-US,en;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("ответ слишком большой")
    return data


def _extract_official_nade(page: str) -> dict | None:
    """Достаёт объект nade из Next.js flight-данных страницы csnades.gg."""
    dec = json.JSONDecoder()
    for m in re.finditer(r'<script>self\.__next_f\.push\((\[1,".*?"\])\)</script>',
                         page, re.S):
        try:
            txt = json.loads(m.group(1))[1]
        except Exception:  # noqa: BLE001
            continue
        i = txt.find('"nade":{')
        if i < 0:
            continue
        try:
            obj, _ = dec.raw_decode(txt[i + 7:])
        except Exception:  # noqa: BLE001
            continue
        if isinstance(obj, dict) and "console" in obj and "titleTo" in obj:
            return obj
    return None


def _official_to_lineup(url: str, p: dict, obj: dict) -> dict:
    console = str(obj.get("console") or "").strip()
    if not re.match(r"^setpos\b", console):
        console = ""
    setpos, setang = _parse_console(console)
    timings = obj.get("timings") or {}
    air = timings.get("airTime") if isinstance(timings, dict) else None
    if isinstance(air, dict):
        air = air.get("value")
    try:
        air = max(0.0, min(30.0, float(air))) if air is not None else 0.0
    except (TypeError, ValueError):
        air = 0.0
    assets = obj.get("assets") or {}
    image_urls = [assets.get("thumbnail"), assets.get("thumbnailSmall")]
    return {
        "sourceUrl": url,
        "map": p["map"],
        "type": CSNADES_TYPE_NORM.get(str(obj.get("type") or ""), p["type"]),
        "side": str(obj.get("team") or "any").lower(),
        "titleFrom": htmlmod.unescape(str(obj.get("titleFrom") or "").strip()),
        "titleTo": htmlmod.unescape(str(obj.get("titleTo") or "").strip()),
        "technique": str(obj.get("technique") or ""),
        "movement": str(obj.get("movement") or ""),
        "precision": str(obj.get("precision") or ""),
        "airTime": air,
        "description": htmlmod.unescape(str(obj.get("description") or "").strip()),
        "console": console,
        "setpos": setpos,
        "setang": setang,
        "hasSetpos": bool(setpos and setang),
        "slug": str(obj.get("slug") or p["slug"]),
        "youtube": "",
        "author": "",
        "imageUrls": [u for u in image_urls if u],
    }


def _community_to_lineup(url: str, p: dict, obj: dict) -> dict:
    videos = obj.get("videos") or []
    yt = ""
    author = ""
    for v in videos:
        if isinstance(v, dict) and v.get("youtubeId"):
            yt = str(v["youtubeId"])
            author = str(v.get("author") or "")
            break
    image_urls = []
    if yt:
        image_urls = [f"https://i.ytimg.com/vi/{yt}/maxresdefault.jpg",
                      f"https://i.ytimg.com/vi/{yt}/hqdefault.jpg",
                      f"https://i.ytimg.com/vi/{yt}/mqdefault.jpg"]
    return {
        "sourceUrl": url,
        "map": p["map"],
        "type": CSNADES_TYPE_NORM.get(str(obj.get("type") or ""), p["type"]),
        "side": str(obj.get("team") or "any").lower(),
        "titleFrom": htmlmod.unescape(str(obj.get("titleFrom") or "").strip()),
        "titleTo": htmlmod.unescape(str(obj.get("titleTo") or "").strip()),
        "technique": str(obj.get("technique") or ""),
        "movement": str(obj.get("movement") or ""),
        "precision": str(obj.get("precision") or ""),
        "airTime": 0,
        "description": htmlmod.unescape(str(obj.get("description") or "").strip()),
        "console": "",
        "setpos": "",
        "setang": "",
        "hasSetpos": False,
        "slug": str(obj.get("slug") or p["slug"]),
        "youtube": yt,
        "author": author,
        "imageUrls": image_urls,
    }


def lineup_from_url(url: str, timeout: float = 15.0) -> dict:
    """Загружает раскидку с csnades.gg и возвращает поля для custom_lineups."""
    p = parse_csnades_url(url)
    if p["kind"] == "official":
        page = _http_get(url, timeout=timeout).decode("utf-8", "replace")
        obj = _extract_official_nade(page)
        if not obj:
            raise ValueError("на странице csnades.gg не найдена раскидка")
        rec = _official_to_lineup(url, p, obj)
    else:
        api = (f"https://csnades.gg/api/server/community/{p['map']}/"
               f"{p['plural']}/{urllib.parse.quote(p['slug'], safe='.')}")
        obj = json.loads(_http_get(api, timeout=timeout).decode("utf-8", "replace"))
        if not isinstance(obj, dict) or obj.get("titleTo") is None:
            raise ValueError("csnades.gg вернул неожиданный ответ")
        rec = _community_to_lineup(url, p, obj)
    if not rec.get("titleFrom") or not rec.get("titleTo"):
        raise ValueError("в раскидке нет названий «откуда/куда»")
    return rec


def download_lineup_image(urls: list[str], rid: str, timeout: float = 15.0) -> str:
    """Скачивает первую доступную картинку и сохраняет как data/img/<rid>.jpg."""
    try:
        import PIL  # noqa: F401
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("для импорта фото нужен Pillow") from e
    last: Exception | None = None
    for u in urls or []:
        try:
            raw = _http_get(u, timeout=timeout, max_bytes=15 * 1024 * 1024)
            tmp_dir = Path(os.environ.get("TEMP") or os.environ.get("TMP")
                           or tempfile.gettempdir()) / "nade-sheet-imports"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            tmp = tmp_dir / f"{rid}_{secrets_token()}.img"
            tmp.write_bytes(raw)
            try:
                return import_custom_image(str(tmp), rid, crop_16_9=True)
            finally:
                try:
                    tmp.unlink()
                except OSError:
                    pass
        except Exception as e:  # noqa: BLE001
            last = e
            continue
    if last is not None:
        raise last
    return ""


def load_custom_lineups() -> list[dict]:
    try:
        raw = json.loads(CUSTOM_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    items = raw.get("lineups") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    out = []
    used = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        r = normalize_custom_lineup(it, it)
        if r["id"] in used:
            continue
        used.add(r["id"])
        out.append(r)
    return out


def save_custom_lineups(items: list[dict]) -> list[dict]:
    out = []
    used = set()
    for it in items:
        r = normalize_custom_lineup(it, it)
        if r["id"] in used:
            r["id"] = "custom_" + uuid.uuid4().hex[:12]
        used.add(r["id"])
        out.append(r)
    CUSTOM_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CUSTOM_PATH.with_suffix(CUSTOM_PATH.suffix + ".tmp")
    tmp.write_text(json.dumps({"version": 1, "lineups": out}, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, CUSTOM_PATH)
    return out


def upsert_custom_lineup(payload: dict) -> dict:
    items = load_custom_lineups()
    rid = str(payload.get("id") or "").strip()
    for i, ex in enumerate(items):
        if ex["id"] == rid:
            merged = normalize_custom_lineup(payload, ex)
            items[i] = merged
            save_custom_lineups(items)
            return merged
    new = normalize_custom_lineup(payload, None)
    items.append(new)
    save_custom_lineups(items)
    return new


def delete_custom_lineup(rid: str) -> bool:
    items = load_custom_lineups()
    kept = [r for r in items if r["id"] != rid]
    if len(kept) == len(items):
        return False
    save_custom_lineups(kept)
    img = IMG_DIR / f"{rid}.jpg"
    try:
        if img.exists():
            img.unlink()
    except OSError:
        pass
    return True


def import_custom_image(src: str, rid: str, crop_16_9: bool = False) -> str:
    """Копирует/конвертирует картинку в data/img/<rid>.jpg. Возвращает путь или ''."""
    srcp = Path(src).expanduser()
    if not srcp.is_file():
        raise FileNotFoundError(str(srcp))
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    dst = IMG_DIR / f"{rid}.jpg"
    try:
        from PIL import Image  # type: ignore
        im = Image.open(srcp)
        im = im.convert("RGB")
        if crop_16_9:
            target = max(1, round(im.width * 9 / 16))
            if im.height > target:
                top = (im.height - target) // 2
                im = im.crop((0, top, im.width, top + target))
        max_w = 1280
        if im.width > max_w:
            im = im.resize((max_w, int(im.height * max_w / im.width)), Image.LANCZOS)
        im.save(dst, "JPEG", quality=88)
    except Exception:
        shutil.copyfile(srcp, dst)
    return str(dst)


def custom_image_path(rid: str) -> Path:
    return IMG_DIR / f"{rid}.jpg"


def lineup_frames(rid: str) -> tuple[Path, Path] | None:
    """Два кадра-подсказки раскидки: (куда прилетает, откуда кидаешь).

    Есть только у официальных раскидок csnades (файлы делает
    tools/fetch_images.py --frames). Для остальных возвращается None —
    тогда оверлей показывает старую склейку data/img/<id>.jpg.
    """
    land = IMG_DIR / f"{rid}_land.jpg"
    stand = IMG_DIR / f"{rid}_stand.jpg"
    if land.is_file() and stand.is_file():
        return land, stand
    return None


def lineup_is_video_preview(r: dict) -> bool:
    """Карточка только с кадром из видео (community): нет пары «откуда/куда».

    Такие раскидки пришли с csnades.gg без кадров броска — на карточке виден
    лишь стоп-кадр видео. Фильтр «Видео: выкл» убирает их из выдачи, оставляя
    раскидки, где видно, откуда кидать, куда целиться и куда прилетит.
    """
    if not r.get("community"):
        return False
    return lineup_frames(str(r.get("id") or "")) is None


# Куда целиться: прицел на кадре «откуда кидаешь» стоит в одной точке у всех
# кадров csnades (317×540). Доли кадра — чтобы работало и на другие размеры.
AIM_POINT = (133.0 / 317.0, 269.0 / 540.0)
# У кадров из других справочников (cs2util, раскидки-гранат.рф) прицел стоит
# ровно в середине кадра — там картинка снята от первого лица.
AIM_POINT_CENTER = (0.5, 0.5)


def lineup_aim_point(r: dict) -> tuple[float, float]:
    """Доли кадра, где на кадре «откуда» стоит прицел."""
    src = str((r or {}).get("source") or "")
    return AIM_POINT if src in ("", "csnades") else AIM_POINT_CENTER


# Подписи кадров: 1 — откуда кидать, 2 — лупа «куда целиться», 3 — куда прилетит.
FRAME_LABEL_FROM = "1 · ОТКУДА КИДАТЬ"
FRAME_LABEL_AIM = "2 · ЦЕЛИМСЯ"
FRAME_LABEL_TO = "3 · КУДА ПРИЛЕТИТ"


def aim_zoom_box(size: tuple[int, int], frac: float = 0.2,
                 point: tuple[float, float] | None = None
                 ) -> tuple[float, float, float, float]:
    """Квадрат вокруг прицела кадра в его пикселях: (x, y, side, side)."""
    w, h = max(1.0, float(size[0])), max(1.0, float(size[1]))
    side = max(8.0, min(w, h) * max(0.05, min(0.9, frac)))
    px, py = point or AIM_POINT
    cx, cy = px * w, py * h
    x = min(max(0.0, cx - side / 2.0), w - side)
    y = min(max(0.0, cy - side / 2.0), h - side)
    return x, y, side, side


# -------------------------------------------------------- overlay IPC/helper
def runtime_dir() -> Path:
    env = os.environ.get("XDG_RUNTIME_DIR")
    if env:
        return Path(env)
    if os.name == "posix":
        return Path(f"/run/user/{os.getuid()}")
    return Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".")


def ipc_uses_tcp() -> bool:
    """На Windows (и при NADE_SHEET_IPC=tcp) IPC идёт через 127.0.0.1 + файл порта.

    В Windows-сборках Python модуль socket обычно не содержит AF_UNIX, поэтому
    общий Unix-сокет там недоступен. На Linux остаётся Unix-сокет.
    """
    return os.name == "nt" or os.environ.get("NADE_SHEET_IPC", "").lower() == "tcp"


def overlay_socket_path() -> Path:
    if ipc_uses_tcp():
        return runtime_dir() / "cs2-nade-sheet.port"
    return runtime_dir() / "cs2-nade-sheet.sock"


def overlay_request(req: dict, timeout: float = 2.0) -> dict:
    p = overlay_socket_path()
    if not p.exists():
        return {"ok": False, "error": "оверлей не запущен (нет сокета)"}
    s = None
    try:
        if ipc_uses_tcp():
            port = int(p.read_text(encoding="ascii").strip())
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(("127.0.0.1", port))
        else:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(str(p))
        s.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
        buf = b""
        while b"\n" not in buf and len(buf) < 131072:
            ch = s.recv(8192)
            if not ch:
                break
            buf += ch
        if not buf.strip():
            return {"ok": False, "error": "пустой ответ оверлея"}
        return json.loads(buf.decode("utf-8").split("\n", 1)[0])
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    finally:
        if s is not None:
            try:
                s.close()
            except OSError:
                pass


def studio_url_path() -> Path:
    return DATA_DIR / "studio-url.txt"


def studio_running_url() -> str:
    """URL уже запущенной Studio (проверяется живым запросом /api/ping)."""
    try:
        p = studio_url_path()
        url = p.read_text(encoding="utf-8").splitlines()[0].strip() if p.is_file() else ""
        if not url.startswith("http://127.0.0.1:"):
            return ""
        port = url.split("127.0.0.1:", 1)[1].split("/", 1)[0]
        if not port.isdigit():
            return ""
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=0.7) as r:
            return url if getattr(r, "status", 200) == 200 else ""
    except Exception:  # noqa: BLE001
        return ""


def open_url(url: str) -> bool:
    try:
        if os.name == "nt":
            os.startfile(url)  # type: ignore[attr-defined]
            return True
    except Exception:  # noqa: BLE001
        pass
    for cmd in (["xdg-open", url], ["gio", "open", url]):
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL)
            return True
        except Exception:  # noqa: BLE001
            continue
    return False


def open_studio() -> tuple[bool, str]:
    """Открыть Studio: сначала уже запущенную, иначе запустить приложение."""
    url = studio_running_url()
    if url:
        return open_url(url), url
    try:
        if getattr(sys, "frozen", False):
            # Единая сборка: тот же exe без --overlay сам поднимет Studio и оверлей.
            cur = Path(sys.executable).resolve()
            exe = cur.parent / "CS2NadeSheet.exe"
            target = exe if exe.is_file() else cur
            subprocess.Popen([str(target)], cwd=str(target.parent),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL)
            return True, str(target)
        app = BASE_DIR / "nade_launcher.py"
        if app.is_file():
            subprocess.Popen([python_executable(), str(app)], cwd=str(BASE_DIR),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, str(app)
    except Exception as e:  # noqa: BLE001
        return False, str(e)
    return False, "Studio не найдена рядом с оверлеем"


def project_env() -> dict:
    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", str(runtime_dir()))
    env.setdefault("WAYLAND_DISPLAY", "wayland-1")
    env.setdefault("NADE_SHEET_HOME", str(BASE_DIR))
    return env


def python_executable() -> str:
    return sys.executable or shutil.which("python3") or "python3"


def studio_command() -> list[str]:
    app = BASE_DIR / "nade_sheet_app.py"
    return [python_executable(), str(app)]
