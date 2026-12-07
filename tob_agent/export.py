"""导出 Word：客户画像（表格）、对话纪要。"""
import datetime
import json
from pathlib import Path

from .config import resolve
from .docx_writer import Docx

SECTION_ORDER = ["企业", "个人", "需求"]


def _out_path(agent, kind, customer, out=None, suffix=""):
    if out:
        p = Path(out)
        if p.suffix.lower() != ".docx":
            p = p.with_suffix(".docx")
    else:
        d = resolve(agent.cfg, agent.cfg.get("export_dir", "exports"))
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        p = Path(d) / f"{kind}_{customer}{suffix}_{stamp}.docx"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def _latest_analysis(agent, cid, module):
    rows = agent.store.q(
        "SELECT a.result_json FROM analyses a JOIN conversations c ON c.id=a.conversation_id "
        "WHERE c.customer_id=? AND a.module=? ORDER BY a.id DESC LIMIT 1", (cid, module))
    return json.loads(rows[0]["result_json"]) if rows else None


# ============================ 客户画像 ============================
def export_profile(agent, customer, out=None):
    c = agent.store.get_customer(customer, create=False)
    if not c:
        raise ValueError(f"没有客户「{customer}」")
    cid = c["id"]
    fstage, fdata = agent.store.get_friend_state(cid)
    n_conv = agent.store.q("SELECT COUNT(*) AS n FROM conversations WHERE customer_id=?", (cid,))[0]["n"]
    open_t = agent.store.q("SELECT id, department, kind, content FROM tickets WHERE customer_id=? AND status='open'", (cid,))
    last = _latest_analysis(agent, cid, "sales")

    doc = Docx(f"客户画像 - {customer}")
    doc.title_(f"客户画像 · {customer}")
    doc.para(f"导出时间：{_now()}　　数据来源：ToB 销售 Agent", color="808080", align="center")

    doc.heading("一、基本信息")
    doc.table(["项目", "内容"], [
        ["客户", customer],
        ["关系阶段", c["sales_stage"]],
        ["销售环节", c["sales_step"] or "-"],
        ["朋友阶段", fstage or "未开启"],
        ["兴趣话题", "、".join(fdata.get("topics", [])) or "-"],
        ["对话次数", str(n_conv)],
        ["待处理工单", str(len(open_t))],
        ["最近更新", c["updated_at"]],
    ], widths=[1, 3])

    doc.heading("二、画像详情")
    rows = []
    prof = c["profile"]
    for sec in SECTION_ORDER + [s for s in prof if s not in SECTION_ORDER]:
        for field, entries in (prof.get(sec) or {}).items():
            if not entries:
                continue
            rows.append([f"{sec}层", field, "、".join(e["v"] for e in entries),
                         "、".join(sorted({e["src"] for e in entries})), max(e["t"] for e in entries)])
    doc.table(["分类", "字段", "内容", "来源", "记录时间"], rows, widths=[1, 1.4, 4, 1.4, 1.8], merge_first=True,
              empty="暂无画像信息，先用 analyze 分析几段对话。")

    if last:
        st = last["stage"]
        doc.heading("三、当前策略")
        doc.table(["项目", "内容"], [
            ["阶段目标", st["goal"]],
            ["可以聊", "\n".join(st["allowed"])],
            ["禁忌", "\n".join(st["taboo"])],
            ["升级到「" + st["next"] + "」的条件", "\n".join(st["upgrade_when"])],
        ], widths=[1.3, 4])
    if open_t:
        doc.heading("四、待处理工单")
        doc.table(["编号", "部门", "类型", "内容"],
                  [[f"#{t['id']}", t["department"], t["kind"], t["content"]] for t in open_t], widths=[0.7, 1.4, 1.2, 4.5])

    return doc.save(_out_path(agent, "客户画像", customer, out))


