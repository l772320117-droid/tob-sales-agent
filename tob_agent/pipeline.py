"""全流程销售工作台引擎：7 个 Skill 环节 + 独立销售陪练，离线规则为主、大模型增强。"""
import copy
import datetime
import json
import re
import time

from .config import resolve
from .export import _latest_analysis
from .kb import KnowledgeBase, to_num
from .llm import LLMError
from .parser import Message, parse_chat
from .profile import extract_profile, merge_profile, profile_brief

LINEAR_ORDER = ["lead", "research", "outreach", "discovery", "proposal", "objection", "closing"]
STEP_TO_STAGE = {
    "首次触达": "outreach",
    "需求挖掘": "discovery",
    "送样/测试": "discovery",
    "方案报价": "proposal",
    "谈判/异议": "objection",
    "成交": "closing",
    "交付维护": "closing",
}

ROLEPLAY_META = {
    "id": "roleplay", "name": "销售陪练", "icon": "🎭", "cmd": "陪练", "aliases": ["销售陪练", "roleplay"],
    "short": "模拟不同难度的客户实战对练，自动逐句反馈并生成复盘评分",
    "goal": "在见客户前通过模拟对话磨练提问、控场与异议应对能力",
    "needs_customer": True, "primary": "", "interactive": True,
    "inputs": [
        {"name": "scenario", "label": "演练场景", "type": "select", "options_key": "roleplay_scenarios"},
        {"name": "difficulty", "label": "客户难度", "type": "select", "options": ["温和", "挑剔", "强硬"], "default": "挑剔"},
    ],
}


def load_pipeline_rules(agent):
    rel = agent.cfg.get("rules", {}).get("pipeline", "rules/pipeline.json")
    with open(resolve(agent.cfg, rel), encoding="utf-8") as f:
        return json.load(f)


def stage_metas(agent):
    metas = []
    for sk in getattr(agent, "skills", []) or []:
        m = copy.deepcopy(sk)
        m["id"] = sk["handler"]
        m["name"] = sk.get("display_name") or sk.get("name") or sk["handler"]
        m.setdefault("interactive", False)
        metas.append(m)
    metas.append(copy.deepcopy(ROLEPLAY_META))
    return metas


def stage_map(agent):
    return {m["id"]: m for m in stage_metas(agent)}


def get_stages(agent):
    rules = load_pipeline_rules(agent)
    opts = {
        "industries": list(rules.get("industry_profiles", {}).keys()),
        "angles": list(rules.get("outreach", {}).get("angles", {}).keys()),
        "closing_phases": list(rules.get("closing", {}).get("plans", {}).keys()),
        "roleplay_scenarios": list(rules.get("roleplay", {}).get("scenarios", {}).keys()),
    }
    defaults = {
        "validity_days": rules.get("quote", {}).get("validity_days", 15),
    }
    out = []
    for s in stage_metas(agent):
        item = copy.deepcopy(s)
        item.pop("instructions", None)
        for inp in item.get("inputs") or []:
            ok = inp.pop("options_key", None)
            if ok:
                inp["options"] = opts.get(ok, [])
                if inp["type"] == "select" and inp["options"] and "default" not in inp:
                    inp["default"] = inp["options"][0]
            dk = inp.pop("default_key", None)
            if dk:
                inp["default"] = defaults.get(dk)
        out.append(item)
    return out


def route_text(agent, text):
    """根据自由文本自动路由到最匹配的 Skill（未命中返回 (None, '')）。"""
    text = (text or "").strip()
    if not text:
        return None, ""
    msgs = parse_chat(text, agent.me_names(), "客户")
    if len(msgs) >= 3 and any(m.is_me for m in msgs) and any(not m.is_me for m in msgs):
        return "discovery", "检测到聊天记录"

    low = text.lower()
    hits_by_id = {}
    for sk in getattr(agent, "skills", []) or []:
        hits = [t for t in (sk.get("triggers") or []) if t.lower() in low]
        hits_by_id[sk["id"]] = (hits, int(sk.get("order", 99)))

    if hits_by_id.get("objection", ([], 99))[0]:
        kws = hits_by_id["objection"][0]
        return "objection", f"命中关键词：{'、'.join(kws[:3])}"

    needs = KnowledgeBase.extract_needs(text)
    prop_hits = hits_by_id.get("proposal", ([], 99))[0]
    if needs or prop_hits:
        parts = []
        if needs:
            parts.append("识别到电容规格")
        if prop_hits:
            parts.append(f"命中关键词：{'、'.join(prop_hits[:3])}")
        return "proposal", "；".join(parts)

    best_id, best_hits, best_order = None, [], 999
    for sid, (hits, order) in hits_by_id.items():
        if hits and (len(hits) > len(best_hits) or (len(hits) == len(best_hits) and order < best_order)):
            best_id, best_hits, best_order = sid, hits, order
    if best_id:
        return best_id, f"命中关键词：{'、'.join(best_hits[:3])}"
    return None, ""


