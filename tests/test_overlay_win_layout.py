import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("NADE_SHEET_HOME", REPO)
import overlay_win as ow
import nade_config as ncfg

fails = []


def check(name, cond, extra=""):
    if cond:
        print("PASS", name)
    else:
        print("FAIL", name, extra)
        fails.append(name)


class Font:
    def __init__(self, char_w=7.0, line_h=16.0):
        self.cw = char_w
        self.lh = line_h

    def measure(self, text):
        return int(round(len(str(text)) * self.cw))

    def metrics(self, name):
        return int(self.lh)


class BoomCanvas:
    def __getattr__(self, name):
        raise AssertionError(f"_layout_for_width touched canvas: {name}")


def make_ov(width=720, height=1048, maps=None):
    ov = ow.WinOverlay.__new__(ow.WinOverlay)
    ov.cfg = ncfg.normalize_config({"layout": {"panel_width": 720}})
    ov.cfg["layout"]["show_images"] = True
    ov.dpi = 1.0
    ov.panel_w = width
    ov.panel_h = height
    ov.canvas = BoomCanvas()
    ov.f_title = Font(8, 18)
    ov.f_sub = Font(6, 12)
    ov.f_chip = Font(7, 15)
    ov.f_small = Font(6, 12)
    ov.f_card_title = Font(8, 16)
    ov.f_meta = Font(6.5, 13)
    ov.f_mono = Font(7, 13)
    ov.f_star = Font(9, 17)
    ov.f_help = Font(7, 14)
    ov.images = False
    ov.hide_video = False
    ov.hide_setpos = False
    ov.focus_mode = False
    ov._resize = None
    ov.search_active = False
    ov.mouse_mode = False
    ov.help_open = False
    ov.fav_only = False
    ov.query = ""
    ov.page = 0
    ov.total = 1267
    ov.lineups = []
    ov._by_id = {}
    ov.favorites = {}
    raw = json.loads(ncfg.DATA_PATH.read_text(encoding="utf-8"))
    ov.meta = raw.get("meta") or {}
    ov.lineups = list(raw.get("lineups") or [])
    counts = {}
    for r in ov.lineups:
        counts[r["map"]] = counts.get(r["map"], 0) + 1
    names = {m["slug"]: m["name"] for m in (ov.meta.get("maps") or [])}
    if maps is None:
        maps = ["mirage", "inferno", "nuke", "ancient", "anubis", "dust2", "overpass",
                "vertigo", "train", "cache", "cobblestone", "office", "italy"]
    ov.maps = [{"slug": s, "name": names.get(s, s.title()), "count": counts.get(s, 10)}
               for s in maps]
    ov.map_slug = maps[0]
    ov.gtype = "all"
    ov.side = "all"
    ov._fav_ids = lambda: set()
    ov._count = lambda ms=None, side="all", typ="all": 50
    ov._img_path = lambda rid: type("P", (), {"is_file": lambda self: False})()
    return ov


def overlap(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw <= bx or bx + bw <= ax or ay + ah <= by or by + bh <= ay)


def inside(r, w, h):
    x, y, rw, rh = r
    return x >= 0 and y >= 0 and x + rw <= w + 0.01 and y + rh <= h + 0.01


# «setpos: выкл»: карточки без фото и без своей заметки из выдачи убираются.
_ov_sp = make_ov(width=720)
_all = _ov_sp._filtered()
_ov_sp.hide_setpos = True
_sp = _ov_sp._filtered()
_dropped = [r for r in _all if r["id"] not in {x["id"] for x in _sp}]
check("hide_setpos убирает карточки без фото", 0 < len(_dropped) < len(_all),
      f"{len(_dropped)} из {len(_all)}")
check("hide_setpos: убранные — без фото и не свои",
      all(not r.get("custom") and not ncfg.lineup_frames(r["id"]) for r in _dropped),
      [r["id"] for r in _dropped if r.get("custom")
       or ncfg.lineup_frames(r["id"])][:5])

