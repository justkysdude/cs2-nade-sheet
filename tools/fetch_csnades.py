#!/usr/bin/env python3
"""Сбор базы раскидок с csnades.gg (официальные + community) в data/lineups.json.

Использование:
    python3 tools/fetch_csnades.py            # собрать всё (с кэшем)
    python3 tools/fetch_csnades.py --test     # только office,italy для проверки

Кэш сырых ответов: /tmp/opencode/csn_cache (можно удалить).
Скрипт не требует сторонних пакетов — только стандартная библиотека Python.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

BASE = "https://csnades.gg"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
CACHE_DIR = os.environ.get("NADE_CACHE_DIR", "/tmp/opencode/csn_cache")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_PATH = os.path.join(ROOT, "data", "lineups.json")

# Порядок карт в интерфейсе и отображаемые имена.
MAPS = [
    ("mirage", "Mirage"),
    ("dust2", "Dust II"),
    ("inferno", "Inferno"),
    ("nuke", "Nuke"),
    ("ancient", "Ancient"),
    ("anubis", "Anubis"),
    ("overpass", "Overpass"),
    ("vertigo", "Vertigo"),
    ("train", "Train"),
    ("cache", "Cache"),
    ("cobblestone", "Cobblestone"),
    ("office", "Office"),
    ("italy", "Italy"),
    ("thera", "Thera"),
    ("mills", "Mills"),
    ("contact", "Contact"),
    ("grail", "Grail"),
    ("jura", "Jura"),
]
MAP_NAMES = dict(MAPS)
TYPE_PLURAL = {
    "smoke": "smokes",
    "flashbang": "flashbangs",
    "molotov": "molotovs",
    "he": "hegrenades",
}
TYPE_NORM = {"smoke": "smoke", "flashbang": "flash", "molotov": "molotov", "he": "he"}

OFFICIAL_RE = re.compile(
    r"^https://csnades\.gg/([^/]+)/(smokes|flashbangs|molotovs|hegrenades)/([^/?#]+)$")
COMMUNITY_RE = re.compile(
    r"^https://csnades\.gg/([^/]+)/community/(smokes|flashbangs|molotovs|hegrenades)/([^/?#]+)$")


def cache_path(key: str) -> str:
    os.makedirs(CACHE_DIR, exist_ok=True)
    h = hashlib.sha1(key.encode()).hexdigest()
    return os.path.join(CACHE_DIR, h + ".json")


def fetch_bytes(url: str, tries: int = 3, timeout: int = 25) -> bytes:
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": UA,
                    "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.8",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.8 * (attempt + 1))
    raise last  # type: ignore[misc]


def extract_official(page: str) -> dict | None:
    """Достаёт объект nade из Next.js flight-данных страницы."""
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


def normalize_official(url: str, map_slug: str, type_plural: str, slug: str,
                       obj: dict) -> dict:
    console = (obj.get("console") or "").strip()
    # У одной записи в поле console лежит ссылка на видео, а не команда.
    if not re.match(r"^setpos\b", console):
        console = ""
    setpos = setang = ""
    m = re.search(r"setpos\s+([^;]+)", console)
    if m:
        setpos = m.group(1).strip()
    m = re.search(r"setang\s+([^;]+)", console)
    if m:
        setang = m.group(1).strip()
    timings = obj.get("timings") or {}
    air = timings.get("airTime")
    if isinstance(air, dict):
        air = air.get("value")
    return {
        "id": obj.get("uid") or f"{map_slug}:{slug}",
        "source": "csnades",
        "sourceUrl": url,
        "community": False,
        "map": map_slug,
        "type": TYPE_NORM.get(obj.get("type") or "", obj.get("type") or ""),
        "side": (obj.get("team") or "any").lower(),
        "titleFrom": obj.get("titleFrom") or "",
        "titleTo": obj.get("titleTo") or "",
        "technique": obj.get("technique") or "",
        "movement": obj.get("movement") or "",
        "precision": obj.get("precision") or "",
        "airTime": air,
        "description": (obj.get("description") or "").strip(),
        "console": console,
        "setpos": setpos,
        "setang": setang,
        "hasSetpos": bool(setpos),
        "slug": obj.get("slug") or slug,
        "video": ((obj.get("assets") or {}).get("videoHq") or {}).get("webm") or "",
        "youtube": "",
    }


def fetch_official(job):
    url, map_slug, type_plural, slug = job
    key = "official:" + url
    cp = cache_path(key)
    if os.path.exists(cp):
        try:
            return json.load(open(cp, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    try:
        page = fetch_bytes(url).decode("utf-8", "replace")
        obj = extract_official(page)
        if obj is None:
            rec = {"_error": "nade object not found", "sourceUrl": url}
        else:
            rec = normalize_official(url, map_slug, type_plural, slug, obj)
    except Exception as e:  # noqa: BLE001
        rec = {"_error": f"{type(e).__name__}: {e}", "sourceUrl": url}
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(cp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
    return rec


def normalize_community(url: str, map_slug: str, type_plural: str, slug: str,
                        obj: dict) -> dict:
    videos = obj.get("videos") or []
    yt = ""
    for v in videos:
        if isinstance(v, dict) and v.get("youtubeId"):
            yt = str(v.get("youtubeId"))
            break
    typ = obj.get("type") or {"smokes": "smoke", "flashbangs": "flashbang",
                              "molotovs": "molotov", "hegrenades": "he"}.get(type_plural, "")
    return {
        "id": obj.get("id") or f"{map_slug}:{slug}",
        "source": "csnades-community",
        "sourceUrl": url,
        "community": True,
        "map": map_slug,
        "type": TYPE_NORM.get(typ, typ),
        "side": (obj.get("team") or "any").lower(),
        "titleFrom": obj.get("titleFrom") or "",
        "titleTo": obj.get("titleTo") or "",
        "technique": obj.get("technique") or "",
        "movement": obj.get("movement") or "",
        "precision": obj.get("precision") or "",
        "airTime": None,
        "description": (obj.get("description") or "").strip(),
        "console": "",
        "setpos": "",
        "setang": "",
        "hasSetpos": False,
        "slug": obj.get("slug") or slug,
        "video": "",
        "youtube": yt,
        "author": products_author(obj),
        "publishedAt": obj.get("publishedAt") or "",
    }


def products_author(obj: dict) -> str:
    for v in obj.get("videos") or []:
        if isinstance(v, dict) and v.get("author"):
            return str(v["author"])
    return ""


def fetch_community(job):
    url, map_slug, type_plural, slug = job
    api = f"{BASE}/api/server/community/{map_slug}/{type_plural}/{urllib.parse.quote(slug, safe='.')}"
    key = "community:" + api
    cp = cache_path(key)
    if os.path.exists(cp):
        try:
            return json.load(open(cp, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    try:
        data = json.loads(fetch_bytes(api).decode("utf-8", "replace"))
        if isinstance(data, dict) and data.get("titleTo") is not None:
            rec = normalize_community(url, map_slug, type_plural, slug, data)
        else:
            rec = {"_error": "unexpected json", "sourceUrl": url}
    except Exception as e:  # noqa: BLE001
        rec = {"_error": f"{type(e).__name__}: {e}", "sourceUrl": url}
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(cp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
    return rec


def get_sitemap_urls() -> list[str]:
    # Свежий sitemap; при ошибке — локальная копия.
    for url in (BASE + "/sitemap.xml",):
        try:
            raw = fetch_bytes(url).decode("utf-8", "replace")
            open("/tmp/opencode/csn-sitemap.xml", "w", encoding="utf-8").write(raw)
            return re.findall(r"<loc>(.*?)</loc>", raw)
        except Exception as e:  # noqa: BLE001
            print(f"! sitemap fetch failed: {e}", file=sys.stderr)
    raw = open("/tmp/opencode/csn-sitemap.xml", encoding="utf-8").read()
    return re.findall(r"<loc>(.*?)</loc>", raw)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help="только office и italy")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--maps", default="", help="через запятую, например office,italy")
    args = ap.parse_args()

    wanted = set(MAP_NAMES)
    if args.test:
        wanted = {"office", "italy"}
    if args.maps:
        wanted = {x.strip() for x in args.maps.split(",") if x.strip()}

    locs = get_sitemap_urls()
    official_jobs = []
    community_jobs = []
    for u in locs:
        m = OFFICIAL_RE.match(u)
        if m and m.group(1) in wanted:
            official_jobs.append((u, m.group(1), m.group(2), m.group(3)))
            continue
        m = COMMUNITY_RE.match(u)
        if m and m.group(1) in wanted:
            community_jobs.append((u, m.group(1), m.group(2), m.group(3)))

    print(f"official: {len(official_jobs)}, community: {len(community_jobs)}", flush=True)
    results = []
    errors = []

    def run(jobs, fn, label):
        done = 0
        t0 = time.time()
        with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = [ex.submit(fn, j) for j in jobs]
            for fut in cf.as_completed(futs):
                rec = fut.result()
                done += 1
                if "_error" in rec:
                    errors.append(rec)
                else:
                    results.append(rec)
                if done % 100 == 0 or done == len(jobs):
                    print(f"  {label}: {done}/{len(jobs)} ({time.time()-t0:.1f}s)", flush=True)

    run(official_jobs, fetch_official, "official")
    run(community_jobs, fetch_community, "community")

    # Дедупликация только по точному id (разные варианты с одинаковыми
    # callout-ами — это отдельные раскидки, их терять нельзя).
    best = {}
    for r in results:
        key = r["id"]
        old = best.get(key)
        if old is None:
            best[key] = r
        elif old.get("community") and not r.get("community"):
            if not r.get("description") and old.get("description"):
                r["description"] = old["description"]
            best[key] = r
    lineups = list(best.values())

    # Нормализация team/type, чистка старых кэшированных записей и сортировка.
    for r in lineups:
        if r["side"] not in ("t", "ct", "any"):
            r["side"] = "any"
        if r.get("console") and not r["console"].lstrip().startswith("setpos"):
            r["console"] = ""
            r["setpos"] = ""
            r["setang"] = ""
            r["hasSetpos"] = False

    map_order = {m: i for i, (m, _) in enumerate(MAPS)}
    side_order = {"t": 0, "ct": 1, "any": 2}
    type_order = {"smoke": 0, "flash": 1, "molotov": 2, "he": 3}
    lineups.sort(key=lambda r: (
        map_order.get(r["map"], 99),
        type_order.get(r["type"], 9),
        side_order.get(r["side"], 9),
        1 if r.get("community") else 0,
        r["titleFrom"].lower(),
        r["titleTo"].lower(),
    ))

    meta = {
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "https://csnades.gg (sitemap + official pages + community API)",
        "maps": [{"slug": s, "name": n} for s, n in MAPS
                 if any(r["map"] == s for r in lineups)],
        "counts": {},
        "errors": len(errors),
    }
    for s, _n in MAPS:
        arr = [r for r in lineups if r["map"] == s]
        if arr:
            meta["counts"][s] = {
                "total": len(arr),
                "withSetpos": sum(1 for r in arr if r.get("hasSetpos")),
                "community": sum(1 for r in arr if r.get("community")),
                "byType": {t: sum(1 for r in arr if r["type"] == t)
                           for t in ("smoke", "flash", "molotov", "he")},
            }
    out_path = OUT_PATH
    if (args.test or args.maps) and os.path.exists(OUT_PATH):
        # Частичный прогон: не затираем полную базу, если она уже есть.
        out_path = os.path.join(ROOT, "data", "lineups.partial.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "lineups": lineups}, f, ensure_ascii=False, indent=1)

    print(f"\nИтого: {len(lineups)} раскидок, ошибок: {len(errors)} -> {out_path}")
    for m in meta["maps"]:
        c = meta["counts"][m["slug"]]
        print(f"  {m['name']:12s} {c['total']:4d}  setpos:{c['withSetpos']:4d}  community:{c['community']:3d}  {c['byType']}")
    if errors:
        for e in errors[:8]:
            print("  ERR", e.get("sourceUrl"), e.get("_error"))
    return 0 if lineups else 1


if __name__ == "__main__":
    raise SystemExit(main())
