"""Резервные копии при обновлении, папка для копий, удаление копий, быстрое скачивание.

Проверяем то, что пользователь видит в Studio: копия ложится в выбранную папку,
её видно в списке, её можно удалить, а обновление не затирает свои раскидки,
избранное и настройки.
"""
import hashlib
import http.server
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import updater  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


tmp = Path(tempfile.mkdtemp(prefix="nade-backup-test-"))

# ---------------------------------------------------------------- установка
target = tmp / "app" / "cs2-nade-sheet"
(target / "data" / "img").mkdir(parents=True)
(target / "data" / "radars").mkdir(parents=True)
(target / "__pycache__").mkdir()
(target / "VERSION").write_text("2.7.1\n", encoding="utf-8")
(target / "nade_sheet_app.py").write_text("# code\n", encoding="utf-8")
(target / "startup-error.log").write_text("старое\n", encoding="utf-8")
(target / "__pycache__" / "x.pyc").write_bytes(b"\0\1")
(target / "data" / "lineups.json").write_text('{"lineups": []}\n', encoding="utf-8")
(target / "data" / "config.json").write_text('{"studio": {"lang": "en"}}\n', encoding="utf-8")
(target / "data" / "favorites.json").write_text('["nade_1"]\n', encoding="utf-8")
(target / "data" / "custom_lineups.json").write_text('{"lineups": [{"id": "c1"}]}\n', encoding="utf-8")
(target / "data" / "img" / "custom_abc.jpg").write_bytes(b"my-photo")
(target / "data" / "img" / "community_dead.jpg").write_bytes(b"x" * 32)

# ------------------------------------------------ копия в выбранную папку
dest = tmp / "Мои копии"
path = Path(updater.make_backup(target, dest, label="before-update"))
check("backup goes to the chosen folder", path.parent == dest.resolve() and path.is_dir(), path)
check("backup name has version and stamp",
      re.match(r"^cs2-nade-sheet\.backup-2\.7\.1-\d{8}-\d{6}-before-update$", path.name), path.name)
check("backup keeps code and settings",
      (path / "nade_sheet_app.py").is_file() and (path / "data" / "config.json").is_file(), "")
check("backup keeps custom lineups and photos",
      (path / "data" / "custom_lineups.json").is_file()
      and (path / "data" / "img" / "custom_abc.jpg").is_file(), "")
check("backup skips community images (69 MB)",
      not (path / "data" / "img" / "community_dead.jpg").exists(), "")
check("backup skips caches and logs",
      not (path / "__pycache__").exists() and not (path / "startup-error.log").exists(), "")

second = Path(updater.make_backup(target, dest))
check("second backup in the same second gets its own name", second != path and second.is_dir(), second)

# --------------------------------------------------------------- список
items = updater.list_backups(target, extra=str(dest))
check("list sees the backups", len(items) >= 2, items)
check("list knows version and size",
      items[0].get("version") == "2.7.1" and items[0].get("size", 0) > 0, items[0])
check("list knows the folder", items[0].get("root") == str(dest.resolve()), items[0].get("root"))
items_default = updater.list_backups(target, extra="")
check("list without extra folder is next to the app", all(i["root"] == str(target.parent) for i in items_default),
      items_default)

# --------------------------------------------------------------- удаление
try:
    updater.remove_backup(target / "data", extra=str(dest), target_dir=target)
    check("delete refuses a non-backup folder", False, "ожидалась ошибка")
except (ValueError, FileNotFoundError) as e:
    check("delete refuses a non-backup folder", "не резервная копия" in str(e), e)
try:
    outside = tmp / "cs2-nade-sheet.backup-2.0.0-20200101-000000"
    outside.mkdir()
    (outside / "VERSION").write_text("2.0.0\n", encoding="utf-8")
    updater.remove_backup(outside, extra=str(dest), target_dir=target)
    check("delete refuses backups outside known folders", False, "ожидалась ошибка")
except ValueError as e:
    check("delete refuses backups outside known folders", "вне известных папок" in str(e), e)
res = updater.remove_backup(second, extra=str(dest), target_dir=target)
check("delete removes the backup", res.get("ok") and not second.exists(), res)
check("delete leaves the other backup", path.is_dir(), "")

# --------------------------- обновление: свои раскидки остаются на месте
stage = tmp / "stage"
(stage / "data").mkdir(parents=True)
for name in ("nade_sheet_app.py", "overlay.py", "nade_config.py", "minimap.py"):
    (stage / name).write_text("# new code\n", encoding="utf-8")
