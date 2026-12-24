"""Все бинды: что нажали → какое действие сработало → какую команду получил оверлей.

Проверяем на настоящем коде разбора: клавиши Студии (RECORD_CODES из
studio.html), цифровой блок, служебные клавиши, кнопки мыши и колесо,
каждое действие оверлея и переход «действие → команда».
"""
import os
import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
TMP = Path(tempfile.mkdtemp(prefix="nade-binds-"))
os.environ.setdefault("NADE_SHEET_HOME", str(REPO))
os.environ["NADE_SHEET_DATA_DIR"] = str(TMP / "data")
os.environ["NADE_SHEET_CONFIG"] = str(TMP / "data" / "config.json")
os.environ["NADE_SHEET_SKIP_SWAY"] = "1"
(TMP / "data").mkdir(parents=True, exist_ok=True)

import nade_config as ncfg  # noqa: E402
import overlay_win as ow  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


# ------------------------------------------------------------ вспомогательное
VK_CTRL, VK_ALT, VK_SHIFT, VK_LWIN, VK_RWIN = 0x11, 0x12, 0x10, 0x5B, 0x5C
MOD_VK = {"Super": VK_LWIN, "Ctrl": VK_CTRL, "Alt": VK_ALT, "Shift": VK_SHIFT}


def press_mods(*mods):
    want = {MOD_VK[m] for m in mods}
    ow._GetAsyncKeyState = lambda vk: -32768 if vk in want else 0


def make_overlay(**binds):
    cfg = ncfg.normalize_config({"keybinds": binds})
    ov = ow.WinOverlay.__new__(ow.WinOverlay)
    ov.cfg = cfg
    ov._hotkeys = []
    ov._mouse_hotkeys = []
    ov._mouse_pressed = set()
    ov._wheel_ts = 0.0
    ov.visible = False
    ov._cursor_on_overlay = False
    ov._win_used = False
    ov._build_hotkeys()
    return ov


# --------------------------------------------- 1. таблица клавиш из Студии
html = (REPO / "studio.html").read_text(encoding="utf-8")
m = re.search(r"const RECORD_CODES = \{(.*?)\n\};", html, re.S)
check("studio.html has RECORD_CODES", bool(m), "RECORD_CODES not found")
codes = dict(re.findall(r'(\w+):\s*"([^"]+)"', m.group(1))) if m else {}
check("studio records numpad digits separately from the top row",
      codes.get("NumpadEnter") == "KP_Enter" and codes.get("NumpadAdd") == "KP_Add", codes)
check("studio records Delete/Insert/Home/End/PageUp/PageDown/Print/Pause/Menu",
      all(codes.get(k) for k in ("Delete", "Insert", "Home", "End", "PageUp",
                                 "PageDown", "PrintScreen", "Pause", "ContextMenu")), codes)
check("studio records punctuation by physical key",
      codes.get("BracketLeft") == "bracketleft" and codes.get("Quote") == "apostrophe"
      and codes.get("Backquote") == "grave", codes)
check("studio uses keyFromCode for capture", "keyFromCode(e.code || \"\")" in html, "")

bad = {}
for code, key in codes.items():
    if ncfg.normalize_binding(key) != key or ow.WinOverlay._vk_for_key(key) is None:
        bad[code] = (key, ncfg.normalize_binding(key), ow.WinOverlay._vk_for_key(key))
check("every recorded key is canonical and bindable in Windows", not bad, bad)

# ------------------------------------------------ 2. бинды по умолчанию
defaults = {}
dups = []
for a in ncfg.ACTIONS:
    norm = ncfg.normalize_binding(a["default"])
    defaults[a["id"]] = norm
    if not norm:
        dups.append((a["id"], a["default"]))
    low = (norm or "").lower()
    if low in [v.lower() for k, v in defaults.items() if k != a["id"] and v]:
        dups.append((a["id"], norm))
check("all default binds are valid and unique", not dups, dups)
missing = {aid: b for aid, b in defaults.items()
           if not b or (not ncfg.mouse_button(b) and ow.WinOverlay._vk_for_key(b.split("+")[-1]) is None)}
check("all default binds can fire in Windows", not missing, missing)

cfg_all = ncfg.normalize_config({})
check("all actions can be rebound in config", set(cfg_all["keybinds"]) == {a["id"] for a in ncfg.ACTIONS})

