import sys, os, types
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("NADE_SHEET_HOME", REPO)
import overlay_win as ow
import nade_config as ncfg

fails = []
def check(name, cond, extra=""):
    if cond: print("PASS", name)
    else:
        print("FAIL", name, extra); fails.append(name)

# ---------- 1. hotkeys parsing ----------
ov = ow.WinOverlay.__new__(ow.WinOverlay)
ov.cfg = ncfg.normalize_config({})
ov._hotkeys = []
ov._build_hotkeys()
h = {aid: (mods, code) for mods, code, aid in ov._hotkeys}
check("hotkey toggle exists", "toggle" in h)
check("hotkey toggle = Super+F1(0x70)", h["toggle"][0] == frozenset({"Super"}) and h["toggle"][1] == 0x70, str(h.get("toggle")))
check("hotkey toggle_help = Super+Shift+F1", h["toggle_help"][0] == frozenset({"Super", "Shift"}) and h["toggle_help"][1] == 0x70)
check("hotkey count == 19 (крупный кадр — кнопкой на карточке)", len(ov._hotkeys) == 19,
      str(len(ov._hotkeys)))
check("крупный кадр не занимает бинд (кнопка ↗ на карточке)", "toggle_big" not in h,
      str(h.get("toggle_big")))
check("vk letters/keys", ow.WinOverlay._vk_for_key("A") == 0x41 and ow.WinOverlay._vk_for_key("F12") == 0x7B and ow.WinOverlay._vk_for_key("F24") == 0x87 and ow.WinOverlay._vk_for_key("space") == 0x20)

# ---------- 2. match_hotkey returns (aid, has_super) ----------
ow._GetAsyncKeyState = lambda vk: -32768 if vk == 0x5B else 0
m = ov._match_hotkey(0x70)
check("match_hotkey Super+F1 -> toggle/True", m == ("toggle", True), repr(m))
m2 = ov._match_hotkey(0x71)  # F2 without shift: Super+F2 -> next_map
check("match_hotkey Super+F2 -> next_map", m2 == ("next_map", True), repr(m2))
m3 = ov._match_hotkey(0x41)  # A without mods: no match
check("match_hotkey plain A -> None", m3 is None, repr(m3))

# ---------- 2b. бинды на кнопки мыши ----------
XDOWN, XUP = 0x020B, 0x020C
WBUT = 0x020A  # WM_MOUSEWHEEL
ovm = ow.WinOverlay.__new__(ow.WinOverlay)
ovm.cfg = ncfg.normalize_config({"keybinds": {"toggle": "Mouse4", "next_map": "Ctrl+Mouse5",
                                              "next_page": "WheelUp"}})
ovm._hotkeys = []
ovm._mouse_hotkeys = []
ovm._mouse_pressed = set()
ovm._wheel_ts = 0.0
ovm.visible = False
ovm._cursor_on_overlay = False
ovm._build_hotkeys()
mh = {aid: (mods, token) for mods, token, aid in ovm._mouse_hotkeys}
check("mouse hotkeys built", mh.get("toggle") == (frozenset(), "Mouse4")
      and mh.get("next_map") == (frozenset({"Ctrl"}), "Mouse5")
      and mh.get("next_page") == (frozenset(), "WheelUp"), str(mh))
check("mouse binds do not leak into keyboard hotkeys",
      all(code != "Mouse4" for _, code, _ in ovm._hotkeys), str(ovm._hotkeys))

_orig_ask = ow._GetAsyncKeyState
ow._GetAsyncKeyState = lambda vk: 0  # ничего не зажато
check("plain Mouse4 press -> toggle", ovm._on_mouse_event(XDOWN, 1 << 16) == "toggle")
check("held Mouse4 doesn't repeat", ovm._on_mouse_event(XDOWN, 1 << 16) is None)
check("Mouse4 release clears state", ovm._on_mouse_event(XUP, 1 << 16) is None and not ovm._mouse_pressed)
check("Mouse4 press again -> toggle", ovm._on_mouse_event(XDOWN, 1 << 16) == "toggle")
ovm._mouse_pressed.clear()
check("other XBUTTON ignored", ovm._on_mouse_event(XDOWN, 2 << 16) is None)
check("left click is not a bound action", ovm._on_mouse_event(0x0201, 0) is None)
check("wheel up -> next_page", ovm._on_mouse_event(WBUT, 120 << 16) == "next_page")
check("wheel burst is throttled", ovm._on_mouse_event(WBUT, 120 << 16) is None)
ovm._wheel_ts = 0.0
check("wheel down has no bind", ovm._on_mouse_event(WBUT, (-120 & 0xFFFF) << 16) is None)