for width in (720, 520, 420):
    ov = make_ov(width=width)
    flt = ov._filtered()
    pages = ov._layout_for_width(flt)
    chips = [h for h in ov.hits if h["key"].startswith(("map:", "type:", "side:", "fav_filter"))]
    types = [h for h in chips if h["key"].startswith("type:")]
    sides = [h for h in chips if h["key"].startswith(("side:", "fav_filter"))]
    maps = [h for h in chips if h["key"].startswith("map:")]
    check(f"w={width}: all 13 maps, 5 types, 4 side chips present",
          len(maps) == 13 and len(types) == 5 and len(sides) == 4,
          f"maps={len(maps)} types={len(types)} sides={len(sides)}")
    # no overlaps among any hit rects
    bad = []
    for i in range(len(ov.hits)):
        for j in range(i + 1, len(ov.hits)):
            if overlap(ov.hits[i]["rect"], ov.hits[j]["rect"]):
                bad.append((ov.hits[i]["key"], ov.hits[j]["key"]))
    check(f"w={width}: no overlapping hit rects", not bad, str(bad[:4]))
    out = [h["key"] for h in ov.hits if not inside(h["rect"], width, ov.panel_h)]
    check(f"w={width}: all hits inside panel", not out, str(out))
    # rows strictly separated: maps above types above sides above cards
    map_bottom = max(h["rect"][1] + h["rect"][3] for h in maps)
    type_top = min(h["rect"][1] for h in types)
    type_bottom = max(h["rect"][1] + h["rect"][3] for h in types)
    side_top = min(h["rect"][1] for h in sides)
    side_bottom = max(h["rect"][1] + h["rect"][3] for h in sides)
    check(f"w={width}: rows stack in order maps<types<sides<cards",
          map_bottom <= type_top and type_bottom <= side_top and side_bottom < ov._cards_top,
          f"{map_bottom} {type_top} {type_bottom} {side_top} {side_bottom} {ov._cards_top}")
    # Подзаголовок с версией не заезжает под поле поиска и виден на любом шрифте.
    sub = ov._subtitle_text()
    sub_w = ov._ms(ov.f_sub, ov._elide(sub, ov.f_sub, ov._sub_max_w))
    sx = ov._search_rect[0]
    check(f"w={width}: subtitle doesn't run under search",
          ov._sub_y != 43.0 or 22.0 + 14.0 + sub_w <= sx + 0.01,
          f"sub_w={sub_w} search_x={sx} sub_y={ov._sub_y}")
    check(f"w={width}: subtitle shows the build version",
          ("v" + ncfg.APP_VERSION) in sub, sub)
    # "Найдено" area is reserved: side chips do not reach the found text
    found_w = ov._ms(ov.f_sub, ov._found_pos[2])
    check(f"w={width}: side chips reserve room for 'Найдено'",
          all(h["rect"][0] + h["rect"][2] <= width - 22 - found_w - 13.5 for h in sides),
          str([(h["key"], h["rect"]) for h in sides]))
    # cards never overlap footer
    over = []
    for pi, pg in enumerate(pages):
        y = ov._cards_top
        for r in pg:
            m = r["_m"] if "_m" in r else ov._card_metrics(r)
            bottom = y + m["height"] if not over else bottom
            if y + m["height"] > ov._cards_bottom + 0.01 and len(pg) > 1:
                over.append((pi, r["id"]))
            y += m["height"] + 10.0
    check(f"w={width}: multi-card pages fit above footer", not over, str(over[:3]))
    check(f"w={width}: card heights >= 60 and pages non-empty",
          pages and all(r["_m"]["height"] >= 60 for pg in pages for r in pg))
    # labels stored, not drawn
    check(f"w={width}: 3 labels recorded", [l[0] for l in ov._labels] == ["КАРТА", "ТИП", "СТОРОНА"])