def _next_stage(stage_id):
    if stage_id in LINEAR_ORDER:
        idx = LINEAR_ORDER.index(stage_id)
        return LINEAR_ORDER[idx + 1] if idx + 1 < len(LINEAR_ORDER) else None
    return None


def _match_products_by_apps(agent, app_keywords, limit=5):
    if not app_keywords:
        return []
    matched = []
    for p in agent.kb.products():
        app = p["f"].get("application") or ""
        if any(k in app for k in app_keywords):
            matched.append(p["f"])
        if len(matched) >= limit:
            break
    return matched


def _profile_vals(profile, sec, field):
    entries = ((profile or {}).get(sec) or {}).get(field) or []
    return [e["v"] for e in entries if e.get("v")]


# ============================ 7 个环节离线逻辑 ============================
def _run_lead(agent, rules, customer, inputs):
    ind_map = rules["industry_profiles"]
    scoring = rules["lead_scoring"]
    selected = inputs.get("industries") or []
    if isinstance(selected, str):
        selected = [x.strip() for x in selected.replace("，", ",").split(",") if x.strip()]
    selected = [x for x in selected if x in ind_map]
    focus = (inputs.get("focus") or "MLCC").strip()
    region = (inputs.get("region") or "全国").strip()
    cand_raw = (inputs.get("candidates") or "").strip()

    target_inds = selected or list(ind_map.keys())
    roles = []
    search_tips = []
    for ind in target_inds:
        for r in ind_map[ind]["roles"]:
            if r not in roles:
                roles.append(r)
        for s in ind_map[ind]["search"]:
            if s not in search_tips:
                search_tips.append(s)

    sections = [
        {"type": "kv", "title": "理想客户画像（ICP）", "items": [
            ["目标行业", "、".join(selected) if selected else "全部行业"],
            ["主推产品/关注点", focus],
            ["目标区域", region],
            ["关键决策链", "；".join(roles[:6])],
        ]},
    ]
    actions = []
    hud_tips = [f"🔎线索：聚焦{'/'.join(target_inds[:2])}"]

    lines = [l.strip() for l in cand_raw.splitlines() if l.strip()]
    if lines:
        rows = []
        ab_names = []
        sig_kws = scoring["signals"]["keywords"]
        size_kws = scoring["size"]["keywords"]
        all_prods = agent.kb.products()

        for line in lines:
            comp = re.split(r"[\s,，;；/]+", line)[0]
            low = line.lower()
            matched_ind = None
            ind_hits = []
            for ind in target_inds:
                kws = [k for k in ind_map[ind]["keywords"] if k.lower() in low]
                if kws:
                    matched_ind = ind
                    ind_hits = kws
                    break
            score = 0
            reasons = []
            rec_parts = []
            if matched_ind:
                score += scoring["industry"]
                reasons.append(f"行业命中({'/'.join(ind_hits[:2])})+{scoring['industry']}")
                app_kws = ind_map[matched_ind]["app_keywords"]
                for p in all_prods:
                    app = p["f"].get("application") or ""
                    if any(ak in app for ak in app_kws):
                        rec_parts.append(p["f"].get("part") or "")
                        if len(rec_parts) >= 3:
                            break
                if rec_parts:
                    score += scoring["product_fit"]
                    reasons.append(f"产品匹配+{scoring['product_fit']}")
            s_hits = [k for k in sig_kws if k in line]
            if s_hits:
                score += scoring["signals"]["score"]
                reasons.append(f"活跃信号({'/'.join(s_hits[:2])})+{scoring['signals']['score']}")
            sz_hits = [k for k in size_kws if k in line]
            if sz_hits:
                score += scoring["size"]["score"]
                reasons.append(f"规模信号({'/'.join(sz_hits[:2])})+{scoring['size']['score']}")

            grade = "A" if score >= scoring["grades"]["A"] else ("B" if score >= scoring["grades"]["B"] else "C")
            if grade in ("A", "B") and comp and comp not in ab_names:
                ab_names.append(comp)
            rows.append((score, [comp, matched_ind or "未匹配", str(score), grade, "、".join(rec_parts) or "-", "；".join(reasons) or "暂无明显信号"]))

        rows.sort(key=lambda x: -x[0])
        sections.append({
            "type": "table", "title": "候选线索评分表",
            "columns": ["公司", "匹配行业", "评分", "等级", "推荐产品", "依据"],
            "rows": [r for _, r in rows],
        })
        if ab_names:
            actions.append({"type": "create_customers", "label": f"导入 A/B 级线索为客户（{len(ab_names)} 家）", "names": ab_names})
            hud_tips.append(f"⭐A/B级线索 {len(ab_names)} 家，优先触达")
        summary = f"已评估 {len(lines)} 家候选公司，其中 A/B 级 {len(ab_names)} 家"
    else:
        for ind in target_inds[:3]:
            prof = ind_map[ind]
            prods = _match_products_by_apps(agent, prof["app_keywords"], limit=4)
            prod_str = "、".join(p.get("part", "") for p in prods) or "（请先上传产品库）"
            sections.append({
                "type": "kv", "title": f"行业切入指南 · {ind}",
                "items": [
                    ["典型痛点", "；".join(prof["pains"])],
                    ["决策链角色", "、".join(prof["roles"])],
                    ["推荐切入产品", prod_str],
                ],
            })
        summary = f"已生成 {len(target_inds)} 个目标行业的 ICP 与找客指南"

    sections.append({"type": "list", "title": "线索来源与搜索建议", "items": search_tips[:8]})
    return {
        "title": f"线索挖掘 · {focus}", "summary": summary, "sections": sections,
        "hud_tips": hud_tips, "actions": actions, "tags": selected or ["全部行业"],
    }


