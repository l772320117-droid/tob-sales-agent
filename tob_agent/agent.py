"""Agent 编排：把解析、阶段识别、机会窗口、画像、知识库、工单、大模型串起来。"""
import json
import re

from .config import load_rules, resolve
from .friend import analyze_friend
from .kb import KnowledgeBase, to_num
from .llm import LLM, LLMError
from .memory import Store
from .parser import parse_chat, transcript
from .profile import extract_profile, merge_profile, profile_brief
from .signals import detect_windows, engagement
from .skills import load_skills
from .stage import ORDER, detect_sales_step, detect_stage
from .tickets import TicketCenter

MLCC_PKGS = {"01005", "0201", "0402", "0603", "0805", "1206", "1210", "1812", "2220"}
PROMISE_RE = re.compile(r"(稍后|马上|明天|今天|下午|回头|尽快|等下|一会儿?|回去|今晚|这周)(就)?.{0,10}?(发|给|安排|确认|寄|报|出|申请|查|问|汇报|联系)")
CUSTOMER_ACT_RE = re.compile(r"(先|可以).{0,6}(寄|发|测试|试)|汇报|讨论|评估|下单|安排")


def need_desc(n):
    parts = [n.get("part"), n.get("category"), n.get("package"), n.get("cap"),
             f"{n['volt']:g}V" if n.get("volt") else None, n.get("dielectric"), "车规" if n.get("auto_grade") else None]
    return " ".join(p for p in parts if p)


def summarize(msgs):
    ours = [m.content for m in msgs if m.is_me and PROMISE_RE.search(m.content)]
    theirs = [m.content for m in msgs if not m.is_me and CUSTOMER_ACT_RE.search(m.content)]
    last = next((m.content for m in reversed(msgs) if not m.is_me), "")
    return {"消息数": len(msgs), "我方承诺": ours, "客户动作": theirs, "客户最后一句": last}