# long text fitting: description/title must be truncated to computed lines
ov = make_ov(width=520)
long_desc = "Очень длинное описание раскидки " * 40
r = {"id": "x1", "map": "mirage", "type": "smoke", "side": "t",
     "titleFrom": "Очень длинное название места откуда кидать гранату " * 3,
     "titleTo": "Очень длинное название места куда она упадёт " * 3,
     "description": long_desc, "technique": "left_jump", "movement": "running",
     "precision": "very_precise", "airTime": 2.1, "console": "setpos 1 2 3; setang 4 5 6"}
m = ov._card_metrics(r)
check("long title truncated to <= 3 lines",
      ov._wrap_lines(m["title"], ov.f_card_title, m["cw"]) <= 3 and m["title"].endswith("…"),
      m["title"][-40:])
check("long desc (no image) truncated to <= 6 lines",
      m["desc"].endswith("…") and ov._wrap_lines(m["desc"], ov.f_small, m["col_w"]) <= 6,
      f"desc_lines={ov._wrap_lines(m['desc'], ov.f_small, m['col_w'])}")
check("card height covers title+body",
      m["height"] >= 11 + 21 + 6 + m["title_h"] + 7 + 11 + 11, str(m["height"]))
# image card: description must be clamped to the image height
ow.Image = object()
ow.ImageTk = object()
ov.images = True
ov._img_path = lambda rid: type("P", (), {"is_file": lambda self: True})()
m2 = ov._card_metrics(dict(r, id="x2"))
desc_lines = ov._wrap_lines(m2["desc"], ov.f_small, m2["col_w"])
overhead = (ov._wrap_lines(m2["guide"], ov.f_small, m2["col_w"]) * 12 + 4
            + (ov._wrap_lines(m2["console"], ov.f_mono, m2["col_w"] - 16) * 13 + 14 + 5))
check("image card shows only the throw line",
      bool(m2.get("guide")) and "На бегу" in m2["guide"] and "Встань" not in m2["guide"],
      m2.get("guide"))
check("images on -> uses image column", m2["use_img"] and m2["title_h"] > 0 and m2["col_w"] < m2["cw"])
check("image card grows to fit full guide when needed",
      m2["height"] >= 11 + 21 + 6 + m2["title_h"] + 7 + max(m2["thumb_h"], overhead) + 11,
      f"h={m2['height']} overhead={overhead} thumb={m2['thumb_h']}")

# vk mapping
check("vk ascii letter", ow.WinOverlay._vk_for_key("A") == 0x41)
check("vk non-ascii letter rejected", ow.WinOverlay._vk_for_key("Ф") is None)
check("vk punctuation named", ow.WinOverlay._vk_for_key("minus") == 0xBD and ow.WinOverlay._vk_for_key("Escape") == 0x1B)


class FakeUser32:
    @staticmethod
    def VkKeyScanW(ch):
        return {";": 0xBA}.get(ch, 0xFFFF)


ow.IS_WIN = True
ow.user32 = FakeUser32()
check("vk single-char punctuation via VkKeyScanW", ow.WinOverlay._vk_for_key(";") == 0xBA)
ow.IS_WIN = False
ow.user32 = None

# kb_short shows Win+
ov3 = make_ov()
check("_kb_short uses Win+", ov3._kb_short("toggle") == "Win+F1", ov3._kb_short("toggle"))

# панель «?»: кнопка выгрузки оверлея на месте и не наезжает на другие
for width in (720, 520, 420):
    ov4 = make_ov(width=width)
    ov4.help_open = True
    ov4._layout_for_width(ov4._filtered())
    hits = {h["key"]: h for h in ov4.hits}
    q = hits.get("help_quit")
    check(f"w={width}: help panel has quit button", q is not None and q["cmd"] == "quit",
          str(sorted(hits)))
    check(f"w={width}: quit button inside panel",
          q is not None and inside(q["rect"], width, ov4.panel_h), str(q and q["rect"]))
    cl = hits.get("help_close")
    st = hits.get("help_studio")
    bad = [(a, b) for a, ka in (("help_quit", q), ("help_close", cl), ("help_studio", st))
           for b, kb in (("help_quit", q), ("help_close", cl), ("help_studio", st))
           if ka is not None and kb is not None and a < b and overlap(ka["rect"], kb["rect"])]
    check(f"w={width}: quit/close/studio buttons don't overlap", not bad, str(bad))
    check(f"w={width}: quit button asks for confirmation",
          (q or {}).get("arg") == "ask", str(q))