def _run_research(agent, rules, customer, inputs, cust):
    company = (inputs.get("company") or "").strip()
    material = (inputs.get("material") or "").strip()
    text = f"{company}\n{material}".strip()
    if not text:
        raise ValueError("请输入目标公司名称或公开资料")

    msgs = [Message(customer, text, False)]
    needs = KnowledgeBase.extract_needs(text)
    new_prof = extract_profile(msgs, needs, agent.friend_rules.get("interest_topics", []))
    if company:
        new_prof["企业"].setdefault("公司", [])
        if company not in new_prof["企业"]["公司"]:
            new_prof["企业"]["公司"].insert(0, company)
    merged = merge_profile(cust["profile"], new_prof, "客户调研")
    agent.store.update_customer(cust["id"], profile=merged)

    kv_fields = [
        ("公司", "企业", "公司"),
        ("行业/应用", "企业", "行业/应用"),
        ("项目节点", "企业", "项目节点"),
        ("现用供应商", "需求", "现用供应商"),
        ("关注点", "需求", "关注点"),
        ("需求规格", "需求", "需求规格"),
        ("决策角色", "个人", "决策角色"),
    ]
    card_items = [[label, "、".join(_profile_vals(merged, sec, fld)) or "-"] for label, sec, fld in kv_fields]

    ind_map = rules["industry_profiles"]
    matched_inds = _profile_vals(merged, "企业", "行业/应用")
    pains, roles, app_kws = [], [], []
    for ind in matched_inds:
        if ind in ind_map:
            pains.extend(x for x in ind_map[ind]["pains"] if x not in pains)
            roles.extend(x for x in ind_map[ind]["roles"] if x not in roles)
            app_kws.extend(x for x in ind_map[ind]["app_keywords"] if x not in app_kws)
    if not matched_inds:
        pains = ["交期不稳定、旺季缺货风险", "降本与第二供应商导入需求", "高可靠性验证与 FAE 响应速度"]
        roles = ["硬件工程师", "品质工程师", "采购经理", "研发/项目负责人"]

    prods = _match_products_by_apps(agent, app_kws, limit=5) if app_kws else [p["f"] for p in agent.kb.products()[:5]]
    prod_rows = [
        [p.get("part", ""), " ".join(x for x in [p.get("package"), p.get("cap"), p.get("volt"), p.get("dielectric"), p.get("cert")] if x),
         p.get("stock", ""), f"¥{p.get('price', '')}"]
        for p in prods
    ]

    pqs = rules["profile_questions"]
    missing_qs = []
    for fld, sec in [("行业/应用", "企业"), ("项目节点", "企业"), ("现用供应商", "需求"), ("用量", "需求"), ("决策角色", "个人"), ("关注点", "需求")]:
        if not _profile_vals(merged, sec, fld) and fld in pqs:
            missing_qs.append(f"【待补·{fld}】{pqs[fld]}")

    sections = [
        {"type": "kv", "title": "调研卡片（已更新客户画像）", "items": card_items},
        {"type": "list", "title": "可能痛点", "items": pains},
        {"type": "list", "title": "决策链待梳理", "items": roles},
        {"type": "table", "title": "推荐切入产品", "columns": ["型号", "规格", "库存", "单价"], "rows": prod_rows},
        {"type": "list", "title": "待确认问题", "items": missing_qs or ["核心画像字段已较完整，可直接进入触达或需求挖掘"]},
    ]
    hud_tips = [f"🧭调研：{customer} · {'/'.join(matched_inds) or '待定行业'}", f"❓待补 {len(missing_qs)} 项关键信息"]
    return {
        "title": f"客户调研 · {customer}",
        "summary": f"识别行业：{'、'.join(matched_inds) or '未明确'}；推荐 {len(prod_rows)} 款切入产品，画像已更新",
        "sections": sections, "hud_tips": hud_tips, "tags": matched_inds,
    }


