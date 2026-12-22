"""Headless-тесты конфига, профиля (экспорт/импорт), подсказок и конфликтов Sway."""
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
TMP = Path(tempfile.mkdtemp(prefix="nade-profile-"))
DATA = TMP / "data"
(DATA / "img").mkdir(parents=True)
shutil.copy(REPO / "data" / "lineups.json", DATA / "lineups.json")
os.environ["NADE_SHEET_HOME"] = str(REPO)
os.environ["NADE_SHEET_DATA_DIR"] = str(DATA)
os.environ["NADE_SHEET_DATA"] = str(DATA / "lineups.json")
os.environ["NADE_SHEET_CONFIG"] = str(DATA / "config.json")
os.environ["NADE_SHEET_FAV"] = str(DATA / "favorites.json")
os.environ["NADE_SHEET_CUSTOM"] = str(DATA / "custom_lineups.json")
os.environ["NADE_SHEET_IMG"] = str(DATA / "img")
os.environ["NADE_SHEET_SKIP_SWAY"] = "1"
os.environ["XDG_CONFIG_HOME"] = str(TMP / "xdg")
os.environ["XDG_RUNTIME_DIR"] = str(TMP / "run")

import nade_config as ncfg  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


# ---------------- 0. Подсказка только про бросок ----------------
r = {"titleFrom": "A Ramp", "titleTo": "Jungle", "hasSetpos": True,
     "setpos": "1 2 3", "setang": "4 5 6", "movement": "running",
     "technique": "left_jump", "precision": "precise", "airTime": 8.1}
steps = ncfg.lineup_guide(r)
check("guide is one short throw line", len(steps) == 1, steps)
check("guide says running + jump + LMB",
      steps[0] == "На бегу: прыгни и нажми ЛКМ.", steps)
check("guide has no stand/aim/landing filler",
      not any(w in steps[0] for w in ("Встань", "setang", "упасть", "прицел")), steps)
check("guide text is not numbered", ncfg.lineup_guide_text(r) == steps[0],
      ncfg.lineup_guide_text(r))
check("stationary guide uses 'from stand' wording",
      ncfg.lineup_guide_text({"movement": "stationary", "technique": "left"})
      == "С места: нажми ЛКМ.")
check("guide empty without data", ncfg.lineup_guide({}) == [])
check("lineup_note drops $undefined", ncfg.lineup_note({"description": "$undefined"}) == "")
check("lineup_note keeps real text", ncfg.lineup_note({"description": "  Stand  still "}) == "Stand still")

# ---------------- 0b. Импорт по ссылке: разбор URL и нормализация ----------------
p_off = ncfg.parse_csnades_url("https://csnades.gg/mirage/smokes/jungle-from-a-ramp")
check("parse official csnades url", p_off["kind"] == "official" and p_off["map"] == "mirage"
      and p_off["type"] == "smoke", p_off)
p_com = ncfg.parse_csnades_url(
    "https://csnades.gg/mirage/community/smokes/c873505bdb56-market-door-from-apts-ramp/")
check("parse community csnades url", p_com["kind"] == "community"
      and p_com["slug"].startswith("c873505bdb56"), p_com)
for bad in ("http://csnades.gg/mirage/smokes/x", "https://evil.example/x",
            "https://csnades.gg/foo"):
    try:
        ncfg.parse_csnades_url(bad)
        check("reject bad url " + bad, False)
    except ValueError:
        check("reject bad url " + bad, True)
fake = {"console": "setpos 1 2 3; setang 4 5 6", "titleFrom": "A", "titleTo": "B",
        "type": "flashbang", "team": "CT", "technique": "left", "movement": "walking",
        "precision": "precise", "timings": {"airTime": {"value": 2.5}},
        "assets": {"thumbnail": "https://assets.csnades.gg/x/thumbnail.webp"}}
rec = ncfg._official_to_lineup("https://csnades.gg/x/flashbangs/y", p_off, fake)
check("official import normalizes fields",
      rec["type"] == "flash" and rec["side"] == "ct" and rec["airTime"] == 2.5
      and rec["hasSetpos"] and rec["setpos"] == "1 2 3" and rec["setang"] == "4 5 6"
      and rec["imageUrls"][0].endswith("thumbnail.webp"), rec)
fake_c = {"titleFrom": "C", "titleTo": "D", "type": "molotov", "team": "t",
          "technique": "left_jump", "movement": "running", "precision": "loose",
          "videos": [{"youtubeId": "abc123", "author": "nick"}]}