# --- максимум ползунка «Ширина фото»: крупная карточка, одна на экране
ov5 = make_ov()
ov5.images = True
ov5._photo_files = lambda rid: [("a.png", "куда"), ("b.png", "откуда")]
ov5._frame_size = lambda path: (16, 9)
orig_image, orig_imagetk = ow.Image, ow.ImageTk
ow.Image, ow.ImageTk = object, object
try:
    for tw in (432, 460, 700, 1400):
        ov5.cfg["layout"]["thumb_width"] = tw
        ov5._card_cache = {}
        flt = ov5._filtered()
        pages = ov5._layout_for_width(flt)
        m = ov5._card_metrics(flt[0])
        stack = bool(m.get("stack"))
        expect_stack = tw > 460
        check(f"thumb {tw}: stack mode {'on' if expect_stack else 'off'}", stack == expect_stack,
              str({k: m.get(k) for k in ("stack", "thumb_w", "thumb_h", "height")}))
        check(f"thumb {tw}: photo fits the card", m["thumb_w"] <= m["cw"] + 0.01, str(m["thumb_w"]))
        if stack:
            check(f"thumb {tw}: photo fills the card width",
                  abs(m["thumb_w"] - m["cw"]) < 0.01, str((m["thumb_w"], m["cw"])))
            avail_h = ov5._cards_bottom - ov5._cards_top
            check(f"thumb {tw}: one card fits the page height",
                  m["height"] <= avail_h + 0.6, str((m["height"], avail_h)))
            check(f"thumb {tw}: one card per page",
                  all(len(p) == 1 for p in pages), str([len(p) for p in pages][:5]))
            check(f"thumb {tw}: text column is full width",
                  abs(m["col_w"] - m["cw"]) < 0.01, str((m["col_w"], m["cw"])))
            check(f"thumb {tw}: card taller than a 16:9 photo",
                  m["height"] > m["thumb_h"] + 40.0, str((m["height"], m["thumb_h"])))
    ov5.cfg["layout"]["thumb_width"] = 432
    ov5._card_cache = {}
    pages = ov5._layout_for_width(ov5._filtered())
    check("thumb 432: default keeps normal stacked two-per-page cards",
          any(len(p) > 1 for p in pages), str([len(p) for p in pages][:5]))

    # --- ползунок «Высота фото»: заданная высота вместо авто 9:16
    ov5.cfg["layout"]["thumb_width"] = 700
    ov5.cfg["layout"]["thumb_height"] = 0
    ov5._card_cache = {}
    auto_m = ov5._card_metrics(ov5._filtered()[0])
    auto_h = auto_m["thumb_h"]
    check("photo height 0 means auto by the frame aspect", auto_h > 0, str(auto_h))
    ov5.cfg["layout"]["thumb_height"] = 120
    ov5._card_cache = {}
    m = ov5._card_metrics(ov5._filtered()[0])
    check("photo height from Studio is applied", abs(m["thumb_h"] - 120) < 0.5,
          str(m["thumb_h"]))
    check("smaller photo height shrinks the large card", m["height"] < auto_m["height"],
          str((m["height"], auto_m["height"])))
    ov5.cfg["layout"]["thumb_height"] = 400
    ov5._card_cache = {}
    m = ov5._card_metrics(ov5._filtered()[0])
    check("larger photo height grows the card", m["height"] > auto_m["height"],
          str((m["height"], auto_m["height"])))
    check("photo height 400 is kept as is", abs(m["thumb_h"] - 400) < 0.5, str(m["thumb_h"]))
    ov5.cfg["layout"]["thumb_height"] = 1000
    ov5._card_cache = {}
    m = ov5._card_metrics(ov5._filtered()[0])
    avail_h = ov5._cards_bottom - ov5._cards_top
    check("huge photo height is squeezed to the page",
          m["thumb_h"] < 1000 and m["height"] <= avail_h + 0.6,
          str((m["thumb_h"], m["height"], avail_h)))
    check("two frames still share the card width",
          abs(sum(fr["w"] for fr in m["frames"]) - m["thumb_w"]) < 0.5,
          str([fr["w"] for fr in m["frames"]]))
    ov5.cfg["layout"]["thumb_height"] = 0
    ov5._card_cache = {}
    # Авто: кадры делят ширину по пропорциям (высота общая).
    check("auto: frames fill the box too",
          abs(sum(fr["w"] for fr in auto_m["frames"]) - auto_m["thumb_w"]) < 0.5,
          str([fr["w"] for fr in auto_m["frames"]]))

    # Обычная карточка (не крупная): высокая подсказка тоже не вылезает
    # за страницу и не утаскивает карточку за край панели.
    ov5.cfg["layout"]["thumb_width"] = 432
    ov5.cfg["layout"]["thumb_height"] = 1000
    ov5._card_cache = {}
    pages = ov5._layout_for_width(ov5._filtered())
    m = ov5._card_metrics(ov5._filtered()[0])
    avail_h = ov5._cards_bottom - ov5._cards_top
    check("normal card: tall photo is squeezed to the page",
          m["height"] <= avail_h + 0.6, str((m["height"], avail_h)))
    check("normal card: one card per page with a tall photo",
          all(len(p) == 1 for p in pages), str([len(p) for p in pages][:5]))
    ov5.cfg["layout"]["thumb_width"] = 432
    ov5.cfg["layout"]["thumb_height"] = 0
