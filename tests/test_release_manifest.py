"""Проверка манифеста релиза: windows-платформа указывает на готовый .exe-архив."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp(prefix="nade-release-test-"))
fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


linux_zip = tmp / "cs2-nade-sheet-linux-x86_64-2.7.0.zip"
exe_zip = tmp / "CS2NadeSheet-2.7.0-windows-x86_64-exe.zip"
with zipfile.ZipFile(linux_zip, "w") as zf:
    zf.writestr("cs2-nade-sheet/VERSION", "2.7.0\n")
with zipfile.ZipFile(exe_zip, "w") as zf:
    zf.writestr("CS2NadeSheet/CS2NadeSheet.exe", b"MZ")

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
except ImportError:  # без cryptography проверить подписи нечем — не роняем сборку
    print("SKIP: нет модуля cryptography")
    print("RESULT: SKIPPED")
    raise SystemExit(0)

key = Ed25519PrivateKey.generate()
key_file = tmp / "key.pem"
key_file.write_bytes(key.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption()))
pub_hex = key.public_key().public_bytes(
    encoding=serialization.Encoding.Raw,
    format=serialization.PublicFormat.Raw).hex()

out = tmp / "out"
r = subprocess.run([
    sys.executable, str(REPO / "tools" / "make_release.py"),
    "--version", "2.7.0", "--channel", "stable", "--notes", "test",
    "--base-url", "https://example.com/releases",
    "--platforms", "linux-x86_64,windows-x86_64",
    "--linux-zip", str(linux_zip), "--windows-exe-zip", str(exe_zip),
    "--private-key", str(key_file), "--out-dir", str(out),
], capture_output=True, text=True, encoding="utf-8", errors="replace",
    env={**os.environ, "PYTHONIOENCODING": "utf-8"})
check("make_release exits 0", r.returncode == 0, (r.returncode, r.stdout[-800:], r.stderr[-800:]))
man = json.loads((out / "update-manifest.json").read_text(encoding="utf-8")) if r.returncode == 0 else {}
plats = man.get("platforms", {})
check("manifest has both platforms", set(plats) == {"linux-x86_64", "windows-x86_64"}, list(plats))
win = plats.get("windows-x86_64", {})
check("windows points to exe archive",
      win.get("url", "").endswith("CS2NadeSheet-2.7.0-windows-x86_64-exe.zip"), win.get("url"))
check("exe archive copied into release dir", (out / "CS2NadeSheet-2.7.0-windows-x86_64-exe.zip").is_file())
lin = plats.get("linux-x86_64", {})
check("linux keeps source zip name", lin.get("url", "").endswith("cs2-nade-sheet-linux-x86_64-2.7.0.zip"),
      lin.get("url"))
sigs_ok = True
for plat, asset in plats.items():
    sig = base64.b64decode(asset.get("signature", ""))
    try:
        key.public_key().verify(sig, f"{man['version']}|{plat}|{asset['sha256']}".encode())
    except Exception:  # noqa: BLE001
        sigs_ok = False
check("manifest signatures verify", bool(plats) and sigs_ok)
sums = (out / "SHA256SUMS.txt").read_text(encoding="utf-8")
check("SHA256SUMS lists both assets", "cs2-nade-sheet-linux-x86_64-2.7.0.zip" in sums
      and "CS2NadeSheet-2.7.0-windows-x86_64-exe.zip" in sums, sums)

# --- исходный Linux-архив: внутри есть запускалка и один вход в приложение ---
out2 = tmp / "out2"
r = subprocess.run([
    sys.executable, str(REPO / "tools" / "make_release.py"),
    "--version", "2.7.0", "--platforms", "linux-x86_64", "--no-images",
    "--out-dir", str(out2),
], capture_output=True, text=True, encoding="utf-8", errors="replace",
    env={**os.environ, "PYTHONIOENCODING": "utf-8"})
check("linux source archive builds", r.returncode == 0, (r.returncode, r.stderr[-500:]))
names = []
modes = {}
if r.returncode == 0:
    with zipfile.ZipFile(out2 / "cs2-nade-sheet-linux-x86_64-2.7.0.zip") as zf:
        for info in zf.infolist():
            names.append(info.filename)
            modes[info.filename] = info.external_attr >> 16
check("linux archive ships cs2-nade-sheet launcher",
      "cs2-nade-sheet/cs2-nade-sheet" in names, [n for n in names if n.endswith("cs2-nade-sheet")])
if os.name != "nt":  # на Windows права файлов в zip не сохраняются
    check("linux launcher is executable",
          bool(modes.get("cs2-nade-sheet/cs2-nade-sheet", 0) & 0o111),
          oct(modes.get("cs2-nade-sheet/cs2-nade-sheet", 0)))
check("linux archive keeps user data out",
      not any(n.endswith(("data/config.json", "data/favorites.json", "data/custom_lineups.json")) for n in names),
      [n for n in names if "config.json" in n][:5])

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
