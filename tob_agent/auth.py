"""公网访问鉴权模块（纯标准库 HMAC-SHA256 签名会话 + 登录防爆破限流）。

- 当未设置密码（本机桌面/开发模式）时自动放行，零打扰。
- 当设置了环境变量 TOB_ACCESS_PASSWORD 或 config.json -> auth.password（公网 VPS 模式）时启用强制登录鉴权。
"""
import hashlib
import hmac
import http.cookies
import os
import secrets
import time

COOKIE_NAME = "tob_session"
SESSION_TTL = 30 * 86400  # 30 天免重复登录
MAX_FAILS = 8
FAIL_WINDOW = 300  # 5 分钟窗口

_FAIL_BUCKETS = {}  # ip -> [timestamps]


def get_access_password(cfg):
    env_pw = os.environ.get("TOB_ACCESS_PASSWORD", "").strip()
    if env_pw:
        return env_pw
    auth_cfg = (cfg or {}).get("auth") or {}
    return str(auth_cfg.get("password") or "").strip()


def auth_enabled(cfg):
    return bool(get_access_password(cfg))


def _signing_key(password):
    return hmac.new(b"tob-sales-agent-session-v1", password.encode("utf-8"), hashlib.sha256).digest()


def make_token(password, ttl=SESSION_TTL):
    exp = int(time.time()) + int(ttl)
    nonce = secrets.token_hex(8)
    payload = f"{exp}.{nonce}"
    sig = hmac.new(_signing_key(password), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_token(token, password):
    if not token or not password:
        return False
    parts = str(token).strip().split(".")
    if len(parts) != 3:
        return False
    exp_s, nonce, sig = parts
    try:
        exp = int(exp_s)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    payload = f"{exp}.{nonce}"
    expected = hmac.new(_signing_key(password), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def extract_request_token(headers):
    auth_hdr = headers.get("Authorization") or ""
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    raw_cookie = headers.get("Cookie") or ""
    if raw_cookie:
        jar = http.cookies.SimpleCookie()
        try:
            jar.load(raw_cookie)
            if COOKIE_NAME in jar:
                return jar[COOKIE_NAME].value
        except http.cookies.CookieError:
            pass
    return ""


def client_ip(handler):
    for hdr in ("CF-Connecting-IP", "X-Forwarded-For", "X-Real-IP"):
        val = (handler.headers.get(hdr) or "").strip()
        if val:
            return val.split(",")[0].strip()
    return handler.client_address[0] if handler.client_address else "unknown"


def check_rate_limit(ip):
    now_ts = time.time()
    recent = [t for t in _FAIL_BUCKETS.get(ip, []) if now_ts - t < FAIL_WINDOW]
    _FAIL_BUCKETS[ip] = recent
    return len(recent) < MAX_FAILS


def record_login_failure(ip):
    now_ts = time.time()
    recent = [t for t in _FAIL_BUCKETS.get(ip, []) if now_ts - t < FAIL_WINDOW]
    recent.append(now_ts)
    _FAIL_BUCKETS[ip] = recent


def clear_login_failures(ip):
    _FAIL_BUCKETS.pop(ip, None)


def build_cookie_header(token, secure=False, clear=False):
    max_age = 0 if clear else SESSION_TTL
    val = "" if clear else token
    parts = [
        f"{COOKIE_NAME}={val}",
        "Path=/",
        f"Max-Age={max_age}",
        "HttpOnly",
        "SameSite=Lax",
    ]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)