finally:
    ow.Image, ow.ImageTk = orig_image, orig_imagetk

# --- положение панели из конфига (кнопка «гребёнка»)
class FakeRoot:
    def __init__(self):
        self.geo = ""

    def winfo_screenwidth(self):
        return 1920

    def winfo_screenheight(self):
        return 1080

    def geometry(self, g):
        self.geo = g

    def attributes(self, *_a):
        pass


class QuietCanvas:
    def configure(self, **_kw):
        pass


ow._enum_monitor_rects = lambda: []
ov6 = make_ov()
ov6.root = FakeRoot()
ov6.canvas = QuietCanvas()
ov6.cfg["layout"]["panel_width"] = 720
ov6.cfg["layout"]["margin"] = 16
ov6.cfg["layout"]["side"] = "right"
ov6.cfg["layout"]["pos_x"], ov6.cfg["layout"]["pos_y"] = -1, -1
ov6._apply_geometry()
check("auto position: right edge with margin", ov6.root.geo == "720x1048+1184+16", ov6.root.geo)
ov6.cfg["layout"]["pos_x"], ov6.cfg["layout"]["pos_y"] = 100, 50
ov6._apply_geometry()
# панель 1048 px на экране 1080: по вертикали остаётся 32 px хода, поэтому y=32
check("dragged position is applied", ov6.root.geo == "720x1048+100+32", ov6.root.geo)
ov6.cfg["layout"]["pos_x"], ov6.cfg["layout"]["pos_y"] = 5000, 5000
ov6._apply_geometry()
check("dragged position is clamped to the screen", ov6.root.geo == "720x1048+1200+32", ov6.root.geo)
# Крупная карточка: панель сама расширяется под ширину фото, иначе ползунок
# «Ширина фото» упирался бы в ширину панели.
ov6.cfg["layout"]["panel_width"] = 720
ov6.cfg["layout"]["thumb_width"] = 700
ov6.cfg["layout"]["pos_x"], ov6.cfg["layout"]["pos_y"] = -1, -1
ov6._apply_geometry()
check("large photo widens the panel", ov6.root.geo == "776x1048+1128+16", ov6.root.geo)
ov6.cfg["layout"]["thumb_width"] = 432
ov6.cfg["layout"]["panel_width"] = 720
ov6._apply_geometry()
check("normal photo keeps the panel width", ov6.root.geo == "720x1048+1184+16", ov6.root.geo)

