#!/usr/bin/env python3
"""Сборка релиза CS2 Nade Sheet для Linux/Windows + update-manifest.json.

Пример:
  python3 tools/make_release.py --version 2.1.0 --notes "Что нового" \
      --base-url https://example.com/releases --out-dir dist/release

Подпись (рекомендуется):
  python3 tools/make_release.py --generate-key keys/     # один раз
  python3 tools/make_release.py ... --private-key keys/ed25519_private.pem
  # публичный ключ keys/ed25519_public.txt вставить в Studio → Обновления → public_key
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DEFAULT_PLATFORMS = ["linux-x86_64", "windows-x86_64"]

COMMON_FILES = [
    "overlay.py", "overlay_win.py", "nade_config.py", "updater.py",
    "nade_sheet_app.py", "nade_launcher.py", "minimap.py", "studio.html", "nade_sheet_ctl", "run.sh",
    "cs2-nade-sheet",
    "README.md", "PUBLISHING.md", "nade_sheet_public_key.txt", "VERSION",
]
COMMON_DIRS = ["tools"]
EXCLUDE_NAMES = {"__pycache__", ".git", "dist", "keys", ".pytest_cache"}
EXCLUDE_FILES = {
    "data/config.json", "data/favorites.json", "data/custom_lineups.json",
    "data/update_state.json",
}
COPY_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".git", "dist",
                                     "config.json", "favorites.json",
                                     "custom_lineups.json", "update_state.json",
                                     "updater", "*.tmp")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_private_key(path: Path):
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except Exception as e:  # noqa: BLE001
        raise SystemExit("Для подписи нужен пакет cryptography: " + str(e))
    raw = path.read_text(encoding="utf-8").strip()
    if "BEGIN" in raw:
        key = serialization.load_pem_private_key(raw.encode("utf-8"), password=None)
    else:
        try:
            b = bytes.fromhex(raw)
        except ValueError:
            b = base64.b64decode(raw)
        key = Ed25519PrivateKey.from_private_bytes(b)
    if not isinstance(key, Ed25519PrivateKey):
        raise SystemExit("Ключ не Ed25519")
    return key


def generate_key(out_dir: Path) -> int:
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except Exception as e:  # noqa: BLE001
        print("Нужен пакет cryptography: " + str(e), file=sys.stderr)
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    priv = out_dir / "ed25519_private.pem"
    pub = out_dir / "ed25519_public.txt"
    priv.write_bytes(key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption()))
    try:
        os.chmod(priv, 0o600)
    except OSError:
        pass
    raw_pub = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw)
    pub.write_text(raw_pub.hex() + "\n", encoding="utf-8")
    print(f"Закрытый ключ (НИКОМУ НЕ ПОКАЗЫВАТЬ): {priv}")
    print(f"Публичный ключ (в Studio → Обновления → public_key): {pub}")
    print(raw_pub.hex())
    return 0


def build_stage(stage: Path, platform: str, no_images: bool, version: str = "") -> None:
    if stage.exists():
        shutil.rmtree(stage)
    root = stage / "cs2-nade-sheet"
    root.mkdir(parents=True, exist_ok=True)
    for rel in COMMON_FILES:
        src = BASE / rel
        if src.is_file():
            shutil.copy2(src, root / rel)
    for rel in COMMON_DIRS:
        src = BASE / rel
        if src.is_dir():
            shutil.copytree(src, root / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for rel in ("packaging",):
        src = BASE / rel
        if src.is_dir():
            shutil.copytree(src, root / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # data: база, мета, картинки (без пользовательских файлов)
    (root / "data").mkdir(parents=True, exist_ok=True)
    for fn in ("lineups.json",):
        src = BASE / "data" / fn
        if src.is_file():
            shutil.copy2(src, root / "data" / fn)
    if not no_images:
        src_img = BASE / "data" / "img"
        if src_img.is_dir():
            shutil.copytree(src_img, root / "data" / "img", copy_function=shutil.copy2)
        else:
            (root / "data" / "img").mkdir(exist_ok=True)
    else:
        (root / "data" / "img").mkdir(exist_ok=True)
    # 2D-радары нужны оверлею для схемы карты.
    src_rad = BASE / "data" / "radars"
    if src_rad.is_dir():
        shutil.copytree(src_rad, root / "data" / "radars", copy_function=shutil.copy2)
    # исполняемые биты скриптов
    for rel in ("run.sh", "cs2-nade-sheet", "nade_sheet_ctl", "overlay.py", "nade_sheet_app.py",
                "packaging/linux/install-desktop.sh"):
        p = root / rel
        if p.is_file():
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
    # Windows .bat-файлы всегда с CRLF (cmd.exe любит CRLF в блоках if/for).
    for bat in root.rglob("*.bat"):
        if bat.is_file():
            data = bat.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            bat.write_bytes(data)
    v = str(version or "").strip()
    if not v and (BASE / "VERSION").is_file():
        v = (BASE / "VERSION").read_text(encoding="utf-8").strip()
    if v:
        (root / "VERSION").write_text(v + "\n", encoding="utf-8")
    if platform.startswith("linux"):
        launch = root / "cs2-nade-sheet"
        if not launch.is_file():
            launch.write_text(
                "#!/usr/bin/env bash\n"
                "# Запуск CS2 Nade Sheet: Studio и оверлей одним процессом.\n"
                "set -e\n"
                'DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"\n'
                'export NADE_SHEET_HOME="$DIR"\n'
                'PY="${NADE_SHEET_PYTHON:-python3}"\n'
                'exec "$PY" "$DIR/nade_launcher.py" "$@"\n', encoding="utf-8")
        os.chmod(launch, 0o755)
    else:
        (root / "NadeSheet.bat").write_bytes(
            ("@echo off\r\nsetlocal\r\nset NADE_SHEET_HOME=%~dp0\r\n"
             "where py >nul 2>nul\r\n"
             "if %errorlevel%==0 (\r\n  start \"\" pyw -3 \"%~dp0nade_launcher.py\" %*\r\n"
             ") else (\r\n  start \"\" pythonw \"%~dp0nade_launcher.py\" %*\r\n)\r\n").encode("utf-8"))
        (root / "OverlayWindows.bat").write_bytes(
            ("@echo off\r\nsetlocal\r\nset NADE_SHEET_HOME=%~dp0\r\n"
             "start \"\" pythonw \"%~dp0nade_launcher.py\" --overlay %*\r\n").encode("utf-8"))


def make_zip(stage: Path, zip_path: Path) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, dirs, files in os.walk(stage):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_NAMES]
            for fn in sorted(files):
                p = Path(root) / fn
                rel = p.relative_to(stage).as_posix()
                if rel in EXCLUDE_FILES or fn.endswith(".pyc"):
                    continue
                zi = zipfile.ZipInfo.from_file(p, arcname=rel)
                zi.compress_type = zipfile.ZIP_DEFLATED
                with open(p, "rb") as f:
                    zf.writestr(zi, f.read(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)


def main(argv=None) -> int:
    # В консоли Windows кодировка по умолчанию не UTF-8: русские сообщения
    # не должны ронять сборку UnicodeEncodeError.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="Сборка релиза CS2 Nade Sheet")
    ap.add_argument("--version", default=(BASE / "VERSION").read_text().strip() if (BASE / "VERSION").is_file() else "")
    ap.add_argument("--notes", default="")
    ap.add_argument("--channel", default="stable")
    ap.add_argument("--base-url", default="")
    ap.add_argument("--out-dir", default=str(BASE / "dist" / "release"))
    ap.add_argument("--platforms", default=",".join(DEFAULT_PLATFORMS))
    ap.add_argument("--private-key", default="", help="Ed25519 private key (PEM или raw hex/base64)")
    ap.add_argument("--generate-key", default="", help="сгенерировать пару ключей в каталог и выйти")
    ap.add_argument("--no-images", action="store_true", help="не включать data/img (для тестов/лёгкой сборки)")
    ap.add_argument("--linux-zip", default="", help="готовый архив Linux (не пересобирать)")
    ap.add_argument("--windows-exe-zip", default="",
                    help="готовый архив .exe для Windows: он и станет обновлением windows-x86_64")
    args = ap.parse_args(argv)
    if args.generate_key:
        return generate_key(Path(args.generate_key))
    version = str(args.version or "").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+([.\-+][A-Za-z0-9.\-]+)?", version):
        print("Укажи --version в формате X.Y.Z", file=sys.stderr)
        return 2
    platforms = [p.strip() for p in args.platforms.split(",") if p.strip()]
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    signer = _load_private_key(Path(args.private_key)) if args.private_key else None
    manifest = {
        "version": version,
        "channel": args.channel,
        "notes": args.notes,
        "published": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "platforms": {},
    }
    sums = []
    tmp_root = Path(tempfile.mkdtemp(prefix="nade-release-"))
    try:
        for plat in platforms:
            if plat == "windows-x86_64" and args.windows_exe_zip:
                zname = f"CS2NadeSheet-{version}-windows-x86_64-exe.zip"
                zpath = out_dir / zname
                src_zip = Path(args.windows_exe_zip).resolve()
                if not src_zip.is_file():
                    print(f"Нет архива .exe: {src_zip}", file=sys.stderr)
                    return 2
                if src_zip != zpath:
                    shutil.copy2(src_zip, zpath)
            elif plat.startswith("linux") and args.linux_zip:
                zname = f"cs2-nade-sheet-{plat}-{version}.zip"
                zpath = out_dir / zname
                src_zip = Path(args.linux_zip).resolve()
                if not src_zip.is_file():
                    print(f"Нет архива Linux: {src_zip}", file=sys.stderr)
                    return 2
                if src_zip != zpath:
                    shutil.copy2(src_zip, zpath)
            else:
                stage = tmp_root / plat
                build_stage(stage, plat, args.no_images, version)
                zname = f"cs2-nade-sheet-{plat}-{version}.zip"
                zpath = out_dir / zname
                make_zip(stage, zpath)
            digest = sha256_file(zpath)
            size = zpath.stat().st_size
            asset = {
                "url": ((args.base_url.rstrip("/") + "/" + zname) if args.base_url else zname),
                "sha256": digest,
                "size": size,
                "version": version,
            }
            if signer is not None:
                sig = signer.sign(f"{version}|{plat}|{digest}".encode("utf-8"))
                asset["signature"] = base64.b64encode(sig).decode("ascii")
            manifest["platforms"][plat] = asset
            sums.append(f"{digest}  {zname}")
            print(f"[release] {zname}: {size / 1048576:.2f} МБ  sha256={digest}")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    (out_dir / "update-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")
    print(f"[release] манифест: {out_dir / 'update-manifest.json'}")
    if signer is None:
        print("[release] ВНИМАНИЕ: релиз без подписи. Для продакшена используй --private-key.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
