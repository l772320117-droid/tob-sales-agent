"""客户大阶段识别：陌生人 → 熟人 → 客户；以及销售流程环节识别。"""
from .parser import customer_text

ORDER = ["陌生人", "熟人", "客户"]


def detect_stage(msgs, metrics, rules, prev=None):
    text = customer_text(msgs).lower()
    stages = {s["name"]: s for s in rules["stages"]}
    hits = {name: [k for k in s["signals"] if k.lower() in text] for name, s in stages.items()}

    if len(hits["客户"]) >= 1:
        detected, conf = "客户", min(0.6 + 0.1 * len(hits["客户"]), 0.95)
        why = f"出现成交/交付信号：{'、'.join(hits['客户'])}"
    elif metrics["score"] >= rules.get("acquaintance_engagement", 55) or len(hits["熟人"]) >= 2:
        detected, conf = "熟人", min(0.5 + 0.08 * len(hits["熟人"]) + metrics["score"] / 400, 0.9)
        why = f"回应强度 {metrics['score']} 分；熟人信号：{'、'.join(hits['熟人']) or '无'}"
    else:
        detected, conf = "陌生人", 0.6
        why = f"回应强度 {metrics['score']} 分，防备信号：{'、'.join(hits['陌生人']) or '无'}"

    note = ""
    final = detected
    if prev in ORDER and ORDER.index(prev) > ORDER.index(detected):
        final = prev
        note = f"本次对话表现像「{detected}」，但历史已到「{prev}」，保持不降级（如关系变冷请留意）"

    s = stages[final]
    nxt = ORDER[ORDER.index(final) + 1] if final != ORDER[-1] else "朋友模块"
    return {
        "name": final, "detected": detected, "previous": prev, "confidence": round(conf, 2),
        "evidence": why, "note": note, "goal": s["goal"], "allowed": s["allowed"], "taboo": s["taboo"],
        "next": nxt, "upgrade_when": s["upgrade_when"], "templates": s["templates"], "hud": s["hud"],
    }


def detect_sales_step(msgs, rules, prev=None):
    text = customer_text(msgs).lower() + "\n" + "\n".join(m.content for m in msgs if m.is_me).lower()
    names = [s["name"] for s in rules["sales_steps"]]
    best = None
    for s in rules["sales_steps"]:
        if any(k.lower() in text for k in s["keywords"]):
            best = s["name"]  # 取走得最远的环节
    if prev in names and (best is None or names.index(prev) > names.index(best)):
        return prev
    return best or "首次触达"