# модификаторы: Ctrl+Mouse5
ow._GetAsyncKeyState = lambda vk: -32768 if vk == 0x11 else 0
ovm._mouse_pressed.clear()
check("Ctrl+Mouse5 -> next_map", ovm._on_mouse_event(XDOWN, 2 << 16) == "next_map")
ovm._mouse_pressed.clear()
ow._GetAsyncKeyState = lambda vk: -32768 if vk in (0x5B, 0x11) else 0
check("extra modifiers block the bind", ovm._on_mouse_event(XDOWN, 2 << 16) is None)

# клик по интерфейсу оверлея не должен срабатывать как бинд
ow._GetAsyncKeyState = lambda vk: 0
ovm.visible = True
ovm._cursor_on_overlay = True
ovm._mouse_pressed.clear()
check("click on overlay ui -> no bind", ovm._on_mouse_event(XDOWN, 1 << 16) is None)
ovm._cursor_on_overlay = False
check("click outside overlay -> bind", ovm._on_mouse_event(XDOWN, 1 << 16) == "toggle")
ovm.visible = False

# Win+Mouse4: отпускание Win проглатывается, чтобы не открылось «Пуск»
ovm.cfg = ncfg.normalize_config({"keybinds": {"toggle": "Super+Mouse4"}})
ovm._build_hotkeys()
ovm._mouse_pressed.clear()
ovm._win_used = False
ow._GetAsyncKeyState = lambda vk: -32768 if vk == 0x5B else 0
check("Win+Mouse4 -> toggle", ovm._on_mouse_event(XDOWN, 1 << 16) == "toggle")
check("Win+Mouse4 sets win_used", ovm._win_used is True)
ow._GetAsyncKeyState = _orig_ask

# экранные подписи
ovm.cfg = ncfg.normalize_config({"keybinds": {"toggle": "Super+Mouse4", "next_map": "Mouse4"}})
check("kb_short shows Win+M4", ovm._kb_short("toggle") == "Win+M4", ovm._kb_short("toggle"))
check("kb_short shows M4", ovm._kb_short("next_map") == "M4", ovm._kb_short("next_map"))

# ---------- 2c. выгрузка оверлея кнопкой из панели «?» ----------
class _QuitRoot:
    def __init__(self):
        self.calls = []

    def after(self, ms, fn=None):
        self.calls.append(("after", ms))
        return "t1"

    def after_cancel(self, tid):
        self.calls.append(("cancel", tid))


ovq = ow.WinOverlay.__new__(ow.WinOverlay)
ovq.root = _QuitRoot()
ovq._quit_armed = False
ovq._quit_timer = None
ovq.visible = True
ovq.render = lambda: None
ovq.status = lambda: {"ok": True, "visible": True}
ovq._quit_command("ask")
check("quit ask only arms the confirmation",
      ovq._quit_armed is True and ("after", 5000) in ovq.root.calls
      and ("after", 60) not in ovq.root.calls, str(ovq.root.calls))
check("quit ask keeps the overlay running", ("after", 60) not in ovq.root.calls)
ovq._quit_command("ask")
check("second quit ask schedules exit",
      ovq._quit_armed is False and ("after", 60) in ovq.root.calls, str(ovq.root.calls))
ovq.root.calls.clear()
ovq._quit_command(None)
check("plain quit exits immediately", ("after", 60) in ovq.root.calls, str(ovq.root.calls))
ovq.root.calls.clear()
ovq._quit_command("ask")
ovq._disarm_quit()
check("disarm resets the confirmation", ovq._quit_armed is False)

# IPC-файл порта удаляется, иначе оверлей «запущен» и после выхода.
_tmp_ipc = __import__("tempfile").mkdtemp(prefix="nade-quit-")
_sock_file = ow.Path(_tmp_ipc) / "cs2-nade-sheet.port"
_sock_file.write_text("1234", encoding="ascii")
_orig_sock = ncfg.overlay_socket_path
ncfg.overlay_socket_path = lambda: _sock_file
ovq._ipc = None
ovq._ipc_close()
ncfg.overlay_socket_path = _orig_sock
check("quit removes the ipc port file", not _sock_file.exists())