# Версия сборки видна в шапке оверлея.
check("subtitle shows the build version",
      ("v" + ncfg.APP_VERSION) in ov6._subtitle_text(), ov6._subtitle_text())

# --- ручки перемещения в шапке
for width in (720, 520):
    ov7 = make_ov(width=width)
    ov7._layout_for_width(ov7._filtered())
    hits = {h["key"]: h for h in ov7.hits}
    mv, hp = hits.get("move_btn"), hits.get("help_btn")
    check(f"w={width}: move handle in the header", mv is not None and mv["cmd"] == "move_panel",
          str(sorted(hits)))
    check(f"w={width}: move handle doesn't cover help",
          mv is not None and hp is not None and not overlap(mv["rect"], hp["rect"]),
          str((mv and mv["rect"], hp and hp["rect"])))
    check(f"w={width}: move handle inside panel",
          mv is not None and inside(mv["rect"], width, ov7.panel_h), str(mv and mv["rect"]))


# ------------------------------------------- «только карточки» и размер панели
ov = make_ov(width=720)
ov.focus_mode = True
flt = ov._filtered()
ov._layout_for_width(flt)
keys = {h["key"] for h in ov.hits}
check("focus: нет чипов, поиска, помощи и подвала",
      not any(k.startswith(("map:", "type:", "side:", "fav_filter", "footer:",
                            "search_box", "help_btn"))
              for k in keys), sorted(k for k in keys if not k.startswith(("fav:", "big:"))))
check("focus: остаются «вернуть панель», «двигать» и угол размера",
      {"focus_btn", "move_btn", "resize_btn"} <= keys, sorted(keys))
check("focus: карточки на всю панель (кроме полосы под уголком ⤡)",
      ov._cards_top == 40.0 and ov._cards_bottom == ov.panel_h - 38.0,
      (ov._cards_top, ov._cards_bottom, ov.panel_h))
rb = next(h for h in ov.hits if h["key"] == "resize_btn")["rect"]
check("focus: угол размера внутри панели", inside(rb, ov.panel_w, ov.panel_h), rb)
mv = next(h for h in ov.hits if h["key"] == "move_btn")["rect"]
fb = next(h for h in ov.hits if h["key"] == "focus_btn")["rect"]
check("focus: «двигать» не наезжает на «вернуть панель»", not overlap(mv, fb), (mv, fb))

ov = make_ov(width=720)
ov._layout_for_width(ov._filtered())
rects = [h for h in ov.hits if h["key"] in ("focus_btn", "resize_btn", "help_btn", "move_btn")]
check("обычный режим: есть «только карточки» и угол размера",
      {h["key"] for h in rects} == {"focus_btn", "resize_btn", "help_btn", "move_btn"},
      [h["key"] for h in rects])
check("обычный режим: кнопки шапки не пересекаются",
      all(not overlap(a["rect"], b["rect"]) for i, a in enumerate(rects)
          for b in rects[i + 1:]), [(h["key"], h["rect"]) for h in rects])


# ручной размер панели: разбор аргумента и сохранение
ov = make_ov(width=720)
check("win: размер «800x900»", ov._parse_size_arg("800x900") == (800, 900))
check("win: размер мусор", ov._parse_size_arg("zzz") == (None, None))
ov._monitor_rect = lambda: (0, 0, 1920, 1080)
ov.saved = []
ov._persist_layout = lambda **kw: ov.saved.append(kw)
ov.root = None
ov.render = lambda: None
ov._set_panel_size(820, 920)
check("win: ручной размер применяется", (ov.panel_w, ov.panel_h) == (820, 920),
      (ov.panel_w, ov.panel_h))
