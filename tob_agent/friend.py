"""朋友模块（独立）：初始阶段 → 相互了解 → 建立共同利益 → 建立情感联系。

与客户阶段、销售流程完全解耦：有自己的规则文件、状态表和命令，只共用解析/存储/大模型基础设施。
"""
from .parser import customer_text, me_text


def _hits(text, kws):
    low = text.lower()
    return [k for k in kws if k.lower() in low]


def analyze_friend(msgs, rules, prev=None):
    cu, me = customer_text(msgs), me_text(msgs)
    stages = rules["stages"]
    names = [s["name"] for s in stages]
    need = rules.get("upgrade_hits", 2)

    # 阶段判断：从高到低，客户侧信号达到阈值即认为进入该阶段（初始阶段为默认）
    detected, sig = names[0], {}
    for s in stages:
        sig[s["name"]] = _hits(cu, s["signals"])
    for s in reversed(stages[1:]):
        if len(sig[s["name"]]) >= need:
            detected = s["name"]
            break
    final = detected
    if prev in names and names.index(prev) > names.index(detected):
        final = prev
    st = stages[names.index(final)]

    # 当前阶段战术完成度检查
    checklist = []
    for t in st["tactics"]:
        src = me if t["by"] == "me" else cu
        h = _hits(src, t["keywords"])
        checklist.append({"name": t["name"], "by": "我" if t["by"] == "me" else "对方", "done": bool(h), "evidence": h})

    topics = _hits(cu, rules.get("interest_topics", []))
    todo = [c for c in checklist if not c["done"]]
    progress = sum(c["done"] for c in checklist) / max(len(checklist), 1)

    suggestions = []
    for c in todo:
        if c["name"] == "从对方找话题":
            suggestions.append("从对方的朋友圈、近况或爱好切入：「看你最近…，是怎么开始的？」")
        elif c["name"] == "积极赞美":
            suggestions.append("具体地赞美对方的行为或选择，比如夸TA的坚持、眼光、专业度")
        elif c["name"] == "由对方把话题引向自己":
            suggestions.append("先别急着讲自己，多问对方的事，等对方问「你呢」再顺势分享")
        elif c["name"] == "传达相似性":
            suggestions.append("找一个和对方相同的点：「我也是…」「巧了，我们都…」")
        elif c["name"] == "传达差异性":
            suggestions.append("讲一个和对方不同、但能引起好奇的点：「不过我更喜欢…」")
        else:
            suggestions.append(f"下一步可以做：{c['name']}")
    if topics:
        suggestions.append(f"对方感兴趣的话题：{'、'.join(topics)} —— 下次可以从这里继续聊")
    if progress >= 0.8 and final != names[-1]:
        suggestions.append(f"本阶段战术基本完成，可以向「{names[names.index(final) + 1]}」推进")

    hud = [st["hud"]] + [f"☐{c['name']}" for c in todo[:2]]
    if topics:
        hud.append(f"💬TA爱：{'、'.join(topics[:3])}")

    return {
        "stage": final, "detected": detected, "previous": prev, "goal": st["goal"],
        "signals": sig[final] if final in sig else [], "checklist": checklist,
        "progress": round(progress, 2), "topics": topics, "advice": st["advice"],
        "taboo": st["taboo"], "suggestions": suggestions, "hud_tips": hud,
        "next": names[names.index(final) + 1] if final != names[-1] else None,
    }