def _run_outreach(agent, rules, customer, inputs, cust):
    out_r = rules["outreach"]
    channel = inputs.get("channel") or "微信"
    angles = out_r["angles"]
    angle = inputs.get("angle") if inputs.get("angle") in angles else next(iter(angles))
    product = (inputs.get("product") or "MLCC").strip()
    extra = (inputs.get("extra") or "").strip()

    scripts = [t.format(name=customer, product=product) for t in angles[angle]]
    if extra:
        scripts.append(f"{customer}您好，结合您提到的「{extra[:30]}」，我整理了对应的 {product} 选型与现货方案，方便发您参考一下吗？")

    cadence_rows = [[c["day"], c["action"], c["content"]] for c in out_r["cadence"]]
    ch_tips = out_r["channel_tips"].get(channel, out_r["channel_tips"]["微信"])
    stranger = next((s for s in agent.sales_rules["stages"] if s["name"] == "陌生人"), agent.sales_rules["stages"][0])

    sections = [
        {"type": "copy", "title": f"开场话术（{angle} · {channel}）", "items": scripts},
        {"type": "table", "title": "20 天跟进节奏", "columns": ["节点", "动作", "内容"], "rows": cadence_rows},
        {"type": "list", "title": f"{channel} 触达建议", "items": ch_tips},
        {"type": "list", "title": "陌生人阶段禁忌", "items": stranger["taboo"]},
    ]
    return {
        "title": f"首次触达 · {customer}（{angle}）",
        "summary": f"已生成 {len(scripts)} 条 {channel} 开场话术与 5 步跟进节奏",
        "sections": sections, "hud_tips": [stranger["hud"]], "tags": [angle, channel],
    }


def _run_discovery(agent, rules, customer, inputs, cust, use_llm):
    chat = (inputs.get("chat") or "").strip()
    me = (inputs.get("me") or "我").strip()
    channel = inputs.get("channel") or "微信"

    analysis = None
    profile = cust["profile"]
    hud_tips = ["💡需求挖掘：用 SPIN 挖痛点量化影响"]
    if chat:
        me_list = agent.me_names([x.strip() for x in me.replace("，", ",").split(",") if x.strip()])
        analysis = agent.analyze(customer, chat, me_list, channel, use_llm=use_llm)
        profile = analysis["profile"]
        hud_tips = analysis["hud_tips"]

    need_sec = (profile or {}).get("需求") or {}
    need_items = [[k, "、".join(e["v"] for e in v)] for k, v in need_sec.items() if v]
    if not need_items:
        need_items = [["提示", "暂无已记录的需求，可在下方 SPIN 清单中逐项确认"]]

    spin = rules["spin"]
    spin_rows = []
    for k, label in [("S", "S·现状"), ("P", "P·痛点"), ("I", "I·影响"), ("N", "N·需求")]:
        for q in spin.get(k, [])[:2]:
            spin_rows.append([label, q])

    pqs = rules["profile_questions"]
    for fld, sec in [("行业/应用", "企业"), ("项目节点", "企业"), ("现用供应商", "需求"), ("用量", "需求"), ("决策角色", "个人"), ("关注点", "需求")]:
        if not _profile_vals(profile, sec, fld) and fld in pqs:
            spin_rows.append([f"补全·{fld}", pqs[fld]])

    next_steps = [
        "优先确认具体规格（封装/容值/耐压/介质）与月用量，以便进入方案报价",
        "了解现有供应商的痛点（交期/价格/认证），争取以第二供应商身份送样测试",
        "摸清决策链（研发/品质/采购/领导），提前准备汇报资料",
    ]
    sections = [
        {"type": "kv", "title": "当前需求清单", "items": need_items},
        {"type": "table", "title": "SPIN 提问与补全清单", "columns": ["类型", "建议提问"], "rows": spin_rows},
        {"type": "list", "title": "下一步推进", "items": next_steps},
    ]
    res = {
        "title": f"需求挖掘 · {customer}",
        "summary": ("已分析聊天记录并提炼需求，" if analysis else "基于已有画像，") + f"生成 {len(spin_rows)} 条 SPIN 提问",
        "sections": sections, "hud_tips": hud_tips,
        "tags": ["含聊天分析"] if chat else ["基于画像"],
    }
    if analysis:
        res["analysis"] = analysis
    return res


