#!/usr/bin/env python3
"""Импорт раскидок с сайтов-справочников в data/lineups.json и data/img.

Источники (только чтение, ничего не публикуем):

* ``cs2util``          — cs2util.com: setpos/setang, обложка «откуда | куда»
                          двумя половинами, отдельный кадр прицела или текст;
* ``raskidki-granat``  — раскидки-гранат.рф: пошаговые кадры Step 1 … Result;
* ``vpenades``         — csnades.website.yandexcloud.net (VPENADES): зеркало
                          csnades.gg, поэтому чаще всего это дубликаты.

Дубликаты не добавляются. Сверяем три ключа:

1. ``setpos`` с точностью 0.1 (та же точка броска — та же раскидка);
2. id ассета csnades.gg (``nades/<asset>/``) — так ловятся зеркала;
3. «карта + тип + откуда + куда» в нормализованном виде.

Кадры сохраняются как ``data/img/<id>_stand.jpg`` и ``<id>_land.jpg`` (пара
«откуда → куда») — их читает ``nade_config.lineup_frames``. Одиночный кадр
(только прицел) — ``data/img/<id>.jpg`` как у community-раскидок.

Использование (кэш страниц заранее снимается отдельными скриптами):

    python3 tools/import_sites.py --cache /tmp/opencode/extra \
        --sites cs2util,vpenades,raskidki-granat --out data/lineups.json
"""
from __future__ import annotations

import argparse
import hashlib
import html as H
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import nade_config as ncfg  # noqa: E402

IMG_DIR = ncfg.IMG_DIR
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

MAP_SLUGS = {"dust2", "mirage", "inferno", "nuke", "ancient", "anubis",
             "train", "cache", "overpass", "vertigo", "cobblestone", "office",
             "italy"}
MAP_FIX = {"dust-2": "dust2", "dust2": "dust2", "cbble": "cobblestone",
           "cobblestone": "cobblestone", "office": "office", "italy": "italy",
           "dust": "dust2"}


def map_slug(raw: str):
    """Слаг карты в любом написании → наш ключ (dust-2 → dust2, cbble → cobblestone)."""
    s = (raw or "").strip().lower()
    if s in MAP_SLUGS:
        return s
    return MAP_FIX.get(s)
MAP_NAMES_RU = {"inferno": "inferno", "office": "office", "dust-2": "dust2",
                "mirage": "mirage", "ancient": "ancient", "vertigo": "vertigo",
                "train": "train", "nuke": "nuke", "overpass": "overpass",
                "anubis": "anubis", "cache": "cache", "cobblestone": "cobblestone"}

MAPS = [
    ("mirage", "Mirage"), ("dust2", "Dust II"), ("inferno", "Inferno"),
    ("nuke", "Nuke"), ("ancient", "Ancient"), ("anubis", "Anubis"),
    ("overpass", "Overpass"), ("vertigo", "Vertigo"), ("train", "Train"),
    ("cache", "Cache"), ("cobblestone", "Cobblestone"), ("office", "Office"),
    ("italy", "Italy"),
]

FRAME_H = 460        # высота сохраняемых кадров: хватает карточке и крупному виду
JPEG_Q = 78


# --------------------------------------------------------------- утилиты
def norm_text(t: str) -> str:
    t = unicodedata.normalize("NFKC", str(t or "")).lower()
    t = re.sub(r"[^a-zа-я0-9]+", " ", t)
    return " ".join(t.split())


def pos_key(setpos: str):
    try:
        parts = [round(float(x), 1) for x in str(setpos).split()[:3]]
    except (TypeError, ValueError):
        return None
    return " ".join(f"{p:.1f}" for p in parts) if len(parts) == 3 else None


def asset_key(url: str) -> str:
    m = re.search(r"assets\.csnades\.gg/nades/([A-Za-z0-9]+-[A-Za-z0-9-]+?)(?:/|$)", url or "")
    return m.group(1) if m else ""


def rid_for(prefix: str, url: str) -> str:
    return f"{prefix}_{hashlib.sha1(url.encode()).hexdigest()[:12]}"