# ---------- 3. reload preserves map/type/side/page ----------
ov2 = ow.WinOverlay.__new__(ow.WinOverlay)
ov2.cfg = {"layout": {"show_images": True}}
ov2.maps = [{"slug": "mirage"}, {"slug": "inferno"}]
ov2.map_slug, ov2.gtype, ov2.side, ov2.page = "inferno", "smoke", "t", 3
ov2._img_cache = {"x": 1}
def fake_load_data():
    ov2.map_slug, ov2.gtype, ov2.side = "mirage", "all", "all"
ov2._load_data = fake_load_data
ov2.reload_config_only = lambda: None
ov2._load_favorites = lambda: None
ov2._validate = lambda: None
rendered = []
ov2.render = lambda: rendered.append(1)
ov2.reload_all()
check("reload preserves selection", (ov2.map_slug, ov2.gtype, ov2.side, ov2.page) == ("inferno", "smoke", "t", 3),
      str((ov2.map_slug, ov2.gtype, ov2.side, ov2.page)))
check("reload cleared image cache and rendered", ov2._img_cache == {} and rendered == [1])

# reload with unknown map falls back to loaded map
ov2.map_slug = "nope"
ov2._load_data = fake_load_data
ov2.reload_all()
check("reload unknown map -> fallback", ov2.map_slug == "mirage", ov2.map_slug)

# ---------- 4. LRU image cache ----------
class FakePath:
    def __init__(self, name="x"): self.name = name
    def is_file(self): return True
    def __str__(self): return self.name
class FakeIm:
    def draft(self, m, sz): return self
    def convert(self, m): return self
    def resize(self, sz, r, **kw): return self
class FakeImage:
    LANCZOS = 1
    @staticmethod
    def open(p): return FakeIm()
class FakeOps:
    """ImageOps.fit: PIL на Windows ставится вместе с Tk, поэтому ветка
    «обрезка краёв» (cover) должна проверяться и без настоящего PIL."""
    calls = []
    @staticmethod
    def fit(im, size, **kw):
        FakeOps.calls.append((size, kw.get("centering")))
        return im
class FakePhoto:
    def __init__(self, im): pass
class FakeImageTk:
    PhotoImage = FakePhoto
ow.Image, ow.ImageTk, ow.ImageOps = FakeImage, FakeImageTk, FakeOps
ov3 = ow.WinOverlay.__new__(ow.WinOverlay)
ov3._img_cache = ow.OrderedDict(); ov3._img_cache_max = 8
ov3._img_path = lambda rid: FakePath()
for i in range(30):
    ov3._get_photo(FakePath(f"r{i}"), 10, 10)
check("LRU cache bounded to max", len(ov3._img_cache) == 8, str(len(ov3._img_cache)))
check("LRU keeps newest", f"r29:10x10" in ov3._img_cache and "r0:10x10" not in ov3._img_cache)
# access promotes
ov3._get_photo(FakePath("r22"), 10, 10)
ov3._get_photo(FakePath("r30"), 10, 10)
check("LRU promotes on access", "r22:10x10" in ov3._img_cache and "r23:10x10" not in ov3._img_cache, str(list(ov3._img_cache)))
# Фото заполняет рамку с обрезкой краёв (cover) и центрированием, а не тянется.
check("photo is cropped to the box (cover)", FakeOps.calls[-1] == ((10, 10), (0.5, 0.5)),
      str(FakeOps.calls[-1:]))
# Без ImageOps (старый PIL) остаётся обычное масштабирование.
ow.ImageOps = None
ov3._img_cache.clear()
ov3._get_photo(FakePath("fallback"), 10, 10)
check("without ImageOps the photo is resized", "fallback:10x10" in ov3._img_cache)
ow.ImageOps = FakeOps

# ---------- 5. DPI helpers ----------
ov4 = ow.WinOverlay.__new__(ow.WinOverlay)
ov4.dpi = 1.5
class Font:
    def measure(self, t): return int(round(len(t) * 8 * 1.5))  # физические px
    def metrics(self, name): return int(18 * 1.5)