def _run_proposal(agent, rules, customer, inputs, cust):
    qcfg = rules["quote"]
    needs_text = (inputs.get("needs") or "").strip()
    if not needs_text:
        specs = _profile_vals(cust["profile"], "需求", "需求规格")
        qtys = _profile_vals(cust["profile"], "需求", "用量")
        needs_text = "；".join(qtys or specs)
    needs = KnowledgeBase.extract_needs(needs_text) if needs_text else []
    if not needs:
        raise ValueError("没有识别到产品规格，请输入如 0805 10uF 50V X7R 20k")

    try:
        extra_disc = float(inputs.get("discount") or 0)
    except (TypeError, ValueError):
        extra_disc = 0.0
    extra_disc = max(0.0, min(50.0, extra_disc))
    try:
        validity = int(inputs.get("validity") or qcfg["validity_days"])
    except (TypeError, ValueError):
        validity = qcfg["validity_days"]

    items, ticket_specs = agent._match_products(needs)
    tiers = sorted(qcfg["tiers"], key=lambda x: x["moq_multiple"])
    today = datetime.date.today()
    valid_until = (today + datetime.timedelta(days=validity)).isoformat()

    rows = []
    total = 0.0
    quoted_count = 0
    for item in items:
        matches = item["matches"]
        if matches:
            chosen = next((m for m in matches if m["enough"]), matches[0])
            moq_n = to_num(chosen.get("moq"))
            moq = int(moq_n) if moq_n and moq_n == moq_n else 1000
            qty = item.get("qty") or moq
            unit_n = to_num(chosen.get("price"))
            unit = unit_n if unit_n is not None and unit_n == unit_n else 0.0
            tier_disc = 0.0
            for t in tiers:
                if qty >= moq * t["moq_multiple"]:
                    tier_disc = float(t["discount"])
            final_unit = unit * (1.0 - tier_disc) * (1.0 - extra_disc / 100.0)
            amount = final_unit * qty
            total += amount
            quoted_count += 1
            stock_txt = f"现货充足（{chosen['stock']:,}）" if chosen["enough"] else f"库存不足（{chosen['stock']:,}）"
            rows.append([
                chosen["part"], chosen["spec"], f"{qty:,}", f"¥{unit:.4f}",
                f"{int(round(tier_disc * 100))}%", f"¥{final_unit:.4f}", f"¥{amount:,.2f}",
                str(chosen.get("leadtime") or "-"), stock_txt,
            ])
        else:
            qty_txt = f"{item['qty']:,}" if item.get("qty") else "-"
            rows.append(["待确认", item["need"], qty_txt, "-", "-", "-", "-", "-", item["status"]])

    created_tickets = [agent.tickets.create(cust["id"], **sp) for sp in ticket_specs]
    need_approval = extra_disc > qcfg["max_discount_no_approval"]
    approval_txt = f"需审批（超过销售直批上限 {qcfg['max_discount_no_approval']}%）" if need_approval else "无需审批"

    sections = [
        {"type": "kv", "title": "报价概要", "items": [
            ["客户", customer],
            ["报价日期", today.isoformat()],
            ["有效期至", f"{valid_until}（{validity} 天）"],
            ["报价总金额", f"¥{total:,.2f}"],
            ["额外折扣", f"{extra_disc:g}%"],
            ["审批状态", approval_txt],
        ]},
        {"type": "table", "title": "报价明细",
         "columns": ["型号", "规格", "数量", "标准单价", "阶梯折扣", "成交单价", "金额", "交期(周)", "库存状态"],
         "rows": rows},
        {"type": "list", "title": "商务条款", "items": qcfg["terms"]},
    ]
    if created_tickets:
        sections.append({
            "type": "table", "title": "已提交部门工单",
            "columns": ["编号", "部门", "类型", "内容"],
            "rows": [[f"#{t['id']}", t["department"], t["kind"], t["content"]] for t in created_tickets],
        })

    send_script = (
        f"{customer}您好，您要的 {len(items)} 项电容规格报价已整理好，总金额约 ¥{total:,.2f}（含 13% 增值税，有效期 {validity} 天至 {valid_until}）。"
        + ("其中缺货/待确认规格已同步产品线和供应链核查，2 小时内补充答复您。" if created_tickets else "现货规格可尽快安排寄样和测试。")
        + "您先过目，用量或交期有调整随时告诉我。"
    )
    sections.append({"type": "copy", "title": "报价发送话术", "items": [send_script]})

    return {
        "title": f"方案报价 · {customer}",
        "summary": f"共 {len(items)} 项需求（已报价 {quoted_count} 项），总金额 ¥{total:,.2f}",
        "sections": sections,
        "hud_tips": [f"💰总价¥{total:.0f}·{len(items)}项"],
        "tags": [f"折扣{extra_disc:g}%", f"{len(items)}项"],
    }


def _run_objection(agent, rules, customer, inputs, cust):
    text = (inputs.get("objection") or "").strip()
    if not text:
        raise ValueError("请输入客户的异议原话")
    low = text.lower()
    scored = []
    for ob in rules["objections"]:
        hits = [k for k in ob["keywords"] if k.lower() in low]
        if hits:
            scored.append((len(hits), ob, hits))
    scored.sort(key=lambda x: -x[0])

    note = ""
    if scored:
        picked = [x[1] for x in scored[:2]]
    else:
        fallback = next((o for o in rules["objections"] if o["name"] == "再考虑/拖延"), rules["objections"][0])
        picked = [fallback]
        note = "（未明确识别具体异议类型，按通用思路应对）"

    sections = []
    hud_tips = []
    for ob in picked:
        prefix = f"【{ob['name']}】"
        sections.append({"type": "text", "title": f"{prefix}真实顾虑{note}", "text": ob["insight"]})
        sections.append({"type": "list", "title": f"{prefix}应对四步", "items": ob["approach"]})
        sections.append({"type": "copy", "title": f"{prefix}推荐话术", "items": ob["scripts"]})
        sections.append({"type": "list", "title": f"{prefix}禁忌", "items": ob["taboo"]})
        hud_tips.append(ob["hud"])
        note = ""

    names = [o["name"] for o in picked]
    return {
        "title": f"异议处理 · {customer}（{'、'.join(names)}）",
        "summary": f"识别异议：{'、'.join(names)}，已生成四步拆解与回应话术",
        "sections": sections, "hud_tips": hud_tips, "tags": names,
    }


