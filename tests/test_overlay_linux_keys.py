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


# ------------------------------------------------ «только карточки» и размер
class _Geom:
    def __init__(self, w, h):
        self.width, self.height = w, h


ov = make_ov()
ov.focus_mode = False
ov.chrome = None
ov._hit_rects = []
ov.saved = []
ov._persist_layout = lambda **kw: ov.saved.append(kw)
ov.status = lambda: {"ok": True}
ov.ensure_rebuilt = lambda: None
ov._set_input_region = lambda *a, **k: True
ov._rebuild_hit_rects = lambda: None
ov._input_rects = lambda: []
ov._resize = None
ov.help_open = True
ov._set_focus(True)
check("focus mode: включается и сохраняется",
      ov.focus_mode is True and ov.saved == [{"focus_mode": True}], (ov.focus_mode, ov.saved))
check("focus mode: панель «?» закрывается", ov.help_open is False)
ov._set_focus(False)
check("focus mode: выключается", ov.focus_mode is False and ov.saved[-1] == {"focus_mode": False},
      ov.saved)

# раскладка «только карточки»: без чипов, поиска и подвала
ov = make_ov()
ov.panel_w, ov.panel_h = 720, 1048
ov.inner_w = 720 - 2 * 22
ov.focus_mode = True
ov._resize = None
ov.chrome = {"map_chips": [1], "type_chips": [1], "side_chips": [1],
             "fav_filter_chip": {"rect": (1, 1, 1, 1)},
             "search_rect": (1, 1, 1, 1), "search_clear": (1, 1, 1, 1),
             "footer_buttons": [1], "help_btn": {"rect": (1, 1, 1, 1)},
             "move_btn": None, "cards_top": 300.0, "cards_bottom": 900.0}
ov._apply_focus_chrome()
ch = ov.chrome
check("focus chrome: нет строк карт/типов/сторон",
      not ch["map_chips"] and not ch["type_chips"] and not ch["side_chips"]
      and ch["fav_filter_chip"] is None)
check("focus chrome: нет поиска, помощи и подвала",
      ch["search_rect"] is None and ch["help_btn"] is None and not ch["footer_buttons"])
check("focus chrome: карточки на всю панель (кроме полосы под уголком ⤡)",
      ch["cards_top"] == 40.0 and ch["cards_bottom"] == ov.panel_h - 40.0,
      (ch["cards_top"], ch["cards_bottom"]))
mb, fb, rb = ch["move_btn"]["rect"], ch["focus_btn"]["rect"], ch["resize_btn"]["rect"]
check("focus chrome: «вернуть панель» и «двигать» внутри панели",
      mb[0] > 0 and mb[0] + mb[2] < ov.panel_w and fb[0] + fb[2] <= ov.panel_w - 20.0,
      (mb, fb))
check("focus chrome: угол размера в панели",
      rb[0] + rb[2] <= ov.panel_w and rb[1] + rb[3] <= ov.panel_h, rb)
check("focus chrome: «двигать» не наезжает на «вернуть»", mb[0] + mb[2] < fb[0], (mb, fb))

# высота панели: 0 — авто, иначе по значению с ограничениями
ov = make_ov()
check("panel height auto = экран с отступами", ov._fit_panel_h(0, _Geom(1920, 1080)) == 1080 - 32,
      ov._fit_panel_h(0, _Geom(1920, 1080)))
check("panel height по значению", ov._fit_panel_h(600, _Geom(1920, 1080)) == 600)
check("panel height не выше экрана", ov._fit_panel_h(5000, _Geom(1920, 1080)) == 1080 - 32)
check("panel height не ниже минимума", ov._fit_panel_h(10, _Geom(1920, 1080)) == 280)

# тянуть угол: размер меняется наискосок и не вылезает за экран
ov = make_ov()
ov.panel_w, ov.panel_h, ov.inner_w = 720, 1048, 720 - 44
ov._monitor_geom = _Geom(1920, 1080)
ov._resize = {"px": 100.0, "py": 100.0, "w": 720.0, "h": 600.0, "pos": (0, 0)}
ov._current_panel_pos = lambda: (0, 0)
ov._place_panel = lambda pos: None
ov.win = type("W", (), {"set_size_request": lambda self, w, h: None,
                        "queue_draw": lambda self: None})()