# -------------------------------- 3. каждое действие: ключ → действие → команда
EXPECTED_CMD = {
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
check("every action has a command mapping", set(EXPECTED_CMD) == {a["id"] for a in ncfg.ACTIONS},
      set(EXPECTED_CMD) ^ {a["id"] for a in ncfg.ACTIONS})

# Каждому действию — своя клавиша цифрового блока: сразу проверяем и нумпад.
KP_KEYS = [f"KP_{i}" for i in range(10)] + ["KP_Add", "KP_Subtract", "KP_Multiply",
                                            "KP_Divide", "KP_Decimal", "KP_Enter",
                                            "KP_Begin", "KP_Home", "KP_End",
                                            "KP_Prior", "KP_Next", "KP_Insert",
                                            "KP_Delete"]
binds = {a["id"]: "Ctrl+" + KP_KEYS[i] for i, a in enumerate(ncfg.ACTIONS)}
ov = make_overlay(**binds)
press_mods("Ctrl")
wrong = {}
for i, a in enumerate(ncfg.ACTIONS):
    vk = ow.WinOverlay._vk_for_key(KP_KEYS[i])
    got = ov._match_hotkey(vk)
    if not got or got[0] != a["id"]:
        wrong[a["id"]] = (KP_KEYS[i], got)
check("each action fires from its own numpad key", not wrong, wrong)

sent = []
ov.handle_command = lambda req: (sent.append(req.get("cmd")), {"ok": True})[1]
ov.reload_all = lambda: sent.append("reload")
for i, a in enumerate(ncfg.ACTIONS):
    ov._do_action(a["id"])
check("actions dispatch the right commands", sent == [EXPECTED_CMD[a["id"]] for a in ncfg.ACTIONS], sent)
check("every action lands in handle_command", all(c in EXPECTED_CMD.values() for c in sent), sent)

# без модификатора Ctrl-бинды не срабатывают
press_mods()
check("numpad binds need their modifier",
      all(ov._match_hotkey(ow.WinOverlay._vk_for_key(k)) is None for k in KP_KEYS), "")

# ------------------------------------------------ 4. цифровой блок и клавиши
vk_expect = {f"KP_{i}": 0x60 + i for i in range(10)}
vk_expect.update({"KP_Multiply": 0x6A, "KP_Add": 0x6B, "KP_Subtract": 0x6D,
                  "KP_Decimal": 0x6E, "KP_Divide": 0x6F, "KP_Enter": 0x0D,
                  "KP_Equal": 0x92})
bad = {k: hex(ow.WinOverlay._vk_for_key(k) or 0) for k, v in vk_expect.items()
       if ow.WinOverlay._vk_for_key(k) != v}
check("numpad keys map to their own VK codes", not bad, bad)
check("numpad digits differ from the top row",
      ow.WinOverlay._vk_for_key("KP_1") == 0x61 and ow.WinOverlay._vk_for_key("1") == 0x31, "")
check("num aliases normalize to KP_*",
      ncfg.normalize_binding("KP_3") == "KP_3" and ncfg.normalize_binding("numpad3") == "KP_3"
      and ncfg.normalize_binding("kp_add") == "KP_Add" and ncfg.normalize_binding("KP_1") != "Kp_1", "")

NAMED = {"Delete": 0x2E, "Insert": 0x2D, "Home": 0x24, "End": 0x23, "Page_Up": 0x21,
         "Page_Down": 0x22, "Print": 0x2C, "Menu": 0x5D, "Pause": 0x13, "Return": 0x0D,
         "Space": 0x20, "Tab": 0x09, "BackSpace": 0x08, "Escape": 0x1B,
         "bracketleft": 0xDB, "bracketright": 0xDD, "semicolon": 0xBA,
         "apostrophe": 0xDE, "grave": 0xC0, "minus": 0xBD, "equal": 0xBB,
         "comma": 0xBC, "period": 0xBE, "slash": 0xBF, "backslash": 0xDC,
         "Up": 0x26, "Down": 0x28, "Left": 0x25, "Right": 0x27}
bad = {k: hex(ow.WinOverlay._vk_for_key(k) or 0) for k, v in NAMED.items()
       if ow.WinOverlay._vk_for_key(k) != v}
check("named keys map to VK codes", not bad, bad)
check("aliases normalize to named keys",
      ncfg.normalize_binding("prior") == "Page_Up" and ncfg.normalize_binding("next") == "Page_Down"
      and ncfg.normalize_binding("printscreen") == "Print" and ncfg.normalize_binding("Super+[") == "Super+bracketleft",
      "")

# --------------------------- 5. каждая записанная Студией клавиша срабатывает
broken = {}
for code, key in sorted(codes.items()):
    ov2 = make_overlay(next_map="Ctrl+" + key)
    press_mods("Ctrl")
    got = ov2._match_hotkey(ow.WinOverlay._vk_for_key(key))
    if not got or got[0] != "next_map":
        broken[code] = (key, got)
check("every key recorded in Studio fires in the Windows overlay", not broken, broken)
press_mods()

# ------------------------------------------------------ 6. кнопки мыши и колесо
XDOWN, XUP, WBUT = 0x020B, 0x020C, 0x020A
BTN = {"MouseLeft": (0x0201, 0x0202, 0), "MouseRight": (0x0204, 0x0205, 0),
       "MouseMiddle": (0x0207, 0x0208, 0)}
MODS = [[], ["Super"], ["Ctrl"], ["Alt"], ["Shift"], ["Super", "Shift"], ["Ctrl", "Alt"]]
mouse_bad = []
for token in ncfg.MOUSE_KEYS:
    for mods in MODS:
        combo = "+".join(mods + [token])
        o = make_overlay(toggle=combo)
        press_mods(*mods)
        up = None
        if token in BTN:
            down, up_wm, data = BTN[token]
            got = o._on_mouse_event(down, data)
            up = (up_wm, data)
        elif token in ("Mouse4", "Mouse5"):
            idx = 1 if token == "Mouse4" else 2
            got = o._on_mouse_event(XDOWN, idx << 16)
            up = (XUP, idx << 16)
        else:
            delta = 120 if token == "WheelUp" else -120
            got = o._on_mouse_event(WBUT, (delta & 0xFFFF) << 16)
        if got != "toggle":
            mouse_bad.append((combo, got))
        # повторное нажатие, пока кнопка зажата, не срабатывает
        if token in BTN:
            again = o._on_mouse_event(BTN[token][0], BTN[token][2])
            if again is not None:
                mouse_bad.append((combo, "repeat:", again))
        if up:
            o._on_mouse_event(*up)
check("every mouse button and wheel works with every modifier", not mouse_bad, mouse_bad)

press_mods()
o = make_overlay(toggle="MouseLeft")
check("left click reaches the game and the bind (not swallowed)",
      o._on_mouse_event(0x0201, 0) == "toggle", "")
check("click on the overlay panel is not a bind",
      (setattr(o, "visible", True), setattr(o, "_cursor_on_overlay", True),
       o._on_mouse_event(0x0201, 0))[2] is None, "")

# ------------------------------------------- 7. GTK/Sway: те же имена клавиш
# Sway пишет bindsym с именами xkb-keysym, а оверлей на Linux сравнивает их с
# тем, что отдаёт Gdk. Проверяем, что ни одно имя из конфига не «неизвестно».
try:
    import types as _types
    import gi
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk
    _orig_require = gi.require_version

    def _require(ns, ver):
        if ns == "GtkLayerShell":
            try:
                _orig_require(ns, ver)
            except ValueError:
                import gi.repository as _gr
                _gr.GtkLayerShell = _types.ModuleType("gi.repository.GtkLayerShell")
            return
        _orig_require(ns, ver)
    gi.require_version = _require
    os.environ.setdefault("XDG_RUNTIME_DIR", tempfile.gettempdir())
    import overlay as ol

    key_names = set(codes.values()) | set(NAMED) | set(vk_expect) | {"F1", "F24", "A", "1"}
    unknown = sorted(k for k in key_names if Gdk.keyval_from_name(k) == 0)
    check("every key name is a real xkb keysym (Sway understands it)", not unknown, unknown)

    ovl = ol.NadeOverlay.__new__(ol.NadeOverlay)
    ovl._kb_map = {"toggle": "KP_1", "next_map": "Super+Print",
                   "next_type": "Super+bracketleft"}

    class Ev:
        def __init__(self, name, state=0):
            self.keyval = Gdk.keyval_from_name(name)
            self.state = state

    SUPER = int(Gdk.ModifierType.SUPER_MASK)
    check("GTK: numpad bind matches its key", ovl._binding_matches_event("toggle", Ev("KP_1", 0)), "")
    check("GTK: print with Super matches", ovl._binding_matches_event("next_map", Ev("Print", SUPER)), "")
    check("GTK: bracket matches by keysym",
          ovl._binding_matches_event("next_type", Ev("bracketleft", SUPER)), "")
    check("GTK: extra modifier blocks the bind",
          not ovl._binding_matches_event("toggle", Ev("KP_1", SUPER)), "")
except Exception as e:  # noqa: BLE001
    print("SKIP GTK checks:", e)

# ------------------------------------------------- 8. подписи для панели «?»
check("numpad labels are readable",
      ncfg.short_binding("Ctrl+KP_4") == "Ctrl+Num4" and ncfg.short_binding("KP_Enter") == "Num Enter"
      and ncfg.short_binding("Page_Down") == "PgDn", "")

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