# Напрямую, без системного прокси: у раскидки-гранат.рф прокси рвёт загрузку
# на 16–20 КБ, а прямое соединение отдаёт файл целиком за доли секунды.
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fetch(url: str, tries: int = 4, timeout: int = 90, direct: bool = False) -> bytes:
    last = None
    open_ = DIRECT.open if direct else urllib.request.urlopen
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with open_(req, timeout=timeout) as f:
                return f.read()
        except urllib.error.HTTPError as e:  # noqa: PERF203
            last = e
            if e.code in (403, 404, 410):
                # Страница/картинка удалена — повторять незачем.
                raise RuntimeError(f"{url}: {e}") from None
            time.sleep(2.0 * (attempt + 1))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"{url}: {last}")


def _photo(src):
    """Открыть картинку из байтов/пути/Image и привести к RGB."""
    from PIL import Image
    if isinstance(src, Image.Image):
        return src.convert("RGB")
    if isinstance(src, (bytes, bytearray)):
        return Image.open(io.BytesIO(src)).convert("RGB")
    return Image.open(src).convert("RGB")


def save_jpeg(img, dst: Path, max_h: int = FRAME_H) -> None:
    from PIL import Image
    w, h = img.size
    if h > max_h:
        k = max_h / float(h)
        img = img.resize((max(1, int(round(w * k))), max_h), Image.LANCZOS)
    dst.parent.mkdir(parents=True, exist_ok=True)
    img.save(dst, "JPEG", quality=JPEG_Q, optimize=True, progressive=True)


def save_pair(rid: str, stand, land) -> None:
    save_jpeg(_photo(stand), IMG_DIR / f"{rid}_stand.jpg")
    save_jpeg(_photo(land), IMG_DIR / f"{rid}_land.jpg")


def save_single(rid: str, img) -> None:
    save_jpeg(_photo(img), IMG_DIR / f"{rid}.jpg")


def real_image(url: str) -> str:
    """Годная картинка cs2util: кадры раскидки, а не заглушки /ugc/ и /other/."""
    u = str(url or "")
    if not u or "/ugc/" in u or "/other/" in u or u.endswith("loading.webp"):
        return ""
    return u


def split_cover(img):
    """Обложка cs2util — два кадра рядом: слева позиция, справа результат."""
    w, h = img.size
    half = w // 2
    return img.crop((0, 0, half, h)), img.crop((half, 0, w, h))


def clean_title(t: str) -> str:
    t = " ".join(str(t or "").split())
    return t.strip(" .·-—")


# --------------------------------------------------------------- cs2util
CS2U_TYPES = {"smoke": "smoke", "flash": "flash", "molotov": "molotov",
              "grenade": "he", "he": "he"}


def cs2u_throw(d: dict) -> tuple[str, str]:
    btn = (d.get("button") or "").upper()
    if "ЛКМ" in btn and "ПКМ" in btn:
        tech = "both"
    elif "ПКМ" in btn:
        tech = "right"
    elif "ЛКМ" in btn:
        tech = "left"
    else:
        tech = ""
    jump = (d.get("jump") or "").lower().startswith("да")
    if tech and jump:
        tech += "_jump"
    move = d.get("move") or ""
    ml = move.lower()
    if "присед" in ml:
        movement = "crouched_stationary"
    elif "бег" in ml or ml.strip() in ("w", "wd", "wa", "d", "a", "s", "wd+", "бегом"):
        movement = "running"
    elif "ход" in ml or "шаг" in ml:
        movement = "walking"
    else:
        movement = "stationary"
    return tech, movement


def cs2u_titles(d: dict) -> tuple[str, str]:
    name = clean_title(d.get("name") or "")
    # «Ramp Smoke From CT Spawn» → to="Ramp", from="CT Spawn"
    m = re.match(r"^(.*?)\s+(?:Smoke|Flashbang|Flash|Molotov|Molly|Grenade|HE)\s+"
                 r"(?:From|from|из)\s+(.+)$", name)
    if m:
        return clean_title(m.group(2)), clean_title(m.group(1))
    # «Dust2 Молик · Зига → Гусь»
    m = re.search(r"·\s*([^→]+?)\s*→\s*(.+)$", name)
    if m:
        return clean_title(m.group(1)), clean_title(m.group(2))
    # «Ramp Smoke From CT Spawn 2» / слаг «ramp-smoke-from-ct-spawn2»
    slug = (d.get("slug") or "").strip()
    m = re.match(r"^(.+?)-(?:smoke|flash|flashbang|molotov|molly|grenade|he)-from-(.+?)\d*$", slug)
    if m:
        return (m.group(2).replace("-", " ").title(),
                m.group(1).replace("-", " ").title())
    return "", name