class Cv:
    def __init__(self): self.kw = None
    def create_text(self, *a, **kw): self.kw = kw
ov4.canvas = Cv()
ov4._text(10, 20, "hi", Font(), "#fff", width=100)
check("_text width scaled to physical", ov4.canvas.kw["width"] == 150, str(ov4.canvas.kw))
check("_lh converts to logical", abs(ov4._lh(Font()) - 18.0) < 1e-6, str(ov4._lh(Font())))
check("_ms converts to logical", abs(ov4._ms(Font(), "abcd") - 32.0) < 1e-6, str(ov4._ms(Font(), "abcd")))
# 20 символов по 8 логических px = 160 px: в строку 100 px влезает 12 символов,
# значит 12 + 8 -> 2 строки (как и у Tk с этим шрифтом). Ширина строки считается
# в тех же целых пикселях, что передаются create_text.
check("_wrap_lines logical width", ov4._wrap_lines("x" * 20, Font(), 100) == 2, str(ov4._wrap_lines("x" * 20, Font(), 100)))
# обычный текст: слова не рвутся, перенос только по пробелам (aaa bbb = 56 px)
check("_wrap_lines по словам",
      ov4._wrap_lines("aaa bbb ccc", Font(), 60) == 2,
      str(ov4._wrap_lines("aaa bbb ccc", Font(), 60)))
check("_wrap_lines: пустая строка — 0 строк", ov4._wrap_lines("", Font(), 60) == 0)
# Tk засчитывает и пробел после слова: «aa bb» ровно в 40 px влезает (последнее
# слово — конец строки), а «aa bb cc» уже нет.
check("_wrap_lines: ровно в ширину — одна строка", ov4._wrap_lines("aa bb", Font(), 40) == 1,
      str(ov4._wrap_lines("aa bb", Font(), 40)))
check("_wrap_lines: пробел после слова учитывается", ov4._wrap_lines("aa bb cc", Font(), 40) == 2,
      str(ov4._wrap_lines("aa bb cc", Font(), 40)))

# ---------- 6. click-through exstyle transitions ----------
ow.IS_WIN = True
state = {"ex": 0x00080000, "calls": []}
ow._GetWindowLong = lambda h, idx: state["ex"]
def fake_set(h, idx, val):
    state["ex"] = val; state["calls"].append(val); return 0
ow._SetWindowLong = fake_set
sp_calls = []
ow._SetWindowPos = lambda *a: sp_calls.append(a) or 1
ov5 = ow.WinOverlay.__new__(ow.WinOverlay)
ov5._hwnd = lambda: 123
ov5._last_ex = None; ov5.search_active = False; ov5.mouse_mode = False
ov5._set_click_through(True)
check("through=True sets TRANSPARENT|NOACTIVATE|LAYERED|TOOLWINDOW",
      (state["ex"] & ow.WS_EX_TRANSPARENT) and (state["ex"] & ow.WS_EX_NOACTIVATE)
      and (state["ex"] & ow.WS_EX_LAYERED) and (state["ex"] & ow.WS_EX_TOOLWINDOW), hex(state["ex"]))
n = len(state["calls"])
ov5._set_click_through(True)
check("repeat same state -> no SetWindowLongPtr call", len(state["calls"]) == n)
ov5.mouse_mode = True; ov5._update_click_through()
check("mouse_mode -> not transparent, NOACTIVATE kept", not (state["ex"] & ow.WS_EX_TRANSPARENT) and (state["ex"] & ow.WS_EX_NOACTIVATE), hex(state["ex"]))
ov5.mouse_mode = False; ov5.search_active = True; ov5._update_click_through()
check("search -> not transparent, NOACTIVATE cleared", not (state["ex"] & ow.WS_EX_TRANSPARENT) and not (state["ex"] & ow.WS_EX_NOACTIVATE), hex(state["ex"]))
ov5.search_active = False; ov5._update_click_through()
check("after search -> transparent + NOACTIVATE restored", (state["ex"] & ow.WS_EX_TRANSPARENT) and (state["ex"] & ow.WS_EX_NOACTIVATE), hex(state["ex"]))
ov5._last_ex = None
state["calls"].clear()
ov5._set_click_through(False)
check("SetWindowPos called with HWND_TOPMOST", sp_calls and sp_calls[-1][1] == -1 and sp_calls[-1][6] == (ow.SWP_NOMOVE | ow.SWP_NOSIZE | ow.SWP_NOACTIVATE), str(sp_calls[-1]) if sp_calls else "none")