def _run_closing(agent, rules, customer, inputs, cust):
    cl = rules["closing"]
    plans = cl["plans"]
    phase = inputs.get("phase") if inputs.get("phase") in plans else next(iter(plans))
    date_s = (inputs.get("date") or "").strip()
    try:
        base = datetime.date.fromisoformat(date_s) if date_s else datetime.date.today()
    except ValueError:
        base = datetime.date.today()
    note = (inputs.get("note") or "").strip()

    plan_rows = [
        [(base + datetime.timedelta(days=int(p["offset"]))).isoformat(), p["task"], p["detail"]]
        for p in plans[phase]
    ]
    last = _latest_analysis(agent, cust["id"], "sales")
    promises = (last.get("summary") or {}).get("我方承诺", []) if last else []
    open_tickets = agent.store.q(
        "SELECT id, department, kind, content FROM tickets WHERE customer_id=? AND status='open' ORDER BY id DESC",
        (cust["id"],),
    )

    sections = [
        {"type": "table", "title": f"维护计划 · {phase}", "columns": ["日期", "任务", "说明"], "rows": plan_rows},
        {"type": "list", "title": "我方待兑现承诺", "items": promises or ["暂无未兑现承诺记录"]},
    ]
    if open_tickets:
        sections.append({
            "type": "table", "title": "未关闭工单",
            "columns": ["编号", "部门", "类型", "内容"],
            "rows": [[f"#{t['id']}", t["department"], t["kind"], t["content"]] for t in open_tickets],
        })
    if note:
        sections.append({"type": "text", "title": "本次备注", "text": note})
    sections.append({"type": "list", "title": "成交检查清单", "items": cl["checklist"]})
    sections.append({"type": "copy", "title": "转介绍话术", "items": [s.replace("X工", customer) for s in cl["referral"]]})

    first_task = plans[phase][0]["task"] if plans[phase] else phase
    return {
        "title": f"成交维护 · {customer}（{phase}）",
        "summary": f"以 {base.isoformat()} 为基准生成 {len(plan_rows)} 个交付维护节点，待处理工单 {len(open_tickets)} 条",
        "sections": sections, "hud_tips": [f"📅下个节点：{first_task}"], "tags": [phase],
    }


# ============================ 大模型增强 ============================
VALID_TYPES = {"kv", "list", "copy", "table", "text"}


def _llm_enhance(agent, meta, customer, inputs, result):
    cust = agent.store.get_customer(customer, create=False) if customer else None
    system = (
        f"你是资深半导体电容 ToB 销售专家。当前环节「{meta['name']}」，目标：{meta['goal']}。"
        "只基于给定数据，不编造型号、库存和价格。"
    )
    if meta.get("instructions"):
        sk_name = meta.get("skill_name") or meta["id"]
        system += f"\n\n## Skill 指令（{sk_name}）\n" + meta["instructions"][:3000]
    user = json.dumps({
        "环节": meta["name"],
        "客户": customer or "（线索筛选）",
        "已有客户画像": profile_brief(cust["profile"]) if cust else [],
        "本次输入": inputs,
        "规则引擎初步输出": result["sections"],
        "话术风格指南": agent.kb.style_text(),
        "输出格式": {
            "sections": [
                {"type": "kv|list|copy|table|text", "title": "小节标题",
                 "items": "kv为[[k,v]], list/copy为[str]", "columns": "table列名", "rows": "table行", "text": "text内容"}
            ],
            "hud_tips": ["给智能眼镜的简短提示，每条≤16字，最多5条"],
        },
    }, ensure_ascii=False, default=str)
    try:
        out = agent.llm.chat_json(system, user)
        for sec in out.get("sections") or []:
            if not isinstance(sec, dict) or sec.get("type") not in VALID_TYPES or not sec.get("title"):
                continue
            cleaned = dict(sec)
            cleaned["title"] = "🤖 " + str(cleaned["title"]).lstrip("🤖 ").strip()
            result["sections"].append(cleaned)
        if out.get("hud_tips"):
            result["hud_tips"] = [str(x)[:20] for x in out["hud_tips"] if x][:5]
        result["engine"] = f"规则引擎 + 大模型（{agent.llm.provider}/{agent.llm.model}）"
    except LLMError as e:
        result["llm_error"] = str(e)