def parse_cs2util(cache: Path) -> list[dict]:
    path = cache / "cs2u_cache.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for url, d in data.items():
        # Карта и тип надёжнее берутся из адреса: /ru/<карта>/<тип>/<слаг>.
        m = re.search(r"/ru/([a-z0-9-]+)/([a-z]+)/", url)
        typ = CS2U_TYPES.get(((m.group(2) if m else d.get("type")) or "").lower())
        mp = map_slug(m.group(1) if m else (d.get("map") or ""))
        if not typ or not mp:
            continue
        side = d.get("side") if d.get("side") in ("t", "ct") else "any"
        frm, to = cs2u_titles(d)
        tech, movement = cs2u_throw(d)
        setpos = (d.get("setpos") or "").strip()
        setang = (d.get("setang") or "").strip()
        console = f"setpos {setpos};setang {setang}" if setpos else ""
        air = None
        try:
            air = round(float(d.get("time")), 2) if d.get("time") else None
        except (TypeError, ValueError):
            air = None
        out.append({
            "importUrl": url,
            "source": "cs2util",
            "map": mp,
            "type": typ,
            "side": side,
            "titleFrom": frm,
            "titleTo": to,
            "technique": tech,
            "movement": movement,
            "precision": "precise",
            "airTime": air,
            "description": clean_title(d.get("hint") or ""),
            "console": console,
            "setpos": setpos,
            "setang": setang,
            "hasSetpos": bool(setpos),
            "_cover": real_image(d.get("cover")),
            "_lineup": real_image(d.get("lineup")),
            "_stitched": bool(real_image(d.get("cover"))),
            "_video": d.get("video") or "",
        })
    return out


# ------------------------------------------------------------ raskidki-granat
RG_STEP_RE = re.compile(
    r'zagolovok-granata">([^<]+)</span>.*?<img[^>]+src="([^"]+)"', re.S)


def rg_throw(steps: list[str]) -> tuple[str, str]:
    label = " ".join(s.lower() for s in steps if "step 2" in s.lower())
    if not label:
        label = " ".join(s.lower() for s in steps)
    both = "mouse 2" in label and "mouse 1" in label
    if both:
        tech = "both"
    elif "mouse 2" in label:
        tech = "right"
    elif "mouse 1" in label:
        tech = "left"
    else:
        tech = ""
    if "jumpthrow" in label and "no jumpthrow" not in label:
        tech = (tech + "_jump") if tech else "jump"
    if "run" in label:
        movement = "running"
    elif "walk" in label:
        movement = "walking"
    else:
        movement = "stationary"
    return tech, movement


def rg_titles(title: str) -> tuple[str, str]:
    """«Раскидка гранат на Mirage от CATWALK на FIREBOX (A) для CS2» → откуда/куда."""
    t = clean_title(title)
    t = re.sub(r"\s*для\s*CS\s*2?\s*$", "", t, flags=re.I)
    t = re.sub(r"^\s*Раскидка\s+гранат\s+(?:на|в)\s+\S+\s+", "", t, flags=re.I)
    t = re.sub(r"\s*/\s*CS2 utility guide$", "", t, flags=re.I)
    t = re.sub(r"\s*CS2$", "", t)
    m = re.search(r"от\s+(.+?)\s+(?:на|в)\s+(.+)$", t, re.I)
    if m:
        return clean_title(m.group(1)), clean_title(m.group(2))
    m = re.search(r"от\s+(.+?)\s+(?:на|в)\s+(.+)$", t, re.I)
    if m:
        return clean_title(m.group(1)), clean_title(m.group(2))
    # Без «от» — делим по последнему «на» («UNDERGROUND на HELP (A)»).
    m = re.search(r"^(.+)\s+(?:на|в)\s+(.+)$", t, re.I)
    if m:
        return clean_title(m.group(1)), clean_title(m.group(2))
    m = re.search(r"от\s+(.+)$", t, re.I)
    if m:
        return clean_title(m.group(1)), ""
    return "", t


