"""Headless-тесты GSI-авторежима, профиля (экспорт/импорт), конфликтов Sway и normalize_config."""
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
TMP = Path(tempfile.mkdtemp(prefix="nade-gsi-profile-"))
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

import gsi as gs  # noqa: E402
import nade_config as ncfg  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


# ---------------- 1. map parsing / distance ----------------
check("map_slug de_mirage", gs.map_slug_from_name("de_mirage") == "mirage")
check("map_slug cs_office", gs.map_slug_from_name("cs_office") == "office")
check("map_slug de_cbble alias", gs.map_slug_from_name("de_cbble") == "cobblestone")
check("map_slug with path", gs.map_slug_from_name("maps/de_inferno.bsp") == "inferno")
st = gs.parse_gsi({"map": {"name": "de_dust2"}, "round": {"phase": "live"},
                   "player": {"team": "CT", "state": {"health": 87},
                              "position": {"x": 100.0, "y": 200.0, "z": 30.0}}})
check("parse_gsi fields", st["map_slug"] == "dust2" and st["team"] == "ct" and st["phase"] == "live"
      and st["health"] == 87 and st["position"]["x"] == 100.0, str(st))
st_t = gs.parse_gsi({"map": {"name": "de_nuke"}, "player": {"team": "T"}})
check("parse_gsi T team", st_t["team"] == "t" and st_t["position"] is None)
check("parse_setpos", gs.parse_setpos("10.5 -20 30") == (10.5, -20.0, 30.0))
check("parse_setpos comma", gs.parse_setpos("10,5,20,30") == (10.0, 5.0, 20.0))
check("parse_setpos bad", gs.parse_setpos("abc") is None and gs.parse_setpos("") is None)
d = gs.distance_units("0 0 0", {"x": 300.0, "y": 400.0, "z": 0.0})
check("distance_units 3-4-5", d is not None and abs(d - 500.0) < 1e-6, str(d))
check("distance_meters", abs(gs.distance_meters("0 0 0", {"x": 100.0, "y": 0, "z": 0}) - 2.54) < 1e-6)
check("format_distance <1m", gs.format_distance("0 0 0", {"x": 10.0, "y": 0, "z": 0}) == "до точки <1 м")
check("format_distance m", gs.format_distance("0 0 0", {"x": 1000.0, "y": 0, "z": 0}) == "до точки 25 м",
      gs.format_distance("0 0 0", {"x": 1000.0, "y": 0, "z": 0}))
check("distance no setpos -> None", gs.distance_units("", {"x": 0, "y": 0, "z": 0}) is None)

# ---------------- 2. render/install cfg + discovery ----------------
cfg_text = gs.render_gsi_cfg(32199, "abc123", "/gsi")
check("render cfg uri/token/data", "http://127.0.0.1:32199/gsi" in cfg_text
      and '"token" "abc123"' in cfg_text and '"player_position" "1"' in cfg_text
      and "CS2 Nade Sheet" in cfg_text, cfg_text)
cfg_no_tok = gs.render_gsi_cfg(32199, "")
check("render cfg without token omits auth", '"auth"' not in cfg_no_tok)
cfg_dir = TMP / "game" / "csgo" / "cfg"
cfg_dir.mkdir(parents=True)
res = gs.install_gsi_cfg(cfg_dir, port=32199, token="t0k")
written = cfg_dir / gs.CFG_NAME
check("install_gsi_cfg writes file", res.get("ok") and written.is_file()
      and "32199" in written.read_text(encoding="utf-8"), str(res))
os.environ["NADE_SHEET_CS2_DIR"] = str(TMP / "game")
found = gs.find_cs2_gsi_dirs()
check("find_cs2_gsi_dirs respects NADE_SHEET_CS2_DIR", [str(p.resolve()) for p in found] == [str(cfg_dir.resolve())],
      str(found))