# ============================ 统一入口 ============================
def run_stage(agent, stage, customer, inputs, use_llm=True, source="form"):
    smap = stage_map(agent)
    if stage not in smap:
        raise ValueError(f"未知的销售环节：{stage}")
    meta = smap[stage]
    customer = (customer or "").strip()
    if meta["needs_customer"] and not customer:
        raise ValueError("请先选择客户")
    if stage == "roleplay":
        raise ValueError("销售陪练请使用互动接口")

    t0 = time.time()
    rules = load_pipeline_rules(agent)
    inputs = inputs or {}
    cust = agent.store.get_customer(customer) if customer else None

    if stage == "lead":
        res = _run_lead(agent, rules, customer, inputs)
    elif stage == "research":
        res = _run_research(agent, rules, customer, inputs, cust)
    elif stage == "outreach":
        res = _run_outreach(agent, rules, customer, inputs, cust)
    elif stage == "discovery":
        res = _run_discovery(agent, rules, customer, inputs, cust, use_llm)
    elif stage == "proposal":
        res = _run_proposal(agent, rules, customer, inputs, cust)
    elif stage == "objection":
        res = _run_objection(agent, rules, customer, inputs, cust)
    elif stage == "closing":
        res = _run_closing(agent, rules, customer, inputs, cust)
    else:
        raise ValueError(f"不支持的环节：{stage}")

    res["stage"] = stage
    res["next"] = _next_stage(stage)
    res.setdefault("engine", "规则引擎")
    res.setdefault("hud_tips", [])
    res.setdefault("tags", [])

    if use_llm and agent.llm.enabled and stage != "discovery":
        _llm_enhance(agent, meta, customer, inputs, res)

    cid = cust["id"] if cust else None
    rid, ts = agent.store.save_run(cid, stage, inputs, res)
    res["run_id"] = rid
    res["created_at"] = ts

    dur_ms = int((time.time() - t0) * 1000)
    ev_detail = {
        "run_id": rid,
        "title": res.get("title", ""),
        "summary": res.get("summary", ""),
        "tags": res.get("tags") or [],
        "duration_ms": dur_ms,
        "engine": res.get("engine", "规则引擎"),
        "inputs": {k: str(v)[:80] for k, v in inputs.items()},
    }
    if res.get("llm_error"):
        ev_detail["llm_error"] = res["llm_error"]
    agent.store.log_event("skill_run", customer_id=cid, skill=stage, source=source, detail=ev_detail)

    if stage == "closing" and cust and (cust.get("deal_status") or "跟进中") == "跟进中":
        agent.store.set_deal_status(cid, "赢单")
        agent.store.log_event("deal_status", customer_id=cid, skill="closing", source="auto", detail={"status": "赢单"})

    return res