# ---------- 7. click hit test honours dpi ----------
ov6 = ow.WinOverlay.__new__(ow.WinOverlay)
ov6.dpi = 1.5; ov6.visible = True
ov6.hits = [{"key": "k", "rect": (10, 10, 20, 20), "cmd": "toggle_images", "arg": None}]
got = []
ov6.handle_command = lambda req: got.append(req) or {"ok": True}
class Ev: pass
e = Ev(); e.x, e.y = int(15 * 1.5), int(15 * 1.5)
ov6._on_click(e)
check("_on_click maps physical->logical and dispatches", got == [{"cmd": "toggle_images"}], str(got))
e2 = Ev(); e2.x, e2.y = 5, 5
ov6._on_click(e2)
check("_on_click outside -> ignored", len(got) == 1)

# ---------- 8. poll cursor toggles lenticular click-through ----------
ow.IS_WIN = True
ov7 = ow.WinOverlay.__new__(ow.WinOverlay)
ov7.dpi = 1.0; ov7.visible = True; ov7.mouse_mode = False; ov7.search_active = False
ov7._ticks = 0
ov7.hits = [{"key": "k", "rect": (10, 10, 20, 20), "cmd": "x", "arg": None}]
ov7.hover = None
class R:
    def winfo_rootx(self): return 100
    def winfo_rooty(self): return 50
    def after(self, ms, fn): self.pending = (ms, fn)
    def configure(self, **kw): pass
ov7.root = R()
cur = {"x": 500, "y": 500}
ov7._cursor_logical = lambda: ((cur["x"] - 100) / ov7.dpi, (cur["y"] - 50) / ov7.dpi)
seen = []
ov7._set_click_through = lambda t: seen.append(t)
ov7._set_hover = lambda k: setattr(ov7, "hover", k)
ov7._poll_cursor()
check("poll: cursor away -> through=True, hover None", seen[-1] is True and ov7.hover is None, str(seen))
cur["x"], cur["y"] = 115, 65
ov7._poll_cursor()
check("poll: cursor over chip -> through=False, hover set", seen[-1] is False and ov7.hover == "k", f"{seen} {ov7.hover}")
cur["x"], cur["y"] = 500, 500
ov7._poll_cursor()
check("poll: cursor leaves -> through=True again", seen[-1] is True and ov7.hover is None)
ov7.mouse_mode = True
cur["x"], cur["y"] = 115, 65
ov7._poll_cursor()
check("poll: mouse_mode -> poll doesn't touch click-through", len(seen) == 3, str(seen))

# ---------- 8b. show/hide: Tk-путь, если нативное окно недоступно ----------
class _FakeRoot:
    def __init__(self):
        self.calls = []

    def deiconify(self):
        self.calls.append("deiconify")

    def lift(self):
        self.calls.append("lift")

    def withdraw(self):
        self.calls.append("withdraw")

    def after(self, ms, fn=None):
        self.calls.append(("after", ms))


ov_sh = ow.WinOverlay.__new__(ow.WinOverlay)
ov_sh.root = _FakeRoot()
ov_sh.visible = True
ov_sh.search_active = False
ov_sh.help_open = True
ov_sh._last_ex = (True, False)
ov_sh._apply_geometry = lambda: ov_sh.root.calls.append("geometry")
ov_sh.render = lambda: ov_sh.root.calls.append("render")
ov_sh._update_click_through = lambda: None
ov_sh._raise_topmost = lambda: None
ov_sh.hide()
check("hide: visible=False", ov_sh.visible is False)
check("hide: falls back to withdraw", "withdraw" in ov_sh.root.calls, str(ov_sh.root.calls))
ov_sh._show()
check("show: visible=True", ov_sh.visible is True)
check("show: falls back to deiconify", "deiconify" in ov_sh.root.calls, str(ov_sh.root.calls))
check("show: geometry applied before deiconify",
      ov_sh.root.calls.index("geometry") < ov_sh.root.calls.index("deiconify"), str(ov_sh.root.calls))
