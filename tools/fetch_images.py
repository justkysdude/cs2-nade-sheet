#!/usr/bin/env python3
"""Фоновая загрузка и подготовка наглядных подсказок-картинок к раскидкам.

Официальные раскидки (csnades.gg, 786 шт. с setpos):
    assets.csnades.gg/nades/<asset>/thumbnail.webp — кадр «split view»:
    слева показано, КУДА прилетает граната, справа — ОТКУДА её кидают
    (вид от точки броска с прицелом). Шов между панелями идёт по диагонали
    (сверху ~0.66 ширины, снизу ~0.59), поэтому кадр режется на два файла
    с запасом по краям шва (--frames):
        data/img/<id>_land.jpg   — «куда прилетает» (левая панель);
        data/img/<id>_stand.jpg  — «откуда кидаешь» (правая панель, с прицелом).
    Старый вариант «одной картинкой» (data/img/<id>.jpg) остаётся для
    community-раскидок и для базы, где пары кадров ещё нет.

Community-раскидки (476 шт., в основном Office/Italy и др.):
    у каждой есть YouTube-ролик; берётся превью i.ytimg.com/vi/<vid>/maxresdefault.jpg
    (fallback mqdefault/hqdefault, обрезка до 16:9) → data/img/<id>.jpg.

Исходники кэшируются в /tmp/opencode/img_raw_cache. Готовые файлы — data/img.

Запуск:
    python3 tools/fetch_images.py [--workers 20] [--maps mirage,dust2] [--limit N] [--force]
                                  [--official-only | --community-only]
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import io
import json
import os
import re
import time
import urllib.error
import urllib.request

from PIL import Image, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_PATH = os.path.join(ROOT, "data", "lineups.json")
IMG_DIR = os.path.join(ROOT, "data", "img")
RAW_CACHE = os.environ.get("NADE_IMG_RAW_CACHE", "/tmp/opencode/img_raw_cache")
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
ASSET_RE = re.compile(r"^(https://assets\.csnades\.gg/nades/[^/]+)/")
# Границы панелей в сплит-кадре csnades (доли ширины): шов диагональный,
# сверху он на ~0.66, снизу на ~0.59 — берём с запасом, чтобы не поймать тень.
SPLIT_LAND = 0.575
SPLIT_STAND = 0.67
FRAME_HEIGHT = 540
FRAME_QUALITY = 74


def download(url: str, timeout: int = 30) -> bytes | None:
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            time.sleep(0.5 * (attempt + 1))
        except Exception:  # noqa: BLE001
            time.sleep(0.5 * (attempt + 1))
    return None


def raw_cached(name: str, urls: list[str], force: bool) -> bytes | None:
    """Скачивает первый доступный URL, кэшируя сырой ответ на диск."""
    os.makedirs(RAW_CACHE, exist_ok=True)
    path = os.path.join(RAW_CACHE, name)
    if os.path.exists(path) and not force:
        try:
            with open(path, "rb") as f:
                data = f.read()
            if data:
                return data
        except Exception:  # noqa: BLE001
            pass
    for url in urls:
        data = download(url)
        if data:
            try:
                with open(path, "wb") as f:
                    f.write(data)
            except Exception:  # noqa: BLE001
                pass
            return data
    return None


def crop_16_9(im: Image.Image) -> Image.Image:
    """Обрезает чёрные поля/лишнюю высоту, оставляя центр 16:9."""
    w, h = im.size
    target = round(w * 9 / 16)
    if h > target:
        top = (h - target) // 2
        im = im.crop((0, top, w, top + target))
    return im


def save_jpg(im: Image.Image, width: int, quality: int, out_path: str) -> None:
    w, h = im.size
    nh = max(1, round(h * width / w))
    im = im.resize((width, nh), Image.Resampling.LANCZOS)
    # Лёгкое повышение резкости: текст на сплит-кадре (позиции/прицел) читается
    # заметно лучше после уменьшения из 1280x720.
    if width >= 480:
        im = im.filter(ImageFilter.UnsharpMask(radius=0.8, percent=45, threshold=3))
    os.makedirs(IMG_DIR, exist_ok=True)
    tmp = out_path + ".tmp"
    im.save(tmp, "JPEG", quality=quality, optimize=True, progressive=True)
    os.replace(tmp, out_path)


def save_frame(im: Image.Image, height: int, quality: int, out_path: str) -> None:
    """Кадр фиксированной высоты height, ширина — по исходным пропорциям."""
    h = int(height)
    w = max(1, round(im.width * h / max(1, im.height)))
    im = im.resize((w, h), Image.Resampling.LANCZOS)
    if w >= 300:
        im = im.filter(ImageFilter.UnsharpMask(radius=0.8, percent=45, threshold=3))
    os.makedirs(IMG_DIR, exist_ok=True)
    tmp = out_path + ".tmp"
    im.save(tmp, "JPEG", quality=quality, optimize=True, progressive=True)
    os.replace(tmp, out_path)


def process_frames(rec: dict, height: int, quality: int,
                   force: bool) -> tuple[str, str]:
    """Два отдельных кадра официальной раскидки.

    <id>_land.jpg  — КУДА прилетает (левая панель сплит-кадра csnades);
    <id>_stand.jpg — ОТКУДА кидают: правая панель с прицелом.
    Оба файла — одной высоты height; ширина считается из пропорций панели,
    поэтому в панели оверлея они стыкуются без полей.
    """
    rid = rec["id"]
    if rec.get("community"):
        return rid, "skip_community"
    m = ASSET_RE.match(rec.get("video") or "")
    if not m:
        return rid, "no_asset"
    base = m.group(1)
    asset = base.rsplit("/", 1)[-1]
    land_path = os.path.join(IMG_DIR, f"{rid}_land.jpg")
    stand_path = os.path.join(IMG_DIR, f"{rid}_stand.jpg")
    if not force and os.path.exists(land_path) and os.path.exists(stand_path):
        return rid, "skip"
    raw = raw_cached(f"thumb_{asset}.webp",
                     [base + "/thumbnail.webp", base + "/thumbnail_small.webp"], force)
    if not raw:
        return rid, "no_thumbnail"
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        w, h = im.size
        # Шов диагональный: снизу ~0.59w, сверху ~0.66w — режем с запасом.
        save_frame(im.crop((0, 0, int(w * SPLIT_LAND), h)), height, quality, land_path)
        save_frame(im.crop((int(w * SPLIT_STAND), 0, w, h)), height, quality, stand_path)
        return rid, "ok_frames"
    except Exception as e:  # noqa: BLE001
        return rid, f"err:{type(e).__name__}"


def process(rec: dict, width: int, quality: int, force: bool) -> tuple[str, str]:
    rid = rec["id"]
    out_path = os.path.join(IMG_DIR, f"{rid}.jpg")
    if os.path.exists(out_path) and not force:
        return rid, "skip"

    if rec.get("community"):
        vid = (rec.get("youtube") or "").strip()
        if not vid:
            return rid, "no_youtube"
        raw = raw_cached(f"yt_{vid}.jpg", [
            f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg",
            f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
            f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        ], force)
        if not raw:
            return rid, "no_yt_thumb"
        try:
            im = crop_16_9(Image.open(io.BytesIO(raw)).convert("RGB"))
            save_jpg(im, width, quality, out_path)
            return rid, "ok_yt"
        except Exception as e:  # noqa: BLE001
            return rid, f"err:{type(e).__name__}"

    m = ASSET_RE.match(rec.get("video") or "")
    if not m:
        return rid, "no_asset"
    base = m.group(1)
    asset = base.rsplit("/", 1)[-1]
    raw = raw_cached(f"thumb_{asset}.webp",
                     [base + "/thumbnail.webp", base + "/thumbnail_small.webp"], force)
    if not raw:
        return rid, "no_thumbnail"
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        save_jpg(im, width, quality, out_path)
        return rid, "ok_official"
    except Exception as e:  # noqa: BLE001
        return rid, f"err:{type(e).__name__}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=20)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--quality", type=int, default=88)
    ap.add_argument("--maps", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--official-only", action="store_true")
    ap.add_argument("--community-only", action="store_true")
    ap.add_argument("--frames", action="store_true",
                    help="только два кадра официальных раскидок: _land и _stand")
    ap.add_argument("--frame-height", type=int, default=FRAME_HEIGHT,
                    help="высота кадров _land/_stand в пикселях")
    ap.add_argument("--frame-quality", type=int, default=FRAME_QUALITY)
    args = ap.parse_args()

    data = json.load(open(DATA_PATH, encoding="utf-8"))
    wanted = {x.strip() for x in args.maps.split(",") if x.strip()}
    recs = []
    for r in data["lineups"]:
        if wanted and r["map"] not in wanted:
            continue
        if args.official_only and r.get("community"):
            continue
        if args.community_only and not r.get("community"):
            continue
        recs.append(r)
    if args.limit:
        recs = recs[:args.limit]
    print(f"К загрузке картинок: {len(recs)} раскидок", flush=True)
    os.makedirs(IMG_DIR, exist_ok=True)

    stats: dict[str, int] = {}
    done = 0
    t0 = time.time()
    submit = process
    if args.frames:
        fq = args.frame_quality
        submit = (lambda r, w, q, f: process_frames(r, args.frame_height, fq, f))
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(submit, r, args.width, args.quality, args.force)
                for r in recs]
        for fut in cf.as_completed(futs):
            _rid, status = fut.result()
            stats[status] = stats.get(status, 0) + 1
            done += 1
            if done % 100 == 0 or done == len(recs):
                print(f"  {done}/{len(recs)} ({time.time()-t0:.1f}s) {stats}",
                      flush=True)
    n_files = len([f for f in os.listdir(IMG_DIR) if f.endswith(".jpg")])
    total_bytes = sum(os.path.getsize(os.path.join(IMG_DIR, f))
                      for f in os.listdir(IMG_DIR) if f.endswith(".jpg"))
    print(f"Готово: {stats}; data/img: {n_files} файлов, "
          f"{total_bytes/1024/1024:.1f} МБ", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