(stage / "VERSION").write_text("2.8.0\n", encoding="utf-8")
(stage / "data" / "lineups.json").write_text('{"lineups": [{"id": "new"}]}\n', encoding="utf-8")
(stage / "data" / "img").mkdir()
(stage / "data" / "img" / "community_dead.jpg").write_bytes(b"y" * 32)
(stage / "data" / "config.json").write_text('{"studio": {"lang": "ru"}}\n', encoding="utf-8")
(stage / "data" / "custom_lineups.json").write_text('{}\n', encoding="utf-8")

upd = updater.apply_staged_update(stage, target, version="2.8.0", backup_root=str(dest))
btarget = Path(upd.get("backup") or "")
check("update returns a backup path", bool(upd.get("ok") and btarget.is_dir()), upd)
check("update backup goes to the chosen folder", btarget.parent == dest.resolve(), btarget)
check("update writes the new version", (target / "VERSION").read_text(encoding="utf-8").strip() == "2.8.0", "")
check("update keeps its own lineups",
      json.loads((target / "data" / "custom_lineups.json").read_text(encoding="utf-8")) == {"lineups": [{"id": "c1"}]},
      (target / "data" / "custom_lineups.json").read_text(encoding="utf-8"))
check("update keeps favorites", (target / "data" / "favorites.json").read_text(encoding="utf-8").strip() == '["nade_1"]', "")
check("update keeps studio settings", "en" in (target / "data" / "config.json").read_text(encoding="utf-8"), "")
check("update keeps custom photos", (target / "data" / "img" / "custom_abc.jpg").read_bytes() == b"my-photo", "")
check("update refreshes the base lineups",
      json.loads((target / "data" / "lineups.json").read_text(encoding="utf-8"))["lineups"] == [{"id": "new"}], "")
check("update refreshes images of the base", (target / "data" / "img" / "community_dead.jpg").read_bytes() == b"y" * 32, "")
check("update state records the backup",
      upd.get("state", {}).get("backup") == str(btarget), upd.get("state"))

# повторное применение того же stage не перезаписывает одинаковые файлы
changed_again = updater._copy_tree_over(stage, target)
check("update skips identical files", changed_again == [], changed_again)

# ------------------------------------------------ манифест: локальный кэш
MANIFEST = {"version": "9.9.9", "channel": "stable", "notes": "тест",
            "platforms": {"linux-x86_64": {"url": "https://example.invalid/a.zip",
                                           "sha256": "0" * 64, "size": 1}}}
requests_seen = []


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        requests_seen.append((self.path, dict(self.headers)))
        body = json.dumps(MANIFEST).encode()
        if self.headers.get("If-None-Match") == '"v1"':
            self.send_response(304)
            self.send_header("ETag", '"v1"')
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("ETag", '"v1"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass

srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_address[1]}/update-manifest.json"

cache_home = tmp / "cache-home"
cache_home.mkdir()
saved_env = os.environ.get("NADE_SHEET_DATA_DIR")
os.environ["NADE_SHEET_DATA_DIR"] = str(cache_home)
try:
    first = updater.fetch_manifest(url, use_cache=True)
    check("manifest is fetched", first.get("version") == "9.9.9", first)
    check("manifest is cached on disk", (cache_home / "update-cache.json").is_file(), "")
    check("cache age is small", 0 <= updater.cached_check_age(url) < 30, updater.cached_check_age(url))
    n = len(requests_seen)
    cached = updater.fetch_manifest(url, use_cache=True, max_age=600)
    check("fresh cache avoids the network", len(requests_seen) == n and cached.get("version") == "9.9.9", requests_seen[n:])
    revalidated = updater.fetch_manifest(url, use_cache=True, max_age=0)
    check("stale cache revalidates with ETag", len(requests_seen) == n + 1
          and requests_seen[-1][1].get("If-None-Match") == '"v1"', requests_seen[n:])
    check("304 keeps the cached manifest", revalidated.get("version") == "9.9.9", revalidated)
    srv.shutdown()
    srv.server_close()
    offline = updater.fetch_manifest(url, use_cache=True, max_age=600)
    check("cache works offline", offline.get("version") == "9.9.9", offline)
