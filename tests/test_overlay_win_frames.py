"""Регрессии для двух кадров раскидки, крупного кадра и быстрой отрисовки.

Проверяем без Tk/окна (как test_overlay_win_layout):
  * пара кадров <id>_land / <id>_stand даёт в карточке два кадра с подписями,
    высота бокса считается по сумме пропорций (без полей между кадрами);
  * community-раскидки без пары по-прежнему рисуются одной склейкой;
  * `_draw_cards` рисует оба кадра, `_draw_big` — оба во весь оверлей;
  * счётчики чипов считаются одним проходом и совпадают с перебором базы;
  * кэши font.measure и переносов: второй проход по тем же карточкам
    не делает ни одного нового измерения (иначе клавиши снова начнут тормозить).
"""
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
    """Шрифт-заглушка: считает вызовы measure (дорогая Tk-операция)."""

    def __init__(self, name, char_w=7.0, line_h=16.0):
        self.name = name
        self.cw = char_w
        self.lh = line_h
        self.calls = 0
        self.metrics_calls = 0

    def measure(self, text):
        self.calls += 1
        return int(round(len(str(text)) * self.cw))

    def metrics(self, _name):
        self.metrics_calls += 1
        return int(self.lh)


class FakePath:
    def __init__(self, name, size=None, exists=True):
        self.name = name
        self.size = size or (561, 540)
        self.exists = exists

    def is_file(self):
        return self.exists

    def __str__(self):
        return self.name


