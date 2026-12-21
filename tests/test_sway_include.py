import os
import pathlib
import shutil
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("NADE_SHEET_HOME", REPO)
import nade_config as ncfg

fails = []


def check(name, cond, extra=""):
    if cond:
        print("PASS", name)
    else:
        print("FAIL", name, extra)
        fails.append(name)


tmp = pathlib.Path(tempfile.mkdtemp(prefix="swayinc-"))
try:
    sway = tmp / "sway"
    sway.mkdir()
    conf = sway / "nade-sheet.conf"
    conf.write_text("# binds\n", encoding="utf-8")
    cfg = sway / "config"

    # 1. No config yet -> not changed, error reported
    r = ncfg.ensure_sway_include(config_path=cfg, conf_path=conf)
    check("missing sway config -> ok False, not created",
          r["ok"] is False and not r["changed"] and not cfg.exists(), str(r))

    # 2. Config without include -> appended + backup created
    cfg.write_text("# my sway\nfocus_follows_mouse yes\n", encoding="utf-8")
    r = ncfg.ensure_sway_include(config_path=cfg, conf_path=conf)
    txt = cfg.read_text(encoding="utf-8")
    check("include added", r["ok"] and r["changed"] and f"include {conf}" in txt.splitlines(), str(r))
    check("backup created with original content",
          (sway / "config.bak-nade-sheet").read_text(encoding="utf-8") == "# my sway\nfocus_follows_mouse yes\n")
    check("newline before include block", "\n\n# CS2 Nade Sheet" in txt, repr(txt))

    # 3. Second call -> idempotent, no duplicate, backup preserved
    r2 = ncfg.ensure_sway_include(config_path=cfg, conf_path=conf)
    txt2 = cfg.read_text(encoding="utf-8")
    check("second call idempotent",
          r2["ok"] and not r2["changed"] and txt2 == txt and txt2.count("nade-sheet.conf") == 1, str(r2))

    # 4. Existing include in another form (quotes / extra spaces) is detected
    for variant in (f'include "{conf}"', "  include   " + str(conf) + "  "):
        cfg.write_text(f"# x\n{variant}\n", encoding="utf-8")
        rv = ncfg.ensure_sway_include(config_path=cfg, conf_path=conf)
        check(f"detects existing include ({variant[:24]}...)",
              rv["ok"] and not rv["changed"] and cfg.read_text(encoding="utf-8").count("nade-sheet.conf") == 1, str(rv))

    # 5. Commented include is ignored -> real include appended
    cfg.write_text(f"# include {conf}\nfoo\n", encoding="utf-8")
    rc = ncfg.ensure_sway_include(config_path=cfg, conf_path=conf)
    txtc = cfg.read_text(encoding="utf-8")
    check("commented include not treated as active",
          rc["changed"] and txtc.rstrip().endswith(f"include {conf}"), str(rc) + " " + repr(txtc))

    # 6. No trailing newline in original -> still separated properly
    cfg.write_text("set $mod Mod4", encoding="utf-8")
    rn = ncfg.ensure_sway_include(config_path=cfg, conf_path=conf)
    txtn = cfg.read_text(encoding="utf-8")
    check("no trailing newline handled",
          rn["changed"] and "set $mod Mod4\n\n# CS2 Nade Sheet" in txtn, repr(txtn))

    # 7. Default paths respect XDG_CONFIG_HOME
    old_xdg = os.environ.get("XDG_CONFIG_HOME")
    os.environ["XDG_CONFIG_HOME"] = str(tmp)
    try:
        check("default paths use XDG_CONFIG_HOME",
              ncfg.default_sway_conf_path() == tmp / "sway" / "nade-sheet.conf"
              and ncfg.default_sway_config_path() == tmp / "sway" / "config",
              f"{ncfg.default_sway_conf_path()} {ncfg.default_sway_config_path()}")
    finally:
        if old_xdg is None:
            os.environ.pop("XDG_CONFIG_HOME", None)
        else:
            os.environ["XDG_CONFIG_HOME"] = old_xdg
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
