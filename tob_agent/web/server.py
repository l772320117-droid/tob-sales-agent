"""本地 Web 服务：只用标准库 http.server，复用 SalesAgent 与导出模块。"""
import hmac
import json
import socket
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import auth, insights, pipeline
from ..config import BUNDLE_ROOT, resolve
from ..export import export_minutes, export_profile, export_run
from ..kb import KnowledgeBase
from ..llm import LLM, LLMError
from ..parser import parse_chat

LOCK = threading.Lock()
_LOCAL_STATIC = Path(__file__).resolve().parent / "static"
STATIC_DIR = _LOCAL_STATIC if _LOCAL_STATIC.exists() else (BUNDLE_ROOT / "tob_agent" / "web" / "static")
MAX_UPLOAD = 50 * 1024 * 1024  # 50 MB

CLIENT_EVENT_KINDS = {"copy_script", "suggest_click", "view_skill"}

LLM_PRESETS = [
    {"name": "规则引擎（离线）", "provider": "none", "base_url": "", "model": ""},
    {"name": "DeepSeek", "provider": "openai_compatible", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    {"name": "通义千问", "provider": "openai_compatible", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
    {"name": "OpenAI", "provider": "openai_compatible", "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    {"name": "Gemini", "provider": "gemini", "base_url": "", "model": "gemini-2.5-flash"},
    {"name": "Claude", "provider": "claude", "base_url": "", "model": "claude-sonnet-4-5"},
    {"name": "自定义（OpenAI 兼容）", "provider": "openai_compatible", "base_url": "", "model": ""},
]
VALID_PROVIDERS = {"none", "openai_compatible", "gemini", "claude"}

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ZIP_MIME = "application/zip"


def _file_resp(path, mime=None, download_name=None):
    data = Path(path).read_bytes()
    headers = {"Content-Type": mime or MIME.get(Path(path).suffix.lower(), "application/octet-stream")}
    if download_name:
        quoted = urllib.parse.quote(download_name)
        headers["Content-Disposition"] = f'attachment; filename="export.docx"; filename*=UTF-8\'\'{quoted}'
    return ("file", 200, headers, data)


# ======================= 访问鉴权 API =======================
def api_auth_status(h, q, body):
    cfg = h.agent.cfg
    req_pw = auth.auth_enabled(cfg)
    if not req_pw:
        return 200, {"required": False, "authenticated": True}
    pw = auth.get_access_password(cfg)
    tok = auth.extract_request_token(h.headers)
    return 200, {"required": True, "authenticated": auth.verify_token(tok, pw)}


def api_auth_login(h, q, body):
    cfg = h.agent.cfg
    if not auth.auth_enabled(cfg):
        return 200, {"ok": True, "required": False}
    ip = auth.client_ip(h)
    if not auth.check_rate_limit(ip):
        return 429, {"error": "密码尝试次数过多，请 5 分钟后再试"}
    pw = auth.get_access_password(cfg)
    given = str((body or {}).get("password") or "").strip()
    if not given or not hmac.compare_digest(given.encode("utf-8"), pw.encode("utf-8")):
        auth.record_login_failure(ip)
        return 401, {"error": "访问密码错误"}
    auth.clear_login_failures(ip)
    tok = auth.make_token(pw)
    is_https = (h.headers.get("X-Forwarded-Proto") or "").lower() == "https"
    h._extra_headers = {"Set-Cookie": auth.build_cookie_header(tok, secure=is_https)}
    return 200, {"ok": True}


def api_auth_logout(h, q, body):
    is_https = (h.headers.get("X-Forwarded-Proto") or "").lower() == "https"
    h._extra_headers = {"Set-Cookie": auth.build_cookie_header("", secure=is_https, clear=True)}
    return 200, {"ok": True}


# ======================= API 处理函数 =======================
def api_status(h, q, body):
    ag = h.agent
    with LOCK:
        hud = dict(ag.cfg.get("hud", {}))
        hud["follow_cps"] = float(ag.store.get_setting("hud_follow_cps", hud.get("follow_cps_default", 5)))
        kb = ag.kb.list_sources()
        return 200, {
            "llm": {"enabled": ag.llm.enabled, "provider": ag.llm.provider, "model": ag.llm.model},
            "me_names": ag.cfg.get("me_names", ["我"]),
            "hud": hud,
            "kb": kb,
        }


def api_analyze(h, q, body):
    customer = (body.get("customer") or "").strip()
    text = (body.get("text") or "").strip()
    if not customer:
        raise ValueError("请输入客户名")
    if not text:
        raise ValueError("请粘贴聊天记录")
    channel = (body.get("channel") or "微信").strip()
    module = body.get("module") or "sales"
    use_llm = bool(body.get("use_llm", True))
    extra_me = body.get("me_names")
    if isinstance(extra_me, str):
        extra_me = [x.strip() for x in extra_me.replace("，", ",").split(",") if x.strip()]
    ag = h.agent
    with LOCK:
        me = ag.me_names(extra_me)
        if module == "friend":
            r = ag.friend(customer, text, me, channel, use_llm=use_llm)
            st_name = r.get("stage", "")
            win_cnt = 0
        else:
            module = "sales"
            r = ag.analyze(customer, text, me, channel, use_llm=use_llm)
            st_name = (r.get("stage") or {}).get("name", "")
            win_cnt = len(r.get("windows") or [])
        c = ag.store.get_customer(customer, create=False)
        ag.store.log_event("analyze", customer_id=c["id"] if c else None, source="form",
                           detail={"module": module, "stage": st_name, "windows": win_cnt})
        r["module"] = module
        return 200, r


def api_customers(h, q, body):
    ag = h.agent
    with LOCK:
        rows = ag.store.list_customers()
        for r in rows:
            r["friend_stage"] = ag.store.get_friend_state(r["id"])[0]
        return 200, rows


def api_customer(h, q, body):
    name = (q.get("name") or "").strip()
    if not name:
        raise ValueError("缺少客户名")
    ag = h.agent
    with LOCK:
        c = ag.store.get_customer(name, create=False)
        if not c:
            raise ValueError(f"没有客户「{name}」")
        fstage, fdata = ag.store.get_friend_state(c["id"])
        c["friend"] = {"stage": fstage, "data": fdata}
        c["history"] = ag.store.history(c["id"], 20)
        c["tickets"] = ag.store.q("SELECT * FROM tickets WHERE customer_id=? ORDER BY id DESC", (c["id"],))
        return 200, c


def api_kb_sources(h, q, body):
    with LOCK:
        return 200, h.agent.kb.list_sources()


def api_kb_upload(h, q, body):
    raw_name = (q.get("name") or "").strip()
    name = Path(raw_name).name if raw_name else ""
    if not name or name in (".", ".."):
        raise ValueError("文件名无效")
    if not isinstance(body, (bytes, bytearray)) or not body:
        raise ValueError("文件内容为空")
    if len(body) > MAX_UPLOAD:
        raise ValueError("文件超过 50MB 限制")
    kind = q.get("kind") or "auto"
    if kind not in ("auto", "products", "glossary", "style", "doc"):
        raise ValueError(f"未知的知识库类型：{kind}")
    ag = h.agent
    with LOCK:
        up_dir = resolve(ag.cfg, "data/uploads")
        up_dir.mkdir(parents=True, exist_ok=True)
        path = up_dir / name
        path.write_bytes(body)
        return 200, ag.kb.add_file(path, kind)


def api_kb_remove(h, q, body):
    name = (body.get("name") or "").strip()
    if not name:
        raise ValueError("缺少文件名")
    with LOCK:
        h.agent.kb.remove(name)
        return 200, {"ok": True, "name": name}


def api_kb_search(h, q, body):
    query = (q.get("q") or "").strip()
    if not query:
        return 200, {"docs": [], "products": []}
    ag = h.agent
    with LOCK:
        docs = ag.kb.search_docs(query, k=5)
        products = []
        for n in KnowledgeBase.extract_needs(query):
            matches = [p["f"] for p in ag.kb.find_products(n)[:10]]
            products.append({"need": n["raw"], "matches": matches})
        return 200, {"docs": docs, "products": products}


def api_kb_products(h, q, body):
    with LOCK:
        return 200, [p["f"] for p in h.agent.kb.products()]


def api_kb_glossary(h, q, body):
    with LOCK:
        return 200, h.agent.kb.glossary()


def api_tickets(h, q, body):
    inc = q.get("all") == "1"
    with LOCK:
        return 200, h.agent.tickets.list(include_closed=inc)


def api_tickets_reply(h, q, body):
    tid = int(body["id"])
    text = (body.get("text") or "").strip()
    if not text:
        raise ValueError("答复内容不能为空")
    with LOCK:
        t = h.agent.tickets.reply(tid, text, h.agent.kb)
        h.agent.store.log_event("ticket_reply", customer_id=t.get("customer_id"), source="form", detail={"id": tid})
        return 200, {"ok": True, "ticket": t}


def api_tickets_close(h, q, body):
    tid = int(body["id"])
    with LOCK:
        h.agent.tickets.close(tid)
        return 200, {"ok": True, "id": tid}


def api_explain(h, q, body):
    term = (q.get("term") or "").strip()
    if not term:
        raise ValueError("请输入要查询的术语")
    with LOCK:
        r = h.agent.explain(term)
    if not r:
        return 404, {"error": f"未找到「{term}」（可上传术语表或配置大模型）"}
    return 200, r


def api_export_profile(h, q, body):
    customer = (q.get("customer") or "").strip()
    if not customer:
        raise ValueError("缺少客户名")
    with LOCK:
        path = Path(export_profile(h.agent, customer))
        c = h.agent.store.get_customer(customer, create=False)
        h.agent.store.log_event("export", customer_id=c["id"] if c else None, detail={"type": "profile"})
    return _file_resp(path, DOCX_MIME, path.name)


def api_export_minutes(h, q, body):
    customer = (q.get("customer") or "").strip()
    if not customer:
        raise ValueError("缺少客户名")
    conv_s = (q.get("conv") or "").strip()
    conv_id = int(conv_s) if conv_s else None
    n = int(q.get("n") or 1)
    include_raw = q.get("raw", "1") != "0"
    with LOCK:
        path = Path(export_minutes(h.agent, customer, conv_id=conv_id, n=n, include_raw=include_raw))
        c = h.agent.store.get_customer(customer, create=False)
        h.agent.store.log_event("export", customer_id=c["id"] if c else None, detail={"type": "minutes"})
    return _file_resp(path, DOCX_MIME, path.name)


def api_settings_hud(h, q, body):
    v = float(body["follow_cps"])
    v = max(1.5, min(25.0, v))
    with LOCK:
        h.agent.store.set_setting("hud_follow_cps", round(v, 2))
    return 200, {"follow_cps": round(v, 2)}


def api_live_parse(h, q, body):
    customer = (body.get("customer") or "客户").strip()
    text = body.get("text") or ""
    extra_me = body.get("me_names")
    if isinstance(extra_me, str):
        extra_me = [x.strip() for x in extra_me.replace("，", ",").split(",") if x.strip()]
    with LOCK:
        me = h.agent.me_names(extra_me)
    msgs = parse_chat(text, me, customer)
    return 200, {"messages": [m.to_dict() for m in msgs]}


def api_live_step(h, q, body):
    customer = (body.get("customer") or "客户").strip()
    text = body.get("text") or ""
    upto = int(body.get("upto") or 1)
    extra_me = body.get("me_names")
    if isinstance(extra_me, str):
        extra_me = [x.strip() for x in extra_me.replace("，", ",").split(",") if x.strip()]
    ag = h.agent
    with LOCK:
        me = ag.me_names(extra_me)
        msgs = parse_chat(text, me, customer)
        if not msgs:
            return 200, {"tips": []}
        r = ag.analyze(customer, msgs=msgs[:upto], use_llm=False, save=False, create_tickets=True)
        tips = list(r["hud_tips"])
        for t in r["terms"]:
            tip = f"📖{t['term']}：{(t.get('customer_explain') or t.get('explain', ''))[:24]}"
            tips.append(tip)
        return 200, {"tips": tips}


def api_hud_push(h, q, body):
    tips = [str(x) for x in (body.get("tips") or []) if x]
    mode = body.get("mode") or "fixed"
    title = body.get("title") or "AI 眼镜"
    ag = h.agent
    hud_cfg = ag.cfg.get("hud", {})
    with LOCK:
        if mode == "follow":
            cps = float(ag.store.get_setting("hud_follow_cps", hud_cfg.get("follow_cps_default", 5)))
        else:
            cps = float(hud_cfg.get("fixed_cps", 6))
    host = hud_cfg.get("socket_host", "127.0.0.1")
    port = int(hud_cfg.get("socket_port", 8765))
    payload = json.dumps({"title": title, "tips": tips, "mode": mode, "cps": cps}, ensure_ascii=False) + "\n"
    try:
        with socket.create_connection((host, port), timeout=3) as s:
            s.sendall(payload.encode("utf-8"))
        return 200, {"ok": True}
    except OSError as e:
        return 200, {"ok": False, "error": f"眼镜未连接（{host}:{port}，{e}）"}


# ======================= 全流程销售工作台 API =======================
def api_pipeline_stages(h, q, body):
    with LOCK:
        return 200, pipeline.get_stages(h.agent)


def api_pipeline_status(h, q, body):
    with LOCK:
        return 200, pipeline.stage_status(h.agent, q.get("customer") or "")


def api_pipeline_run(h, q, body):
    stage = (body.get("stage") or "").strip()
    customer = (body.get("customer") or "").strip()
    inputs = body.get("inputs") or {}
    use_llm = bool(body.get("use_llm", True))
    source = (body.get("source") or "form").strip()
    with LOCK:
        return 200, pipeline.run_stage(h.agent, stage, customer, inputs, use_llm=use_llm, source=source)


def api_pipeline_runs(h, q, body):
    customer = (q.get("customer") or "").strip()
    stage = (q.get("stage") or "").strip() or None
    ag = h.agent
    with LOCK:
        if stage == "lead":
            return 200, ag.store.list_runs(stage="lead")
        if not customer:
            return 200, []
        c = ag.store.get_customer(customer, create=False)
        if not c:
            return 200, []
        return 200, ag.store.list_runs(c["id"], stage)


def api_pipeline_get_run(h, q, body):
    rid = int(q.get("id") or 0)
    with LOCK:
        r = h.agent.store.get_run(rid)
    if not r:
        raise ValueError(f"运行记录 #{rid} 不存在")
    return 200, r


def api_pipeline_export(h, q, body):
    rid = int(q.get("id") or 0)
    with LOCK:
        r = h.agent.store.get_run(rid)
        path = Path(export_run(h.agent, rid))
        h.agent.store.log_event("export", customer_id=r.get("customer_id") if r else None,
                                skill=r.get("stage") if r else None, detail={"type": "pipeline_run", "run_id": rid})
    return _file_resp(path, DOCX_MIME, path.name)


# ======================= Skills / 对话 / 习惯与蒸馏 API =======================
def api_skills(h, q, body):
    with LOCK:
        keys = ("id", "skill_name", "display_name", "icon", "cmd", "aliases", "short",
                "description", "instructions", "folder", "order", "primary", "needs_customer")
        return 200, [{k: sk.get(k) for k in keys} for sk in h.agent.skills]


def api_chat_send(h, q, body):
    customer = (body.get("customer") or "").strip()
    text = (body.get("text") or "").strip()
    skill = (body.get("skill") or "").strip() or None
    inputs = dict(body.get("inputs") or {})
    source = (body.get("source") or "").strip() or None
    use_llm = bool(body.get("use_llm", True))

    ag = h.agent
    with LOCK:
        routed = False
        reason = ""
        if not skill:
            skill, reason = pipeline.route_text(ag, text)
            routed = True
            source = "auto"
        else:
            source = source or "picker"

        cust = ag.store.get_customer(customer, create=False) if customer else None
        cid = cust["id"] if cust else None

        if not skill:
            if not text:
                raise ValueError("请输入内容或选择一个 Skill")
            uid, uts = ag.store.add_chat(cid, "user", text)
            sug_meta = {"type": "suggest", "suggestions": list(pipeline.LINEAR_ORDER)}
            aid, ats = ag.store.add_chat(cid, "assistant", "我没判断出要调用哪个 Skill，请选择：", meta=sug_meta)
            return 200, {
                "user": {"id": uid, "role": "user", "content": text, "skill": None, "meta": {}, "created_at": uts},
                "assistant": {"id": aid, "role": "assistant", "content": "我没判断出要调用哪个 Skill，请选择：",
                              "skill": None, "run_id": None, "meta": sug_meta, "created_at": ats},
            }

        smap = pipeline.stage_map(ag)
        meta = smap.get(skill)
        if not meta:
            raise ValueError(f"未知的 Skill：{skill}")
        primary = meta.get("primary") or ""
        if text and primary and not str(inputs.get(primary) or "").strip():
            inputs[primary] = text

        res = pipeline.run_stage(ag, skill, customer, inputs, use_llm=use_llm, source=source)

        cust_after = ag.store.get_customer(customer, create=False) if customer else None
        cid_after = cust_after["id"] if cust_after else None
        cmd = meta.get("cmd") or skill
        user_content = f"/{cmd} {text}".strip() if not routed else (text or f"/{cmd}")
        uid, uts = ag.store.add_chat(cid_after, "user", user_content, skill=skill, meta={"source": source})
        asst_meta = {"type": "result", "routed": routed, "reason": reason}
        asst_content = res.get("summary") or res.get("title") or ""
        aid, ats = ag.store.add_chat(cid_after, "assistant", asst_content, skill=skill, run_id=res.get("run_id"), meta=asst_meta)
        return 200, {
            "user": {"id": uid, "role": "user", "content": user_content, "skill": skill, "meta": {"source": source}, "created_at": uts},
            "assistant": {"id": aid, "role": "assistant", "content": asst_content, "skill": skill,
                          "run_id": res.get("run_id"), "meta": asst_meta, "created_at": ats, "result": res},
        }


def api_chat_history(h, q, body):
    customer = (q.get("customer") or "").strip()
    ag = h.agent
    with LOCK:
        if not customer:
            return 200, ag.store.chat_history(None, limit=30)
        c = ag.store.get_customer(customer, create=False)
        if not c:
            return 200, []
        return 200, ag.store.chat_history(c["id"], limit=30)


def api_events(h, q, body):
    kind = (body.get("kind") or "").strip()
    if kind not in CLIENT_EVENT_KINDS:
        raise ValueError(f"不允许的事件类型：{kind}")
    skill = (body.get("skill") or "").strip() or None
    customer = (body.get("customer") or "").strip()
    detail = body.get("detail") or {}
    ag = h.agent
    with LOCK:
        c = ag.store.get_customer(customer, create=False) if customer else None
        eid = ag.store.log_event(kind, customer_id=c["id"] if c else None, skill=skill, source="client", detail=detail)
        return 200, {"ok": True, "id": eid}


def api_customer_deal(h, q, body):
    name = (body.get("name") or "").strip()
    status = (body.get("status") or "").strip()
    if not name:
        raise ValueError("缺少客户名")
    ag = h.agent
    with LOCK:
        c = ag.store.get_customer(name, create=False)
        if not c:
            raise ValueError(f"没有客户「{name}」")
        out = ag.store.set_deal_status(c["id"], status)
        ag.store.log_event("deal_status", customer_id=c["id"], source="manual", detail={"status": status})
        return 200, {"ok": True, "name": name, **out}


def api_journey(h, q, body):
    with LOCK:
        return 200, insights.journey(h.agent, q.get("customer") or "")


def api_insights(h, q, body):
    with LOCK:
        return 200, insights.insights(h.agent)


def api_distill(h, q, body):
    name = body.get("name") or "我的销售方法论"
    slug = body.get("slug") or "my-sales-playbook"
    use_llm = bool(body.get("use_llm", False))
    with LOCK:
        built = insights.build_skill(h.agent, name, slug, use_llm=use_llm)
        return 200, {
            "slug": built["slug"],
            "skill_md": built["skill_md"],
            "files": [f"{built['slug']}/SKILL.md"] + [f"{built['slug']}/{k}" for k in built["files"]],
        }


def api_distill_export(h, q, body):
    name = q.get("name") or "我的销售方法论"
    slug = q.get("slug") or "my-sales-playbook"
    use_llm = q.get("use_llm") == "1"
    with LOCK:
        data, filename = insights.export_skill_zip(h.agent, name, slug, use_llm=use_llm)
    quoted = urllib.parse.quote(filename)
    headers = {
        "Content-Type": ZIP_MIME,
        "Content-Disposition": f'attachment; filename="skill.zip"; filename*=UTF-8\'\'{quoted}',
    }
    return ("file", 200, headers, data)


def api_pipeline_roleplay(h, q, body):
    customer = (body.get("customer") or "").strip()
    scenario = (body.get("scenario") or "").strip()
    difficulty = (body.get("difficulty") or "挑剔").strip()
    history = body.get("history") or []
    action = (body.get("action") or "").strip()
    use_llm = bool(body.get("use_llm", True))
    with LOCK:
        return 200, pipeline.roleplay(h.agent, customer, scenario, difficulty, history, action, use_llm=use_llm)


def api_customers_create(h, q, body):
    names = body.get("names") or []
    created = []
    with LOCK:
        for n in names:
            nm = str(n or "").strip()
            if nm:
                h.agent.store.get_customer(nm, create=True)
                if nm not in created:
                    created.append(nm)
    return 200, {"created": created}


# ======================= 大模型设置 API =======================
def _llm_payload(ag):
    llm = ag.llm
    key = llm.api_key or ""
    if not key:
        masked = ""
    elif len(key) > 8:
        masked = key[:3] + "****" + key[-4:]
    else:
        masked = "****"
    return {
        "provider": llm.provider,
        "model": llm.model,
        "base_url": llm.base_url,
        "temperature": llm.temperature,
        "timeout": llm.timeout,
        "has_key": bool(key),
        "key_masked": masked,
        "key_source": llm.key_source,
        "enabled": llm.enabled,
        "presets": LLM_PRESETS,
    }


def api_settings_llm_get(h, q, body):
    with LOCK:
        return 200, _llm_payload(h.agent)


def api_settings_llm_set(h, q, body):
    provider = (body.get("provider") or "none").strip().lower()
    if provider not in VALID_PROVIDERS:
        raise ValueError(f"不支持的模型提供商：{provider}")
    model = (body.get("model") or "").strip()
    base_url = (body.get("base_url") or "").strip()
    temperature = float(body.get("temperature", 0.3))
    if not (0.0 <= temperature <= 2.0):
        raise ValueError("temperature 需在 0 到 2 之间")
    timeout = int(body.get("timeout", 90))
    if not (5 <= timeout <= 300):
        raise ValueError("timeout 需在 5 到 300 秒之间")
    api_key = (body.get("api_key") or "").strip()
    clear_key = bool(body.get("clear_key", False))

    ag = h.agent
    with LOCK:
        saved = dict(ag.store.get_setting("llm_config") or {})
        saved.update({
            "provider": provider,
            "model": model,
            "base_url": base_url,
            "temperature": temperature,
            "timeout": timeout,
        })
        if clear_key:
            saved.pop("api_key", None)
            ag.cfg.setdefault("llm", {}).pop("api_key", None)
        elif api_key:
            saved["api_key"] = api_key
        ag.store.set_setting("llm_config", saved)
        ag.cfg.setdefault("llm", {}).update(saved)
        ag.reload_llm()
        return 200, _llm_payload(ag)


def api_settings_llm_test(h, q, body):
    with LOCK:
        merged = dict(h.agent.cfg.get("llm") or {})
    provider = (body.get("provider") or merged.get("provider") or "none").strip().lower()
    if provider == "none":
        return 200, {"ok": False, "error": "当前为规则引擎（未启用大模型）"}
    merged["provider"] = provider
    if "model" in body:
        merged["model"] = (body.get("model") or "").strip()
    if "base_url" in body:
        merged["base_url"] = (body.get("base_url") or "").strip()
    if body.get("api_key"):
        merged["api_key"] = body["api_key"].strip()
    if body.get("clear_key"):
        merged.pop("api_key", None)
    if "temperature" in body:
        merged["temperature"] = float(body["temperature"])
    timeout = int(body.get("timeout") or merged.get("timeout") or 20)
    merged["timeout"] = min(max(timeout, 5), 20)

    llm = LLM({"llm": merged})
    if not llm.enabled:
        return 200, {"ok": False, "error": "请先填写模型名称和 API Key"}
    t0 = time.time()
    try:
        reply = llm.chat("你是连接测试助手。", "请只回复：OK")
        ms = int((time.time() - t0) * 1000)
        return 200, {"ok": True, "latency_ms": ms, "reply": (reply or "").strip()[:100]}
    except (LLMError, Exception) as e:
        return 200, {"ok": False, "error": str(e)}


ROUTES = {
    ("GET", "/api/auth/status"): api_auth_status,
    ("POST", "/api/auth/login"): api_auth_login,
    ("POST", "/api/auth/logout"): api_auth_logout,
    ("GET", "/api/status"): api_status,
    ("POST", "/api/analyze"): api_analyze,
    ("GET", "/api/customers"): api_customers,
    ("GET", "/api/customer"): api_customer,
    ("POST", "/api/customers/create"): api_customers_create,
    ("GET", "/api/kb/sources"): api_kb_sources,
    ("POST", "/api/kb/upload"): api_kb_upload,
    ("POST", "/api/kb/remove"): api_kb_remove,
    ("GET", "/api/kb/search"): api_kb_search,
    ("GET", "/api/kb/products"): api_kb_products,
    ("GET", "/api/kb/glossary"): api_kb_glossary,
    ("GET", "/api/tickets"): api_tickets,
    ("POST", "/api/tickets/reply"): api_tickets_reply,
    ("POST", "/api/tickets/close"): api_tickets_close,
    ("GET", "/api/explain"): api_explain,
    ("GET", "/api/export/profile"): api_export_profile,
    ("GET", "/api/export/minutes"): api_export_minutes,
    ("POST", "/api/settings/hud"): api_settings_hud,
    ("GET", "/api/settings/llm"): api_settings_llm_get,
    ("POST", "/api/settings/llm"): api_settings_llm_set,
    ("POST", "/api/settings/llm/test"): api_settings_llm_test,
    ("POST", "/api/live/parse"): api_live_parse,
    ("POST", "/api/live/step"): api_live_step,
    ("POST", "/api/hud/push"): api_hud_push,
    ("GET", "/api/pipeline/stages"): api_pipeline_stages,
    ("GET", "/api/pipeline/status"): api_pipeline_status,
    ("POST", "/api/pipeline/run"): api_pipeline_run,
    ("GET", "/api/pipeline/runs"): api_pipeline_runs,
    ("GET", "/api/pipeline/run"): api_pipeline_get_run,
    ("GET", "/api/pipeline/export"): api_pipeline_export,
    ("POST", "/api/pipeline/roleplay"): api_pipeline_roleplay,
    ("GET", "/api/skills"): api_skills,
    ("POST", "/api/chat/send"): api_chat_send,
    ("GET", "/api/chat/history"): api_chat_history,
    ("POST", "/api/events"): api_events,
    ("POST", "/api/customer/deal"): api_customer_deal,
    ("GET", "/api/journey"): api_journey,
    ("GET", "/api/insights"): api_insights,
    ("POST", "/api/distill"): api_distill,
    ("GET", "/api/distill/export"): api_distill_export,
}
RAW_BODY_PATHS = {"/api/kb/upload"}
PUBLIC_API_PATHS = {"/api/auth/status", "/api/auth/login", "/api/auth/logout"}
MIME[".webmanifest"] = "application/manifest+json; charset=utf-8"


class WebHandler(BaseHTTPRequestHandler):
    agent = None

    def log_message(self, fmt, *args):
        print(f"[Web] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)

    def _send_json(self, status, obj):
        data = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        for k, v in (getattr(self, "_extra_headers", None) or {}).items():
            self.send_header(k, v)
        self._extra_headers = {}
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_raw(self, status, headers, data):
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _serve_static(self, rel):
        rel = urllib.parse.unquote(rel)
        if "\\" in rel or "\x00" in rel:
            self._send_json(404, {"error": "未找到文件"})
            return
        base = STATIC_DIR.resolve()
        target = (base / rel).resolve()
        if not target.is_file() or not target.is_relative_to(base):
            self._send_json(404, {"error": "未找到文件"})
            return
        _, status, headers, data = _file_resp(target)
        headers["Cache-Control"] = "no-cache"
        self._send_raw(status, headers, data)

    def _dispatch(self, method):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        if method == "GET" and path == "/":
            self._serve_static("index.html")
            return
        if method == "GET" and path.startswith("/static/"):
            self._serve_static(path[len("/static/"):])
            return

        fn = ROUTES.get((method, path))
        if not fn:
            self._send_json(404, {"error": f"接口不存在：{method} {path}"})
            return

        if path not in PUBLIC_API_PATHS and auth.auth_enabled(self.agent.cfg):
            pw = auth.get_access_password(self.agent.cfg)
            tok = auth.extract_request_token(self.headers)
            if not auth.verify_token(tok, pw):
                self._send_json(401, {"error": "请先输入访问密码登录", "auth_required": True})
                return

        qs = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items()}
        body = {}
        if method == "POST":
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_UPLOAD:
                self._send_json(400, {"error": "请求体超过 50MB 限制"})
                return
            raw = self.rfile.read(length) if length > 0 else b""
            if path in RAW_BODY_PATHS:
                body = raw
            elif raw:
                try:
                    body = json.loads(raw.decode("utf-8"))
                except Exception as e:
                    self._send_json(400, {"error": f"JSON 格式错误：{e}"})
                    return

        try:
            res = fn(self, qs, body)
            if isinstance(res, tuple) and res and res[0] == "file":
                _, status, headers, data = res
                self._send_raw(status, headers, data)
            else:
                status, obj = res
                self._send_json(status, obj)
        except (ValueError, FileNotFoundError, RuntimeError, KeyError) as e:
            self._send_json(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            self._send_json(500, {"error": repr(e)})

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")


def make_server(agent, host="127.0.0.1", port=8000):
    class BoundHandler(WebHandler):
        pass

    BoundHandler.agent = agent
    try:
        httpd = ThreadingHTTPServer((host, port), BoundHandler)
    except OSError as e:
        print(f"⚠ 端口 {port} 无法绑定（{e}），自动切换随机端口……", flush=True)
        httpd = ThreadingHTTPServer((host, 0), BoundHandler)
    actual_port = httpd.server_address[1]
    return httpd, f"http://{host}:{actual_port}/"


def serve(agent, host="127.0.0.1", port=8000, open_browser=True):
    httpd, url = make_server(agent, host, port)
    print(f"🌐 ToB 销售 Agent Web 界面已启动：{url}（按 Ctrl+C 停止）", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nWeb 服务已停止", flush=True)
    finally:
        httpd.server_close()