# ============================ 销售陪练（独立互动） ============================
def roleplay(agent, customer, scenario, difficulty, history, action, use_llm=True):
    customer = (customer or "").strip()
    if not customer:
        raise ValueError("请先选择客户")
    cust = agent.store.get_customer(customer)
    rules = load_pipeline_rules(agent)["roleplay"]
    scenarios = rules["scenarios"]
    if scenario not in scenarios:
        scenario = next(iter(scenarios))
    if difficulty not in ("温和", "挑剔", "强硬"):
        difficulty = "挑剔"
    sc = scenarios[scenario]
    lines = sc["lines"]
    history = history or []

    def llm_persona_reply(prompt_msg):
        sys_p = (
            f"你正在扮演半导体电容采购/研发客户「{customer}」。场景：{scenario}；性格难度：{difficulty}。"
            f"客户背景：{'；'.join(profile_brief(cust['profile'])) or '新能源/电子制造企业'}。"
            "保持角色，回复≤50字，中文，不要跳出角色，不要做教练点评。"
        )
        return agent.llm.chat(sys_p, prompt_msg).strip()

    if action == "start":
        opening = sc["opening"][difficulty]
        if use_llm and agent.llm.enabled:
            try:
                opening = llm_persona_reply(f"请按「{scenario}」场景、{difficulty}态度说出你的第一句话。")
            except LLMError:
                pass
        return {"reply": opening, "turn": 0, "done": False}

    if action == "reply":
        cu_turns = sum(1 for m in history if m.get("role") == "customer")
        last_me = next((m.get("content", "") for m in reversed(history) if m.get("role") == "me"), "")
        idx = max(0, min(cu_turns - 1, len(lines) - 1))
        exp_item = lines[idx]
        hits = [k for k in exp_item["expect"] if k.lower() in last_me.lower()]
        feedback = f"✅ 做到了：命中「{'、'.join(hits)}」" if hits else f"💡 提示：{exp_item['hint']}"

        done = cu_turns >= len(lines)
        if done:
            reply_txt = "好的，你先把资料发我，我们内部评估一下。"
        else:
            reply_txt = lines[cu_turns]["text"]
            if use_llm and agent.llm.enabled:
                try:
                    conv_s = "\n".join(f"{'销售' if m.get('role') == 'me' else '你'}：{m.get('content', '')}" for m in history[-8:])
                    reply_txt = llm_persona_reply(f"对话记录：\n{conv_s}\n请说出你的下一句回应：")
                except LLMError:
                    pass
        return {"reply": reply_txt, "feedback": feedback, "done": done}

    if action == "review":
        scoring = rules["scoring"]
        me_msgs = [m.get("content", "") for m in history if m.get("role") == "me"]
        n_me = max(len(me_msgs), 1)

        q_cnt = sum(1 for t in me_msgs if any(w in t for w in scoring["question_words"]))
        q_ratio = q_cnt / n_me
        s_q = 25 if q_ratio >= 0.4 else round(25 * q_ratio / 0.4)

        avg_len = sum(len(t) for t in me_msgs) / n_me if me_msgs else 0
        max_len = scoring["max_len"]
        s_len = 20 if avg_len <= max_len else max(5, round(20 * max_len / max(avg_len, 1)))

        hit_turns = 0
        checked = min(len(me_msgs), len(lines))
        for i in range(checked):
            if any(k.lower() in me_msgs[i].lower() for k in lines[i]["expect"]):
                hit_turns += 1
        s_hit = round(35 * hit_turns / max(checked, 1)) if checked else 0

        s_pace = 20
        pace_notes = []
        all_me = "\n".join(me_msgs)
        if scenario == "首次触达" and any(w in all_me for w in scoring["push_words"]):
            s_pace -= 10
            pace_notes.append("首次触达出现过早逼单词(-10)")
        if any(w in all_me for w in scoring["bad_words"]):
            s_pace -= 10
            pace_notes.append("出现贬低/负面词(-10)")
        s_pace = max(0, s_pace)

        total = s_q + s_len + s_hit + s_pace
        grade = "优秀" if total >= 85 else ("良好" if total >= 70 else ("合格" if total >= 60 else "需加强"))

        advices = []
        if s_q < 20:
            advices.append("多用开放式提问引导客户说出痛点和用量，不要只顾着讲产品")
        if s_len < 16:
            advices.append(f"单条回复偏长（平均 {avg_len:.0f} 字），建议控制在 {max_len} 字以内")
        if s_hit < 25:
            advices.append("多紧扣客户关切点（交期、认证、阶梯价、第二供应商）回应")
        if pace_notes:
            advices.extend(pace_notes)
        if not advices:
            advices.append("整体控场与提问节奏很好，可挑战更高难度或直接约见客户")

        res = {
            "stage": "roleplay", "next": None, "engine": "规则引擎",
            "title": f"销售陪练复盘 · {customer}（{scenario}/{difficulty}）",
            "summary": f"总分 {total}/100（{grade}），共对练 {len(me_msgs)} 轮",
            "sections": [
                {"type": "kv", "title": "总评", "items": [
                    ["演练场景", f"{scenario}（{difficulty}）"],
                    ["总分", f"{total} / 100"],
                    ["评级", grade],
                    ["发言轮数", str(len(me_msgs))],
                ]},
                {"type": "table", "title": "评分明细", "columns": ["维度", "得分", "满分", "说明"], "rows": [
                    ["提问能力", str(s_q), "25", f"含提问消息 {q_cnt}/{len(me_msgs)} 条"],
                    ["简洁度", str(s_len), "20", f"平均 {avg_len:.0f} 字（建议 ≤{max_len} 字）"],
                    ["关键点命中", str(s_hit), "35", f"命中 {hit_turns}/{checked} 轮核心要点"],
                    ["节奏把控", str(s_pace), "20", "；".join(pace_notes) or "节奏稳健，无禁忌词"],
                ]},
                {"type": "list", "title": "改进建议", "items": advices},
                {"type": "table", "title": "对练记录", "columns": ["角色", "内容"],
                 "rows": [["我" if m.get("role") == "me" else customer, m.get("content", "")] for m in history]},
            ],
            "hud_tips": [f"🎭陪练 {total}分({grade})"],
        }
        if use_llm and agent.llm.enabled:
            _llm_enhance(agent, stage_map(agent)["roleplay"], customer, {"scenario": scenario, "difficulty": difficulty, "history": history}, res)
        rid, ts = agent.store.save_run(cust["id"], "roleplay", {"scenario": scenario, "difficulty": difficulty}, res)
        res["run_id"] = rid
        res["created_at"] = ts
        agent.store.log_event(
            "roleplay_review", customer_id=cust["id"], skill="roleplay", source="form",
            detail={"run_id": rid, "score": total, "grade": grade, "scenario": scenario, "difficulty": difficulty},
        )
        return res

    raise ValueError(f"未知的陪练动作：{action}")


def stage_status(agent, customer):
    customer = (customer or "").strip()
    if not customer:
        return {"current": "lead", "counts": {}}
    c = agent.store.get_customer(customer, create=False)
    if not c:
        return {"current": "lead", "counts": {}}
    counts = agent.store.stage_counts(c["id"])
    step = c.get("sales_step") or ""
    current = STEP_TO_STAGE.get(step, "research") if step else "research"
    return {"current": current, "counts": counts}