# ============================ 对话纪要 ============================
def _conversations(agent, cid, conv_id=None, n=1):
    if conv_id:
        convs = agent.store.q("SELECT * FROM conversations WHERE id=? AND customer_id=?", (conv_id, cid))
        if not convs:
            raise ValueError(f"对话#{conv_id} 不属于该客户或不存在")
        for c in convs:
            c["messages"] = agent.store.q("SELECT speaker, is_me, ts, content FROM messages WHERE conversation_id=? ORDER BY id", (c["id"],))
            a = agent.store.q("SELECT result_json FROM analyses WHERE conversation_id=? ORDER BY id DESC LIMIT 1", (c["id"],))
            c["analysis"] = json.loads(a[0]["result_json"]) if a else None
        return convs
    return list(reversed(agent.store.history(cid, n)))


def _sales_minutes(doc, agent, a):
    st, m, s = a["stage"], a["metrics"], a["summary"]
    doc.table(["项目", "内容"], [
        ["关系阶段", f"{st['name']}（置信度 {st['confidence']}）"],
        ["阶段依据", st.get("llm_evidence") or st["evidence"]],
        ["销售环节", a["sales_step"]],
        ["回应强度", f"{m['score']} 分；字数 客户 {m['customer_chars']} / 我 {m['my_chars']}（平衡 {m['balance']}）；"
                 f"客户提问 {m['customer_questions']} 次" +
                 (f"；平均 {m['avg_reply_minutes']} 分钟回复" if m.get("avg_reply_minutes") is not None else "")],
        ["分析引擎", a.get("engine", "")],
    ], widths=[1, 4])

    if s.get("一句话总结"):
        doc.heading("总结", 2)
        doc.para(s["一句话总结"])

    doc.heading("机会窗口", 2)
    doc.table(["类型", "窗口", "客户原话", "建议"],
              [["机会" if w["type"] == "opportunity" else "风险", w["name"], w["evidence"], w["advice"]] for w in a["windows"]],
              widths=[0.7, 1.3, 3, 3.5], empty="本次对话未识别到机会窗口")

    doc.heading("产品需求", 2)
    prow = []
    for p in a["products"]:
        qty = f"{p['qty']:,}" if p.get("qty") else "-"
        if p["matches"]:
            for x in p["matches"]:
                stock = f"{x['stock']:,}" if x["stock"] is not None else "未知"
                prow.append([p["need"], qty, x["part"], stock, f"¥{x['price']}", p["status"]])
        else:
            prow.append([p["need"], qty, "-", "-", "-", p["status"] + ("\n" + p["answer"] if p.get("answer") else "")])
    doc.table(["需求规格", "用量", "匹配型号", "库存", "单价", "状态"], prow, widths=[2, 0.9, 1.9, 0.9, 0.8, 2.2],
              merge_first=True, empty="本次对话未识别到具体产品规格")

    doc.heading("承诺与待办", 2)
    trows = [["我方承诺", x, "待兑现"] for x in s.get("我方承诺", [])] + \
            [["客户动作", x, "跟进"] for x in s.get("客户动作", [])] + \
            [["待办", x, "待完成"] for x in s.get("待办", [])]
    doc.table(["类型", "内容", "状态"], trows, widths=[1, 5, 1], merge_first=True)

    if a.get("tickets"):
        doc.heading("已同步部门的工单", 2)
        status = {t["id"]: t for t in agent.store.q("SELECT id, status, reply FROM tickets")}
        doc.table(["编号", "部门", "类型", "内容", "状态/答复"],
                  [[f"#{t['id']}", t["department"], t["kind"], t["content"],
                    (status.get(t["id"], {}).get("status", "") + ("\n" + status[t["id"]]["reply"] if status.get(t["id"], {}).get("reply") else ""))]
                   for t in a["tickets"]], widths=[0.6, 1.3, 1.1, 3.6, 1.8])

    if a.get("terms"):
        doc.heading("涉及的专业术语", 2)
        doc.table(["术语", "解释", "给客户讲"],
                  [[t["term"], t.get("explain", ""), t.get("customer_explain", "")] for t in a["terms"]], widths=[1.2, 4, 2.8])

    doc.heading("下一步建议", 2)
    if a.get("replies"):
        doc.para("建议回复：", bold=True)
        doc.bullets(a["replies"])
    doc.bullets([x for x in a.get("suggestions", [])])