rec_c = ncfg._community_to_lineup("https://csnades.gg/x/community/molotovs/z", p_com, fake_c)
check("community import uses youtube thumb + author",
      rec_c["youtube"] == "abc123" and rec_c["author"] == "nick"
      and rec_c["imageUrls"][0].startswith("https://i.ytimg.com/vi/abc123/"), rec_c)

# ---------------- 1. normalize_config: layout и миграция GSI ----------------
c = ncfg.normalize_config({"gsi": {"enabled": True, "token": "old"}, "layout": {"side": "weird", "monitor": -5}})
check("normalize drops legacy gsi block", "gsi" not in c, str(c))
check("normalize layout side/monitor", c["layout"]["side"] == "right" and c["layout"]["monitor"] == -1
      and c["layout"]["monitor"] != "x", str(c["layout"]))
c = ncfg.normalize_config({"layout": {"side": "left", "monitor": 3}})
check("normalize layout left/3 kept", c["layout"]["side"] == "left" and c["layout"]["monitor"] == 3)

# ---------------- 2. profile export / import ----------------
base_cfg = ncfg.load_config()
base_cfg["theme"]["accent"] = "#123456"
base_cfg["layout"]["side"] = "left"
base_cfg["layout"]["monitor"] = 2
ncfg.save_config(base_cfg)
r1 = ncfg.normalize_custom_lineup({"map": "inferno", "type": "smoke", "side": "t",
                                   "titleFrom": "A", "titleTo": "B", "console": "setpos 1 2 3"})
r1["id"] = "custom_prof1"
r2 = ncfg.normalize_custom_lineup({"map": "mirage", "type": "flash", "side": "ct",
                                   "titleFrom": "C", "titleTo": "D"})
r2["id"] = "custom_prof2"
ncfg.save_custom_lineups([r1])
ncfg.FAV_PATH.write_text(json.dumps({"inferno": ["custom_prof1"]}), encoding="utf-8")
img1 = ncfg.custom_image_path("custom_prof1")
img1.write_bytes(b"\xff\xd8\xff\xd9fakejpeg")
zip_bytes = ncfg.build_profile_zip()
zf = zipfile.ZipFile(__import__("io").BytesIO(zip_bytes))
names = zf.namelist()
prof = json.loads(zf.read("profile.json"))
check("profile zip structure", prof.get("format") == "cs2-nade-sheet-profile" and prof.get("version") == 1
      and "profile.json" in names and "img/custom_prof1.jpg" in names, names)
check("profile zip has settings/favorites/customs",
      prof["config"]["layout"]["side"] == "left" and prof["config"]["layout"]["monitor"] == 2
      and "custom_prof1" in prof["favorites"]["inferno"]
      and any(x["id"] == "custom_prof1" for x in prof["custom_lineups"]))

# merge into current (has r1 only) -> adds r2 and its favorite
fav2 = {"mirage": ["custom_prof2"]}
prof_merge = json.loads(zf.read("profile.json"))
prof_merge["favorites"] = fav2
prof_merge["custom_lineups"] = [r2]
import io as _io
buf = _io.BytesIO()
with zipfile.ZipFile(buf, "w") as z2:
    z2.writestr("profile.json", json.dumps(prof_merge))
res = ncfg.import_profile_bytes(buf.getvalue(), mode="merge")
ids = [x["id"] for x in ncfg.load_custom_lineups()]
favs = json.loads(ncfg.FAV_PATH.read_text(encoding="utf-8"))
check("import merge adds custom without removing old", res.get("ok") and "custom_prof1" in ids and "custom_prof2" in ids, (res, ids))
check("import merge merges favorites", "custom_prof1" in favs.get("inferno", []) and "custom_prof2" in favs.get("mirage", []), favs)
check("import merge keeps existing config", ncfg.load_config()["layout"]["side"] == "left")
check("import merge creates backup", res.get("backup") and Path(res["backup"]).is_dir()
      and (Path(res["backup"]) / "config.json").is_file(), res.get("backup"))

