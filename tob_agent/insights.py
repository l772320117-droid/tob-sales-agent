"""客户成交旅程、使用习惯统计与「蒸馏为 Skill」导出。"""
import collections
import datetime
import io
import json
import re
import zipfile
from pathlib import Path

from .config import resolve
from .llm import LLMError
from .pipeline import LINEAR_ORDER, stage_map

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
NUMS = ["①", "②", "③", "④", "⑤", "⑥", "⑦"]
SOURCE_LABELS = {
    "slash": "斜杠指令 (/)",
    "picker": "Skill 选择器",
    "rail": "进度条点击",
    "suggest": "下一步建议",
    "auto": "自动路由",
    "form": "表单运行",
}


def _parse_dt(s):
    if not s:
        return None
    try:
        return datetime.datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _stage_label(smap, sid, with_num=False):
    name = (smap.get(sid) or {}).get("name") or sid
    if with_num and sid in LINEAR_ORDER:
        return f"{NUMS[LINEAR_ORDER.index(sid)]} {name}"
    return name


def _format_event(ev, smap):
    kind = ev["kind"]
    d = ev.get("detail") or {}
    sk = ev.get("skill") or ""
    sk_name = _stage_label(smap, sk) if sk else ""
    if kind == "skill_run":
        title = d.get("title") or f"调用 {sk_name}"
        text = d.get("summary") or ""
    elif kind == "analyze":
        title = f"对话分析：关系阶段{d.get('stage') or '-'}"
        text = f"模块：{d.get('module') or 'sales'}，机会窗口 {d.get('windows', 0)} 个"
    elif kind == "ticket_reply":
        title = f"工单答复 #{d.get('id', '')}"
        text = "答复已写回知识库"
    elif kind == "deal_status":
        title = f"成交状态 → {d.get('status') or '-'}"
        text = f"来源：{ev.get('source') or 'manual'}"
    elif kind == "export":
        title = f"导出 {d.get('type') or '文档'}"
        text = d.get("slug") or ""
    elif kind == "roleplay_review":
        title = f"陪练复盘 {d.get('score', 0)} 分"
        text = f"{d.get('scenario') or ''} / {d.get('difficulty') or ''}（{d.get('grade') or ''}）"
    elif kind == "copy_script":
        title = "复制话术"
        text = (d.get("text") or "")[:60]
    else:
        title = kind
        text = str(d)[:60] if d else ""
    return {
        "ts": ev["created_at"], "kind": kind, "skill": sk,
        "skill_name": sk_name, "title": title, "detail_text": text,
    }


def journey(agent, customer):
    customer = (customer or "").strip()
    c = agent.store.get_customer(customer, create=False)
    if not c:
        raise ValueError(f"没有客户「{customer}」")
    smap = stage_map(agent)
    evs = agent.store.events(customer_id=c["id"], limit=2000)

    path = []
    counts = collections.Counter()
    for ev in evs:
        if ev["kind"] == "skill_run" and ev.get("skill"):
            sk = ev["skill"]
            if sk not in path:
                path.append(sk)
            counts[sk] += 1

    first_at = evs[0]["created_at"] if evs else None
    last_at = evs[-1]["created_at"] if evs else None
    end_at = c.get("won_at") or last_at
    days = 0.0
    dt1, dt2 = _parse_dt(first_at), _parse_dt(end_at)
    if dt1 and dt2 and dt2 >= dt1:
        days = round((dt2 - dt1).total_seconds() / 86400.0, 2)

    items = [_format_event(ev, smap) for ev in evs[-200:]]
    return {
        "customer": c["name"],
        "deal_status": c.get("deal_status") or "跟进中",
        "won_at": c.get("won_at"),
        "path": path,
        "counts": dict(counts),
        "first_at": first_at,
        "last_at": last_at,
        "days": days,
        "items": items,
    }