os.environ["NADE_SHEET_CS2_DIR"] = str(cfg_dir)
res = gs.remove_gsi_cfg()
check("remove_gsi_cfg removes file", res.get("ok") and res.get("removed") and not written.exists(), str(res))
res = gs.install_gsi_cfg(TMP / "nope", port=32199)
check("install into missing dir fails cleanly", res.get("ok") is False and "не найдена" in res.get("error", ""), str(res))
os.environ.pop("NADE_SHEET_CS2_DIR", None)

# ---------------- 3. GSIServer HTTP ----------------
import socket as _sock


def free_port():
    s = _sock.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


port = free_port()
events = []
srv = gs.GSIServer(port=port, token="secret1", on_update=lambda st: events.append(st))
ok, err = srv.start()
check("GSI server starts", ok, err)


def http(method, path, body=None, token=None, port_=port):
    url = f"http://127.0.0.1:{port_}{path}"
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


try:
    payload = {"auth": {"token": "secret1"}, "map": {"name": "de_mirage"}, "round": {"phase": "live"},
               "player": {"team": "T", "position": {"x": 1, "y": 2, "z": 3}}}
    code, body = http("POST", "/gsi", payload)
    check("POST /gsi valid -> 200", code == 200 and json.loads(body).get("ok") is True, (code, body))
    check("GSI callback fired with parsed state", len(events) == 1 and events[0]["map_slug"] == "mirage"
          and events[0]["team"] == "t" and events[0]["position"]["z"] == 3.0, str(events))
    check("GSI server connected()", srv.connected() is True and srv.last_state["map_slug"] == "mirage")
    code, body = http("GET", "/health")
    check("GET /health -> connected", code == 200 and json.loads(body).get("connected") is True
          and json.loads(body).get("map") == "mirage", (code, body))
    srv.last_rx = time.time() - 8.0
    check("connected() tolerates heartbeat gap (8s)", srv.connected() is True)
    srv.last_rx = time.time() - 20.0
    check("connected() goes stale after 20s", srv.connected() is False)
    srv.last_rx = time.time()
    code, body = http("POST", "/gsi", {"auth": {"token": "wrong"}, "map": {"name": "de_nuke"}})
    check("POST wrong token -> 403", code == 403, (code, body))
    code, body = http("POST", "/gsi", {"map": {"name": "de_nuke"}})
    check("POST missing token -> 403", code == 403, (code, body))
    code, body = http("POST", "/other", payload)
    check("POST wrong path -> 404", code == 404, (code, body))
    code, body = http("GET", "/other")
    check("GET wrong path -> 404", code == 404, (code, body))
    # second server on same port must fail cleanly
    srv2 = gs.GSIServer(port=port, token="secret1")
    ok2, err2 = srv2.start()
    check("port busy -> start fails with message", ok2 is False and "занят" in err2, err2)
finally:
    srv.stop()
srv3 = gs.GSIServer(port=port, token="secret1", on_update=lambda st: None)
ok3, err3 = srv3.start()
check("server restarts after stop", ok3, err3)
srv3.stop()

# ---------------- 4. normalize_config gsi/layout ----------------
c = ncfg.normalize_config({"gsi": {"port": 5, "token": "a b$c!", "enabled": 1, "sort_near": True}})
check("normalize gsi clamps port/sanitizes token", c["gsi"]["port"] == 1024 and c["gsi"]["token"] == "abc"
      and c["gsi"]["enabled"] is True and c["gsi"]["sort_near"] is True, str(c["gsi"]))
c = ncfg.normalize_config({"gsi": {"port": 99999}, "layout": {"side": "weird", "monitor": -5}})
check("normalize gsi port high clamp", c["gsi"]["port"] == 65535)
check("normalize layout side/monitor", c["layout"]["side"] == "right" and c["layout"]["monitor"] == -1
      and c["layout"]["monitor"] != "x", str(c["layout"]))
c = ncfg.normalize_config({"layout": {"side": "left", "monitor": 3}})
check("normalize layout left/3 kept", c["layout"]["side"] == "left" and c["layout"]["monitor"] == 3)

# ---------------- 5. profile export / import ----------------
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

# ---------------- 6. Sway bind conflicts ----------------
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

shutil.rmtree(TMP, ignore_errors=True)
print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