ov.chrome = None
ov.invalidate = lambda: setattr(ov, "chrome", None)
ov.ensure_rebuilt = lambda: None
ev = type("E", (), {"x_root": 150.0, "y_root": 80.0})()
check("resize: тянем вправо-вниз — панель больше", ov._resize_motion(ev) is True
      and (ov.panel_w, ov.panel_h) == (770, 580), (ov.panel_w, ov.panel_h))
ev = type("E", (), {"x_root": 5000.0, "y_root": 5000.0})()
ov._resize_motion(ev)
check("resize: панель не вылезает за экран",
      ov.panel_w <= 1920 - 32 and ov.panel_h <= 1080 - 32, (ov.panel_w, ov.panel_h))
ev = type("E", (), {"x_root": -5000.0, "y_root": -5000.0})()
ov._resize_motion(ev)
check("resize: панель не сжимается меньше минимума",
      ov.panel_w == 420 and ov.panel_h == 280, (ov.panel_w, ov.panel_h))


# ручная ширина панели: крупное фото не расширяет её у пользователя за спиной
ov = make_ov()
ov._monitor_geom = _Geom(1920, 1080)
ov._place_panel = lambda pos: None
ov._current_panel_pos = lambda: (0, 0)
ov.win = type("W", (), {"set_size_request": lambda self, w, h: None})()
ov.cfg = {"layout": {"panel_manual": False}}
_over = (ol.PANEL_WIDTH, ol.THUMB_W)
ol.PANEL_WIDTH, ol.THUMB_W = 720, 900
ov._apply_panel_geometry()
check("крупное фото расширяет панель сама", ov.panel_w == 976, ov.panel_w)
ov.cfg = {"layout": {"panel_manual": True}}
ov._apply_panel_geometry()
check("ручную ширину панели не расширяем под фото", ov.panel_w == 720, ov.panel_w)
ol.PANEL_WIDTH, ol.THUMB_W = _over

# разбор аргумента размера «800x900» (кириллическая «х» тоже)
ov = make_ov()
check("размер панели: «800x900»", ov._parse_size_arg("800x900") == (800, 900),
      ov._parse_size_arg("800x900"))
check("размер панели: кириллическая «800х900»", ov._parse_size_arg("800х900") == (800, 900))
check("размер панели: мусор", ov._parse_size_arg("abc") == (None, None))

# ручной размер: сохраняется, ограничен экраном, 0 — высота авто
ov = make_ov()
ov.panel_w, ov.panel_h, ov.inner_w = 720, 1048, 720 - 44
ov._monitor_geom = _Geom(1920, 1080)
ov._resize = {"px": 0}
ov.saved = []
ov._persist_layout = lambda **kw: ov.saved.append(kw)
ov.cfg = {"layout": {}}
ov.invalidate = lambda: None
ov.ensure_rebuilt = lambda: None
ov._current_panel_pos = lambda: (0, 0)
ov._place_panel = lambda pos: None
ov.win = None
ov._set_panel_size(800, 900)
check("ручной размер применяется", (ov.panel_w, ov.panel_h) == (800, 900), (ov.panel_w, ov.panel_h))
check("ручной размер сохраняется",
      ov.saved[-1] == {"panel_width": 800, "panel_height": 900, "panel_manual": True},
      ov.saved[-1])
check("ручной размер снимает «тянуть»", ov._resize is None)
ov._set_panel_size(5000, 0)
check("ручной размер не шире экрана и 0 = авто",
      ov.panel_w == 1920 - 2 * ol.MARGIN and ov.panel_h == 1080 - 2 * ol.MARGIN,
      (ov.panel_w, ov.panel_h))
check("ручной размер 0 по высоте пишется как авто",
      ov.saved[-1] == {"panel_width": ov.panel_w, "panel_height": 0,
                       "panel_manual": True}, ov.saved[-1])

# ---- плавные перемещение и размер: без пересборки на каждый пиксель ----
class _FakeLayerShell:
    class Edge:
        LEFT = 1
        RIGHT = 2
        TOP = 3
        BOTTOM = 4

    calls = []

    @classmethod
    def set_anchor(cls, win, edge, on):
        cls.calls.append(("anchor", edge, bool(on)))

    @classmethod
    def set_margin(cls, win, edge, val):
        cls.calls.append(("margin", edge, int(val)))


