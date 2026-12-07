"""智能眼镜显示层：眼镜只做外部显示器，所有分析由 Agent 完成。

- TerminalHUD：在终端里模拟眼镜单行滚动显示
    · fixed  固定速度：按设定的每秒字数滚动
    · follow 跟随读速：使用校准得到的个人阅读速度；显示时可按 +/- 微调，调整结果会被记住
- SocketDisplay：把提示通过 TCP 推送给外部眼镜端（雷鸟眼镜 App / 自研眼镜均可按此协议接入）
- serve()：一个模拟眼镜端，接收推送并显示

推送协议（每行一个 JSON）：{"title": "...", "tips": ["..."], "mode": "fixed|follow", "cps": 6}
"""
import json
import os
import socket
import sys
import time
import unicodedata

try:
    import msvcrt  # Windows 键盘
except ImportError:
    msvcrt = None

MIN_CPS, MAX_CPS = 1.5, 25.0


def cell_w(ch):
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def text_w(s):
    return sum(cell_w(c) for c in s)


def fit(s, width):
    out, w = [], 0
    for ch in s:
        cw = cell_w(ch)
        if w + cw > width:
            break
        out.append(ch)
        w += cw
    return "".join(out) + " " * (width - w)


class Display:
    def show(self, tips, title=""):
        raise NotImplementedError


class TerminalHUD(Display):
    def __init__(self, store=None, mode="fixed", fixed_cps=6.0, follow_default=5.0, width=32):
        self.store, self.mode, self.width = store, mode, width
        if mode == "follow":
            self.cps = float(store.get_setting("hud_follow_cps", follow_default)) if store else float(follow_default)
        else:
            self.cps = float(fixed_cps)
        self._start = self.cps
        self.paused = self.skip = self.quit = False
        if os.name == "nt":
            os.system("")  # 打开 Windows 终端的 ANSI 支持

    # ---------- 键盘 ----------
    def _poll(self):
        if not msvcrt:
            return
        while msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch in "+=" and self.mode == "follow":
                self.cps = min(self.cps * 1.15, MAX_CPS)
            elif ch in "-_" and self.mode == "follow":
                self.cps = max(self.cps / 1.15, MIN_CPS)
            elif ch == " ":
                self.paused = not self.paused
            elif ch in "nN":
                self.skip = True
            elif ch in "qQ\x1b":
                self.quit = True

    def _sleep(self, sec):
        end = time.time() + sec
        while True:
            self._poll()
            if self.skip or self.quit:
                return
            if self.paused:
                end += 0.05
                time.sleep(0.05)
                continue
            if time.time() >= end:
                return
            time.sleep(0.02)

    # ---------- 渲染 ----------
    def _frame(self, s, idx, total):
        mode = "跟随读速" if self.mode == "follow" else "固定速度"
        state = "⏸暂停" if self.paused else f"{self.cps:.1f}字/秒"
        sys.stdout.write(f"\r│{fit(s, self.width)}│ {idx}/{total} {mode} {state}\x1b[K")
        sys.stdout.flush()

    def _scroll(self, text, idx, total):
        self.skip = False
        if text_w(text) <= self.width:
            self._frame(text, idx, total)
            self._sleep(max(1.2, len(text) / self.cps))
            return
        # 长文本：先停留读完第一屏，然后按读速逐字滚动
        first_len = len(fit(text, self.width).rstrip())
        self._frame(text, idx, total)
        self._sleep(first_len / self.cps)
        for i in range(1, len(text)):
            if self.skip or self.quit:
                return
            rest = text[i:]
            self._frame(rest, idx, total)
            if text_w(rest) <= self.width:
                self._sleep(max(0.8, first_len / self.cps / 2))
                return
            self._sleep(1 / self.cps)

    def show(self, tips, title="AI 眼镜"):
        tips = [t for t in tips if t]
        if not tips:
            return
        if not sys.stdout.isatty():
            for t in tips:
                print(f"  [眼镜] {t}")
            return
        keys = "+/- 调速  " if self.mode == "follow" else ""
        print(f"┌{'─' * self.width}┐ 👓 {title}  ({keys}空格 暂停  n 下一条  q 跳过)")
        for i, t in enumerate(tips, 1):
            if self.quit:
                break
            self._scroll(t, i, len(tips))
        print(f"\n└{'─' * self.width}┘")
        if self.mode == "follow" and self.store and abs(self.cps - self._start) > 0.01:
            self.store.set_setting("hud_follow_cps", round(self.cps, 2))
            print(f"  已记住你的阅读速度：{self.cps:.1f} 字/秒")


class SocketDisplay(Display):
    def __init__(self, host, port, mode="fixed", cps=6.0):
        self.host, self.port, self.mode, self.cps = host, port, mode, cps

    def show(self, tips, title="AI 眼镜"):
        msg = json.dumps({"title": title, "tips": tips, "mode": self.mode, "cps": self.cps}, ensure_ascii=False) + "\n"
        try:
            with socket.create_connection((self.host, self.port), timeout=3) as s:
                s.sendall(msg.encode("utf-8"))
            print(f"  👓 已推送 {len(tips)} 条提示到眼镜 {self.host}:{self.port}")
        except OSError as e:
            print(f"  👓 眼镜未连接（{self.host}:{self.port}，{e}），提示内容：")
            for t in tips:
                print(f"     {t}")


def calibrate(store):
    sample = ("芯容电子主营多层陶瓷电容和钽电容，车规系列通过AEC-Q200认证，"
              "主流规格常备安全库存，四周内交付，FAE团队二十四小时响应客户需求。")
    print("阅读速度校准：屏幕上会出现一段文字，请按平时的速度读完，读完立刻按回车。")
    input("准备好后按回车开始……")
    print(f"\n{sample}\n")
    t = time.time()
    input()
    cps = max(MIN_CPS, min(MAX_CPS, len(sample) / max(time.time() - t, 0.5)))
    store.set_setting("hud_follow_cps", round(cps, 2))
    return cps


def get_display(cfg, store, mode=None, device=None, cps=None):
    h = cfg.get("hud", {})
    mode = mode or h.get("mode", "fixed")
    device = device or h.get("device", "terminal")
    fixed = cps or h.get("fixed_cps", 6)
    if device == "socket":
        follow_cps = store.get_setting("hud_follow_cps", h.get("follow_cps_default", 5))
        return SocketDisplay(h.get("socket_host", "127.0.0.1"), h.get("socket_port", 8765), mode,
                             follow_cps if mode == "follow" else fixed)
    return TerminalHUD(store, mode, fixed, h.get("follow_cps_default", 5), h.get("width", 32))


def serve(cfg, store, host=None, port=None):
    """模拟眼镜端：接收 Agent 推送的提示并滚动显示。"""
    h = cfg.get("hud", {})
    host = host or h.get("socket_host", "127.0.0.1")
    port = port or h.get("socket_port", 8765)
    srv = socket.create_server((host, port))
    srv.settimeout(1.0)
    print(f"👓 模拟眼镜已启动，监听 {host}:{port}（Ctrl+C 退出）")
    try:
        while True:
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            with conn:
                data = b""
                while True:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    data += chunk
            for line in data.decode("utf-8", "ignore").splitlines():
                if not line.strip():
                    continue
                msg = json.loads(line)
                hud = TerminalHUD(store, msg.get("mode", "fixed"), msg.get("cps", 6),
                                  h.get("follow_cps_default", 5), h.get("width", 32))
                hud.show(msg.get("tips", []), msg.get("title", "AI 眼镜"))
    except KeyboardInterrupt:
        print("\n眼镜端已退出")
    finally:
        srv.close()