check("win: ручной размер сохраняется",
      ov.saved[-1] == {"panel_width": 820, "panel_height": 920}, ov.saved[-1])
ov._set_panel_size(820, 0)
check("win: 0 по высоте — авто", ov.panel_h > 900 and ov.saved[-1]["panel_height"] == 0,
      (ov.panel_h, ov.saved[-1]))

# высота панели из конфига: 0 — авто, иначе точно
ov = make_ov(width=720)
ov._monitor_rect = lambda: (0, 0, 1920, 1080)
ov.cfg["layout"]["panel_height"] = 640
ov.dpi = 1.0


class _Root:
    def geometry(self, geo):
        self.geo = geo

    def attributes(self, *a):
        pass


ov.root = _Root()
ov.canvas = type("C", (), {"configure": lambda self, **kw: None})()
ov._last_geo = None
ov._apply_geometry()
check("win: panel_height из конфига", ov.panel_h == 640, ov.panel_h)
ov.cfg["layout"]["panel_height"] = 0
ov._apply_geometry()
check("win: panel_height 0 — на весь экран", ov.panel_h > 900, ov.panel_h)

# ---- иконка размера: диагональная двунаправленная стрелка ----


class _IconCanvas:
    def __init__(self):
        self.lines = []
        self.poly = 0

    def create_polygon(self, *a, **kw):
        self.poly += 1
        return self.poly

    def create_line(self, *a, **kw):
        self.lines.append((a, kw))
        return len(self.lines)


ovi = make_ov(width=720)
ovi.canvas = _IconCanvas()
ovi._resize_rect = (100.0, 100.0, 25.0, 22.0)
ovi._resize = None
ovi.hover = None
ovi._draw_resize_button(ovi._theme())
_lines = ovi.canvas.lines
check("иконка размера: диагональ + два наконечника", len(_lines) == 3
      and len(_lines[0][0]) == 4 and len(_lines[1][0]) == 6 and len(_lines[2][0]) == 6,
      _lines)
if len(_lines) == 3:
    _x1, _y1, _x2, _y2 = _lines[0][0]
    _l2 = _lines[1][0]
    _l3 = _lines[2][0]
    check("иконка размера: диагональ ровно наискосок",
          abs((_x2 - _x1) + (_y2 - _y1)) < 0.01 and abs(_x2 - _x1) > 5.0,
          (_x1, _y1, _x2, _y2))
    check("иконка размера: наконечники на обоих концах диагонали",
          abs(_l2[2] - _x2) < 0.01 and abs(_l2[3] - _y2) < 0.01
          and abs(_l3[2] - _x1) < 0.01 and abs(_l3[3] - _y1) < 0.01,
          (_l2, _l3))


# ---- плавные перемещение и размер: коалесинг геометрии и ступени раскладки ----
class _TkRoot:
    def __init__(self):
        self.geos = []
        self.jobs = {}
        self.seq = 0

    def after(self, ms, fn):
        self.seq += 1
        self.jobs[self.seq] = (ms, fn)
        return self.seq

    def after_idle(self, fn):
        self.seq += 1
        self.jobs[self.seq] = ("idle", fn)
        return self.seq

    def after_cancel(self, jid):
        self.jobs.pop(jid, None)

    def run_idle(self):
        for jid, (kind, fn) in list(self.jobs.items()):
            if kind == "idle":
                self.jobs.pop(jid, None)
                fn()

    def run_after(self, ms):
        for jid, (kind, fn) in list(self.jobs.items()):
            if kind == ms:
                self.jobs.pop(jid, None)
                fn()

    def winfo_x(self):
        return 100

    def winfo_y(self):
        return 50

    def geometry(self, g):
        self.geos.append(g)


