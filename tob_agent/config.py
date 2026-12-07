"""配置与规则加载（兼容源码运行与 PyInstaller 独立 .exe 打包）。"""
import json
import os
import sys
from pathlib import Path


def _detect_root():
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "config.json").exists():
            return exe_dir
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass and (Path(meipass) / "config.json").exists():
            return Path(meipass)
        return exe_dir
    return Path(__file__).resolve().parent.parent


ROOT = _detect_root()
BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", ROOT)).resolve()


def load_config(path=None):
    p = Path(path or os.environ.get("TOB_CONFIG") or ROOT / "config.json")
    with open(p, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["_root"] = str(p.resolve().parent)
    return cfg


def resolve(cfg, rel):
    p = Path(rel)
    return p if p.is_absolute() else Path(cfg["_root"]) / p


def load_rules(cfg, name):
    with open(resolve(cfg, cfg["rules"][name]), encoding="utf-8") as f:
        return json.load(f)