def _friend_minutes(doc, a):
    doc.table(["项目", "内容"], [
        ["朋友阶段", a["stage"]], ["阶段目标", a["goal"]],
        ["战术完成度", f"{int(a['progress'] * 100)}%"], ["对方兴趣", "、".join(a.get("topics", [])) or "-"],
    ], widths=[1, 4])
    doc.heading("战术检查", 2)
    doc.table(["战术", "执行方", "完成", "依据"],
              [[c["name"], c["by"], "☑" if c["done"] else "☐", "、".join(c["evidence"])] for c in a["checklist"]],
              widths=[2.2, 0.8, 0.6, 3])
    doc.heading("下一步建议", 2)
    doc.bullets((a.get("replies") or []) + a.get("suggestions", []))


def export_minutes(agent, customer, conv_id=None, n=1, out=None, include_raw=True):
    c = agent.store.get_customer(customer, create=False)
    if not c:
        raise ValueError(f"没有客户「{customer}」")
    convs = _conversations(agent, c["id"], conv_id, n)
    if not convs:
        raise ValueError(f"客户「{customer}」还没有对话记录")

    doc = Docx(f"对话纪要 - {customer}")
    doc.title_(f"对话纪要 · {customer}")
    doc.para(f"导出时间：{_now()}　　共 {len(convs)} 次对话", color="808080", align="center")

    for i, conv in enumerate(convs, 1):
        mod = "朋友模块" if conv["module"] == "friend" else "销售"
        doc.heading(f"{i}. 对话#{conv['id']}　{conv['created_at']}　{conv['channel']} · {mod}")
        doc.table(["客户", "时间", "渠道", "消息数"],
                  [[customer, conv["created_at"], conv["channel"], str(len(conv["messages"]))]], widths=[1, 1.6, 1, 1])
        a = conv.get("analysis")
        if not a:
            doc.para("（该对话没有分析结果）", color="808080")
        elif conv["module"] == "friend":
            _friend_minutes(doc, a)
        else:
            _sales_minutes(doc, agent, a)
        if include_raw:
            doc.heading("对话原文", 2)
            doc.table(["时间", "发言人", "内容"],
                      [[m["ts"] or "", "我" if m["is_me"] else m["speaker"], m["content"]] for m in conv["messages"]],
                      widths=[1.4, 0.8, 5.8])

    suffix = f"_对话{conv_id}" if conv_id else ""
    return doc.save(_out_path(agent, "对话纪要", customer, out, suffix))


# ============================ 工作台环节记录 ============================
def export_run(agent, run_id, out=None):
    from .pipeline import stage_map

    run = agent.store.get_run(int(run_id))
    if not run:
        raise ValueError(f"运行记录 #{run_id} 不存在")
    res = run["result"]
    st = stage_map(agent).get(run["stage"], {"name": run["stage"]})
    stage_name = st["name"]
    cust = run.get("customer") or "线索"

    doc = Docx(f"{stage_name} - {cust}")
    doc.title_(f"{stage_name} · {cust}")
    doc.para(f"导出时间：{_now()}　　记录时间：{run['created_at']}　　引擎：{res.get('engine', '')}", color="808080", align="center")
    if res.get("summary"):
        doc.para(res["summary"])

    for sec in res.get("sections") or []:
        doc.heading(sec.get("title") or "详情", 1)
        t = sec.get("type")
        if t == "kv":
            doc.table(["项目", "内容"], sec.get("items") or [], widths=[1, 3])
        elif t in ("list", "copy"):
            doc.bullets(sec.get("items") or [])
        elif t == "table":
            doc.table(sec.get("columns") or [], sec.get("rows") or [])
        elif t == "text":
            doc.para(sec.get("text") or "")

    an = res.get("analysis")
    if isinstance(an, dict):
        doc.heading("对话分析", 1)
        st_info = an.get("stage") or {}
        if st_info.get("name"):
            doc.kv("关系阶段", f"{st_info['name']}（置信度 {st_info.get('confidence', '')}）")
        if an.get("sales_step"):
            doc.kv("销售环节", an["sales_step"])
        wins = [f"{w.get('name')}：{w.get('advice')}" for w in (an.get("windows") or [])]
        if wins:
            doc.heading("机会窗口", 2)
            doc.bullets(wins)

    return doc.save(_out_path(agent, stage_name, cust, out, f"_记录{run_id}"))