def parse_raskidki(cache: Path) -> list[dict]:
    """Страницы раскидки-гранат.рф, снятые в подпапку rg/."""
    rg_dir = cache / "rg"
    if not rg_dir.is_dir():
        return []
    out = []
    base = "https://xn----7sbbane1abpc1b0aig0a.xn--p1ai/"
    for p in sorted(rg_dir.glob("*.html")):
        s = p.read_text(encoding="utf-8", errors="replace")
        steps = [(H.unescape(a).strip(), b) for a, b in RG_STEP_RE.findall(s)]
        if not steps:
            continue
        # Имя раскидки — заголовок h2 («Раскидка гранат на … от … на … для CS2»).
        title = ""
        m = re.search(r"<h2>\s*<span>(.*?)</span>\s*</h2>", s, re.S)
        if m:
            title = H.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
        if not title:
            m = re.search(r"<title>(.*?)</title>", s, re.S)
            if m:
                title = H.unescape(m.group(1)).strip()
        # Имя файла кэша: …/mirage/smoke/имя.html → путь /mirage/smoke/имя.html
        rel = p.name[:-5]
        if rel.endswith(".html"):
            rel = rel[:-5]
        rel = rel.replace("__", "/")
        parts = rel.split("/")
        if len(parts) < 4:
            continue
        mp = MAP_NAMES_RU.get(parts[1])
        typ_raw = parts[2]
        typ = {"smoke": "smoke", "flash": "flash", "molotov": "molotov",
               "hegrenade": "he", "oneway": "smoke"}.get(typ_raw)
        if not mp or not typ:
            continue
        stand = next((img for lab, img in steps if "step 1" in lab.lower()), None)
        land = next((img for lab, img in reversed(steps) if "result" in lab.lower()), None)
        if stand is None:
            stand = steps[0][1]
        if land is None:
            land = steps[-1][1]
        if not stand or not land or stand == land:
            continue
        frm, to = rg_titles(title)
        tech, movement = rg_throw([lab for lab, _ in steps])
        out.append({
            "importUrl": base + rel + ".html",
            "source": "raskidki-granat",
            "map": mp,
            "type": typ,
            "side": "any",
            "titleFrom": frm,
            "titleTo": to,
            "technique": tech,
            "movement": movement,
            "precision": "precise",
            "airTime": None,
            "description": "",
            "console": "",
            "setpos": "",
            "setang": "",
            "hasSetpos": False,
            "_stand": urllib.parse.urljoin(base, stand),
            "_land": urllib.parse.urljoin(base, land),
        })
    return out


# ------------------------------------------------------------------ vpenades
# Тип гранаты в заголовке VPENADES: «Ancient Molotov», «Vertigo HE граната».
YC_TYPES = [("smoke", "smoke"), ("смок", "smoke"), ("дым", "smoke"),
            ("flashbang", "flash"), ("flash", "flash"), ("флеш", "flash"),
            ("molotov", "molotov"), ("molly", "molotov"), ("incendiary", "molotov"),
            ("молотов", "molotov"), ("коктейл", "molotov"),
            ("he grenade", "he"), ("he граната", "he"), ("he", "he"),
            ("хе", "he"), ("grenade", "he"), ("граната", "he")]


def yc_type(head: str):
    """Тип гранаты по заголовку. «HE» и «he» — только целым словом."""
    low = " " + re.sub(r"[^0-9a-zа-я]+", " ", head.lower()) + " "
    for key, typ in YC_TYPES:
        if f" {key} " in low:
            return typ
    return None


def parse_vpenades(cache: Path) -> list[dict]:
    path = cache / "yc_cache.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for url, d in data.items():
        h1 = clean_title(d.get("h1") or "")
        m = re.match(r"^(.+?):\s*(.+)$", h1)
        if not m:
            continue
        head, tail = m.group(1), m.group(2)
        typ = yc_type(head)
        if not typ:
            continue
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        mp = map_slug(slug.split("-")[0])
        if not mp:
            m = re.search(r"/maps/([a-z0-9-]+)/", url)
            mp = map_slug(m.group(1)) if m else None
        if not mp:
            continue
        frm, to = "", tail
        m2 = re.match(r"^(.+?)\s+(?:to|в|на)\s+(.+)$", tail, re.I)
        if m2:
            frm, to = clean_title(m2.group(1)), clean_title(m2.group(2))
        setpos = (d.get("setpos") or "").strip()
        setang = (d.get("setang") or "").strip()
        # Список картинок на странице — это ещё и «похожие раскидки». Свои
        # кадры берём по id ассета: nades/<asset>/lineup.webp и thumbnail.webp.
        imgs = set(d.get("images") or [])
        asset = d.get("asset") or ""
        base = f"https://assets.csnades.gg/nades/{asset}/" if asset else ""
        lineup = base + "lineup.webp" if base and base + "lineup.webp" in imgs else ""
        cover = next((base + n for n in ("thumbnail.webp", "cover.webp")
                      if base and base + n in imgs), "")
        out.append({
            "importUrl": url,
            "source": "vpenades",
            "map": mp,
            "type": typ,
            "side": "any",
            "titleFrom": frm,
            "titleTo": to,
            "technique": "",
            "movement": "stationary",
            "precision": "precise",
            "airTime": None,
            "description": "",
            "console": f"setpos {setpos};setang {setang}" if setpos else "",
            "setpos": setpos,
            "setang": setang,
            "hasSetpos": bool(setpos),
            "_lineup": lineup,
            "_cover": cover,
            "_asset": d.get("asset") or "",
        })
    return out