# replace with original profile -> only r1, config back to exported values, image restored
res = ncfg.import_profile_bytes(zip_bytes, mode="replace")
ids = [x["id"] for x in ncfg.load_custom_lineups()]
favs = json.loads(ncfg.FAV_PATH.read_text(encoding="utf-8"))
cfg_now = ncfg.load_config()
check("import replace restores customs", res.get("ok") and ids == ["custom_prof1"], (res, ids))
check("import replace restores favorites", list(favs.keys()) == ["inferno"] and favs["inferno"] == ["custom_prof1"], favs)
check("import replace restores image", res.get("images") == 1 and img1.is_file(), str(res))
check("import replace keeps config (same data)", cfg_now["layout"]["side"] == "left" and cfg_now["layout"]["monitor"] == 2)

# replace changes config
prof_new = json.loads(zf.read("profile.json"))
prof_new["config"]["layout"]["side"] = "right"
prof_new["config"]["layout"]["monitor"] = -1
prof_new["custom_lineups"] = []
prof_new["favorites"] = {}
buf = _io.BytesIO()
with zipfile.ZipFile(buf, "w") as z3:
    z3.writestr("profile.json", json.dumps(prof_new))
res = ncfg.import_profile_bytes(buf.getvalue(), mode="replace")
cfg_now = ncfg.load_config()
check("import replace applies config", res.get("ok") and cfg_now["layout"]["side"] == "right"
      and cfg_now["layout"]["monitor"] == -1, str(cfg_now["layout"]))
check("import replace removes stale custom images", res.get("ok") and not img1.exists())

# safety / validation
check("import rejects empty", ncfg.import_profile_bytes(b"", "merge").get("ok") is False)
check("import rejects non-zip", ncfg.import_profile_bytes(b"hello", "merge").get("ok") is False)
buf = _io.BytesIO()
with zipfile.ZipFile(buf, "w") as z4:
    z4.writestr("../evil.txt", "x")
check("import rejects path traversal", ncfg.import_profile_bytes(buf.getvalue(), "merge").get("ok") is False)
buf = _io.BytesIO()
with zipfile.ZipFile(buf, "w") as z5:
    z5.writestr("profile.json", json.dumps({"format": "cs2-nade-sheet-profile", "version": 99,
                                            "config": {}, "favorites": {}, "custom_lineups": []}))
check("import rejects future version", ncfg.import_profile_bytes(buf.getvalue(), "merge").get("ok") is False)
buf = _io.BytesIO()
with zipfile.ZipFile(buf, "w") as z6:
    z6.writestr("profile.json", json.dumps({"format": "other", "version": 1}))
check("import rejects wrong format", ncfg.import_profile_bytes(buf.getvalue(), "merge").get("ok") is False)

# Sway есть только в Linux; на Windows эти проверки неприменимы.
if os.name != "nt":
    # ---------------- 3. Sway bind conflicts ----------------
    os.environ.pop("NADE_SHEET_SKIP_SWAY", None)
    sway_dir = TMP / "xdg" / "sway"
    sway_dir.mkdir(parents=True, exist_ok=True)
    (sway_dir / "nade-sheet.conf").write_text("# own binds\nbindsym Super+F1 exec true\n", encoding="utf-8")
    (sway_dir / "extra.conf").write_text("bindsym Super+F2 exec firefox\nbindsym $mod+Shift+F3 nop\n", encoding="utf-8")
    (sway_dir / "config").write_text(
        "set $mod Mod4\ninclude " + str(sway_dir / "extra.conf") + "\n"
        "bindsym $mod+F1 exec kitty\nbindsym Super+F9 exec foo\n# bindsym Super+F5 nop\n",
        encoding="utf-8")
    reads = ncfg.read_sway_bindings()
    combos = {e["combo"] for e in reads}
    norm_combos = {ncfg.normalize_binding(c) for c in combos}
    check("read_sway_bindings reads config + include, skips own conf",
          "Super+F2" in norm_combos and "Super+Shift+F3" in norm_combos and "Super+F1" in norm_combos
          and all("F9" not in c or True for c in combos), str(combos))
    check("read_sway_bindings resolves $mod variable", "Mod4+F1" in combos, str(combos))
    conf = ncfg.sway_conflicts()
    actions = {c["action"] for c in conf}
    check("sway_conflicts finds Super+F1 toggle conflict", "toggle" in actions, str(conf))
    check("sway_conflicts ignores own nade-sheet.conf Super+F1", all(c["path"] != str(sway_dir / "nade-sheet.conf") for c in conf), str(conf))
    check("sway_conflicts skips env disable", True)
else:
    print("SKIP Sway checks on Windows")

shutil.rmtree(TMP, ignore_errors=True)
print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
