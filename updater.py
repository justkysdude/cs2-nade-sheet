# CS2 Nade Sheet — удалённые обновления кода и приложения (Linux / Windows).
#
# Манифест (JSON, обычно HTTPS):
# {
#   "version": "2.0.0",
#   "channel": "stable",
#   "notes": "что нового",
#   "published": "2026-12-20",
#   "platforms": {
#     "linux-x86_64":  {"url": "https://.../cs2-nade-sheet-linux-x86_64-2.0.0.zip",
#                        "sha256": "<hex>", "size": 123456, "signature": "<base64|hex>"},
#     "windows-x86_64": {"url": "...", "sha256": "<hex>", "size": 123456, "signature": "..."}
#   }
# }
# Подпись (необязательна, но рекомендуется): Ed25519 по строке
#   "<version>|<platform>|<sha256>"  (base64 или hex), проверяется public_key из
#   data/config.json (раздел updater). Закрытый ключ хранится только у автора
#   релиза (tools/make_release.py подписывает манифест).
from __future__ import annotations

import base64
import filecmp
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

# Платформу определяем один раз при импорте: тесты подменяют флаг, не трогая
# os.name (иначе pathlib начинает создавать WindowsPath на Linux).
_IS_WIN = os.name == "nt"

BASE_DIR = Path(os.environ.get("NADE_SHEET_HOME") or Path(__file__).resolve().parent)
VERSION_PATH = BASE_DIR / "VERSION"
MAX_ARCHIVE_SIZE = 512 * 1024 * 1024  # 512 МБ
USER_FILES = {
    "data/config.json",
    "data/favorites.json",
    "data/custom_lineups.json",
    "data/update_state.json",
}
# Что не трогаем при обновлении и не тащим в резервную копию.
USER_PREFIXES = ("data/img/custom_", "data/backups/")
DOWNLOAD_CHUNK = 1024 * 1024
DOWNLOAD_THREADS = 4


def is_user_file(rel: str) -> bool:
    rel = str(rel).replace("\\", "/").lstrip("./")
    return rel in USER_FILES or rel.startswith(USER_PREFIXES)


def data_dir() -> Path:
    return Path(os.environ.get("NADE_SHEET_DATA_DIR") or (BASE_DIR / "data"))
REQUIRED_FILES = ("nade_sheet_app.py", "overlay.py", "nade_config.py", "minimap.py", "VERSION")


def current_version() -> str:
    env = os.environ.get("NADE_SHEET_VERSION")
    if env:
        return env.strip()
    try:
        v = VERSION_PATH.read_text(encoding="utf-8").strip()
        if v:
            return v
    except OSError:
        pass
    return "0.0.0"


def platform_key() -> str:
    sysname = platform.system().lower()
    mach = platform.machine().lower()
    if mach in ("amd64", "x86_64", "x64"):
        arch = "x86_64"
    elif mach in ("arm64", "aarch64"):
        arch = "arm64"
    else:
        arch = mach or "unknown"
    if sysname.startswith("win"):
        osname = "windows"
    elif sysname == "darwin":
        osname = "macos"
    else:
        osname = "linux"
    return f"{osname}-{arch}"


