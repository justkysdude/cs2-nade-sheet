import json, os, re, shutil, socket, subprocess, sys, tempfile, time, urllib.request, urllib.error
from pathlib import Path
REPO = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp(prefix="nade-studio-test-"))
(tmp / "data").mkdir()
shutil.copy(REPO / "data" / "lineups.json", tmp / "data" / "lineups.json")
env = os.environ.copy()
env.update({
    "NADE_SHEET_HOME": str(REPO),
    "NADE_SHEET_DATA_DIR": str(tmp / "data"),
    "NADE_SHEET_DATA": str(tmp / "data" / "lineups.json"),
    "NADE_SHEET_CONFIG": str(tmp / "data" / "config.json"),
    "NADE_SHEET_FAV": str(tmp / "data" / "favorites.json"),
    "NADE_SHEET_CUSTOM": str(tmp / "data" / "custom_lineups.json"),
    "NADE_SHEET_IMG": str(tmp / "data" / "img"),
    "NADE_SHEET_SKIP_SWAY": "1",
    "NADE_SHEET_DEV": "0",
    "NADE_SHEET_NO_AUTOCHECK": "1",
    "NADE_SHEET_NO_DIALOG": "1",
    "TEMP": str(tmp), "TMP": str(tmp),
})
env.pop("XDG_RUNTIME_DIR", None)
tok = "testtoken123"
proc = subprocess.Popen([sys.executable, str(REPO / "nade_sheet_app.py"), "--headless", "--port", "8791", "--token", tok],
                        cwd=str(REPO), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
fails = []
def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond: fails.append(name)
try:
    url = None
    deadline = time.time() + 15
    lines = []
    while time.time() < deadline:
        line = proc.stdout.readline()
        if not line: break
        lines.append(line.strip())
        if line.startswith("STUDIO_URL="):
            url = line.strip().split("=", 1)[1]
            break
    check("studio started and printed URL", bool(url and "127.0.0.1" in url and tok in url), lines)
    base = url.split("/?")[0]
    def req(path, method="GET", body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(base + path, data=data, method=method,
                                   headers={"X-Nade-Token": tok, "Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, resp.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()
    code, body = req("/api/ping")
    check("GET /api/ping 200", code == 200, (code, body[:200]))
    code, body = req("/api/state")
    st = json.loads(body)
    check("GET /api/state 200 with config", code == 200 and "config" in st and "platform" in st, body[:200])
    code, body = req("/api/appearance", "POST", {"theme": {"accent": "#ff00aa"}})
    check("save appearance 200", code == 200 and json.loads(body)["ok"], (code, body[:300]))
    code, body = req("/api/binds", "POST", {"keybinds": {"toggle": "Super+F1", "toggle_help": "Super+Shift+F1", "open_studio": "Super+Shift+F2", "next_map": "Super+F2", "prev_map": "Super+F3", "next_type": "Super+F4", "prev_type": "Super+Shift+F4", "prev_page": "Super+F5", "next_page": "Super+F6", "next_side": "Super+F7", "toggle_search": "Super+F11", "toggle_fav_only": "Super+F12", "toggle_images": "Super+F9", "toggle_mouse": "Super+F10", "reload": "Super+F8"}})
    check("save binds 200", code == 200 and json.loads(body)["ok"], (code, body[:300]))
    code, body = req("/api/binds", "POST", {"keybinds": {"toggle": "Super+F1", "toggle_help": "Super+F1"}})
    check("duplicate binds rejected 400", code == 400, (code, body[:200]))
    code, body = req("/api/ping", headers={"Host": "evil.example"})
    check("bad Host rejected", code in (400, 403), (code, body[:200]))
    # overlay status without overlay
    code, body = req("/api/overlay", "POST", {"cmd": "status"})
    check("overlay status 500 when not running", code == 500, (code, body[:200]))
    # no token rejected
    r = urllib.request.Request(base + "/api/state")
    try:
        urllib.request.urlopen(r, timeout=5)
        check("no token rejected", False, "200")
    except urllib.error.HTTPError as e:
        check("no token rejected", e.code in (401, 403), e.code)
    code, body = req("/api/ping", headers={"Host": f"[::1]:8791"})
    check("IPv6 Host accepted", code == 200, (code, body[:200]))
    # --- v2.7: настройки Studio, автообновление, скрытый блок публикации ---
    page = urllib.request.urlopen(urllib.request.Request(base + "/?token=" + tok), timeout=5)
    html = page.read().decode("utf-8")
    check("page has no unreplaced placeholders",
          not any(x in html for x in ("{{TOKEN}}", "{{VERSION}}", "{{DEV_DISPLAY}}", "{{STUDIO_LANG}}", "{{STUDIO_THEME}}")),
          [x for x in ("{{TOKEN}}", "{{VERSION}}", "{{DEV_DISPLAY}}", "{{STUDIO_LANG}}", "{{STUDIO_THEME}}") if x in html])
    check("page has settings tab and update banner",
          'data-tab="settings"' in html and 'id="updateBanner"' in html and 'id="segLang"' in html, "")
    check("publish block hidden for non-dev", 'id="publishCard" style="display:none"' in html,
          html[html.find("publishCard") - 60:html.find("publishCard") + 60])
    code, body = req("/api/state")
    st = json.loads(body)
    check("state reports dev flag and update cache", st.get("dev") is False and isinstance(st.get("update"), dict), str(st.get("dev")))
    check("state has studio settings", isinstance(st.get("config", {}).get("studio"), dict)
          and st["config"]["studio"].get("lang") in ("ru", "en"), str(st.get("config", {}).get("studio")))
    code, body = req("/api/studio", "POST", {"studio": {"lang": "en", "theme": "light", "start_tab": "help", "open_browser": False}})
    stc = json.loads(body).get("state", {}).get("config", {}).get("studio", {}) if code == 200 else {}
    check("studio settings saved", code == 200 and stc.get("lang") == "en" and stc.get("theme") == "light"
          and stc.get("start_tab") == "help" and stc.get("open_browser") is False, (code, body[:300]))
    code, body = req("/api/studio", "POST", {"studio": {"lang": "de", "theme": "neon", "start_tab": "nope"}})
    stc = json.loads(body).get("state", {}).get("config", {}).get("studio", {}) if code == 200 else {}
    check("studio settings normalized", code == 200 and stc.get("lang") == "ru" and stc.get("theme") == "dark"
          and stc.get("start_tab") == "binds", (code, body[:300]))

    # --- v2.8: резервные копии в Studio: сделать, выбрать папку, удалить ---
    bkdir = tmp / "my-backups"
    code, body = req("/api/updater/backup_dir", "POST", {"dir": str(bkdir)})
    st = json.loads(body).get("state", {}) if code == 200 else {}
    check("backup folder saved", code == 200 and st.get("backupDir") == str(bkdir.resolve())
          and bkdir.is_dir(), (code, body[:300]))
    code, body = req("/api/updater/backup", "POST", {})
    obj = json.loads(body) if code == 200 else {}
    made = obj.get("path", "")
    check("backup made on demand", code == 200 and Path(made).is_dir()
          and Path(made).parent == bkdir.resolve(), (code, body[:300]))
    check("state lists the new backup", any(b.get("path") == made for b in obj.get("state", {}).get("backups", [])),
          obj.get("state", {}).get("backups"))
    code, body = req("/api/updater/backup/delete", "POST", {"path": made})
    check("backup deleted", code == 200 and not Path(made).exists(), (code, body[:300]))
    code, body = req("/api/updater/backup/delete", "POST", {"path": str(REPO / "data")})
    check("deleting a normal folder is refused", code == 400 and (REPO / "data").is_dir(), (code, body[:200]))
    code, body = req("/api/updater/pick_dir", "POST", {"start": str(bkdir)})
    check("folder picker answers without hanging", code == 200 and "ok" in json.loads(body), (code, body[:200]))
    src = (REPO / "studio.html").read_text(encoding="utf-8")
    check("backup list has roll back and delete buttons",
          'data-rollback=' in src and 'data-delete=' in src and 'id="btnBackupNow"' in src
          and 'id="btnBackupDir"' in src, "")
    check("no hardcoded backup folder in page", 'backupDir' in src and "DEFAULT" not in src, "")

    # --- v2.7.1: язык интерфейса действительно переключается ---
    def page_lang() -> str:
        h = urllib.request.urlopen(urllib.request.Request(base + "/?token=" + tok), timeout=5).read().decode("utf-8")
        return h[h.find("<html"):h.find(">", h.find("<html"))]
    code, _ = req("/api/studio", "POST", {"studio": {"lang": "en"}})
    check("EN language lands in <html lang>", code == 200 and 'lang="en"' in page_lang(), page_lang())
    code, _ = req("/api/studio", "POST", {"studio": {"lang": "ru"}})
    check("RU language lands in <html lang>", code == 200 and 'lang="ru"' in page_lang(), page_lang())
    src = (REPO / "studio.html").read_text(encoding="utf-8")
    check("applyLang translates only in EN mode",
          'const toEn = LANG === "en";' in src and 'const tr = toEn ? EN[key] : "";' in src, "")
    check("theme/language labels are a real function",
          bool(re.search(r"^function setThemeLabels\(", src, re.M)) and "\nsetThemeLabels();" in src
          and "(function setThemeLabels(" not in src, "")
    check("language button saves the choice",
          'if (await saveStudio({lang: LANG}))' in src, "")
    import re as _re
    tabs = _re.findall(r'class="tab[^"]*" data-tab="[a-z]+"><svg class="icon"><use href="#i-[a-z]+"/></svg>([^<]+)</div>', src)
    dict_src = src[src.find("const EN = {"):src.find("let LANG =")]
    check("every tab label has an English translation",
          len(tabs) == 7 and all(f'"{label}":' in dict_src for label in tabs), tabs)

    code, body = req("/api/custom/save", "POST", {})
    check("custom validation 400", code == 400, (code, body[:200]))

    # --- v2.2: импорт раскидки по ссылке ---
    code, body = req("/api/custom/import_url", "POST", {"url": ""})
    check("import url empty rejected 400", code == 400, (code, body[:160]))
    code, body = req("/api/custom/import_url", "POST", {"url": "https://evil.example/nade"})
    check("import url foreign host rejected 400", code == 400
          and "csnades.gg" in body, (code, body[:160]))
    code, body = req("/api/custom/import_url", "POST", {"url": "http://csnades.gg/mirage/smokes/x"})
    check("import url http rejected 400", code == 400, (code, body[:160]))

    # --- v2.2: авторежим GSI удалён полностью ---
    code, body = req("/api/state")
    st = json.loads(body) if code == 200 else {}
    check("state has no gsi section", code == 200 and "gsi" not in st.get("config", {})
          and "gsi" not in st, str(st.keys())[:200])
    for path_ in ("/api/gsi/save", "/api/gsi/install", "/api/gsi/remove"):
        code, body = req(path_, "POST", {})
        check(f"{path_} removed (404)", code == 404, (code, body[:120]))
    code, body = req("/api/gsi/cfg")
    check("GET /api/gsi/cfg removed (404)", code == 404, (code, body[:120]))

    # --- v2.1: appearance monitor/side ---
    code, body = req("/api/appearance", "POST", {"layout": {"side": "left", "monitor": 2}})
    lay = json.loads(body).get("state", {}).get("config", {}).get("layout", {}) if code == 200 else {}
    check("appearance saves side/monitor", code == 200 and lay.get("side") == "left" and lay.get("monitor") == 2,
          (code, body[:300]))
    code, body = req("/api/appearance", "POST", {"layout": {"side": "up", "monitor": 99}})
    lay = json.loads(body).get("state", {}).get("config", {}).get("layout", {}) if code == 200 else {}
    check("appearance clamps bad side/monitor", code == 200 and lay.get("side") == "right"
          and lay.get("monitor") == 7, (code, str(lay)))

    # --- v2.1: profile export/import ---
    code, body = req("/api/custom/save", "POST", {
        "map": "inferno", "type": "smoke", "side": "t", "titleFrom": "Test A", "titleTo": "Test B",
        "technique": "left", "movement": "stationary", "precision": "precise",
        "console": "setpos 1 2 3; setang 0 0 0", "description": "profile test", "author": "tester"})
    custom_state = json.loads(body).get("state", {}) if code == 200 else {}
    custom_id = next((c["id"] for c in custom_state.get("customs", []) if c.get("titleFrom") == "Test A"), "")
    check("custom saved for profile test", code == 200 and bool(custom_id), (code, body[:300]))
    (tmp / "data" / "favorites.json").write_text(json.dumps({"inferno": [custom_id]}), encoding="utf-8")
    r = urllib.request.Request(base + "/api/profile/export", headers={"X-Nade-Token": tok})
    with urllib.request.urlopen(r, timeout=10) as resp:
        zip_bytes = resp.read()
        cd = resp.headers.get("Content-Disposition", "")
    check("GET /api/profile/export zip", resp.status == 200 and zip_bytes[:2] == b"PK"
          and "attachment" in cd and len(zip_bytes) > 100, (cd, len(zip_bytes)))
    import io, zipfile as _zf
    names = _zf.ZipFile(io.BytesIO(zip_bytes)).namelist()
    check("profile zip has profile.json", "profile.json" in names, names)
    code, body = req("/api/custom/delete", "POST", {"id": custom_id})
    (tmp / "data" / "favorites.json").write_text("{}", encoding="utf-8")
    check("custom deleted before import", code == 200 and not json.loads(body)["state"].get("customs"), (code, body[:200]))
    r = urllib.request.Request(base + "/api/profile/import?mode=merge", data=zip_bytes, method="POST",
                               headers={"X-Nade-Token": tok, "Content-Type": "application/zip"})
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            code, body = resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read().decode()
    imp = json.loads(body)
    check("profile import merge 200 restores custom + favorites",
          code == 200 and any(c["id"] == custom_id for c in imp["state"].get("customs", []))
          and custom_id in json.loads((tmp / "data" / "favorites.json").read_text()).get("inferno", []),
          (code, body[:300]))
    check("profile import makes backup", any(p.name.startswith("backup-import-") for p in (tmp / "data").iterdir()),
          [p.name for p in (tmp / "data").iterdir()])
    r = urllib.request.Request(base + "/api/profile/import?mode=merge", data=b"not a zip", method="POST",
                               headers={"X-Nade-Token": tok, "Content-Type": "application/zip"})
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            code, body = resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read().decode()
    check("bad profile zip rejected 400", code == 400 and "zip" in body.lower(), (code, body[:200]))
finally:
    proc.terminate()
    try:
        out, err = proc.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill(); out, err = proc.communicate()
    print("studio stderr:", err[-500:] if err else "")
    shutil.rmtree(tmp, ignore_errors=True)
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