class _TkCanvas:
    def __init__(self):
        self.cfg = []

    def configure(self, **kw):
        self.cfg.append(kw)


def _tk_ov(w=720, h=900):
    o = ow.WinOverlay.__new__(ow.WinOverlay)
    o.cfg = ncfg.normalize_config({"layout": {"panel_width": w, "panel_height": h}})
    o.dpi = 1.0
    o.panel_w, o.panel_h = w, h
    o.root = _TkRoot()
    o.canvas = _TkCanvas()
    o._resize = None
    o._resize_click_ts = 0.0
    o._resize_render_job = None
    o._resize_geo_job = None
    o._resize_target = None
    o._drag = None
    o._drag_pos = None
    o._drag_geo_job = None
    o._drag_target = None
    o._monitor_rect = lambda: (0, 0, 1920, 1080)
    o._update_click_through = lambda: None
    o.renders = []
    o._persist_layout = lambda **kw: o.cfg["layout"].update(kw)
    o._persist_pos = lambda px, py: o.cfg["layout"].update({"pos_x": px, "pos_y": py})
    o._apply_geometry = lambda: None
    o.render = lambda: o.renders.append((o.panel_w, o.panel_h))
    return o


_ev = lambda x, y: type("E", (), {"x_root": int(x), "y_root": int(y)})()
ovr = _tk_ov(720, 900)
ovr._resize_press(_ev(100, 100))
for i in range(1, 11):
    ovr._resize_move(_ev(100 + i, 100 + i))
check("win resize: окно тянется каждый пиксель, но render — раз в ступень 8 px",
      (ovr.panel_w, ovr.panel_h) == (730, 910) and ovr.root.geos == []
      and ovr.renders == [] and ovr._resize_geo_job is not None
      and ovr._resize_render_job is not None,
      (ovr.panel_w, ovr.panel_h, ovr.root.geos, ovr.renders))
ovr.root.run_idle()
check("win resize: пачка движений — один root.geometry с актуальным размером",
      ovr.root.geos == ["730x910+1174+0"], ovr.root.geos)
ovr.root.run_after(16)
check("win resize: render на квантованной раскладке, окно — актуального размера",
      ovr.renders == [(728, 904)] and (ovr.panel_w, ovr.panel_h) == (730, 910),
      (ovr.renders, ovr.panel_w, ovr.panel_h))
ovr._on_drag_end(_ev(0, 0))
check("win resize end: точный render под итоговый размер и размер сохранён",
      ovr.renders[-1] == (730, 910) and ovr._resize is None
      and ovr._resize_render_job is None and ovr._resize_geo_job is None
      and ovr.cfg["layout"]["panel_width"] == 730
      and ovr.cfg["layout"]["panel_height"] == 910,
      (ovr.renders[-1], ovr._resize, ovr.cfg["layout"]))

# Перетаскивание: несколько motion — один root.geometry на простое, финал точен.
ovd = _tk_ov(720, 900)
ovd._move_press(_ev(300, 100))
for i in range(1, 6):
    ovd._on_drag_move(_ev(300 + i * 4, 100 + i * 2))
check("win drag: движения копятся до простоя", ovd.root.geos == []
      and ovd._drag_pos == (120, 60), (ovd.root.geos, ovd._drag_pos))
ovd.root.run_idle()
check("win drag: один перенос окна на пачку событий", ovd.root.geos == ["+120+60"],
      ovd.root.geos)
ovd._on_drag_end(_ev(120, 60))
check("win drag end: позиция сохранена в конфиг, курсор сброшен",
      ovd._drag is None and ovd._drag_geo_job is None
      and (ovd.cfg["layout"]["pos_x"], ovd.cfg["layout"]["pos_y"]) == (120, 60)
      and ovd.root.geos[-1] == "+120+60",
      (ovd.cfg["layout"], ovd.root.geos))


print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
