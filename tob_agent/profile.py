"""客户画像：从对话中增量抽取（企业层 / 个人层 / 需求层），每条信息记录来源与时间。"""
import re

from .memory import now
from .parser import customer_text

INDUSTRY = {
    "汽车电子": ["汽车", "车规", "新能源车", "整车", "BMS", "电驱", "OBC", "车载"],
    "光伏储能": ["光伏", "逆变器", "储能", "PCS"],
    "消费电子": ["手机", "耳机", "平板", "穿戴", "消费类", "TWS"],
    "服务器/通信": ["服务器", "数据中心", "基站", "通信", "交换机", "GPU", "AI"],
    "工控": ["工控", "PLC", "变频器", "伺服"],
    "电源": ["电源", "适配器", "充电器", "快充"],
    "医疗": ["医疗"],
}
COMPETITORS = ["村田", "Murata", "TDK", "三星电机", "国巨", "Yageo", "太阳诱电", "风华", "宇阳", "三环", "KEMET", "基美", "AVX", "京瓷"]
CONCERNS = {"价格": ["价格", "贵", "便宜", "成本", "报价"], "交期": ["交期", "货期", "缺货", "现货", "排到"],
            "质量/可靠性": ["质量", "失效", "可靠", "稳定", "掉容"], "认证": ["车规", "AEC", "认证", "PPAP"],
            "替代/国产化": ["替代", "国产", "第二供应商"], "账期": ["账期", "付款方式"]}
COMPANY_RE = re.compile(r"([\u4e00-\u9fa5A-Za-z]{2,12}(?:科技|电子|半导体|微电子|电气|汽车|能源|集团|股份|有限公司))")
ROLE_MAP = [("采购", "采购", "把关者（商务）"), ("硬件", "硬件工程师", "技术影响者/使用者"),
            ("研发", "研发", "技术影响者"), ("FAE", "FAE", "技术影响者"), ("品质", "品质", "把关者（质量）"),
            ("总监", "总监", "决策者/高影响者"), ("经理", "经理", "影响者"), ("老板", "老板", "最终决策者"),
            ("总经理", "总经理", "最终决策者")]
REPORT_UP = ["跟领导", "跟老板", "汇报", "领导那边", "审批", "开会讨论"]


def extract_profile(msgs, needs=None, interest_topics=()):
    cu = customer_text(msgs)
    p = {"企业": {}, "个人": {}, "需求": {}}

    companies = sorted(set(COMPANY_RE.findall(cu)))
    if companies:
        p["企业"]["公司"] = companies
    ind = [k for k, kws in INDUSTRY.items() if any(w.lower() in cu.lower() for w in kws)]
    if ind:
        p["企业"]["行业/应用"] = ind
    stage_kw = [k for k in ["新项目", "量产", "试产", "立项", "下季度", "明年", "招标"] if k in cu]
    if stage_kw:
        p["企业"]["项目节点"] = stage_kw

    names = [m.speaker for m in msgs if not m.is_me]
    if names:
        nm = names[0]
        if nm.endswith("工"):
            p["个人"]["角色"] = ["工程师（称呼推断）"]
            p["个人"]["决策角色"] = ["技术影响者/使用者"]
        elif nm.endswith("总"):
            p["个人"]["角色"] = ["管理层（称呼推断）"]
            p["个人"]["决策角色"] = ["决策者/高影响者"]
    for kw, role, dm in ROLE_MAP:
        if re.search(rf"我(是|做|负责|在|主要负责)[^，。,.\n]{{0,6}}{kw}", cu):
            p["个人"]["角色"] = [role]
            p["个人"]["决策角色"] = [dm]
    if any(k in cu for k in REPORT_UP):
        p["个人"].setdefault("决策角色", []).append("非最终决策人（需向上汇报）")

    cu_msgs = [m.content for m in msgs if not m.is_me]
    if cu_msgs:
        avg = sum(len(x) for x in cu_msgs) / len(cu_msgs)
        style = []
        if avg < 12:
            style.append("简洁直接（偏 D 型）")
        if len(re.findall(r"哈哈|😄|😂|!|！", cu)) >= 2:
            style.append("热情外向（偏 I 型）")
        if len(re.findall(r"规格|曲线|参数|测试|数据|报告", cu)) >= 2:
            style.append("注重细节和数据（偏 C 型）")
        if style:
            p["个人"]["沟通风格"] = style
    interests = [t for t in interest_topics if t in cu]
    if interests:
        p["个人"]["兴趣"] = interests

    comp = [c for c in COMPETITORS if c.lower() in cu.lower()]
    if comp:
        p["需求"]["现用供应商"] = comp
    conc = [k for k, kws in CONCERNS.items() if any(w.lower() in cu.lower() for w in kws)]
    if conc:
        p["需求"]["关注点"] = conc
    for n in needs or []:
        spec = " ".join(x for x in [n.get("part"), n.get("package"), n.get("cap"),
                                    f"{n['volt']:g}V" if n.get("volt") else None,
                                    n.get("dielectric"), "车规" if n.get("auto_grade") else None] if x)
        if spec:
            p["需求"].setdefault("需求规格", []).append(spec)
        if n.get("qty"):
            p["需求"].setdefault("用量", []).append(f"{spec}：{n['qty']:,} pcs")
    return p


def merge_profile(old, new, source):
    """把新抽取的信息合并进旧画像：值去重，记录来源和时间。"""
    merged = {sec: {k: list(v) for k, v in fields.items()} for sec, fields in (old or {}).items()}
    t = now()
    for sec, fields in new.items():
        for field, values in fields.items():
            if isinstance(values, str):
                values = [values]
            cur = merged.setdefault(sec, {}).setdefault(field, [])
            existing = {e["v"] for e in cur}
            for v in values:
                if v and v not in existing:
                    cur.append({"v": v, "src": source, "t": t})
                    existing.add(v)
    return merged


def profile_brief(profile):
    lines = []
    for sec, fields in (profile or {}).items():
        for field, entries in fields.items():
            if entries:
                lines.append(f"{sec}·{field}：{'、'.join(e['v'] for e in entries)}")
    return lines