def _version_tuple(v: str) -> tuple:
    parts = []
    for tok in re.split(r"[.\-+]", str(v or "").strip().lstrip("vV")):
        m = re.match(r"^(\d+)", tok)
        parts.append(int(m.group(1)) if m else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(remote: str, local: str | None = None) -> bool:
    local = local or current_version()
    return _version_tuple(remote) > _version_tuple(local)


def _ua() -> str:
    return f"CS2-Nade-Sheet-Updater/{current_version()}"


def _urlopen(url: str, timeout: float = 15.0, headers: dict | None = None):
    hdrs = {
        "User-Agent": _ua(),
        "Cache-Control": "no-cache",
        "Accept-Encoding": "identity",
    }
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    return urllib.request.urlopen(req, timeout=timeout)


def normalize_manifest_url(url: str) -> str:
    u = str(url or "").strip()
    if not u:
        return ""
    if u.startswith(("http://", "https://", "file://")):
        return u
    # Короткая запись: владелец/репозиторий → manifest.json в ветке main.
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", u):
        return f"https://raw.githubusercontent.com/{u}/main/update-manifest.json"
    return u


def _cache_path() -> Path:
    return data_dir() / "update-cache.json"


def _read_cache() -> dict:
    try:
        raw = json.loads(_cache_path().read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _write_cache(cache: dict) -> None:
    try:
        p = _cache_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:  # noqa: BLE001
        pass


def cached_check_age(url: str) -> float:
    """Сколько секунд назад проверяли этот манифест (или -1)."""
    entry = _read_cache().get(normalize_manifest_url(url)) or {}
    try:
        return max(0.0, time.time() - float(entry.get("checkedAt") or 0))
    except Exception:  # noqa: BLE001
        return -1.0


def fetch_manifest(url: str, timeout: float = 15.0, use_cache: bool = True,
                   max_age: float | None = None) -> dict:
    """Манифест обновлений. С кэшем: повторная проверка не качает его заново."""
    url = normalize_manifest_url(url)
    if not url:
        raise ValueError("не задан URL манифеста обновлений")
    cache = _read_cache() if use_cache else {}
    entry = cache.get(url) or {}
    if use_cache and max_age is not None and entry.get("manifest"):
        try:
            if time.time() - float(entry.get("checkedAt") or 0) <= max_age:
                return dict(entry["manifest"])
        except Exception:  # noqa: BLE001
            pass
    headers = {}
    if use_cache and entry.get("etag"):
        headers["If-None-Match"] = str(entry["etag"])
    if use_cache and entry.get("lastModified"):
        headers["If-Modified-Since"] = str(entry["lastModified"])
    try:
        with _urlopen(url, timeout=timeout, headers=headers) as r:
            etag = r.headers.get("ETag") if hasattr(r, "headers") else None
            last_mod = r.headers.get("Last-Modified") if hasattr(r, "headers") else None
            data = r.read(4 * 1024 * 1024)
    except urllib.error.HTTPError as e:
        # Не изменился с прошлой проверки — берём кэш, это мгновенно.
        if e.code == 304 and entry.get("manifest"):
            entry["checkedAt"] = time.time()
            if use_cache:
                cache[url] = entry
                _write_cache(cache)
            return dict(entry["manifest"])
        raise
    m = json.loads(data.decode("utf-8"))
    if not isinstance(m, dict):
        raise ValueError("манифест должен быть JSON-объектом")
    if not m.get("version"):
        raise ValueError("в манифесте нет поля version")
    if use_cache:
        cache[url] = {"manifest": m, "checkedAt": time.time(),
                      "etag": etag or "", "lastModified": last_mod or ""}
        _write_cache(cache)
    return m


def resolve_asset(manifest: dict, plat: str | None = None) -> dict | None:
    plat = plat or platform_key()
    platforms = manifest.get("platforms") or manifest.get("assets") or {}
    asset = None
    if isinstance(platforms, dict):
        asset = platforms.get(plat)
        if asset is None and "-" in plat:
            asset = platforms.get(plat.split("-", 1)[0])  # "linux"/"windows"
        if asset is None and plat.startswith("linux"):
            asset = platforms.get("linux-x86_64")
    if asset is None and manifest.get("url"):
        asset = {"url": manifest.get("url"), "sha256": manifest.get("sha256"),
                 "size": manifest.get("size"), "signature": manifest.get("signature")}
    if not isinstance(asset, dict) or not asset.get("url") or not asset.get("sha256"):
        return None
    return asset


def verify_signature(version: str, plat: str, sha256: str, signature: str,
                     public_key: str) -> tuple[bool, str]:
    if not public_key:
        return True, "подпись не проверялась (public_key не задан)"
    if not signature:
        return False, "в манифесте нет подписи, а public_key задан"
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except Exception as e:  # noqa: BLE001
        return False, f"нет модуля cryptography для проверки подписи: {e}"
    msg = f"{version}|{plat}|{sha256}".encode("utf-8")
    sig_txt = signature.strip()
    raw = None
    try:
        raw = bytes.fromhex(sig_txt)
    except ValueError:
        try:
            raw = base64.b64decode(sig_txt, validate=True)
        except Exception:  # noqa: BLE001
            raw = None
    if not raw:
        return False, "не удалось декодировать подпись (нужен base64 или hex)"
    key_txt = public_key.strip()
    try:
        key_raw = bytes.fromhex(key_txt)
    except ValueError:
        try:
            key_raw = base64.b64decode(key_txt, validate=True)
        except Exception:  # noqa: BLE001
            key_raw = key_txt.encode("ascii", "ignore")
    try:
        pub = Ed25519PublicKey.from_public_bytes(key_raw)
        pub.verify(raw, msg)
        return True, "подпись Ed25519 верна"
    except Exception as e:  # noqa: BLE001
        return False, f"подпись неверна: {e}"


def resolve_url(base_url: str, rel: str) -> str:
    if rel.startswith(("http://", "https://", "file://")):
        return rel
    base_dir = base_url if base_url.endswith("/") else base_url.rsplit("/", 1)[0] + "/"
    return urllib.parse.urljoin(base_dir, rel)


def check_for_update(manifest_url: str, current: str | None = None,
                     channel: str = "stable", plat: str | None = None,
                     public_key: str = "", timeout: float = 15.0,
                     use_cache: bool = True, max_age: float | None = None) -> dict:
    cur = current or current_version()
    plat = plat or platform_key()
    url = normalize_manifest_url(manifest_url)
    out = {"ok": False, "available": False, "current": cur, "platform": plat,
           "latest": "", "notes": "", "url": "", "sha256": "", "size": 0,
           "channel": channel, "manifestUrl": url, "error": ""}
    if not url:
        out["error"] = "не задан URL манифеста обновлений"
        return out
    try:
        manifest = fetch_manifest(url, timeout=timeout, use_cache=use_cache, max_age=max_age)
    except Exception as e:  # noqa: BLE001
        out["error"] = f"не удалось получить манифест: {e}"
        return out
    if use_cache:
        out["checkedAt"] = time.time()
        out["cached"] = bool(max_age is not None)
    latest = str(manifest.get("version") or "").strip()
    out["latest"] = latest
    out["notes"] = str(manifest.get("notes") or "")
    out["published"] = str(manifest.get("published") or "")
    out["latestChannel"] = str(manifest.get("channel") or "stable")
    if channel and out["latestChannel"] and channel != out["latestChannel"]:
        out["error"] = (f"канал обновлений «{channel}» не совпадает с манифестом "
                        f"«{out['latestChannel']}»")
        return out
    asset = resolve_asset(manifest, plat)
    if asset is None:
        out["error"] = f"в манифесте нет сборки для платформы {plat}"
        return out
    out["url"] = resolve_url(url, str(asset["url"]))
    out["sha256"] = str(asset.get("sha256") or "").strip().lower()
    out["size"] = int(asset.get("size") or 0)
    out["assetVersion"] = str(asset.get("version") or latest)
    sig = str(asset.get("signature") or manifest.get("signature") or "")
    ok_sig, sig_msg = verify_signature(latest, plat, out["sha256"], sig, public_key)
    out["signatureVerified"] = bool(ok_sig and public_key)
    out["signatureMessage"] = sig_msg
    if not ok_sig:
        out["error"] = sig_msg
        return out
    if not re.fullmatch(r"[0-9a-f]{64}", out["sha256"]):
        out["error"] = "в манифесте некорректный sha256"
        return out
    out["ok"] = True
    out["available"] = is_newer(latest, cur)
    if not out["available"]:
        out["notes"] = ""
    return out


class _NoRange(Exception):
    """Сервер не умеет отдавать куски — качаем одним потоком."""


def _probe_ranges(url: str, timeout: float) -> int:
    with _urlopen(url, timeout=timeout, headers={"Range": "bytes=0-0"}) as r:
        if int(getattr(r, "status", 200) or 200) != 206:
            raise _NoRange("нет поддержки Range")
        cr = r.headers.get("Content-Range") or ""
        m = re.match(r"bytes\s+\d+-\d+/(\d+)", str(cr))
        if not m:
            raise _NoRange("некорректный Content-Range")
        return int(m.group(1))


def _download_ranged(url: str, dest: Path, total: int, progress, timeout: float) -> None:
    """Качает архив в 4 соединения — на медленном канале в разы быстрее."""
    total = int(total)
    if total <= 0 or total > MAX_ARCHIVE_SIZE:
        raise _NoRange("неподходящий размер")
    n = max(1, min(DOWNLOAD_THREADS, total // DOWNLOAD_CHUNK or 1))
    step = total // n
    parts = []
    for i in range(n):
        start = i * step
        end = total - 1 if i == n - 1 else (start + step - 1)
        parts.append((start, end))
    with open(dest, "wb") as f:
        f.truncate(total)
    done = [0]
    lock = threading.Lock()
    errors: list[BaseException] = []

    def worker(start: int, end: int) -> None:
        try:
            with _urlopen(url, timeout=timeout,
                          headers={"Range": f"bytes={start}-{end}"}) as r:
                if int(getattr(r, "status", 200) or 200) != 206:
                    raise _NoRange("сервер отдал не кусок")
                pos = start
                with open(dest, "r+b") as fh:
                    while pos <= end:
                        chunk = r.read(min(DOWNLOAD_CHUNK, end - pos + 1))
                        if not chunk:
                            raise IOError("соединение прервалось на середине файла")
                        fh.seek(pos)
                        fh.write(chunk)
                        pos += len(chunk)
                        with lock:
                            done[0] += len(chunk)
                            if progress:
                                progress(done[0], total)
        except BaseException as e:  # noqa: BLE001
            with lock:
                errors.append(e)

    threads = [threading.Thread(target=worker, args=p, daemon=True) for p in parts]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    if errors:
        raise errors[0]


def download_update(url: str, dest_dir: str | Path, expected_sha256: str,
                    expected_size: int = 0, progress=None, timeout: float = 30.0) -> Path:
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    parsed = urllib.parse.urlparse(url)
    name = Path(urllib.parse.unquote(parsed.path)).name or "update.zip"
    if not name.lower().endswith(".zip"):
        name += ".zip"
    name = re.sub(r"[^A-Za-z0-9_.\-]+", "_", name)
    dest = dest_dir / name
    total = 0
    ranged = False
    try:
        parts_total = _probe_ranges(url, timeout)
        if not expected_size or parts_total == int(expected_size):
            _download_ranged(url, dest, parts_total, progress, timeout)
            ranged = True
            total = parts_total
    except Exception:  # noqa: BLE001
        ranged = False
    if not ranged:
        total = 0
        with _urlopen(url, timeout=timeout) as r, open(dest, "wb") as f:
            clen = r.headers.get("Content-Length") if hasattr(r, "headers") else None
            expected_total = int(clen) if clen and str(clen).isdigit() else expected_size
            while True:
                chunk = r.read(DOWNLOAD_CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ARCHIVE_SIZE:
                    raise ValueError("архив обновления слишком большой (>512 МБ)")
                f.write(chunk)
                if progress:
                    progress(total, expected_total)
    if total > MAX_ARCHIVE_SIZE:
        raise ValueError("архив обновления слишком большой (>512 МБ)")
    h = hashlib.sha256()
    with open(dest, "rb") as f:
        for chunk in iter(lambda: f.read(DOWNLOAD_CHUNK), b""):
            h.update(chunk)
    digest = h.hexdigest().lower()
    if digest != str(expected_sha256).strip().lower():
        try:
            dest.unlink()
        except OSError:
            pass
        raise ValueError(f"sha256 не совпал: получено {digest}, ожидалось {expected_sha256}")
    if expected_size and total != int(expected_size):
        try:
            dest.unlink()
        except OSError:
            pass
        raise ValueError(f"размер архива не совпал: {total} != {expected_size}")
    return dest


BACKUP_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]+[.-]backup-[A-Za-z0-9_.\-]+$")


PREVIEW_IMG_RE = re.compile(r"^(?:community|nade)_[0-9a-f]+\.(?:jpe?g|png|webp)$", re.I)
BACKUP_SKIP_DIRS = {
    "__pycache__", ".git", ".venv", "venv", ".pytest_cache", "node_modules",
    "dist", "build", "_internal", "keys", "backups", "updater",
}


def _backup_ignore(dirpath: str, names: list[str]) -> set[str]:
    """Копия — это код и данные пользователя, а не сборки и 70 МБ картинок базы."""
    skip = set()
    for n in names:
        if n in BACKUP_SKIP_DIRS:
            skip.add(n)
        elif n.endswith((".pyc", ".log", ".tmp", ".upd-tmp", ".bak-0")) or ".bak-" in n:
            skip.add(n)
        elif PREVIEW_IMG_RE.match(n):
            # Превью базовых раскидок: приходят с обновлением и качаются заново.
            skip.add(n)
    return skip


def make_backup(target_dir: str | Path, dest_root: str | Path | None = None,
                label: str = "") -> str:
    """Копия установки (код + настройки + свои раскидки) в выбранную папку."""
    target = Path(target_dir or BASE_DIR).resolve()
    if not target.is_dir():
        raise FileNotFoundError(f"каталог приложения не найден: {target}")
    root = Path(dest_root).expanduser() if str(dest_root or "").strip() else target.parent
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    ver = _read_version_dir(target) or "old"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    tail = ("-" + re.sub(r"[^A-Za-z0-9_.\-]+", "_", label)) if label else ""
    dest = root / f"{target.name}.backup-{ver}-{stamp}{tail}"
    n = 1
    while dest.exists():
        n += 1
        dest = root / f"{target.name}.backup-{ver}-{stamp}{tail}-{n}"
    shutil.copytree(target, dest, symlinks=True, ignore=_backup_ignore)
    return str(dest)


def backup_roots(target_dir: str | Path | None = None, extra: str | Path | None = None) -> list[Path]:
    """Где искать резервные копии: рядом с приложением и в выбранной папке."""
    target = Path(target_dir or BASE_DIR).resolve()
    roots = [target.parent]
    if str(extra or "").strip():
        try:
            p = Path(str(extra)).expanduser().resolve()
            if p not in roots:
                roots.append(p)
        except Exception:  # noqa: BLE001
            pass
    return roots


def list_backups(target_dir: str | Path | None = None, extra: str | Path | None = None,
                 limit: int = 50) -> list[dict]:
    out: list[dict] = []
    target = Path(target_dir or BASE_DIR).resolve()
    prefix = target.name + ".backup-"
    for root in backup_roots(target, extra):
        try:
            items = [p for p in root.iterdir()
                     if p.is_dir() and p.name.startswith(prefix)]
        except OSError:
            continue
        for p in items:
            try:
                st = p.stat()
                ver = (p / "VERSION").read_text(encoding="utf-8").strip()
            except OSError:
                continue
            size = 0
            for dirpath, _dirs, files in os.walk(p):
                for fn in files:
                    try:
                        size += (Path(dirpath) / fn).stat().st_size
                    except OSError:
                        pass
            out.append({"path": str(p), "name": p.name, "version": ver,
                        "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                        "mtimeRaw": st.st_mtime, "size": size,
                        "root": str(root)})
    out.sort(key=lambda b: b.get("mtimeRaw") or 0, reverse=True)
    return out[:limit]


def remove_backup(path: str | Path, extra: str | Path | None = None,
                  target_dir: str | Path | None = None) -> dict:
    """Удаляет резервную копию. Только папки-копии внутри известных каталогов."""
    p = Path(str(path)).resolve()
    if not p.is_dir():
        raise FileNotFoundError(f"резервная копия не найдена: {p}")
    if not BACKUP_NAME_RE.match(p.name):
        raise ValueError("это не резервная копия")
    allowed = [r.resolve() for r in backup_roots(target_dir, extra)]
    if p.parent not in allowed:
        raise ValueError("резервная копия лежит вне известных папок")
    if not (p / "VERSION").is_file() and not (p / "nade_sheet_app.py").is_file():
        raise ValueError("в папке нет файлов приложения — не удаляю")
    shutil.rmtree(p)
    return {"ok": True, "removed": str(p)}


def _safe_extract(zip_path: Path, dest: Path) -> None:
    dest = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or name.startswith("../") or "/../" in name or name == "..":
                raise ValueError(f"небезопасный путь в архиве: {info.filename}")
            # защита от zip-slip и символических ссылок
            target = (dest / name).resolve()
            if dest != target and dest not in target.parents:
                raise ValueError(f"небезопасный путь в архиве: {info.filename}")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:  # symlink
                raise ValueError(f"символические ссылки в архиве запрещены: {info.filename}")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            # сохраняем исполняемость скриптов
            if info.filename.endswith((".sh", "nade_sheet_ctl", "cs2-nade-sheet")):
                try:
                    os.chmod(target, 0o755)
                except OSError:
                    pass


def stage_archive(zip_path: str | Path, staging_dir: str | Path | None = None) -> Path:
    zip_path = Path(zip_path)
    root = Path(staging_dir) if staging_dir else Path(tempfile.mkdtemp(prefix="nade-sheet-update-"))
    raw = root / "raw"
    if raw.exists():
        shutil.rmtree(raw)
    raw.mkdir(parents=True, exist_ok=True)
    _safe_extract(zip_path, raw)
    # Если всё лежит в одной верхней папке — снимаем её.
    entries = list(raw.iterdir())
    src = raw
    if len(entries) == 1 and entries[0].is_dir():
        src = entries[0]
    missing = [f for f in REQUIRED_FILES if not (src / f).is_file()]
    if missing:
        raise ValueError("в архиве обновления нет обязательных файлов: " + ", ".join(missing))
    stage = root / "stage"
    if stage.exists():
        shutil.rmtree(stage)
    shutil.move(str(src), str(stage))
    if raw.exists():
        shutil.rmtree(raw, ignore_errors=True)
    return stage


def _copy_tree_over(src: Path, dst: Path) -> list[str]:
    changed: list[str] = []
    if not dst.exists():
        dst.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != "__pycache__" and d != ".git"]
        rel_dir = Path(root).relative_to(src)
        (dst / rel_dir).mkdir(parents=True, exist_ok=True)
        for fn in files:
            rel = (rel_dir / fn).as_posix()
            if is_user_file(rel) or rel.startswith(("data/studio-url.txt", "data/update-cache.json")):
                continue  # пользовательские данные никогда не перезаписываем
            s = Path(root) / fn
            d = dst / rel
            try:
                # Картинки базы (десятки МБ) чаще всего не изменились — не пишем их заново.
                if d.is_file() and d.stat().st_size == s.stat().st_size and filecmp.cmp(s, d, shallow=False):
                    continue
            except OSError:
                pass
            d.parent.mkdir(parents=True, exist_ok=True)
            tmp = d.with_name(d.name + ".upd-tmp")
            shutil.copy2(s, tmp)
            os.replace(tmp, d)
            changed.append(rel)
    return changed


def write_update_state(target: Path, info: dict) -> None:
    try:
        p = target / "data" / "update_state.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def read_update_state(base: str | Path | None = None) -> dict:
    p = Path(base or BASE_DIR) / "data" / "update_state.json"
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _write_restart_helper(target: Path, restart_cmd: list[str] | None,
                          wait_pid: int | None) -> Path | None:
    if not restart_cmd:
        return None
    helpers = target / "data" / "updater"
    helpers.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if os.name == "nt":
        path = helpers / f"restart-{stamp}.cmd"
        cmdline = subprocess.list2cmdline(restart_cmd)
        lines = ["@echo off", "ping 127.0.0.1 -n 3 >nul"]
        if wait_pid:
            lines.append(f"tasklist /FI \"PID eq {int(wait_pid)}\" | find \"{int(wait_pid)}\" >nul")
            lines.append("if not errorlevel 1 (ping 127.0.0.1 -n 2 >nul & goto wait)")
            lines = ["@echo off", ":wait",
                     f"tasklist /FI \"PID eq {int(wait_pid)}\" 2>nul | find \"{int(wait_pid)}\" >nul",
                     "if not errorlevel 1 (ping 127.0.0.1 -n 1 >nul & goto wait)",
                     "ping 127.0.0.1 -n 1 >nul"]
        lines.append(f"start \"\" /D \"{target}\" {cmdline}")
        path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    else:
        path = helpers / f"restart-{stamp}.sh"
        import shlex
        cmdline = " ".join(shlex.quote(c) for c in restart_cmd)
        lines = ["#!/bin/sh", "sleep 0.6"]
        if wait_pid:
            lines += [f"i=0", f"while kill -0 {int(wait_pid)} 2>/dev/null && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done"]
        lines += [f"cd {shlex.quote(str(target))} || exit 1",
                  f"nohup {cmdline} >> data/updater/restart.log 2>&1 &"]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.chmod(path, 0o755)
    return path


def _spawn_detached(cmd: list[str]) -> None:
    if os.name == "nt":
        subprocess.Popen(cmd, close_fds=True,
                         creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                         | getattr(subprocess, "DETACHED_PROCESS", 0))
    else:
        subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


def perform_rollback_deferred(backup_dir: str | Path, target_dir: str | Path,
                              exe_name: str = "CS2NadeSheet.exe",
                              wait_pid: int | None = None) -> dict:
    """Откат к резервной копии после выхода .exe (Windows-сборка).

    Содержимое копии копируется поверх установки после закрытия приложения:
    работающий .exe и его DLL нельзя перезаписать. Пользовательские файлы
    помощник пропускает.
    """
    backup = Path(backup_dir).resolve()
    target = Path(target_dir).resolve()
    if not backup.is_dir():
        raise FileNotFoundError(f"резервная копия не найдена: {backup}")
    if not target.is_dir():
        raise ValueError(f"каталог установки не найден: {target}")
    old_version = _read_version_dir(target)
    helper = _write_apply_helper(target, backup, exe_name, wait_pid=wait_pid,
                                 remove_source=False)
    info = {
        "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "fromVersion": old_version,
        "toVersion": _read_version_dir(backup) or old_version,
        "notes": "откат к резервной копии",
        "backup": str(backup),
        "rollback": True,
    }
    write_update_state(target, info)
    _spawn_detached(["cmd.exe", "/c", str(helper)])
    return {"ok": True, "updated": True, "pending": True, "rollback": True,
            "fromVersion": old_version, "toVersion": info["toVersion"],
            "helper": str(helper), "state": info}


def apply_staged_update(stage_dir: str | Path, target_dir: str | Path | None = None,
                        version: str = "", notes: str = "",
                        restart_cmd: list[str] | None = None,
                        wait_pid: int | None = None,
                        backup: bool = True,
                        backup_root: str | Path | None = None) -> dict:
    """Копирует распакованное обновление поверх установки, сохраняя данные пользователя."""
    stage = Path(stage_dir).resolve()
    target = Path(target_dir or BASE_DIR).resolve()
    if not (stage / "nade_sheet_app.py").is_file():
        raise ValueError("stage не содержит приложения")
    if not target.is_dir():
        raise ValueError(f"каталог установки не найден: {target}")
    old_version = ""
    try:
        old_version = (target / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    backup_dir = ""
    if backup:
        backup_dir = make_backup(target, backup_root, label="before-update")
    changed = _copy_tree_over(stage, target)
    helper = _write_restart_helper(target, restart_cmd, wait_pid)
    info = {
        "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "fromVersion": old_version,
        "toVersion": version or _read_version_dir(target),
        "notes": notes,
        "backup": backup_dir,
        "filesChanged": len(changed),
        "previousVersion": old_version,
    }
    write_update_state(target, info)
    if helper is not None:
        _spawn_detached([str(helper)])
    return {"ok": True, "updated": True, "fromVersion": old_version,
            "toVersion": info["toVersion"], "backup": backup_dir,
            "filesChanged": len(changed), "restartHelper": str(helper) if helper else "",
            "state": info}


def _read_version_dir(target: Path) -> str:
    try:
        return (target / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _write_apply_helper(target: Path, stage: Path, exe_name: str,
                        wait_pid: int | None = None,
                        remove_source: bool = True) -> Path:
    """Скрипт, который заменит файлы после выхода приложения и запустит .exe.

    Запущенный .exe и его _internal\\*.dll заблокированы Windows, поэтому
    копировать обновление поверх работающего приложения нельзя. Помощник
    лежит в data\\updater, пишет журнал apply.log и удаляет себя в конце.
    """
    helpers = target / "data" / "updater"
    helpers.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if not _IS_WIN:
        raise RuntimeError("отложенное обновление поддерживается только в Windows-сборке")
    path = helpers / f"apply-{stamp}.cmd"
    rel_stage = os.path.relpath(str(stage), str(helpers))
    lines = [
        "@echo off",
        "setlocal",
        "cd /d \"%~dp0\"",
        f'set "STAGE=%~dp0{rel_stage}"',
        'set "TARGET=%~dp0..\\.."',
        'set "LOG=%~dp0apply.log"',
        "echo [%DATE% %TIME%] update %STAGE% -> %TARGET%>> \"%LOG%\"",
        ":wait",
    ]
    if wait_pid:
        lines += [
            f'tasklist /FI "PID eq {int(wait_pid)}" 2>nul | find "{int(wait_pid)}" >nul',
            "if not errorlevel 1 (",
            "  timeout /t 1 /nobreak >nul",
            "  goto wait",
            ")",
        ]
    else:
        lines += [
            f'tasklist /FI "IMAGENAME eq {exe_name}" 2>nul | find /I "{exe_name}" >nul',
            "if not errorlevel 1 (",
            "  timeout /t 1 /nobreak >nul",
            "  goto wait",
            ")",
        ]
    lines += [
        # дочерний процесс (оверлей) мог пережить родителя — ждём и его, но не вечно
        "set /a TRIES=0",
        ":waitimg",
        f'tasklist /FI "IMAGENAME eq {exe_name}" 2>nul | find /I "{exe_name}" >nul',
        "if errorlevel 1 goto copy",
        "set /a TRIES+=1",
        "if %TRIES% GEQ 20 goto copy",
        "timeout /t 1 /nobreak >nul",
        "goto waitimg",
        ":copy",
        'robocopy "%STAGE%" "%TARGET%" /E /IS /IT /NFL /NDL /NJH /NJS /NP /R:3 /W:1'
        ' /XF config.json favorites.json custom_lineups.json update_state.json'
        ' studio-url.txt update-cache.json custom_*'
        ' >> "%LOG%" 2>&1',
        "echo [%DATE% %TIME%] robocopy=%ERRORLEVEL%>> \"%LOG%\"",
        'del /q "%TARGET%\\CS2NadeSheetStudio.exe" 2>nul',
        'del /q "%TARGET%\\CS2NadeSheetOverlay.exe" 2>nul',
    ]
    if remove_source:
        lines.append('rd /s /q "%STAGE%" 2>nul')
    lines += [
        f'start "" "%TARGET%\\{exe_name}"',
        '(goto) 2>nul & del "%~f0"',
    ]
    path.write_text("\r\n".join(lines) + "\r\n", encoding="ascii")
    return path


def perform_update_deferred(manifest_url: str, target_dir: str | Path,
                            channel: str = "stable", public_key: str = "",
                            current: str | None = None, plat: str | None = None,
                            exe_name: str = "CS2NadeSheet.exe",
                            wait_pid: int | None = None,
                            progress=None,
                            backup_root: str | Path | None = None) -> dict:
    """Скачать обновление и применить его после выхода .exe (Windows-сборка)."""
    target = Path(target_dir).resolve()
    plat = plat or platform_key()
    chk = check_for_update(manifest_url, current=current, channel=channel,
                           plat=plat, public_key=public_key)
    if not chk.get("ok"):
        return {"ok": False, "updated": False, "stage": "check", "check": chk,
                "error": chk.get("error") or "ошибка проверки обновлений"}
    if not chk.get("available"):
        return {"ok": True, "updated": False, "stage": "check", "check": chk,
                "error": "", "message": "установлена актуальная версия"}
    backup_dir = ""
    try:
        # Копию делаем до подмены файлов: в .exe-сборке файлы меняет помощник,
        # у которого доступа к настройкам уже нет.
        backup_dir = make_backup(target, backup_root, label="before-update")
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "updated": False, "stage": "backup", "check": chk,
                "error": f"не удалось сделать резервную копию: {e}"}
    tmp = Path(tempfile.mkdtemp(prefix="nade-sheet-dl-"))
    try:
        archive = download_update(chk["url"], tmp, chk["sha256"],
                                  expected_size=chk.get("size") or 0,
                                  progress=progress)
        stage = stage_archive(archive, tmp / "unpacked")
        if not (stage / exe_name).is_file():
            return {"ok": False, "updated": False, "stage": "apply", "check": chk,
                    "error": ("в архиве обновления нет " + exe_name +
                              ": для .exe-сборки манифест должен указывать на exe-архив")}
        dest = target / "data" / "updater" / ("stage-" + time.strftime("%Y%m%d-%H%M%S"))
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(stage), str(dest))
        helper = _write_apply_helper(target, dest, exe_name, wait_pid=wait_pid)
        _spawn_detached(["cmd.exe", "/c", str(helper)])
        return {"ok": True, "updated": True, "pending": True,
                "toVersion": chk["latest"], "helper": str(helper),
                "backup": backup_dir,
                "fromVersion": chk.get("current") or "", "check": chk}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "updated": False, "stage": "apply",
                "error": str(e)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def rollback_update(backup_dir: str | Path, target_dir: str | Path | None = None,
                    restart_cmd: list[str] | None = None) -> dict:
    """Откат на резервную копию (пользовательские данные остаются текущими)."""
    backup = Path(backup_dir).resolve()
    target = Path(target_dir or BASE_DIR).resolve()
    if not backup.is_dir():
        raise FileNotFoundError(f"резервная копия не найдена: {backup}")
    saved = {}
    for rel in USER_FILES:
        p = target / rel
        if p.is_file():
            saved[rel] = p.read_bytes()
    changed = _copy_tree_over(backup, target)
    for rel, data in saved.items():
        p = target / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    old_v = ""
    try:
        old_v = (target / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    write_update_state(target, {"rolledBackAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                "restoredFrom": str(backup), "toVersion": old_v})
    helper = _write_restart_helper(target, restart_cmd, None)
    return {"ok": True, "rolledBack": True, "toVersion": old_v,
            "filesChanged": len(changed), "restartHelper": str(helper) if helper else ""}


def perform_update(manifest_url: str, channel: str = "stable",
                   public_key: str = "", target_dir: str | Path | None = None,
                   current: str | None = None, plat: str | None = None,
                   restart_cmd: list[str] | None = None,
                   wait_pid: int | None = None, progress=None,
                   backup_root: str | Path | None = None) -> dict:
    """Проверяет, скачивает, проверяет sha256/подпись и устанавливает обновление."""
    target = Path(target_dir or BASE_DIR).resolve()
    chk = check_for_update(manifest_url, current=current, channel=channel,
                           plat=plat, public_key=public_key)
    if not chk.get("ok"):
        return {"ok": False, "updated": False, "stage": "check", "check": chk,
                "error": chk.get("error") or "ошибка проверки обновлений"}
    if not chk.get("available"):
        return {"ok": True, "updated": False, "stage": "check", "check": chk,
                "error": "", "message": "установлена актуальная версия"}
    tmp = Path(tempfile.mkdtemp(prefix="nade-sheet-dl-"))
    try:
        archive = download_update(chk["url"], tmp, chk["sha256"],
                                  expected_size=chk.get("size") or 0,
                                  progress=progress)
        stage = stage_archive(archive, tmp / "unpacked")
        res = apply_staged_update(stage, target, version=chk["latest"],
                                  notes=chk.get("notes") or "",
                                  restart_cmd=restart_cmd, wait_pid=wait_pid,
                                  backup_root=backup_root)
        res["check"] = chk
        return res
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "updated": False, "stage": "apply", "check": chk,
                "error": str(e)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
