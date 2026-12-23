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

# Позиция панели: кнопка «гребёнка» сохраняет её в конфиг, а оверлей ставит
# панель туда, где её оставили (и не даёт уехать за монитор).
class _Geom:
    def __init__(self, w, h):
        self.width, self.height = w, h


def pos_ov(pos_x, pos_y, side="right", w=1920, h=1080):
    o = ol.NadeOverlay.__new__(ol.NadeOverlay)
    o.cfg = {"layout": {"pos_x": pos_x, "pos_y": pos_y, "side": side, "margin": 16}}
    o._monitor_geom = _Geom(w, h)
    o.panel_w, o.panel_h = 720, 900
    o.panel_side = side
    return o


o = pos_ov(-1, -1)
check("auto panel position: right edge with margin",
      o._current_panel_pos() == (1920 - 720 - 16, 16), str(o._current_panel_pos()))
o = pos_ov(-1, -1, side="left")
check("auto panel position: left edge", o._current_panel_pos() == (16, 16),
      str(o._current_panel_pos()))
o = pos_ov(100, 50)
check("dragged panel position is restored", o._current_panel_pos() == (100, 50),
      str(o._current_panel_pos()))
o = pos_ov(5000, 5000)
check("dragged panel position is clamped to the monitor",
      o._current_panel_pos() == (1920 - 720, 1080 - 900), str(o._current_panel_pos()))

# Кнопки «в избранное» и «крупно» должны быть на карточках любой страницы,
# а не только той, что была открыта при сборке.
o = ol.NadeOverlay.__new__(ol.NadeOverlay)
o.chrome = {"cards_top": 200.0, "cards_bottom": 1000.0}
o.inner_w = 676.0
o.pages = [[{"height": 500.0}], [{"height": 500.0}],
           [{"height": 500.0, "stack": True}]]
o.page = 0
o._hit_rects = []
o._rebuild_hit_rects = lambda: None
first = o._place_page_cards()
check("first layout of a page asks for hit rects", first is True)
check("same page again doesn't rebuild", o._place_page_cards() is False)
p0 = o.pages[0][0]
check("page 0: card placed", abs(p0["card_y"] - 200.0) < 0.01, str(p0.get("card_y")))
check("page 0: star placed on the card",
      abs(p0["fav_rect"][1] - (p0["card_y"] + ol.CARD_TOP_PAD)) < 0.01,
      str(p0.get("fav_rect")))
o.page = 1
check("page change asks for hit rects", o._place_page_cards() is True)
p1 = o.pages[1][0]
check("page 1: card gets star and big buttons",
      p1.get("fav_rect") is not None and p1.get("big_rect") is not None, str(p1.get("fav_rect")))
check("page 1: buttons sit on the card",
      abs(p1["fav_rect"][1] - (p1["card_y"] + ol.CARD_TOP_PAD)) < 0.01,
      str((p1.get("card_y"), p1.get("fav_rect"))))
o.page = 2
o._place_page_cards()
p2 = o.pages[2][0]
check("stack card is centered",
      abs(p2["card_y"] - 350.0) < 0.01, str(p2.get("card_y")))
check("stack card buttons follow the centering",
      abs(p2["fav_rect"][1] - (350.0 + ol.CARD_TOP_PAD)) < 0.01, str(p2.get("fav_rect")))

# Шапка: версия видна и на узкой панели, длинный заголовок/подзаголовок
# обрезается по «…», а не наезжает на счётчик страниц и поиск.
o = ol.NadeOverlay.__new__(ol.NadeOverlay)
o.total, o.with_setpos, o.maps = 1267, 786, ["mirage", "inferno", "nuke"]
sub = o._subtitle_text()
check("subtitle starts with the build version",
      sub.startswith("v" + ncfg.APP_VERSION), sub)
check("subtitle keeps the base counters",
      "1267 раскидок" in sub and "csnades.gg" in sub, sub)


class _Lay:
    def __init__(self, text):
        self.text = text


o._layout = lambda txt, font, **kw: _Lay(txt)
o._pixel_size = lambda lay: (len(lay.text) * 10, 14)
_font = object()
el = o._elide_text("CS2 · ШПАРГАЛКА ПО РАСКИДКАМ", _font, 155.0)
check("long title is elided", el.endswith("…") and len(el) * 10 <= 155, el)
check("elided title is cached", o._elide_text("CS2 · ШПАРГАЛКА ПО РАСКИДКАМ",
                                              _font, 155.0) is el)
short = o._elide_text("v2.12.0 · 3 карты", _font, 500.0)
check("short line is kept as is", short == "v2.12.0 · 3 карты", short)

# ImageStore LRU default
st = ol.ImageStore("/nonexistent")
check("ImageStore cache capped at 64", st.max_items == 64, str(st.max_items))

# «Высота фото»: кадры делят ширину по пропорциям и заполняют рамку с
# обрезкой краёв, а не растягиваются под заданную высоту.
ws = ol.frame_widths(600.0, [("a.jpg", 16 / 9), ("b.jpg", 16 / 9)])
check("two equal frames split the width", abs(sum(ws) - 600.0) < 0.01, str(ws))
check("two equal frames get equal halves", abs(ws[0] - ws[1]) < 0.01, str(ws))
ws = ol.frame_widths(600.0, [("a.jpg", 16 / 9), ("b.jpg", 4 / 3)])
check("frames with different aspects share by aspect",
      abs(ws[0] / ws[1] - (16 / 9) / (4 / 3)) < 0.01, str(ws))


class _FakeSrc:
    def __init__(self):
        self.filt = None

    def set_filter(self, f):
        self.filt = f


class _FakeSurf:
    def __init__(self, w, h):
        self._w, self._h = w, h

    def get_width(self):
        return self._w

    def get_height(self):
        return self._h


class _FakeCR:
    def __init__(self):
        self.tx = self.ty = 0.0
        self.k = 1.0
        self.src = _FakeSrc()
        self.painted = False

    def translate(self, x, y):
        self.tx += x * self.k
        self.ty += y * self.k

    def scale(self, kx, ky):
        self.k *= kx

    def set_source_surface(self, *_a):
        pass

    def get_source(self):
        return self.src

    def paint(self):
        self.painted = True


# Рамка 400x300, кадр 16:9 (640x360): масштаб по высоте (0.833), по бокам
# лишнее обрезается — картинка накрывает рамку целиком и центрирована.
cr = _FakeCR()
ol.NadeOverlay._paint_cover(cr, _FakeSurf(640, 360), 0.0, 0.0, 400.0, 300.0)
check("cover fills the frame height", abs(cr.k - 300.0 / 360.0) < 1e-6, str(cr.k))
check("cover crops the sides evenly",
      abs(cr.tx + 640 * cr.k / 2 - 200.0) < 0.01 and abs(cr.ty) < 0.01,
      str((cr.tx, cr.ty)))
check("cover paints the photo", cr.painted)
cr = _FakeCR()
ol.NadeOverlay._paint_cover(cr, _FakeSurf(640, 360), 10.0, 20.0, 1000.0, 150.0)
check("cover keeps the photo unsqueezed on wide frames",
      abs(cr.k - 1000.0 / 640.0) < 1e-6 and abs(cr.tx - 10.0) < 0.01
      and abs(cr.ty - (20.0 - (360 * 1000.0 / 640.0 - 150.0) / 2.0)) < 0.01,
      str((cr.k, cr.tx, cr.ty)))

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
