"""机会窗口识别：关键词信号 + 回应强度（字数平衡、主动提问、回复速度、积极情绪）。"""
import re

QUESTION_RE = re.compile(r"[?？]|吗|呢|怎么|多少|几|什么|哪|能不能|有没有|可不可以")
POSITIVE_RE = re.compile(r"哈哈|嘿嘿|😄|😂|👍|\[呲牙\]|\[偷笑\]|\[强\]|好的|没问题|可以|不错|谢谢")
HM_RE = re.compile(r"(\d{1,2}):(\d{2})")


def _minutes(ts):
    m = HM_RE.search(ts or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def engagement(msgs):
    me = [m for m in msgs if m.is_me]
    cu = [m for m in msgs if not m.is_me]
    me_chars = sum(len(m.content) for m in me)
    cu_chars = sum(len(m.content) for m in cu)
    balance = cu_chars / me_chars if me_chars else (1.0 if cu_chars else 0.0)
    q_msgs = sum(1 for m in cu if QUESTION_RE.search(m.content))
    pos = sum(1 for m in cu if POSITIVE_RE.search(m.content))
    turn_ratio = len(cu) / len(me) if me else (1.0 if cu else 0.0)

    # 客户在我发言之后的回复间隔（有时间戳时）
    gaps = []
    for prev, cur in zip(msgs, msgs[1:]):
        if prev.is_me and not cur.is_me:
            a, b = _minutes(prev.ts), _minutes(cur.ts)
            if a is not None and b is not None and b >= a:
                gaps.append(b - a)
    avg_gap = sum(gaps) / len(gaps) if gaps else None

    score = (min(balance, 1.0) * 40
             + min(q_msgs / max(len(cu), 1), 1.0) * 20
             + min(turn_ratio, 1.0) * 20
             + min(pos / max(len(cu), 1), 1.0) * 10)
    if avg_gap is None:
        score += 5
    elif avg_gap <= 5:
        score += 10
    elif avg_gap <= 30:
        score += 6
    elif avg_gap <= 120:
        score += 3

    return {
        "my_msgs": len(me), "customer_msgs": len(cu),
        "my_chars": me_chars, "customer_chars": cu_chars,
        "balance": round(balance, 2), "customer_questions": q_msgs,
        "positive": pos, "avg_reply_minutes": round(avg_gap, 1) if avg_gap is not None else None,
        "score": round(score),
    }


def detect_windows(msgs, metrics, rules):
    cu = [m for m in msgs if not m.is_me]
    recent_ids = {id(m) for m in cu[-3:]}
    windows = []
    for w in rules["keyword_windows"]:
        hits = []
        for m in cu:
            kws = [k for k in w["keywords"] if k.lower() in m.content.lower()]
            if kws:
                hits.append((m, kws))
        if not hits:
            continue
        m, kws = hits[-1]
        windows.append({
            "id": w["id"], "name": w["name"], "type": w.get("type", "opportunity"),
            "keywords": sorted({k for _, ks in hits for k in ks}),
            "evidence": m.content[:60], "open_now": id(m) in recent_ids,
            "advice": w["advice"], "hud": w["hud"],
        })

    e = rules["engagement"]
    if metrics["customer_msgs"] >= e["min_customer_msgs"]:
        detail = (f"字数平衡 {metrics['balance']}（客户/我），客户提问 {metrics['customer_questions']} 次，"
                  f"积极回应 {metrics['positive']} 次"
                  + (f"，平均 {metrics['avg_reply_minutes']} 分钟回复" if metrics["avg_reply_minutes"] is not None else ""))
        if metrics["score"] >= e["strong_score"]:
            windows.append({"id": "strong", "name": "客户回应强烈", "type": "opportunity", "keywords": [],
                            "evidence": detail, "open_now": True, "advice": e["strong_advice"], "hud": e["strong_hud"]})
        elif metrics["balance"] < e["weak_balance"]:
            windows.append({"id": "weak", "name": "客户回应偏弱", "type": "risk", "keywords": [],
                            "evidence": detail, "open_now": True, "advice": e["weak_advice"], "hud": e["weak_hud"]})
    # 正在发生的窗口排在前面
    windows.sort(key=lambda w: (not w["open_now"], w["type"] != "opportunity"))
    return windows