def insights(agent):
    evs = agent.store.events(limit=5000)
    customers = agent.store.list_customers()
    cust_by_id = {c["id"]: c for c in customers}

    skill_counts = collections.Counter()
    sources = collections.Counter()
    hours = collections.Counter()
    stage_tags = collections.defaultdict(collections.Counter)
    scripts_cnt = collections.Counter()
    scripts_meta = {}
    llm_runs = 0
    total_runs = 0
    active_cids = set()
    roleplay_scores = []

    runs_by_cust = collections.defaultdict(list)
    for ev in evs:
        if ev.get("customer_id") is not None:
            active_cids.add(ev["customer_id"])
        kind = ev["kind"]
        d = ev.get("detail") or {}
        if kind == "skill_run" and ev.get("skill"):
            total_runs += 1
            sk = ev["skill"]
            skill_counts[sk] += 1
            sources[ev.get("source") or "form"] += 1
            if "大模型" in (d.get("engine") or ""):
                llm_runs += 1
            for tag in d.get("tags") or []:
                if tag:
                    stage_tags[sk][str(tag)] += 1
            dt = _parse_dt(ev["created_at"])
            if dt:
                hours[str(dt.hour)] += 1
            if ev.get("customer_id") is not None:
                runs_by_cust[ev["customer_id"]].append((sk, ev["created_at"]))
        elif kind == "copy_script":
            txt = (d.get("text") or "").strip()
            if txt:
                key = txt[:120]
                scripts_cnt[key] += 1
                scripts_meta[key] = {"skill": ev.get("skill") or "", "text": txt}
        elif kind == "roleplay_review":
            sc = d.get("score")
            if isinstance(sc, (int, float)):
                roleplay_scores.append(sc)

    # 环节流转：统计同一客户相邻不同的 skill_run
    trans = collections.Counter()
    for cid, seq in runs_by_cust.items():
        for (a, _), (b, _) in zip(seq, seq[1:]):
            if a != b:
                trans[(a, b)] += 1
    transitions = [{"from": a, "to": b, "count": cnt} for (a, b), cnt in trans.most_common(10)]

    # 赢单路径与丢单最后环节
    won_paths = []
    lost_last = collections.Counter()
    won_cnt, lost_cnt = 0, 0
    for c in customers:
        st = c.get("deal_status") or "跟进中"
        seq = runs_by_cust.get(c["id"], [])
        if st == "赢单":
            won_cnt += 1
            uniq = []
            for sk, _ in seq:
                if sk not in uniq:
                    uniq.append(sk)
            dt1 = _parse_dt(seq[0][1]) if seq else None
            dt2 = _parse_dt(c.get("won_at") or (seq[-1][1] if seq else None))
            days = round((dt2 - dt1).total_seconds() / 86400.0, 2) if (dt1 and dt2 and dt2 >= dt1) else 0.0
            won_paths.append({"customer": c["name"], "path": uniq, "days": days, "runs": len(seq)})
        elif st == "丢单":
            lost_cnt += 1
            if seq:
                lost_last[seq[-1][0]] += 1

    path_counter = collections.Counter(tuple(w["path"]) for w in won_paths if w["path"])
    common_path = None
    if path_counter:
        p_tup, p_cnt = path_counter.most_common(1)[0]
        common_path = {"path": list(p_tup), "count": p_cnt}

    avg_won_days = round(sum(w["days"] for w in won_paths) / len(won_paths), 2) if won_paths else None
    top_scripts = [
        {"skill": scripts_meta[k]["skill"], "text": scripts_meta[k]["text"], "count": cnt}
        for k, cnt in scripts_cnt.most_common(10)
    ]

    return {
        "totals": {
            "events": len(evs),
            "runs": total_runs,
            "customers_active": len(active_cids),
            "won": won_cnt,
            "lost": lost_cnt,
            "llm_rate": round(llm_runs / total_runs, 3) if total_runs else 0.0,
        },
        "skill_counts": dict(skill_counts),
        "sources": dict(sources),
        "transitions": transitions,
        "won_paths": won_paths,
        "common_path": common_path,
        "avg_won_days": avg_won_days,
        "stage_tags": {sk: cnt.most_common(5) for sk, cnt in stage_tags.items()},
        "top_scripts": top_scripts,
        "hours": dict(hours),
        "roleplay_avg": round(sum(roleplay_scores) / len(roleplay_scores), 1) if roleplay_scores else None,
        "lost_last_stage": dict(lost_last),
        "first_at": evs[0]["created_at"] if evs else None,
        "last_at": evs[-1]["created_at"] if evs else None,
    }


