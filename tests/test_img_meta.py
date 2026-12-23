"""Размеры кадров читаются из заголовка JPEG, а не через GdkPixbuf.

Первый клик по карте на Linux раньше ждал ~0,7 с: для каждой карточки
GdkPixbuf.get_file_info разбирал файл заново. Теперь ширина/высота берутся
из SOF-маркера (десятки микросекунд) и кэшируются на путь; фоновый прогрев
заполняет кэш сразу после старта.
"""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
os.environ.setdefault("NADE_SHEET_SKIP_SWAY", "1")

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


try:
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import GdkPixbuf
except Exception as e:  # noqa: BLE001
    print("SKIP: нет GTK/GdkPixbuf:", repr(e))
    print()
    print("RESULT: SKIPPED")
    sys.exit(0)

import overlay as ov  # noqa: E402

img_dir = REPO / "data" / "img"
files = sorted(img_dir.glob("*.jpg"))[:60]

t0 = time.perf_counter()
fast = [ov.jpeg_size(str(p)) for p in files]
t_fast = (time.perf_counter() - t0) / max(1, len(files)) * 1000
slow = []
for p in files:
    info = GdkPixbuf.Pixbuf.get_file_info(str(p))
    slow.append((int(info[1]), int(info[2])) if info else None)

bad = [(p.name, a, b) for p, a, b in zip(files, fast, slow) if a != b]
check("jpeg_size совпадает с GdkPixbuf на всех кадрах", not bad, bad[:4])
check("jpeg_size быстрее 1 мс на файл", t_fast < 1.0, f"{t_fast:.3f} ms")

tmp = Path(tempfile.mkdtemp(prefix="nade-imgmeta-"))
(tmp / "broken.jpg").write_bytes(b"not a jpeg at all")
(tmp / "empty.jpg").write_bytes(b"")
(tmp / "short.jpg").write_bytes(b"\xff\xd8")
check("не-JPEG → None", ov.jpeg_size(str(tmp / "broken.jpg")) is None)
check("пустой файл → None", ov.jpeg_size(str(tmp / "empty.jpg")) is None)
check("обрезанный заголовок → None", ov.jpeg_size(str(tmp / "short.jpg")) is None)
check("нет файла → None", ov.jpeg_size(str(tmp / "nope.jpg")) is None)
shutil.rmtree(tmp, ignore_errors=True)

store = ov.ImageStore(str(img_dir))
calls = {"n": 0}
real = ov.jpeg_size


def counting(path):
    calls["n"] += 1
    return real(path)


ov.jpeg_size = counting
try:
    first = store.sizes(files[0].stem)
    again = store.sizes(files[0].stem)
finally:
    ov.jpeg_size = real
check("sizes кэширует результат по раскидке", first == again and calls["n"] <= 2,
      f"calls={calls['n']} first={first}")

store2 = ov.ImageStore(str(img_dir))
calls["n"] = 0
ov.jpeg_size = counting
try:
    rids = [p.stem for p in files]
    store2.warm_meta(rids)
    th = getattr(store2, "_warm_thread", None)
    if th is not None:
        th.join(30)
    warm_calls = calls["n"]
    for rid in rids:
        store2.sizes(rid)
finally:
    ov.jpeg_size = real
check("после warm_meta новые чтения заголовков не нужны", calls["n"] == warm_calls,
      f"warm={warm_calls} total={calls['n']}")
check("warm_meta прогрел все раскидки", all(store2.sizes(rid) for rid in rids),
      [rid for rid in rids if not store2.sizes(rid)][:3])

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