class SalesAgent:
    def __init__(self, cfg):
        self.cfg = cfg
        self.store = Store(resolve(cfg, cfg.get("db_path", "data/tob.db")))
        saved_llm = self.store.get_setting("llm_config")
        if isinstance(saved_llm, dict):
            cfg.setdefault("llm", {}).update(saved_llm)
        self.kb = KnowledgeBase(self.store)
        self.llm = LLM(cfg)
        self.tickets = TicketCenter(self.store, cfg)
        self.sales_rules = load_rules(cfg, "sales_stages")
        self.friend_rules = load_rules(cfg, "friend_stages")
        self.window_rules = load_rules(cfg, "windows")
        self.skills = load_skills(cfg)

    def reload_llm(self):
        self.llm = LLM(self.cfg)

    def me_names(self, extra=None):
        names = list(self.cfg.get("me_names", ["我"]))
        if extra:
            names += [x for x in extra if x not in names]
        return names

    # ======================= 销售主流程分析 =======================
    def analyze(self, customer, text=None, me_names=None, channel="微信", use_llm=True,
                save=True, create_tickets=None, msgs=None):
        me_names = me_names or self.me_names()
        msgs = msgs if msgs is not None else parse_chat(text or "", me_names, customer)
        if not msgs:
            raise ValueError("没有解析到任何消息，请检查聊天记录格式")
        create_tickets = save if create_tickets is None else create_tickets
        cust = self.store.get_customer(customer)

        metrics = engagement(msgs)
        windows = detect_windows(msgs, metrics, self.window_rules)
        stage = detect_stage(msgs, metrics, self.sales_rules, prev=cust["sales_stage"])
        step = detect_sales_step(msgs, self.sales_rules, prev=cust["sales_step"] or None)
        terms = self.kb.detect_terms("\n".join(m.content for m in msgs))
        needs = [n for m in msgs if not m.is_me for n in self.kb.extract_needs(m.content)]
        products, ticket_specs = self._match_products(needs)
        profile_new = extract_profile(msgs, needs, self.friend_rules.get("interest_topics", []))

        r = {
            "customer": customer, "channel": channel, "engine": "规则引擎",
            "metrics": metrics, "stage": stage, "sales_step": step, "windows": windows,
            "terms": terms, "products": products, "summary": summarize(msgs),
            "replies": [], "tickets": [],
        }
        r["suggestions"] = self._suggest(stage, windows, products, ticket_specs)
        r["hud_tips"] = self._hud(stage, windows, products)

        if use_llm and self.llm.enabled:
            try:
                self._llm_enhance(r, msgs, cust, profile_new)
                r["engine"] = f"规则引擎 + 大模型（{self.llm.provider}/{self.llm.model}）"
            except LLMError as e:
                r["llm_error"] = str(e)

        conv_id = None
        if save:
            conv_id, _ = self.store.save_conversation(cust["id"], channel, "sales", text or transcript(msgs), msgs)
        if create_tickets:
            r["tickets"] = [self.tickets.create(cust["id"], conversation_id=conv_id, **s) for s in ticket_specs]
        r["profile"] = merge_profile(cust["profile"], profile_new, f"对话#{conv_id}" if conv_id else "实时")
        if save:
            self.store.update_customer(cust["id"], sales_stage=r["stage"]["name"], sales_step=r["sales_step"],
                                       profile=r["profile"])
            r["conversation_id"] = conv_id
            self.store.save_analysis(conv_id, "sales", r)
        return r

    def _match_products(self, needs):
        out, specs = [], []
        hours = self.cfg.get("tickets", {}).get("reply_promise_hours", 2)
        for n in needs:
            desc, qty = need_desc(n), n.get("qty")
            rows = self.kb.find_products(n)
            item = {"need": desc, "qty": qty, "raw": n["raw"], "matches": []}
            for p in rows[:3]:
                f = p["f"]
                stock = to_num(f.get("stock"))
                stock = None if stock is None or stock != stock else int(stock)
                item["matches"].append({
                    "part": f.get("part"), "category": f.get("category"),
                    "spec": " ".join(x for x in [f.get("package"), f.get("cap"), f.get("volt"), f.get("dielectric"), f.get("cert")] if x),
                    "stock": stock, "price": f.get("price"), "moq": f.get("moq"), "leadtime": f.get("leadtime"),
                    "enough": stock is None or not qty or stock >= qty,
                })
            category = n.get("category") or ("MLCC" if n.get("package") in MLCC_PKGS or n.get("dielectric") else None)
            qty_txt = f"，用量 {qty:,} pcs" if qty else ""
            answers = [] if rows else [a for a in self.kb.search_docs(desc, k=1, kinds=("answer",)) if a["score"] >= 0.6]
            if answers:
                item["status"] = "产品表无此型号，但部门已答复过 → 直接引用"
                item["answer"] = answers[0]["text"]
            elif not rows:
                kind = "竞品料号替代" if n.get("part") else "产品未收录"
                specs.append({"kind": kind, "category": category,
                              "content": f"客户需求：{desc}{qty_txt}。原话：「{n['raw']}」，请确认是否有对应/替代料号及报价。"})
                item["status"] = "知识库无匹配 → 提交工单"
                item["buffer"] = f"「{desc} 这颗我跟产品线确认一下最新信息，{hours} 小时内回复您。」"
            elif qty and not any(m["enough"] for m in item["matches"]):
                stocks = "、".join(f"{m['part']} 库存 {m['stock']:,}" for m in item["matches"])
                specs.append({"kind": "库存不足", "category": category,
                              "content": f"客户需求：{desc}{qty_txt}；候选 {stocks}，请确认排产/调货/交期。"})
                item["status"] = "有匹配但库存不足 → 提交工单"
                item["buffer"] = f"「这颗现货有一部分，剩下的我跟供应链确认交期，{hours} 小时内给您准确答复。」"
            else:
                item["status"] = "有匹配，可直接推荐"
            out.append(item)
        return out, specs

    def _suggest(self, stage, windows, products, specs):
        s = [f"【阶段目标·{stage['name']}】{stage['goal']}"]
        for w in windows[:4]:
            s.append(f"【{w['name']}】{w['advice']}")
        for p in products:
            ok = [m for m in p["matches"] if m["enough"]]
            if ok:
                m = ok[0]
                s.append(f"【可推荐】{m['part']}（{m['spec']}）库存 {m['stock']:,}，单价 ¥{m['price']}，MOQ {m['moq']}，交期 {m['leadtime']} 周")
            if p.get("buffer"):
                s.append(f"【缓冲话术】{p['buffer']}")
        if stage.get("templates"):
            s.append(f"【参考话术】{stage['templates'][0]}")
        return s

    def _hud(self, stage, windows, products):
        tips = [stage["hud"]]
        tips += [w["hud"] for w in windows if w["open_now"]][:3]
        for p in products:
            ok = [m for m in p["matches"] if m["enough"]]
            if ok:
                tips.append(f"✅{ok[0]['part']} 库存{ok[0]['stock']:,} ¥{ok[0]['price']}")
            elif p.get("answer"):
                tips.append(f"💡{p['need']} 部门已答复，见详情")
            elif p["matches"]:
                tips.append(f"⚠{p['need']} 库存不足，已转供应链")
            else:
                tips.append(f"⏳{p['need']} 已转产品线确认")
        return tips[:6]

    def _llm_enhance(self, r, msgs, cust, profile_new):
        stages_brief = [{k: s[k] for k in ("name", "goal", "allowed", "taboo", "upgrade_when")} for s in self.sales_rules["stages"]]
        last_cu = "\n".join(m.content for m in msgs if not m.is_me)[-500:]
        kb_ctx = [c["text"] for c in self.kb.search_docs(last_cu, k=3)]
        system = (
            "你是资深的半导体（电容）ToB 销售教练，帮助销售分析与客户的对话。"
            "严格依据给定的关系阶段规则：客户大阶段为 陌生人→熟人→客户，陌生人/客户阶段以提供安全感和价值为主，熟人阶段以提供价值为主。"
            "产品与价格只能引用给定的产品匹配结果和知识库，不得编造型号、库存和价格。回复话术要符合话术风格指南。"
        )
        user = json.dumps({
            "关系阶段规则": stages_brief,
            "话术风格指南": self.kb.style_text(),
            "知识库片段": kb_ctx,
            "已有客户画像": profile_brief(cust["profile"]),
            "规则引擎初步结果": {
                "关系阶段": r["stage"]["name"], "依据": r["stage"]["evidence"], "历史阶段": cust["sales_stage"],
                "销售环节": r["sales_step"], "回应强度": r["metrics"],
                "机会窗口": [{k: w[k] for k in ("name", "evidence", "advice")} for w in r["windows"]],
                "产品匹配": r["products"], "术语": [t["term"] for t in r["terms"]],
            },
            "聊天记录": transcript(msgs, limit=60),
            "输出格式": {
                "relation_stage": "陌生人|熟人|客户", "stage_confidence": "0~1", "stage_evidence": "引用客户原话说明理由",
                "sales_step": "首次触达|需求挖掘|送样/测试|方案报价|谈判/异议|成交|交付维护",
                "extra_windows": [{"name": "规则没识别到的机会窗口", "evidence": "原话", "advice": "建议", "hud": "≤16字"}],
                "profile_updates": {"企业": {"字段": ["值"]}, "个人": {"字段": ["值"]}, "需求": {"字段": ["值"]}},
                "extra_terms": [{"term": "知识库未收录的专业术语", "explain": "给销售的解释", "customer_explain": "给客户的通俗版", "extra": "可补充的卖点"}],
                "suggested_replies": ["2~3 条可直接发送的下一句回复"],
                "hud_tips": ["给智能眼镜的提示，每条≤16字，最多5条"],
                "summary": "一句话总结本次对话", "todos": ["待办事项"],
            },
        }, ensure_ascii=False)
        out = self.llm.chat_json(system, user)

        st = out.get("relation_stage")
        if st in ORDER and st != r["stage"]["name"]:
            prev = cust["sales_stage"]
            if not (prev in ORDER and ORDER.index(prev) > ORDER.index(st)):
                s = next(x for x in self.sales_rules["stages"] if x["name"] == st)
                r["stage"].update({"name": st, "goal": s["goal"], "allowed": s["allowed"], "taboo": s["taboo"],
                                   "upgrade_when": s["upgrade_when"], "templates": s["templates"], "hud": s["hud"],
                                   "next": ORDER[ORDER.index(st) + 1] if st != ORDER[-1] else "朋友模块"})
        if out.get("stage_evidence"):
            r["stage"]["llm_evidence"] = out["stage_evidence"]
        if out.get("stage_confidence"):
            try:
                r["stage"]["confidence"] = round(float(out["stage_confidence"]), 2)
            except (TypeError, ValueError):
                pass
        if out.get("sales_step"):
            r["sales_step"] = out["sales_step"]
        names = {w["name"] for w in r["windows"]}
        for w in out.get("extra_windows") or []:
            if w.get("name") and w["name"] not in names:
                r["windows"].append({"id": "llm", "name": w["name"], "type": "opportunity", "keywords": [],
                                     "evidence": w.get("evidence", ""), "open_now": True,
                                     "advice": w.get("advice", ""), "hud": w.get("hud", "")})
        for sec, fields in (out.get("profile_updates") or {}).items():
            if isinstance(fields, dict):
                for k, v in fields.items():
                    vals = v if isinstance(v, list) else [v]
                    profile_new.setdefault(sec, {}).setdefault(k, []).extend(str(x) for x in vals if x)
        known = {t["term"].lower() for t in r["terms"]}
        for t in out.get("extra_terms") or []:
            if t.get("term") and t["term"].lower() not in known:
                r["terms"].append({**t, "source": "大模型（非官方口径）"})
        r["replies"] = out.get("suggested_replies") or []
        if out.get("hud_tips"):
            r["hud_tips"] = [str(x)[:20] for x in out["hud_tips"]][:5]
        r["summary"]["一句话总结"] = out.get("summary", "")
        r["summary"]["待办"] = out.get("todos", [])

    # ======================= 朋友模块（独立） =======================
    def friend(self, customer, text, me_names=None, channel="微信", use_llm=True, save=True):
        me_names = me_names or self.me_names()
        msgs = parse_chat(text, me_names, customer)
        if not msgs:
            raise ValueError("没有解析到任何消息")
        cust = self.store.get_customer(customer)
        prev, data = self.store.get_friend_state(cust["id"])
        r = analyze_friend(msgs, self.friend_rules, prev)
        r["customer"] = customer
        r["engine"] = "规则引擎"
        r["replies"] = []
        if use_llm and self.llm.enabled:
            try:
                st = next(s for s in self.friend_rules["stages"] if s["name"] == r["stage"])
                out = self.llm.chat_json(
                    "你是擅长人际关系的销售教练。现在处于「朋友模块」，与销售无关，绝对不要把话题引回推销。",
                    json.dumps({"当前朋友阶段": st, "战术完成情况": r["checklist"], "对方兴趣": r["topics"],
                                "聊天记录": transcript(msgs, 40),
                                "输出格式": {"suggested_replies": ["2~3 条下一句回复"], "hud_tips": ["≤16字，最多4条"],
                                             "observations": "对方性格/情绪观察"}}, ensure_ascii=False))
                r["replies"] = out.get("suggested_replies") or []
                if out.get("hud_tips"):
                    r["hud_tips"] = [str(x)[:20] for x in out["hud_tips"]][:4]
                r["observations"] = out.get("observations", "")
                r["engine"] = f"规则引擎 + 大模型（{self.llm.provider}/{self.llm.model}）"
            except LLMError as e:
                r["llm_error"] = str(e)
        if save:
            conv_id, _ = self.store.save_conversation(cust["id"], channel, "friend", text, msgs)
            topics = sorted(set(data.get("topics", [])) | set(r["topics"]))
            self.store.set_friend_state(cust["id"], r["stage"], {"topics": topics, "checklist": r["checklist"]})
            self.store.save_analysis(conv_id, "friend", r)
            r["all_topics"] = topics
            r["conversation_id"] = conv_id
        return r

    # ======================= 术语解释 =======================
    def explain(self, term):
        g = self.kb.lookup_term(term)
        if g:
            return g
        docs = self.kb.search_docs(term, k=2, kinds=("doc", "answer"))
        if self.llm.enabled:
            try:
                out = self.llm.chat_json(
                    "你是半导体与电子元器件专家，向销售解释专业术语。",
                    json.dumps({"术语": term, "知识库参考": [d["text"] for d in docs],
                                "输出格式": {"term": term, "explain": "给销售的专业解释", "customer_explain": "给客户的通俗版",
                                             "extra": "和电容销售相关、可以顺势补充的点"}}, ensure_ascii=False))
                return {**out, "source": "大模型（非官方口径）"}
            except LLMError as e:
                return {"term": term, "explain": f"大模型调用失败：{e}", "source": "错误"}
        if docs:
            return {"term": term, "explain": docs[0]["text"][:300], "source": f"知识库文档：{docs[0]['name']}"}
        return None