def build_skill(agent, name="我的销售方法论", slug="my-sales-playbook", use_llm=False):
    name = (name or "我的销售方法论").strip()
    slug = (slug or "my-sales-playbook").strip()
    if not SLUG_RE.match(slug):
        raise ValueError("Skill 标识只能包含小写字母、数字和连字符")

    ins = insights(agent)
    totals = ins["totals"]
    if totals["runs"] == 0:
        raise ValueError("使用数据不足：请先在销售工作台中调用 Skill 推进客户")

    smap = stage_map(agent)
    desc = (
        f"基于 {totals['customers_active']} 个客户、{totals['runs']} 次 Skill 调用蒸馏出的「{name}」"
        "ToB 电容销售方法论；在推进客户、选择下一步动作、生成触达/报价/异议话术时使用。"
    )

    lines = [
        "---",
        f"name: {slug}",
        f"description: {desc}",
        "---",
        "",
        f"# {name}",
        "",
        "## 数据来源",
        f"- 统计区间：{ins['first_at'] or '-'} 至 {ins['last_at'] or '-'}",
        f"- 活跃客户数：{totals['customers_active']}（赢单 {totals['won']} / 丢单 {totals['lost']}）",
        f"- Skill 调用总次数：{totals['runs']} 次（总行为事件 {totals['events']} 条）",
        "",
    ]

    if use_llm and agent.llm.enabled:
        lines.append("## 核心销售思维（AI 提炼）")
        try:
            ai_md = agent.llm.chat(
                "你是资深销售教练，请把销售人员的行为数据提炼为可复用的销售思维与方法论，输出 Markdown，不超过 600 字，不编造数据。",
                json.dumps(ins, ensure_ascii=False, default=str),
            ).strip()
            lines.append(ai_md)
        except LLMError as e:
            lines.append(f"> 大模型提炼失败：{e}，已使用规则蒸馏结果。")
        lines.append("")

    # 我的成交路径
    lines.append("## 我的成交路径")
    if ins["common_path"]:
        cp = " → ".join(_stage_label(smap, s, True) for s in ins["common_path"]["path"])
        lines.append(f"- **最高频成交路径**（{ins['common_path']['count']} 个赢单客户）：{cp}")
    else:
        lines.append("- 暂无足够赢单路径数据。")
    if ins["avg_won_days"] is not None:
        lines.append(f"- **平均赢单周期**：{ins['avg_won_days']} 天")
    if ins["won_paths"]:
        lines.append("")
        for w in ins["won_paths"]:
            p_str = " → ".join(_stage_label(smap, s) for s in w["path"]) or "直接成交"
            lines.append(f"- **{w['customer']}**：{p_str}（{w['runs']} 次调用，耗时 {w['days']} 天）")
    lines.append("")

    # 各环节的做法
    lines.append("## 各环节的做法")
    trans_from = collections.defaultdict(list)
    for tr in ins["transitions"]:
        trans_from[tr["from"]].append(tr)
    scripts_by_sk = collections.defaultdict(list)
    for sc in ins["top_scripts"]:
        scripts_by_sk[sc["skill"]].append(sc)

    for sid in LINEAR_ORDER:
        label = _stage_label(smap, sid, True)
        cnt = ins["skill_counts"].get(sid, 0)
        tags = ins["stage_tags"].get(sid) or []
        tag_str = "、".join(f"{t}({n}次)" for t, n in tags) or "暂无足够数据"
        nxt = trans_from.get(sid)
        nxt_str = f"{_stage_label(smap, nxt[0]['to'])}（{nxt[0]['count']} 次）" if nxt else "暂无足够数据"
        sc_list = scripts_by_sk.get(sid) or []
        lines.append(f"### {label}")
        lines.append(f"- **调用次数**：{cnt} 次")
        lines.append(f"- **常用参数/标签**：{tag_str}")
        lines.append(f"- **通常下一步**：{nxt_str}")
        if sc_list:
            lines.append("- **最常复制的话术**：")
            for sc in sc_list[:2]:
                lines.append(f"  - 「{sc['text']}」（复制 {sc['count']} 次）")
        else:
            lines.append("- **最常复制的话术**：暂无足够数据")
        lines.append("")

    # 调用习惯
    lines.append("## 调用习惯")
    total_src = sum(ins["sources"].values()) or 1
    src_parts = [f"{SOURCE_LABELS.get(k, k)} {round(v * 100 / total_src)}%" for k, v in sorted(ins["sources"].items(), key=lambda x: -x[1])]
    lines.append(f"- **触发方式分布**：{'、'.join(src_parts) or '暂无足够数据'}")
    top_hours = sorted(ins["hours"].items(), key=lambda x: -x[1])[:3]
    hour_str = "、".join(f"{int(h):02d}:00({c}次)" for h, c in top_hours) or "暂无足够数据"
    lines.append(f"- **最活跃时段**：{hour_str}")
    lines.append(f"- **大模型辅助占比**：{round(totals['llm_rate'] * 100, 1)}%")
    lines.append("")

    # 决策规则
    lines.append("## 决策规则")
    rules_bullets = []
    for tr in ins["transitions"][:6]:
        rules_bullets.append(f"- 完成「{_stage_label(smap, tr['from'])}」后，优先进入「{_stage_label(smap, tr['to'])}」（历史流转 {tr['count']} 次）。")
    obj_tags = ins["stage_tags"].get("objection") or []
    obj_scripts = scripts_by_sk.get("objection") or []
    for tag, cnt in obj_tags[:3]:
        extra = f"并优先参考话术：「{obj_scripts[0]['text'][:50]}」" if obj_scripts else ""
        rules_bullets.append(f"- 当客户提出「{tag}」异议时（遇过 {cnt} 次），立即调用异议处理{extra}。")
    if not rules_bullets:
        rules_bullets.append("- 暂无足够数据，继续积累客户跟进记录后将自动提炼流转规则。")
    lines.extend(rules_bullets)
    lines.append("")

    # 避坑提醒
    lines.append("## 避坑提醒")
    if ins["lost_last_stage"]:
        for sk, cnt in sorted(ins["lost_last_stage"].items(), key=lambda x: -x[1]):
            lines.append(f"- 有 {cnt} 个丢单客户停留在「{_stage_label(smap, sk)}」后流失，在该环节需重点复盘推进节奏与异议化解。")
    else:
        lines.append("- 暂无丢单记录。")
    if ins["roleplay_avg"] is not None:
        lines.append(f"- 销售陪练历史平均分：{ins['roleplay_avg']} / 100。")
    lines.append("")

    # 如何使用本 Skill
    lines.extend([
        "## 如何使用本 Skill",
        "1. 先判断目标客户当前所处的关系阶段与销售环节。",
        "2. 对照「我的成交路径」确认最稳妥的推进顺序，不要跳过关键验证节点。",
        "3. 遇到价格、竞品或交期阻力时，按「决策规则」快速调用对应策略。",
        "4. 直接复用 `references/scripts.md` 中高频验证过的话术，并结合 `references/journeys.md` 中的历史成交案例调整表达。",
        "",
    ])

    skill_md = "\n".join(lines)

    # references/journeys.md
    j_lines = [f"# 客户成交旅程归档（{name}）", ""]
    has_journey = False
    for c in agent.store.list_customers():
        jr = journey(agent, c["name"])
        if not jr["counts"]:
            continue
        has_journey = True
        p_str = " → ".join(_stage_label(smap, s) for s in jr["path"])
        j_lines.append(f"## {jr['customer']}（{jr['deal_status']} · {jr['days']} 天）")
        j_lines.append(f"- 路径：{p_str}")
        for it in jr["items"][-30:]:
            j_lines.append(f"- `{it['ts']}` **{it['title']}** {it['detail_text']}")
        j_lines.append("")
    if not has_journey:
        j_lines.append("暂无客户旅程记录。")

    # references/scripts.md
    sc_lines = [f"# 高频复制话术库（{name}）", ""]
    if ins["top_scripts"]:
        grouped = collections.defaultdict(list)
        for sc in ins["top_scripts"]:
            grouped[sc["skill"] or "其他"].append(sc)
        for sk, items in grouped.items():
            sc_lines.append(f"## {_stage_label(smap, sk) if sk in smap else sk}")
            for it in items:
                sc_lines.append(f"- （复制 {it['count']} 次）{it['text']}")
            sc_lines.append("")
    else:
        sc_lines.append("暂无复制话术记录。")

    files = {
        "references/journeys.md": "\n".join(j_lines),
        "references/scripts.md": "\n".join(sc_lines),
        "references/stats.json": json.dumps(ins, ensure_ascii=False, indent=2),
    }
    return {"slug": slug, "skill_md": skill_md, "files": files}


def export_skill_zip(agent, name="我的销售方法论", slug="my-sales-playbook", use_llm=False):
    built = build_skill(agent, name, slug, use_llm=use_llm)
    s = built["slug"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{s}/SKILL.md", built["skill_md"].encode("utf-8"))
        for rel, content in built["files"].items():
            z.writestr(f"{s}/{rel}", content.encode("utf-8"))
    data = buf.getvalue()

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{s}_{stamp}.zip"
    out_dir = Path(resolve(agent.cfg, agent.cfg.get("export_dir", "exports"))) / "skills"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / filename).write_bytes(data)

    agent.store.log_event("export", detail={"type": "skill", "slug": s, "filename": filename})
    return data, filename