# ------------------------------------------------------------------ импорт
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", default=os.environ.get("NADE_EXTRA_CACHE",
                                                      "/tmp/opencode/extra"))
    ap.add_argument("--out", default=str(ROOT / "data" / "lineups.json"))
    ap.add_argument("--sites", default="cs2util,vpenades,raskidki-granat")
    ap.add_argument("--dry-run", action="store_true",
                    help="только посчитать, без картинок и записи базы")
    ap.add_argument("--limit", type=int, default=0, help="ограничить число новых")
    ap.add_argument("--images", action="store_true", default=True)
    args = ap.parse_args()

    cache = Path(args.cache)
    out_path = Path(args.out)
    db = json.loads(out_path.read_text(encoding="utf-8"))
    lineups: list[dict] = db["lineups"]

    pos_seen = {pos_key(r.get("setpos")) for r in lineups if r.get("setpos")}
    pos_seen.discard(None)
    asset_seen = {asset_key(r.get("video") or "") for r in lineups}
    asset_seen.discard("")
    name_seen = {(r.get("map"), r.get("type"), norm_text(r.get("titleFrom")),
                  norm_text(r.get("titleTo"))) for r in lineups}
    url_seen = {r.get("sourceUrl") for r in lineups}

    parsers = {"cs2util": parse_cs2util, "vpenades": parse_vpenades,
               "raskidki-granat": parse_raskidki}
    prefixes = {"cs2util": "cs2util", "vpenades": "vpe",
                "raskidki-granat": "rg"}

    stats = {}
    added_total = 0
    for site in [s.strip() for s in args.sites.split(",") if s.strip()]:
        parser = parsers.get(site)
        if parser is None:
            print(f"пропуск {site}: нет парсера")
            continue
        cands = parser(cache)
        add = skip_dup = skip_img = fail = 0
        for d in cands:
            url = d["importUrl"]
            pk = pos_key(d.get("setpos") or "")
            ak = d.get("_asset") or asset_key(d.get("_video") or "")
            nk = (d["map"], d["type"], norm_text(d["titleFrom"]),
                  norm_text(d["titleTo"]))
            if url in url_seen or (pk and pk in pos_seen) or (ak and ak in asset_seen) \
                    or (nk[2] or nk[3]) and nk in name_seen:
                skip_dup += 1
                continue
            if args.limit and added_total >= args.limit:
                break
            rid = rid_for(prefixes[site], url)
            ok = False
            try:
                ok = import_images(site, d, rid, args.dry_run)
            except Exception as e:  # noqa: BLE001
                print(f"  ошибка картинок {url}: {e}")
                ok = False
            if not ok and not d.get("setpos"):
                # Ни кадров, ни координат — в карточке нечего показать.
                skip_img += 1
                continue
            rec = {k: v for k, v in d.items() if not k.startswith("_")}
            rec.update({
                "id": rid,
                "sourceUrl": url,
                "community": False,
                "slug": re.sub(r"[^a-z0-9]+", "-", (d["titleTo"] or d["titleFrom"]).lower()).strip("-")
                        or rid,
                "video": "", "youtube": "",
                "better": True,
                "importedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            })
            rec.pop("importUrl", None)
            if d.get("_photoKind"):
                rec["photoKind"] = d["_photoKind"]
            lineups.append(rec)
            url_seen.add(url)
            if pk:
                pos_seen.add(pk)
            if ak:
                asset_seen.add(ak)
            name_seen.add(nk)
            add += 1
            added_total += 1
            if add % 50 == 0:
                print(f"  {site}: +{add} (пропущено дублей {skip_dup})", flush=True)
        stats[site] = (len(cands), add, skip_dup, skip_img)
        print(f"{site}: найдено {len(cands)}, добавлено {add}, "
              f"дубликатов {skip_dup}, без картинок {skip_img}", flush=True)
        if add and not args.dry_run:
            write_db(out_path, lineups, db.get("meta") or {}, site)
        fail += 0

    print("ИТОГО добавлено:", added_total)
    for site, (n, add, dup, noimg) in stats.items():
        print(f"  {site:18s} всего {n:5d}  +{add:5d}  дубли {dup:5d}  без фото {noimg:4d}")
    return 0


def import_images(site: str, d: dict, rid: str, dry_run: bool) -> bool:
    """Скачать и сохранить кадры. True — картинки есть, False — нет вовсе."""
    if site == "cs2util":
        cover, lineup = d.get("_cover"), d.get("_lineup")
        if cover:
            if dry_run:
                return True
            img = _photo(fetch(cover))
            if not d.get("_stitched") or img.size[0] < img.size[1] * 1.2:
                # Не обложка-склейка, а одиночный кадр.
                save_single(rid, img)
                d["_photoKind"] = "aim"
                return True
            left, right = split_cover(img)
            save_pair(rid, left, right)
            return True
        if lineup:
            if dry_run:
                return True
            save_single(rid, _photo(fetch(lineup)))
            d["_photoKind"] = "aim"
            return True
        return False
    if site == "raskidki-granat":
        stand, land = d.get("_stand"), d.get("_land")
        if not stand or not land:
            return False
        if dry_run:
            return True
        save_pair(rid,
                  _photo(fetch(stand, direct=True)),
                  _photo(fetch(land, direct=True)))
        return True
    if site == "vpenades":
        lineup, cover = d.get("_lineup"), d.get("_cover")
        if lineup and cover:
            if dry_run:
                return True
            save_pair(rid, _photo(fetch(cover)), _photo(fetch(lineup)))
            return True
        if lineup:
            if dry_run:
                return True
            save_single(rid, _photo(fetch(lineup)))
            d["_photoKind"] = "aim"
            return True
        if cover:
            if dry_run:
                return True
            save_single(rid, _photo(fetch(cover)))
            d["_photoKind"] = "video"
            return True
        return False
    return False


def write_db(path: Path, lineups: list[dict], meta: dict, extra_source: str) -> None:
    map_order = {slug: i for i, (slug, _name) in enumerate(MAPS)}
    type_order = {"smoke": 0, "flash": 1, "molotov": 2, "he": 3}
    side_order = {"t": 0, "ct": 1, "any": 2}
    lineups.sort(key=lambda r: (
        map_order.get(r.get("map"), 99),
        type_order.get(r.get("type"), 9),
        side_order.get(r.get("side"), 9),
        1 if r.get("community") else 0,
        (r.get("titleFrom") or "").lower(),
        (r.get("titleTo") or "").lower(),
    ))
    # Источник в meta: база csnades.gg плюс те справочники, чьи раскидки есть.
    src = "https://csnades.gg (sitemap + official pages + community API)"
    extra = []
    for key, label in (("cs2util", "cs2util.com"),
                       ("raskidki-granat", "раскидки-гранат.рф"),
                       ("vpenades", "csnades.website (VPENADES)")):
        if any(r.get("source") == key for r in lineups):
            extra.append(label)
    if extra:
        src += "; + " + ", ".join(extra)
    new_meta = dict(meta)
    new_meta.update({
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": src,
        "maps": [{"slug": slug, "name": name} for slug, name in MAPS
                 if any(r.get("map") == slug for r in lineups)],
        "counts": {},
    })
    for slug, _name in MAPS:
        arr = [r for r in lineups if r.get("map") == slug]
        if arr:
            new_meta["counts"][slug] = {
                "total": len(arr),
                "withSetpos": sum(1 for r in arr if r.get("hasSetpos")),
                "community": sum(1 for r in arr if r.get("community")),
                "byType": {t: sum(1 for r in arr if r.get("type") == t)
                           for t in ("smoke", "flash", "molotov", "he")},
            }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"meta": new_meta, "lineups": lineups},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
    print(f"  записано {len(lineups)} раскидок -> {path.name}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
