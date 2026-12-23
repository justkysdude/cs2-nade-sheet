"""Размеры кадров читаются из заголовка JPEG, а не через GdkPixbuf.

Первый клик по карте на Linux раньше ждал ~0,7 с: для каждой карточки
GdkPixbuf.get_file_info разбирал файл заново. Теперь ширина/высота берутся
из SOF-маркера (десятки микросекунд) и кэшируются на путь; фоновый прогрев
заполняет кэш сразу после старта.

`overlay.py` целиком здесь не импортируется: на чистом раннере без
GtkLayerShell импорт падает. Берём только функции разбора и класс кэша —
они не требуют GTK (GdkPixbuf нужен лишь для сверки, если он есть).
"""
import os
import shutil
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
os.environ.setdefault("NADE_SHEET_HOME", str(REPO))
os.environ.setdefault("NADE_SHEET_SKIP_SWAY", "1")

import nade_config as ncfg  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


src = (REPO / "overlay.py").read_text(encoding="utf-8")
helpers = src[src.index("_JPEG_SOF = frozenset"):src.index("class ImageStore:")]
ns = {"os": os}
exec(helpers, ns)  # noqa: S102 — берём только jpeg_size из исходника
jpeg_size = ns["jpeg_size"]

store_src = src[src.index("class ImageStore:"):src.index("    def has(self, rid: str) -> bool:")]
store_ns = {"os": os, "ncfg": ncfg, "threading": threading,
            "OrderedDict": OrderedDict, "_UNSET": ns["_UNSET"], "jpeg_size": jpeg_size}
exec(store_src, store_ns)  # noqa: S102
ImageStore = store_ns["ImageStore"]

# --- настоящие кадры: наш разбор совпадает с GdkPixbuf (если он есть)
files = sorted((REPO / "data" / "img").glob("*.jpg"))[:60]
try:
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
except Exception:  # noqa: BLE001
    GdkPixbuf = None
    print("SKIP: нет GdkPixbuf — сверка с эталоном пропущена")

if files and GdkPixbuf is not None:
    t0 = time.perf_counter()
    fast = [jpeg_size(str(p)) for p in files]
    t_fast = (time.perf_counter() - t0) / len(files) * 1000
    slow = []
    for p in files:
        info = GdkPixbuf.Pixbuf.get_file_info(str(p))
        slow.append((int(info[1]), int(info[2])) if info else None)
    bad = [(p.name, a, b) for p, a, b in zip(files, fast, slow) if a != b]
    check("jpeg_size совпадает с GdkPixbuf на всех кадрах", not bad, bad[:4])
    # Заголовок читается без декодирования: на загруженной машине бывает
    # 1–2 мс, полное декодирование было бы на порядок дороже.
    check("jpeg_size быстрее 3 мс на файл", t_fast < 3.0, f"{t_fast:.3f} ms")
else:
    print("SKIP: кадров в data/img нет или нет эталона")

# --- синтетические JPEG: APP1 перед SOF0, короткий и битый файлы
tmp = Path(tempfile.mkdtemp(prefix="nade-imgmeta-"))


def make_jpeg(w, h):
    app1 = b"\xff\xe1" + (0x0200).to_bytes(2, "big") + b"\x00" * 0x0200
    sof = (b"\xff\xc0" + (17).to_bytes(2, "big") + b"\x08"
           + h.to_bytes(2, "big") + w.to_bytes(2, "big") + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01")
    return b"\xff\xd8" + app1 + sof + b"\xff\xd9"


(tmp / "big.jpg").write_bytes(make_jpeg(1280, 720))
check("размер по SOF после длинного APP1", jpeg_size(str(tmp / "big.jpg")) == (1280, 720),
      jpeg_size(str(tmp / "big.jpg")))
(tmp / "tall.jpg").write_bytes(make_jpeg(317, 540))
check("вертикальный кадр", jpeg_size(str(tmp / "tall.jpg")) == (317, 540),
      jpeg_size(str(tmp / "tall.jpg")))
(tmp / "broken.jpg").write_bytes(b"not a jpeg at all")
(tmp / "empty.jpg").write_bytes(b"")
(tmp / "short.jpg").write_bytes(b"\xff\xd8")
(tmp / "no_sof.jpg").write_bytes(b"\xff\xd8\xff\xd9")
check("не-JPEG → None", jpeg_size(str(tmp / "broken.jpg")) is None)
check("пустой файл → None", jpeg_size(str(tmp / "empty.jpg")) is None)
check("обрезанный заголовок → None", jpeg_size(str(tmp / "short.jpg")) is None)
check("нет SOF → None", jpeg_size(str(tmp / "no_sof.jpg")) is None)
check("нет файла → None", jpeg_size(str(tmp / "nope.jpg")) is None)

# --- кэш ImageStore: размеры по пути читаются один раз
store_dir = tmp / "store"
store_dir.mkdir()
(store_dir / "a.jpg").write_bytes(make_jpeg(561, 540))
(store_dir / "b.jpg").write_bytes(make_jpeg(317, 540))
real = store_ns["jpeg_size"]
calls = {"n": 0}


def counting(path):
    calls["n"] += 1
    return real(path)


store_ns["jpeg_size"] = counting
try:
    store = ImageStore(str(store_dir))
    first = store.sizes("a")
    again = store.sizes("a")
    check("sizes кэширует результат по раскидке", first == again == [(561, 540)] and calls["n"] == 1,
          f"calls={calls['n']} first={first}")
    check("sizes без файлов — пусто", store.sizes("missing") == [], store.sizes("missing"))

    warm = ImageStore(str(store_dir))
    calls["n"] = 0
    warm.warm_meta(["a", "b", "missing"])
    th = getattr(warm, "_warm_thread", None)
    if th is not None:
        th.join(30)
    warmed = calls["n"]
    for rid in ("a", "b", "missing"):
        warm.sizes(rid)
    check("после warm_meta новые чтения заголовков не нужны", calls["n"] == warmed,
          f"warm={warmed} total={calls['n']}")
    check("warm_meta прогрел реальные кадры", warm.sizes("a") == [(561, 540)] and warm.sizes("b") == [(317, 540)],
          (warm.sizes("a"), warm.sizes("b")))
finally:
    store_ns["jpeg_size"] = real
shutil.rmtree(tmp, ignore_errors=True)

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
