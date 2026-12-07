"""桌面软件窗口运行时：
- 无黑框日志重定向（兼容 pythonw / PyInstaller --noconsole）
- 首次运行自动导入示例知识库（产品表、术语表、话术风格）
- 单实例检测：若桌面端已在运行，直接唤起窗口复用该实例
- 使用 Edge / Chrome 独立无地址栏应用窗口（--app + 独立窗口配置目录），关闭窗口即自动停止后台服务
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

from .agent import SalesAgent
from .config import ROOT, load_config, resolve
from .web.server import make_server


def _setup_windowless_logging(root_dir):
    """在无控制台模式下将 stdout/stderr 重定向到 data/desktop.log，避免 NoneType.write 崩溃。"""
    if sys.stdout is not None and sys.stderr is not None and not getattr(sys, "frozen", False):
        return
    log_dir = Path(root_dir) / "data"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = open(log_dir / "desktop.log", "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file


def _msg_box(title, text, style=0x10):
    if os.name == "nt":
        try:
            ctypes.windll.user32.MessageBoxW(0, str(text), str(title), style)
            return
        except Exception:
            pass
    print(f"[{title}] {text}", flush=True)


def _find_chromium_browser():
    """查找本机 Edge 或 Chrome，用于启动无地址栏独立桌面窗口。"""
    candidates = []
    for env_name in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"):
        base = os.environ.get(env_name)
        if not base:
            continue
        candidates.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
        candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    for p in candidates:
        if p.is_file():
            return str(p)
    return None


def _ping_instance(state_file):
    if not state_file.exists():
        return None
    try:
        info = json.loads(state_file.read_text(encoding="utf-8"))
        url = info.get("url") or ""
        if not url:
            return None
        with urllib.request.urlopen(url.rstrip("/") + "/api/status", timeout=1.5) as resp:
            if resp.status == 200:
                return url
    except Exception:
        pass
    return None


def _auto_seed_samples(agent):
    """全新环境首次打开桌面版时，自动导入 samples/ 下的示例产品库、术语库和话术风格。"""
    if agent.store.get_setting("samples_initialized"):
        return
    if agent.kb.list_sources():
        agent.store.set_setting("samples_initialized", True)
        return
    samples_dir = Path(resolve(agent.cfg, "samples"))
    if not samples_dir.exists():
        samples_dir = ROOT / "samples"
    for fname, kind in [("products.csv", "products"), ("glossary.csv", "glossary"), ("sales_playbook.md", "style")]:
        fpath = samples_dir / fname
        if fpath.is_file():
            try:
                agent.kb.add_file(fpath, kind)
            except Exception as e:
                print(f"[Desktop] 导入示例 {fname} 失败: {e}", flush=True)
    agent.store.set_setting("samples_initialized", True)


def _open_app_window(url, profile_dir, wait=True):
    browser = _find_chromium_browser()
    if browser:
        profile_dir.mkdir(parents=True, exist_ok=True)
        args = [
            browser,
            f"--app={url}",
            f"--user-data-dir={profile_dir}",
            "--window-size=1440,900",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(args, creationflags=creationflags)
        if wait:
            proc.wait()
        return True
    webbrowser.open(url)
    if wait:
        _msg_box(
            "ToB 销售 Agent 正在运行",
            f"已在默认浏览器打开：{url}\n\n点击「确定」将关闭后台服务并退出程序。",
            style=0x40,
        )
    return False


def run_desktop(agent=None, config_path=None, host="127.0.0.1", port=0, smoke_test=False):
    _setup_windowless_logging(ROOT)
    try:
        if agent is None:
            cfg = load_config(config_path)
            agent = SalesAgent(cfg)
        else:
            cfg = agent.cfg

        _auto_seed_samples(agent)

        data_dir = Path(resolve(cfg, "data"))
        data_dir.mkdir(parents=True, exist_ok=True)
        state_file = data_dir / "desktop_instance.json"
        profile_dir = data_dir / "window_profile"

        cloud_url = str(cfg.get("cloud_url") or "").strip()
        if cloud_url and not smoke_test:
            print(f"[Desktop] Opening cloud URL: {cloud_url}", flush=True)
            _open_app_window(cloud_url, profile_dir / "cloud", wait=True)
            return

        if not smoke_test:
            existing_url = _ping_instance(state_file)
            if existing_url:
                _open_app_window(existing_url, profile_dir / f"extra_{os.getpid()}", wait=False)
                return

        httpd, url = make_server(agent, host, port)
        srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_thread.start()

        # 等待本地 HTTP 就绪
        for _ in range(30):
            try:
                with urllib.request.urlopen(url.rstrip("/") + "/api/status", timeout=1.0) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.1)

        if smoke_test:
            with urllib.request.urlopen(url, timeout=3.0) as r1:
                html = r1.read()
            with urllib.request.urlopen(url.rstrip("/") + "/api/skills", timeout=3.0) as r2:
                sks = json.loads(r2.read().decode("utf-8"))
            assert b"<html" in html.lower() and len(sks) == 7
            print(f"DESKTOP_SMOKE_OK url={url} skills={len(sks)}", flush=True)
            httpd.shutdown()
            httpd.server_close()
            return

        state_file.write_text(json.dumps({"pid": os.getpid(), "url": url}), encoding="utf-8")
        print(f"[Desktop] Started at {url} (PID={os.getpid()})", flush=True)
        try:
            _open_app_window(url, profile_dir, wait=True)
        finally:
            try:
                if state_file.exists():
                    cur = json.loads(state_file.read_text(encoding="utf-8"))
                    if cur.get("pid") == os.getpid():
                        state_file.unlink(missing_ok=True)
            except Exception:
                pass
            httpd.shutdown()
            httpd.server_close()
            print("[Desktop] Cleanly stopped.", flush=True)
    except Exception:
        err = traceback.format_exc()
        print(err, flush=True)
        if smoke_test:
            raise
        _msg_box("ToB 销售 Agent 启动失败", err[:1200], style=0x10)
        sys.exit(1)