finally:
    if saved_env is None:
        os.environ.pop("NADE_SHEET_DATA_DIR", None)
    else:
        os.environ["NADE_SHEET_DATA_DIR"] = saved_env
    try:
        srv.shutdown()
    except Exception:
        pass

# ---------------------------------------------- скачивание: кусками и целиком
payload = bytes(range(256)) * 8000  # ~2 МБ
sha = hashlib.sha256(payload).hexdigest()


class RangeHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        rng = self.headers.get("Range") or ""
        m = re.match(r"bytes=(\d+)-(\d+)$", rng)
        if not m:
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        start, end = int(m.group(1)), min(int(m.group(2)), len(payload) - 1)
        chunk = payload[start:end + 1]
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
        self.send_header("Content-Length", str(len(chunk)))
        self.end_headers()
        self.wfile.write(chunk)

    def log_message(self, *a):
        pass

srv2 = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
threading.Thread(target=srv2.serve_forever, daemon=True).start()
url2 = f"http://127.0.0.1:{srv2.server_address[1]}/big.zip"
try:
    seen = []

    def prog(done, total):
        seen.append((done, total))

    out = updater.download_update(url2, tmp / "dl1", sha, expected_size=len(payload), progress=prog)
    check("ranged download is intact", out.read_bytes() == payload and out.name == "big.zip", out)
    check("ranged download reports progress", seen and seen[-1][0] == len(payload), seen[-1:] or seen)
    try:
        updater.download_update(url2, tmp / "dl2", sha, expected_size=len(payload) + 1)
        check("wrong size in manifest is caught", False, "ожидалась ошибка")
    except ValueError as e:
        check("wrong size in manifest is caught", "размер" in str(e), e)
    try:
        updater.download_update(url2, tmp / "dl3", "0" * 64, expected_size=len(payload))
        check("bad sha256 is rejected", False, "ожидалась ошибка")
    except ValueError as e:
        check("bad sha256 is rejected", "sha256" in str(e).lower() or "не совпадает" in str(e), e)
finally:
    srv2.shutdown()
    srv2.server_close()

# -------- без поддержки Range (как на некоторых прокси) — всё равно качается
class PlainHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *a):
        pass

srv3 = http.server.ThreadingHTTPServer(("127.0.0.1", 0), PlainHandler)
threading.Thread(target=srv3.serve_forever, daemon=True).start()
try:
    out3 = updater.download_update(f"http://127.0.0.1:{srv3.server_address[1]}/plain.zip", tmp / "dl4", sha,
                                   expected_size=len(payload))
    check("server without Range still works", out3.read_bytes() == payload, out3)
finally:
    srv3.shutdown()
    srv3.server_close()

# ------------------------------------------------------------- конфиг
home = tmp / "cfg-home"
home.mkdir()
saved_config = os.environ.get("NADE_SHEET_CONFIG")
os.environ["NADE_SHEET_CONFIG"] = str(home / "config.json")
os.environ["NADE_SHEET_DATA_DIR"] = str(home / "data")
try:
    import importlib

    import nade_config as ncfg  # noqa: E402

    # Путь к конфигу считается при импорте — перечитываем его для временной папки.
    ncfg = importlib.reload(ncfg)
    check("test config is isolated", str(ncfg.CONFIG_PATH) == os.environ["NADE_SHEET_CONFIG"],
          ncfg.CONFIG_PATH)
    cfg = ncfg.load_config()
    check("backup dir defaults to next to the app", cfg["studio"].get("backup_dir") == "", cfg["studio"])
    cfg["studio"]["backup_dir"] = str(dest)
    ncfg.save_config(cfg)
    again = ncfg.load_config()
    check("backup dir survives a reload", again["studio"]["backup_dir"] == str(dest), again["studio"])
finally:
    if saved_config is None:
        os.environ.pop("NADE_SHEET_CONFIG", None)
    else:
        os.environ["NADE_SHEET_CONFIG"] = saved_config
    os.environ.pop("NADE_SHEET_DATA_DIR", None)

# Проверяем, что тест не писал в настоящий конфиг приложения.
real_cfg = REPO / "data" / "config.json"
try:
    real_backup_dir = json.loads(real_cfg.read_text(encoding="utf-8"))["studio"].get("backup_dir", "")
except Exception:  # noqa: BLE001
    real_backup_dir = ""
check("test does not touch the real config", not str(real_backup_dir).startswith(str(tmp)), real_backup_dir)

shutil.rmtree(tmp, ignore_errors=True)

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