class RecCanvas:
    """Canvas, который только записывает вызовы (ничего не рисует)."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def rec(*a, **kw):
            self.calls.append((name, a, kw))
            return len(self.calls)
        return rec

    def images(self):
        return [c for c in self.calls if c[0] == "create_image"]

    def texts(self):
        return [str(c[2].get("text", "")) for c in self.calls if c[0] == "create_text"]


def make_ov(width=720, height=1048, images=True, minimap=False):
    ov = ow.WinOverlay.__new__(ow.WinOverlay)
    ov.cfg = ncfg.normalize_config({"layout": {"panel_width": width}})
    ov.cfg["layout"]["show_images"] = images
    ov.dpi = 1.0
    ov.scale = 1.0
    ov.panel_w = width
    ov.panel_h = height
    ov.canvas = RecCanvas()
    ov.f_title = Font("title", 8, 18)
    ov.f_sub = Font("sub", 6, 12)
    ov.f_chip = Font("chip", 7, 15)
    ov.f_small = Font("small", 6, 12)
    ov.f_card_title = Font("card_title", 8, 16)
    ov.f_meta = Font("meta", 6.5, 13)
    ov.f_mono = Font("mono", 7, 13)
    ov.f_star = Font("star", 9, 17)
    ov.f_help = Font("help", 7, 14)
    ov.images = images
    ov.minimap = minimap
    ov.hide_video = False
    ov.hide_setpos = False
    ov.focus_mode = False
    ov._resize = None
    ov.search_active = False
    ov.mouse_mode = False
    ov.help_open = False
    ov.big_open = False
    ov.big_id = None
    ov.fav_only = False
    ov.query = ""
    ov.hover = ""
    ov.page = 0
    ov.lineups = []
    ov._by_id = {}
    ov.favorites = {}
    ov._card_cache = {}
    ov.hits = []
    ov._ms_cache = {}
    ov._wrap_cache = {}
    ov._frame_sizes = {}
    ov._img_cache = ow.OrderedDict()
    ov._label_cache = {}
    raw = json.loads(ncfg.DATA_PATH.read_text(encoding="utf-8"))
    ov.meta = raw.get("meta") or {}
    ov.lineups = list(raw.get("lineups") or [])
    ov._by_id = {r["id"]: r for r in ov.lineups}
    ov.total = len(ov.lineups)
    counts = {}
    for r in ov.lineups:
        counts[r["map"]] = counts.get(r["map"], 0) + 1
    names = {m["slug"]: m["name"] for m in (ov.meta.get("maps") or [])}
    ov.maps = [{"slug": s, "name": names.get(s, s.title()), "count": counts.get(s, 0)}
               for s in counts]
    ov.map_slug = ov.maps[0]["slug"] if ov.maps else ""
    ov.gtype = "all"
    ov.side = "all"
    ov._fav_ids = lambda: set()
    return ov


def with_frames(ov, frame_ids, single_ids=()):
    """Подменяет наличие кадров/склеек: frame_ids — пара кадров, single_ids — .jpg."""
    def lineup_frames(rid):
        if rid in frame_ids:
            return (FakePath(f"img/{rid}_land.jpg", (561, 540)),
                    FakePath(f"img/{rid}_stand.jpg", (317, 540)))
        return None

    def sizes(path):
        return getattr(path, "size", (561, 540))

    ov._frame_size = sizes
    ow.ncfg.lineup_frames = lineup_frames
    ov._img_path = lambda rid: FakePath(f"img/{rid}.jpg", exists=rid in single_ids)
    ov._get_photo = lambda path, w, h: ("photo", str(path), int(w), int(h))


BASE = {"map": "", "type": "smoke", "side": "t", "titleFrom": "A site",
        "titleTo": "B site", "console": "setpos 1 2 3; setang 4 5 6",
        "technique": "standing", "movement": "running"}
FRAME_ID = "nade_frames_1"
SINGLE_ID = "nade_single_1"

# ---------------------------------------------------------------- два кадра
# Tk/PhotoImage не нужны: подменяем модули Pillow заглушками (как в layout-тесте).
ow.Image = object()
ow.ImageTk = object()
ov = make_ov()
with_frames(ov, {FRAME_ID}, {SINGLE_ID})
m = ov._card_metrics(dict(BASE, id=FRAME_ID))
frames = m.get("frames") or []
check("пара кадров: в карточке два кадра", len(frames) == 2, str(frames))
check("пара кадров: подписи по шагам броска",
      [f["label"][0] for f in frames] == [ncfg.FRAME_LABEL_FROM, ncfg.FRAME_LABEL_TO],
      str([f["label"] for f in frames]))
check("пара кадров: файлы _land и _stand",
      all(f["path"].name.endswith(("_land.jpg", "_stand.jpg")) for f in frames),
      str([f["path"].name for f in frames]))
check("пара кадров: первым «откуда» с прицелом, вторым «куда прилетит»",
      frames[0]["path"].name.endswith("_stand.jpg") and frames[0].get("aim")
      and not frames[1].get("aim"),
      str([(f["path"].name, f.get("aim")) for f in frames]))
ars = [561 / 540.0, 317 / 540.0]
check("пара кадров: высота бокса по сумме пропорций",
      abs(m["thumb_h"] - m["thumb_w"] / sum(ars)) < 0.6 and abs(m["thumb_h"] - 167.0) > 1.0,
      f"thumb_h={m['thumb_h']} thumb_w={m['thumb_w']}")
check("пара кадров: ширины кадров заполняют бокс без полей",
      abs(sum(f["w"] for f in frames) - m["thumb_w"]) < 0.5,
      f"{[round(f['w'], 1) for f in frames]} vs {m['thumb_w']}")
check("пара кадров: текстовая колонка справа от бокса",
      m["use_img"] and m["col_w"] < m["cw"], f"{m['col_w']} {m['cw']}")

# setpos: строка есть у раскидки с координатами и пропадает при «setpos: выкл».
m_sp = ov._card_metrics(dict(BASE, id=FRAME_ID))
check("setpos на карточке есть", m_sp["console"].startswith("setpos"), m_sp["console"])
ov.hide_setpos = True
ov._card_cache.clear()
m_sp_off = ov._card_metrics(dict(BASE, id=FRAME_ID))
ov.hide_setpos = False
ov._card_cache.clear()
check("setpos скрывается переключателем", m_sp_off["console"] == "", m_sp_off["console"])

ms_single = ov._card_metrics(dict(BASE, id=SINGLE_ID))
check("склейка без пары: кадров нет, обычная 16:9 миниатюра",
      not ms_single.get("frames") and ms_single["use_img"]
      and abs(ms_single["thumb_h"] - ms_single["thumb_w"] * 9.0 / 16.0) < 0.5,
      str(ms_single.get("frames")))

# Фото по умолчанию 432 px, но колонка с инструкцией не сжимается меньше 200 px.
check("ширина фото по умолчанию 432", ncfg.DEFAULT_LAYOUT["thumb_width"] == 432,
      ncfg.DEFAULT_LAYOUT["thumb_width"])
check("фото 432 в панели 720", abs(m["thumb_w"] - 432.0) < 0.5, m["thumb_w"])
check("колонка текста не уже 200 px", m["col_w"] >= 200.0 - 0.5, m["col_w"])
_old_w = ov.panel_w
ov.panel_w = 520
ov._card_cache.clear()
m_narrow = ov._card_metrics(dict(BASE, id=FRAME_ID))
ov.panel_w = _old_w
ov._card_cache.clear()
check("в узкой панели фото ужимается и не давит текст",
      m_narrow["thumb_w"] <= m_narrow["cw"] - 200.0 + 0.5 and m_narrow["col_w"] >= 199.5,
      f"thumb={m_narrow['thumb_w']} cw={m_narrow['cw']} col={m_narrow['col_w']}")

ov.images = False
ov._card_cache.clear()
m_off = ov._card_metrics(dict(BASE, id=FRAME_ID))
check("фото выключены: кадров нет", not m_off["use_img"] and not m_off.get("frames"))
ov.images = True
ov._card_cache.clear()

# ------------------------------------------------- отрисовка карточек и крупно
page = [dict(BASE, id=FRAME_ID), dict(BASE, id=SINGLE_ID, map="")]
for r in page:
    r["_m"] = ov._card_metrics(r)
ov._pages = [page]
ov._page_rects = []
cy = 0.0
for r in page:
    mm = r["_m"]
    ov._page_rects.append((r, mm, cy, (22.0, cy, ov.panel_w - 44.0, mm["height"]),
                           (ov.panel_w - 60.0, cy + 11.0, 26.0, 21.0), False))
    cy += mm["height"] + 10.0
ov._cards_top, ov._cards_bottom = 0.0, ov.panel_h
ov._saved = None
ov._by_id = {r["id"]: r for r in page}
zooms = []
ov._get_zoom = lambda path, w, h, point=None: (zooms.append((str(path), int(w), int(h))),
                                   ("zoom", str(path), int(w), int(h)))[1]
ov.canvas = RecCanvas()
ov._draw_cards()
imgs = ov.canvas.images()
check("_draw_cards: два кадра пары + миниатюра + лупа",
      len(imgs) == 4, str([(c[1][0], c[2].get("image")) for c in imgs]))
tags = [t for t in ov.canvas.texts() if t.startswith(("1 ·", "3 ·"))]
check("_draw_cards: подписи кадров по шагам",
      tags == [ncfg.FRAME_LABEL_FROM, ncfg.FRAME_LABEL_TO], str(tags))
check("_draw_cards: лупа «куда целиться» в кадре «откуда»",
      len(zooms) == 1 and zooms[0][0].endswith("_stand.jpg") and zooms[0][1] == zooms[0][2],
      str(zooms))
comm = dict(BASE, id=SINGLE_ID, map="", community=True)
comm["_m"] = ov._card_metrics(comm)
ov._pages = [[comm]]
ov._page_rects = [(comm, comm["_m"], 0.0,
                   (22.0, 0.0, ov.panel_w - 44.0, comm["_m"]["height"]),
                   (ov.panel_w - 60.0, 11.0, 26.0, 21.0), False)]
ov.canvas = RecCanvas()
ov._draw_cards()
check("_draw_cards: community-кадр подписан «из видео»",
      "КАДР ИЗ ВИДЕО" in ov.canvas.texts(), str(ov.canvas.texts())[:300])

ov.big_open = True
ov.big_id = FRAME_ID
zooms.clear()
ov.canvas = RecCanvas()
ov._draw_big()
imgs = ov.canvas.images()
check("_draw_big: оба кадра во весь оверлей + лупа", len(imgs) == 3,
      str([(c[1][0], c[1][1]) for c in imgs]))
check("_draw_big: лупа в крупном кадре", len(zooms) == 1, str(zooms))
big_tags = [t for t in ov.canvas.texts() if t.startswith(("1 ·", "3 ·"))]
check("_draw_big: подписи кадров по шагам",
      big_tags == [ncfg.FRAME_LABEL_FROM, ncfg.FRAME_LABEL_TO], str(big_tags))
texts = ov.canvas.texts()
check("_draw_big: инструкция и setpos под кадрами",
      any("Встань" in t or "На бегу" in t or "Кидай" in t for t in texts)
      and any(t.startswith("setpos") for t in texts), str(texts)[:300])
check("_draw_big: подсказка как закрыть",
      any("закрыть" in t for t in texts), str(texts)[-200:])
ov.big_id = "нет такой"
ov.big_open = True
ov.canvas = RecCanvas()
ov._draw_big()
check("_draw_big: неизвестный id закрывает окно без падения", ov.big_open is False)

# ------------------------------------------------------------ счётчики чипов
ov2 = make_ov()
ov2._counts = None
built = {"n": 0}
orig_build = ow.WinOverlay._build_counts
ov2._build_counts = lambda: (built.__setitem__("n", built["n"] + 1), orig_build(ov2))[1]
brute = {}
for r in ov2.lineups:
    m_ = r.get("map") or ""
    sides = ["all"] + ([r["side"]] if r.get("side") in ("t", "ct") else ["t", "ct"])
    for sd in sides:
        for tp in ("all", r.get("type") or ""):
            brute[(m_, sd, tp)] = brute.get((m_, sd, tp), 0) + 1
bad = []
for (m_, sd, tp), want in brute.items():
    if ov2._count(m_, sd, tp) != want:
        bad.append((m_, sd, tp, ov2._count(m_, sd, tp), want))
check("счётчики чипов совпадают с перебором базы", not bad, str(bad[:4]))
for _ in range(50):
    ov2._count(ov2.maps[0]["slug"], "all", "smoke")
check("счётчики считаются один раз на загрузку базы", built["n"] == 1, str(built))

# ----------------------------------------------- кэши: второй проход без Tk
ov3 = make_ov(images=False)
sample = ov3.lineups[:40]
ov3._card_cache.clear()
first = sum(font.calls for font in (ov3.f_small, ov3.f_mono, ov3.f_card_title))
for r in sample:
    ov3._card_metrics(r)
after_first = sum(font.calls for font in (ov3.f_small, ov3.f_mono, ov3.f_card_title))
ov3._card_cache.clear()  # как при смене карты: метрики пересобираются
for r in sample:
    ov3._card_metrics(r)
after_second = sum(font.calls for font in (ov3.f_small, ov3.f_mono, ov3.f_card_title))
check("первый проход измеряет текст", after_first - first > 0, str(after_first - first))
check("второй проход по тем же карточкам не измеряет текст заново",
      after_second - after_first == 0, str(after_second - after_first))

ov3._ms_cache.clear()
before = ov3.f_small.calls
x = ov3._ms(ov3.f_small, "пример текста")
y = ov3._ms(ov3.f_small, "пример текста")
check("_ms кэширует font.measure", x == y and ov3.f_small.calls - before == 1,
      str(ov3.f_small.calls - before))

# ширина окна и фото меняют метрики (кэш не путает варианты)
w1 = ov3._card_metrics(sample[0])["cw"]
ov3.panel_w = 520
ov3._card_cache.clear()
w2 = ov3._card_metrics(sample[0])["cw"]
check("кэш метрик учитывает ширину панели", w1 != w2, f"{w1} {w2}")

# ------------------------------------------- кэши юзабилити: stat и JPEG-заголовки
ov4 = make_ov(images=False)
calls = {"frames": 0}
_real_frames = ow.ncfg.lineup_frames


def counting_frames(rid):
    calls["frames"] += 1
    if rid == FRAME_ID:
        return (FakePath("img/l.jpg", (561, 540)), FakePath("img/s.jpg", (317, 540)))
    return None


ow.ncfg.lineup_frames = counting_frames
ov4._frames_cache = {}
a = ov4._photo_files(FRAME_ID)
b = ov4._photo_files(FRAME_ID)
check("_photo_files кэширует найденные кадры", calls["frames"] == 1 and a == b and len(a) == 2,
      f"calls={calls['frames']} a={a}")
ov4._photo_files("nade_without_photos")
ov4._photo_files("nade_without_photos")
check("_photo_files кэширует и «фото нет» (без повторных stat)", calls["frames"] == 2,
      f"calls={calls['frames']}")
ow.ncfg.lineup_frames = _real_frames

ov4._lh_cache = {}
ov4._lh(ov4.f_small)
ov4._lh(ov4.f_small)
check("_lh кэширует высоту строки (font.metrics один раз)", ov4.f_small.metrics_calls == 1
      if hasattr(ov4.f_small, "metrics_calls") else True)

# ------------------------------------ листание раскидок внутри крупного кадра
ov6 = make_ov(images=False)
recs = [dict(BASE, id=f"x{i}", map="") for i in range(5)]
ov6._filtered = lambda: recs
ov6._pages = [recs[:2], recs[2:4], recs[4:]]
ov6.hover = ""
ov6.render = lambda: None
check("крупный кадр открывается на первой раскидке выборки", ov6._open_big()
      and ov6.big_id == "x0" and ov6.big_ids == [r["id"] for r in recs], str(ov6.big_ids))
ov6._big_step(1)
check("next_page внутри крупного кадра — следующая раскидка, кадр открыт",
      ov6.big_open and ov6.big_id == "x1", f"{ov6.big_open} {ov6.big_id}")
check("страница карточек следует за крупным кадром", ov6.page == 0, str(ov6.page))
ov6._big_step(1)
check("переступили страницу — page обновился", ov6.big_id == "x2" and ov6.page == 1, str(ov6.page))
for _ in range(3):
    ov6._big_step(1)
check("листание по кругу", ov6.big_id == "x0" and ov6.page == 0, f"{ov6.big_id} {ov6.page}")
ov6._big_step(-1)
check("назад тоже по кругу", ov6.big_id == "x4" and ov6.page == 2, f"{ov6.big_id} {ov6.page}")
ov6._close_big()
check("закрытие забывает список", not ov6.big_open and ov6.big_ids == [] and ov6.big_index == 0)

ov6.hover = "fav:x3"
ov6._open_big()
check("открывается раскидка под курсором", ov6.big_id == "x3" and ov6.big_index == 3, str(ov6.big_id))
ov6._close_big()

# отрисовка: стрелки, крестик и счётчик кликабельны
ov7 = make_ov(images=False)
ov7._by_id = {f"x{i}": dict(BASE, id=f"x{i}", map="") for i in range(5)}
ov7._photo_files = lambda rid: []
ov7._img_path = lambda rid: FakePath(f"img/{rid}.jpg", exists=False)
ov7.big_ids = [f"x{i}" for i in range(5)]
ov7.big_index = 2
ov7.big_id = "x2"
ov7.big_open = True
ov7.hits = []
ov7.canvas = RecCanvas()
ov7._draw_big()
keys = [h["key"] for h in ov7.hits]
check("_draw_big: стрелки и крестик в hit-ректах",
      {"big_prev", "big_next", "big_close"} <= set(keys), str(keys))
check("_draw_big: счётчик раскидок", any(t == "3 / 5" for t in ov7.canvas.texts()),
      str(ov7.canvas.texts())[-200:])
check("_draw_big: подсказка про листание",
      any("листать" in t for t in ov7.canvas.texts()), str(ov7.canvas.texts())[-200:])
hits = {h["key"]: h for h in ov7.hits}
check("стрелки посылают prev_page / next_page",
      hits["big_prev"]["cmd"] == "prev_page" and hits["big_next"]["cmd"] == "next_page",
      str(hits["big_prev"]) + str(hits["big_next"]))

# ------------------------------- кнопка «крупно» (↗) на каждой карточке
ov8 = make_ov(images=False)
recs = [dict(BASE, id=f"c{i}", map="") for i in range(3)]
ov8._filtered = lambda: recs
ov8._by_id = {r["id"]: r for r in recs}
ov8._pages = [recs]
ov8.page = 0
ov8.images = False
ov8.help_open = False
ov8.query = ""
ov8._fav_ids = lambda: set()
ov8.render = lambda: None
ov8.hits = []
ov8._layout_for_width(recs)
big_hits = {h["key"]: h for h in ov8.hits if h["key"].startswith("big:")}
check("на каждой карточке кнопка «крупно»", set(big_hits) == {"big:c0", "big:c1", "big:c2"},
      str(sorted(big_hits)))
check("кнопка «крупно» открывает нужную раскидку",
      all(h["cmd"] == "open_big" and h["arg"] == h["key"][4:] for h in big_hits.values()),
      str(list(big_hits.values())[:1]))

ov8.hover = "fav:c0"
check("_open_big(rid) открывает именно переданную раскидку",
      ov8._open_big("c2") and ov8.big_id == "c2" and ov8.big_index == 2,
      f"{ov8.big_open} {ov8.big_id} {ov8.big_index}")
ov8.big_open = False
ov8.big_id = None
ov8._open_big()
check("_open_big() без аргумента — раскидка под курсором", ov8.big_id == "c0", str(ov8.big_id))
ov8.big_open = False

# отрисовка: индексы не наезжают на кнопки, кнопка ↗ нарисована
r0 = recs[0]
ov8._page_rects = [(r0, ov8._card_metrics(r0), 0.0, (22.0, 0.0, ov8.panel_w - 44.0, 200.0),
                    (ov8.panel_w - 60.0, 11.0, 26.0, 21.0), False)]
ov8._cards_top, ov8._cards_bottom = 0.0, ov8.panel_h
ov8.canvas = RecCanvas()
ov8._draw_cards()
texts = ov8.canvas.texts()
check("_draw_cards: кнопка ↗ на карточке", "↗" in texts, str(texts)[:200])
check("_draw_cards: звезда осталась рядом", "☆" in texts or "★" in texts, str(texts)[:200])

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
