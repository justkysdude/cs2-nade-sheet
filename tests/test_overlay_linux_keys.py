import os
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("NADE_SHEET_HOME", REPO)
os.environ.setdefault("XDG_RUNTIME_DIR", tempfile.gettempdir())
import gi
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk

# В CI может не быть typelib GtkLayerShell — для тестов клавиш он не нужен.
_orig_require_version = gi.require_version


def _require_version(ns: str, ver: str) -> None:
    if ns == "GtkLayerShell":
        try:
            _orig_require_version(ns, ver)
        except ValueError:
            import types as _types
            import gi.repository as _girepo
            _girepo.GtkLayerShell = _types.ModuleType("gi.repository.GtkLayerShell")
        return
    _orig_require_version(ns, ver)


gi.require_version = _require_version

import overlay as ol
import nade_config as ncfg

fails = []


def check(name, cond, extra=""):
    if cond:
        print("PASS", name)
    else:
        print("FAIL", name, extra)
        fails.append(name)


class Ev:
    def __init__(self, name, state=0):
        self.keyval = Gdk.keyval_from_name(name)
        self.state = state
        self.string = ""


def make_ov():
    ov = ol.NadeOverlay.__new__(ol.NadeOverlay)
    ov.cfg = ncfg.normalize_config({})
    ov._kb_map = {a["id"]: ov.cfg["keybinds"].get(a["id"], a["default"]) for a in ncfg.ACTIONS}
    ov.search_active = True
    ov.visible = True
    ov.query = "mi"
    ov.page = 0
    ov.invalidated = 0
    ov.cmds = []
    ov.search_calls = []
    ov._set_search_active = lambda active: (ov.search_calls.append(active), setattr(ov, "search_active", active))
    ov.invalidate = lambda: setattr(ov, "invalidated", ov.invalidated + 1)
    ov.handle_command = lambda req: (ov.cmds.append(req), {"ok": True})[1]
    ov.win = type("W", (), {"queue_draw": lambda self: None})()
    return ov


SUPER = int(Gdk.ModifierType.SUPER_MASK)
MOD4 = int(getattr(Gdk.ModifierType, "MOD4_MASK", 0))
SHIFT = int(Gdk.ModifierType.SHIFT_MASK)

ov = make_ov()
# regular letter is typed
check("typing letter handled as text", ov._on_key_press(None, Ev("m", 0)) is True)
# Esc closes search
ov = make_ov()
check("Esc closes search", ov._on_key_press(None, Ev("Escape", 0)) is True and ov.search_active is False and ov.search_calls == [False])
# Enter closes
ov = make_ov()
check("Enter closes search", ov._on_key_press(None, Ev("Return", 0)) is True and ov.search_active is False)
# Super+F11 closes search (was the bug: swallowed, never exited)
for mod in (SUPER, MOD4):
    ov = make_ov()
    ev = Ev("F11", mod)
    check(f"Super+F11 closes search (mask {mod})", ov._binding_matches_event("toggle_search", ev) is True)
    check(f"Super+F11 handled in _on_key_press (mask {mod})",
          ov._on_key_press(None, ev) is True and ov.search_active is False and ov.cmds == [])
# Super+Shift+F11 must not match toggle_search
ov = make_ov()
check("Super+Shift+F11 doesn't match toggle_search",
      ov._binding_matches_event("toggle_search", Ev("F11", SUPER | SHIFT)) is False)
# Super+F1 hides overlay while search active
ov = make_ov()
ev = Ev("F1", SUPER)
check("Super+F1 toggles overlay while search active",
      ov._on_key_press(None, ev) is True and ov.cmds == [{"cmd": "toggle"}])
# rebinding toggle_search to Super+Alt+K matches
ov = make_ov()
ov._kb_map["toggle_search"] = "Super+Alt+K"
alt = int(Gdk.ModifierType.MOD1_MASK)
check("rebound toggle_search matched", ov._binding_matches_event("toggle_search", Ev("k", SUPER | alt)) is True)
check("old binding no longer matched", ov._binding_matches_event("toggle_search", Ev("F11", SUPER)) is False)
# Backspace deletes last char
ov = make_ov()
ov._apply_query_text = lambda q: setattr(ov, "query", q)
ov._on_key_press(None, Ev("BackSpace", 0))
check("Backspace edits query", ov.query == "m", ov.query)
# Ctrl+U clears
ov = make_ov()
ov._apply_query_text = lambda q: setattr(ov, "query", q)
ov._on_key_press(None, Ev("u", int(Gdk.ModifierType.CONTROL_MASK)))
check("Ctrl+U clears query", ov.query == "", ov.query)

# ImageStore LRU default
st = ol.ImageStore("/nonexistent")
check("ImageStore cache capped at 64", st.max_items == 64, str(st.max_items))

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