check("show: schedules click-through/topmost/render",
      sum(1 for c in ov_sh.root.calls if isinstance(c, tuple)) >= 3, str(ov_sh.root.calls))
check("no-windows: _window_visible is False", ow.WinOverlay._window_visible(ov_sh) is False)

# show: нативный показ не отменяет Tk-путь — работают оба механизма
ov_both = ow.WinOverlay.__new__(ow.WinOverlay)
ov_both.root = _FakeRoot()
ov_both.visible = False
ov_both.search_active = False
ov_both.help_open = False
ov_both._last_ex = None
ov_both._apply_geometry = lambda: ov_both.root.calls.append("geometry")
ov_both.render = lambda: None
ov_both._update_click_through = lambda: None
ov_both._raise_topmost = lambda: None
ov_both._native_show = lambda: True
ov_both._native_hide = lambda: True
ov_both._show()
check("show: deiconify runs even when native show works",
      "deiconify" in ov_both.root.calls, str(ov_both.root.calls))
ov_both.hide()
check("hide: withdraw runs even when native hide works",
      "withdraw" in ov_both.root.calls and ov_both.visible is False, str(ov_both.root.calls))

# ---------- 8c. хук клавиатуры кладёт действия в очередь, а не в Tk ----------
import queue as _queue

ov_q = ow.WinOverlay.__new__(ow.WinOverlay)
ov_q.root = _FakeRoot()
ov_q.visible = False          # скрытый оверлей обязан забирать бинды
ov_q._ticks = 0
ov_q._hotkeys_q = _queue.Queue()
ov_q._hotkeys_q.put("toggle")
ov_q._hotkeys_q.put("next_map")
_q_seen = []
ov_q._do_action = lambda aid: _q_seen.append(aid)
ov_q._poll_cursor()
check("poll drains hotkey queue even when hidden", _q_seen == ["toggle", "next_map"], str(_q_seen))
check("poll reschedules itself",
      any(isinstance(c, tuple) and c[0] == "after" for c in ov_q.root.calls), str(ov_q.root.calls))
import inspect as _inspect
_hook_src = _inspect.getsource(ow.WinOverlay._install_keyboard_hook)
check("hook does not call Tk directly", "root.after" not in _hook_src)
check("hook queues the action with a timestamp (для lastActionMs)",
      "_hotkeys_q.put((aid, time.perf_counter()))" in _hook_src)

# ---------- 8c. topmost: без окон выше Z-порядок не трогаем ----------
ow.IS_WIN = True
_tp_calls = []
ow._SetWindowPos = lambda *a: _tp_calls.append(a) or 1
_ov_tp = ow.WinOverlay.__new__(ow.WinOverlay)
_ov_tp.visible = True
_ov_tp._hwnd = lambda: 4242
_ov_tp._last_ex = True
_ov_tp.search_active = False
ow._GetWindow = lambda hwnd, cmd: 0
_ov_tp._raise_topmost()
check("topmost: панель уже сверху — SetWindowPos не вызывается", _tp_calls == [], str(_tp_calls))
ow._GetWindow = lambda hwnd, cmd: 777
_ov_tp._raise_topmost()
check("topmost: над панелью есть окно — поднимаем",
      bool(_tp_calls) and _tp_calls[-1][1] == ow.HWND_TOPMOST, str(_tp_calls))

# ---------- 9. безопасный режим: fallback запускается как <exe> --overlay --safe ----------
_launched = []
_RealPopen = ow.subprocess.Popen


class _FakePopen:
    def __init__(self, cmd, **kw):
        _launched.append((list(cmd), dict(kw)))


ow.subprocess.Popen = _FakePopen
_had_frozen = hasattr(sys, "frozen")
_old_frozen = getattr(sys, "frozen", None)
sys.frozen = True
try:
    _ok = ow._safe_launch()
finally:
    ow.subprocess.Popen = _RealPopen
    if _had_frozen:
        sys.frozen = _old_frozen
    else:
        del sys.frozen
check("safe_launch uses <exe> --overlay --safe",
      bool(_ok and _launched and _launched[0][0][-2:] == ["--overlay", "--safe"]), str(_launched))
check("safe_launch keeps cwd", bool(_launched and _launched[0][1].get("cwd")), str(_launched))

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