_orig_ls = ol.GtkLayerShell
ol.GtkLayerShell = _FakeLayerShell
try:
    ovp = ol.NadeOverlay.__new__(ol.NadeOverlay)
    ovp.win = object()
    _FakeLayerShell.calls = []
    ovp._place_panel((100, 50))
    first_calls = list(_FakeLayerShell.calls)
    _FakeLayerShell.calls = []
    ovp._place_panel((100, 50))
    same_calls = list(_FakeLayerShell.calls)
    _FakeLayerShell.calls = []
    ovp._place_panel((120, 50))
    moved_calls = list(_FakeLayerShell.calls)
    _FakeLayerShell.calls = []
    ovp._place_panel((120, 70))
    moved2_calls = list(_FakeLayerShell.calls)
finally:
    ol.GtkLayerShell = _orig_ls
check("place panel: якоря и правый/нижний отступ ставятся один раз",
      sum(1 for c in first_calls if c[0] == "anchor") == 6
      and sum(1 for c in first_calls if c[0] == "margin") == 4, first_calls)
check("place panel: повторная та же позиция — ни одного запроса", same_calls == [])
check("place panel: сдвиг по X — только левый margin",
      moved_calls == [("margin", _FakeLayerShell.Edge.LEFT, 120)], moved_calls)
check("place panel: сдвиг по Y — только верхний margin",
      moved2_calls == [("margin", _FakeLayerShell.Edge.TOP, 70)], moved2_calls)

# Перетаскивание размера: размер меняется сразу, тяжёлая пересборка — нет.
ov = make_ov()
ov.panel_w, ov.panel_h, ov.inner_w = 720, 600, 720 - 44
ov._monitor_geom = _Geom(1920, 1080)
ov._resize = {"px": 100.0, "py": 100.0, "w": 720.0, "h": 600.0,
              "lw": 720.0, "lh": 600.0, "sched": False}
ov._current_panel_pos = lambda: (0, 0)
placed = []
ov._place_panel = lambda pos: placed.append(pos)
rebuilt = []
ov.ensure_rebuilt = lambda: rebuilt.append(1)
ov.invalidate = lambda: rebuilt.append("invalidate")
win_calls = []
ov.win = type("W", (), {
    "set_size_request": lambda self, w, h: win_calls.append((w, h)),
    "queue_draw": lambda self: win_calls.append("draw"),
})()
ev = type("E", (), {"x_root": 150.0, "y_root": 80.0})()
check("resize motion: размер обновляется сразу",
      ov._resize_motion(ev) is True and (ov.panel_w, ov.panel_h) == (770, 580),
      (ov.panel_w, ov.panel_h))
check("resize motion: без пересборки карточек на каждый пиксель", rebuilt == [], rebuilt)
check("resize motion: геометрия окна применяется пакетом в простое",
      win_calls == [] and placed == [], (win_calls, placed))
call_ok = ov._resize_apply()
check("resize apply: размер окна и позиция одним пакетом",
      call_ok is False and win_calls == [(770, 580), "draw"] and placed == [(0, 0)],
      (win_calls, placed))

# Снимок кадра для плавного ресайза (RecordingSurface) рисуется масштабом.
import cairo as _cairo
ovs = make_ov()
ovs.panel_w, ovs.panel_h, ovs.inner_w = 720, 600, 720 - 44
ovs.chrome = {}


def _draw_rec(cr):
    cr.set_source_rgba(1.0, 0.0, 0.0, 1.0)
    cr.rectangle(0.0, 0.0, 720.0, 600.0)
    cr.fill()


ovs._draw_panel = _draw_rec
snap = ovs._capture_resize_surface()
check("resize snapshot: RecordingSurface записан", snap is not None)
ovs._resize = {"lw": 720.0, "lh": 600.0}
ovs._resize_surface = snap
ovs.panel_w, ovs.panel_h = 800, 500
ovs.big_open = False
ovs.ensure_rebuilt = lambda: None
ovs._input_rects = lambda: []
ovs._set_input_region = lambda *a, **k: None
_img = _cairo.ImageSurface(_cairo.FORMAT_ARGB32, 800, 500)
_cr = _cairo.Context(_img)
_ok = ovs._on_draw(None, _cr)
_img.flush()
_off = 250 * _img.get_stride() + 400 * 4
_b, _g, _r, _a = bytes(_img.get_data())[_off:_off + 4]
check("resize preview: кадр рисуется масштабированным снимком без draw_panel",
      _ok is True and _r > 200 and _g < 30 and _b < 30, (_r, _g, _b, _a))


print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
