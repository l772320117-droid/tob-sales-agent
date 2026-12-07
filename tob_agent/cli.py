"""命令行入口：python -m tob_agent <命令>"""
import argparse
import json
import sys
import time

from .agent import SalesAgent
from .config import ROOT, load_config
from .export import export_minutes, export_profile
from .hud import calibrate, get_display, serve
from .kb import KnowledgeBase
from .parser import parse_chat
from .profile import profile_brief

for s in (sys.stdout, sys.stderr):
    try:
        s.reconfigure(encoding="utf-8")
    except Exception:
        pass

LINE = "─" * 60


def _read_chat(args):
    if getattr(args, "file", None):
        return KnowledgeBase._read_text(args.file)
    print("请粘贴聊天记录（微信/飞书复制即可），粘贴完后另起一行输入 END 回车：")
    lines = []
    while True:
        try:
            l = input()
        except EOFError:
            break
        if l.strip().upper() == "END":
            break
        lines.append(l)
    return "\n".join(lines)


def _bullets(items, indent="     "):
    for x in items:
        print(f"{indent}· {x}")


# ============================ 渲染 ============================
def render_sales(r):
    st, m = r["stage"], r["metrics"]
    print(f"\n{'═' * 60}\n 客户：{r['customer']}   渠道：{r['channel']}   引擎：{r['engine']}\n{'═' * 60}")
    if r.get("llm_error"):
        print(f"⚠ 大模型调用失败，已使用规则引擎结果：{r['llm_error']}")

    print(f"\n【关系阶段】{st['name']}（置信度 {st['confidence']}）   历史：{st.get('previous') or '无'}  →  下一阶段：{st['next']}")
    print(f"     依据：{st.get('llm_evidence') or st['evidence']}")
    if st.get("note"):
        print(f"     注意：{st['note']}")
    print(f"     目标：{st['goal']}")
    print("     可以聊："); _bullets(st["allowed"], "       ")
    print("     禁忌："); _bullets(st["taboo"], "       ")
    print(f"     升级条件：{'；'.join(st['upgrade_when'])}")

    print(f"\n【销售环节】{r['sales_step']}")
    gap = f" | 平均回复 {m['avg_reply_minutes']} 分钟" if m["avg_reply_minutes"] is not None else ""
    print(f"【回应强度】{m['score']} 分 | 字数 客户{m['customer_chars']} / 我{m['my_chars']}（平衡 {m['balance']}）"
          f" | 客户提问 {m['customer_questions']} 次 | 积极回应 {m['positive']} 次{gap}")

    print("\n【机会窗口】" + ("" if r["windows"] else "暂无"))
    for w in r["windows"]:
        icon = "🟢" if w["type"] == "opportunity" else "🔴"
        now_tag = "[正在发生] " if w["open_now"] else ""
        print(f"  {icon} {now_tag}{w['name']}" + (f"（{'、'.join(w['keywords'])}）" if w["keywords"] else ""))
        print(f"       依据：「{w['evidence']}」")
        print(f"       建议：{w['advice']}")

    print("\n【专业术语】" + ("" if r["terms"] else "未发现"))
    for t in r["terms"]:
        print(f"  ▸ {t['term']}  [{t['source']}]")
        print(f"       解释：{t.get('explain', '')}")
        if t.get("customer_explain"):
            print(f"       给客户讲：{t['customer_explain']}")
        if t.get("extra"):
            print(f"       可补充：{t['extra']}")

    print("\n【产品匹配】" + ("" if r["products"] else "对话中没有识别到具体规格"))
    for p in r["products"]:
        qty = f" × {p['qty']:,} pcs" if p["qty"] else ""
        print(f"  需求：{p['need']}{qty}")
        for x in p["matches"]:
            mark = "✅" if x["enough"] else "⚠"
            stock = f"{x['stock']:,}" if x["stock"] is not None else "未知"
            print(f"     {mark} {x['part']}  {x['spec']}  库存 {stock}  ¥{x['price']}  MOQ {x['moq']}  交期 {x['leadtime']} 周")
        print(f"     状态：{p['status']}")
        if p.get("answer"):
            print("     " + p["answer"].replace("\n", "\n     "))
    if r["tickets"]:
        print("\n【工单 · 已同步部门】")
        for t in r["tickets"]:
            push = "（已推送）" if t.get("pushed") else ("（已存在，未重复创建）" if not t["new"] else "（未配置 webhook，仅本地记录）")
            print(f"  #{t['id']} → {t['department']} [{t['kind']}] {push}\n       {t['content']}")

    print("\n【客户画像（累计）】")
    _bullets(profile_brief(r["profile"]) or ["暂无"], "  ")

    s = r["summary"]
    print("\n【对话纪要】")
    if s.get("一句话总结"):
        print(f"  {s['一句话总结']}")
    print(f"  消息数：{s['消息数']}   客户最后一句：「{s['客户最后一句'][:50]}」")
    if s["我方承诺"]:
        print("  我方承诺（需兑现）："); _bullets(s["我方承诺"], "    ")
    if s["客户动作"]:
        print("  客户动作："); _bullets(s["客户动作"], "    ")
    if s.get("待办"):
        print("  待办："); _bullets(s["待办"], "    ")

    if r["replies"]:
        print("\n【建议回复】"); _bullets(r["replies"], "  ")
    print("\n【行动建议】"); _bullets(r["suggestions"], "  ")
    print("\n【眼镜提示】"); _bullets(r["hud_tips"], "  ")
    print()


def render_friend(r):
    print(f"\n{'═' * 60}\n 朋友模块 · {r['customer']}   引擎：{r['engine']}\n{'═' * 60}")
    if r.get("llm_error"):
        print(f"⚠ 大模型调用失败：{r['llm_error']}")
    print(f"\n【朋友阶段】{r['stage']}   历史：{r.get('previous') or '无'}  →  下一阶段：{r['next'] or '已是最高阶段'}")
    print(f"     目标：{r['goal']}")
    print(f"\n【本阶段战术完成度】{int(r['progress'] * 100)}%")
    for c in r["checklist"]:
        ev = f"（{'、'.join(c['evidence'])}）" if c["evidence"] else ""
        print(f"   {'☑' if c['done'] else '☐'} {c['name']}  [{c['by']}]{ev}")
    print("\n【方法】"); _bullets(r["advice"], "  ")
    print("【禁忌】"); _bullets(r["taboo"], "  ")
    if r["topics"]:
        print(f"\n【对方兴趣话题】{'、'.join(r.get('all_topics') or r['topics'])}")
    if r.get("observations"):
        print(f"【观察】{r['observations']}")
    if r["replies"]:
        print("\n【建议回复】"); _bullets(r["replies"], "  ")
    print("\n【下一步】"); _bullets(r["suggestions"], "  ")
    print("\n【眼镜提示】"); _bullets(r["hud_tips"], "  ")
    print()


# ============================ 命令 ============================
def cmd_init(agent, args):
    for f, kind in [("products.csv", "products"), ("glossary.csv", "glossary"), ("sales_playbook.md", "style")]:
        res = agent.kb.add_file(ROOT / "samples" / f, kind)
        print(f"  已导入 {res['name']}（{res['kind']}，{res['items']} 条）")
    print("初始化完成。试试：python -m tob_agent analyze -c 王工 -f samples/chat_wechat.txt")


def cmd_kb(agent, args):
    if args.kb_cmd == "add":
        for f in args.files:
            res = agent.kb.add_file(f, args.kind)
            print(f"  ✅ {res['name']} → {res['kind']}（{res['items']} 条）")
    elif args.kb_cmd == "list":
        rows = agent.kb.list_sources()
        if not rows:
            print("知识库为空，先运行 init 或 kb add <文件>")
        for r in rows:
            print(f"  [{r['kind']:<8}] {r['name']:<30} {r['items']:>5} 条   {r['created_at']}")
    elif args.kb_cmd == "remove":
        agent.kb.remove(args.name)
        print(f"已删除 {args.name}")
    elif args.kb_cmd == "search":
        for d in agent.kb.search_docs(args.query, k=5, kinds=("doc", "style", "answer")):
            print(f"  ({d['score']}) [{d['name']}] {d['text'][:150]}")
        needs = KnowledgeBase.extract_needs(args.query)
        for n in needs:
            rows = agent.kb.find_products(n)
            print(f"  产品检索「{n['raw']}」：{len(rows)} 个匹配")
            for p in rows[:5]:
                f = p["f"]
                print(f"     {f.get('part')}  {f.get('package')} {f.get('cap')} {f.get('volt')} {f.get('dielectric')}  库存 {f.get('stock')}  ¥{f.get('price')}")


def _me(agent, args):
    return agent.me_names(args.me)


def _do_export(agent, customer, what, conv_id=None):
    what = set(what or [])
    if "all" in what:
        what = {"profile", "minutes"}
    if "profile" in what:
        print(f"📄 客户画像已导出：{export_profile(agent, customer)}")
    if "minutes" in what:
        print(f"📄 对话纪要已导出：{export_minutes(agent, customer, conv_id=conv_id)}")


def cmd_analyze(agent, args):
    text = _read_chat(args)
    r = agent.analyze(args.customer, text, _me(agent, args), args.channel, use_llm=not args.no_llm)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        render_sales(r)
    if args.hud:
        get_display(agent.cfg, agent.store, args.mode).show(r["hud_tips"], f"{args.customer} · 销售")
    _do_export(agent, args.customer, args.export, r.get("conversation_id"))


def cmd_friend(agent, args):
    text = _read_chat(args)
    r = agent.friend(args.customer, text, _me(agent, args), args.channel, use_llm=not args.no_llm)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        render_friend(r)
    if args.hud:
        get_display(agent.cfg, agent.store, args.mode).show(r["hud_tips"], f"{args.customer} · 朋友")
    _do_export(agent, args.customer, args.export, r.get("conversation_id"))


def cmd_export(agent, args):
    if args.what == "profile":
        print(f"📄 客户画像已导出：{export_profile(agent, args.customer, args.output)}")
    else:
        p = export_minutes(agent, args.customer, conv_id=args.conv, n=args.n, out=args.output, include_raw=not args.no_raw)
        print(f"📄 对话纪要已导出：{p}")


def cmd_live(agent, args):
    """模拟线下见面：逐句读入转写文本，实时把新提示推到眼镜。"""
    me = _me(agent, args)
    all_msgs = parse_chat(KnowledgeBase._read_text(args.file), me, args.customer)
    display = get_display(agent.cfg, agent.store, args.mode)
    shown = set()
    print(f"🎙 线下会谈模拟开始：{args.customer}（共 {len(all_msgs)} 句）\n{LINE}")
    for i, m in enumerate(all_msgs, 1):
        who = "我" if m.is_me else m.speaker
        print(f"{who}：{m.content}")
        time.sleep(args.interval)
        if m.is_me:
            continue
        r = agent.analyze(args.customer, msgs=all_msgs[:i], use_llm=False, save=False, create_tickets=True)
        new = [t for t in r["hud_tips"] if t not in shown]
        for t in r["terms"]:
            tip = f"📖{t['term']}：{(t.get('customer_explain') or t.get('explain', ''))[:24]}"
            if tip not in shown:
                new.append(tip)
        if new:
            shown.update(new)
            display.show(new, f"{args.customer} · 实时")
    print(f"{LINE}\n会谈结束，正在生成完整分析并记录……")
    text = "\n".join(f"{'我' if m.is_me else m.speaker}：{m.content}" for m in all_msgs)
    r = agent.analyze(args.customer, text, me, "线下", use_llm=not args.no_llm)
    render_sales(r)


def cmd_profile(agent, args):
    c = agent.store.get_customer(args.customer, create=False)
    if not c:
        print(f"没有客户「{args.customer}」")
        return
    print(f"\n客户：{c['name']}   关系阶段：{c['sales_stage']}   销售环节：{c['sales_step'] or '-'}   更新：{c['updated_at']}")
    for sec, fields in c["profile"].items():
        if not fields:
            continue
        print(f"\n【{sec}】")
        for field, entries in fields.items():
            vals = "、".join(f"{e['v']}" for e in entries)
            src = "、".join(sorted({e['src'] for e in entries}))
            print(f"  {field}：{vals}   〔来源：{src}〕")
    stage, data = agent.store.get_friend_state(c["id"])
    if stage:
        print(f"\n【朋友模块】阶段：{stage}   兴趣话题：{'、'.join(data.get('topics', [])) or '-'}")
    print()


def cmd_history(agent, args):
    c = agent.store.get_customer(args.customer, create=False)
    if not c:
        print(f"没有客户「{args.customer}」")
        return
    for conv in agent.store.history(c["id"], args.n):
        a = conv["analysis"] or {}
        tag = a.get("stage", {}).get("name") if conv["module"] == "sales" else a.get("stage")
        print(f"\n{LINE}\n对话#{conv['id']}  {conv['created_at']}  渠道：{conv['channel']}  模块：{conv['module']}  阶段：{tag}")
        for m in conv["messages"]:
            print(f"  {'我' if m['is_me'] else m['speaker']}{(' ' + m['ts']) if m['ts'] else ''}：{m['content']}")


def cmd_customers(agent, args):
    rows = agent.store.list_customers()
    if not rows:
        print("还没有客户记录")
    for r in rows:
        stage, _ = agent.store.get_friend_state(r["id"])
        print(f"  {r['name']:<10} 关系：{r['sales_stage']:<4} 环节：{r['sales_step'] or '-':<8} 朋友：{stage or '-':<8} {r['updated_at']}")


def cmd_tickets(agent, args):
    if args.t_cmd in (None, "list"):
        rows = agent.tickets.list(include_closed=getattr(args, "all", False))
        if not rows:
            print("没有待处理工单")
        for t in rows:
            print(f"  #{t['id']} [{t['status']}] {t['customer']} → {t['department']}（{t['kind']}）{t['created_at']}\n      {t['content']}")
            if t["reply"]:
                print(f"      答复：{t['reply']}")
    elif args.t_cmd == "reply":
        t = agent.tickets.reply(args.id, args.text, agent.kb)
        print(f"工单 #{t['id']} 已答复，答复内容已自动写入知识库")
    elif args.t_cmd == "close":
        agent.tickets.close(args.id)
        print(f"工单 #{args.id} 已关闭")


def cmd_explain(agent, args):
    r = agent.explain(args.term)
    if not r:
        print(f"知识库里没有「{args.term}」，也未配置大模型。可以 kb add 上传术语表，或在 config.json 配置大模型。")
        return
    print(f"\n▸ {r.get('term', args.term)}  [{r.get('source')}]")
    print(f"  解释：{r.get('explain', '')}")
    if r.get("customer_explain"):
        print(f"  给客户讲：{r['customer_explain']}")
    if r.get("extra"):
        print(f"  可补充：{r['extra']}")
    print()


def cmd_hud(agent, args):
    if args.h_cmd == "calibrate":
        cps = calibrate(agent.store)
        print(f"你的阅读速度约 {cps:.1f} 字/秒，已保存，跟随读速模式将使用这个速度。")
    elif args.h_cmd == "serve":
        serve(agent.cfg, agent.store, args.host, args.port)
    else:
        tips = args.text or ["🤝熟人：挖痛点，给方案", "💰客户在问价→先确认用量和交期，再报阶梯价，不要一开口就报底价",
                             "✅XRA0805C475K500 库存30,000 ¥0.12", "📖DC偏压：电容加上电压后实际容量会变小"]
        get_display(agent.cfg, agent.store, args.mode, cps=args.cps).show(tips, "演示")


def cmd_web(agent, args):
    from .web.server import serve as serve_web
    serve_web(agent, args.host, args.port, not args.no_browser)


def cmd_desktop(agent, args):
    from .desktop import run_desktop
    run_desktop(agent=agent, host=args.host, port=args.port, smoke_test=args.smoke_test)


def build_parser():
    p = argparse.ArgumentParser(prog="python -m tob_agent", description="ToB 销售 Agent（半导体 · 电容）原型")
    p.add_argument("--config", help="配置文件路径，默认 config.json")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="初始化并导入示例产品库、术语库、话术风格")

    kb = sub.add_parser("kb", help="知识库：上传文件 / 查看 / 删除 / 检索")
    kbs = kb.add_subparsers(dest="kb_cmd", required=True)
    a = kbs.add_parser("add", help="上传文件建立知识库（同名文件重新上传即更新）")
    a.add_argument("files", nargs="+")
    a.add_argument("--kind", default="auto", choices=["auto", "products", "glossary", "style", "doc"])
    kbs.add_parser("list")
    r = kbs.add_parser("remove"); r.add_argument("name")
    s = kbs.add_parser("search"); s.add_argument("query")

    def chat_args(sp):
        sp.add_argument("-c", "--customer", required=True, help="客户名，例如 王工")
        sp.add_argument("-f", "--file", help="聊天记录文本文件；不填则在终端粘贴")
        sp.add_argument("--me", nargs="*", help="聊天记录里代表我的名字（默认 config.json 的 me_names）")
        sp.add_argument("--channel", default="微信", help="微信 / 飞书 / 线下")
        sp.add_argument("--no-llm", action="store_true", help="只用规则引擎")
        sp.add_argument("--hud", action="store_true", help="分析后把提示推送到眼镜")
        sp.add_argument("--mode", choices=["fixed", "follow"], help="眼镜滚动模式：固定速度 / 跟随读速")
        sp.add_argument("--json", action="store_true", help="输出 JSON")
        sp.add_argument("--export", nargs="+", choices=["profile", "minutes", "all"],
                        help="分析后导出 Word：profile=客户画像，minutes=本次对话纪要，all=两者")

    chat_args(sub.add_parser("analyze", help="分析销售对话：关系阶段、机会窗口、画像、术语、产品、工单"))
    chat_args(sub.add_parser("friend", help="朋友模块（独立）：朋友阶段与战术检查"))

    lv = sub.add_parser("live", help="模拟线下见面：逐句实时分析并推送到眼镜")
    lv.add_argument("-c", "--customer", required=True)
    lv.add_argument("-f", "--file", required=True, help="对话转写文本（每行「姓名：内容」）")
    lv.add_argument("--me", nargs="*")
    lv.add_argument("--interval", type=float, default=1.0, help="每句间隔秒数")
    lv.add_argument("--mode", choices=["fixed", "follow"])
    lv.add_argument("--no-llm", action="store_true")

    pr = sub.add_parser("profile", help="查看客户画像"); pr.add_argument("customer")
    hi = sub.add_parser("history", help="查看对话记录"); hi.add_argument("customer"); hi.add_argument("-n", type=int, default=5)
    sub.add_parser("customers", help="客户列表")

    tk = sub.add_parser("tickets", help="工单：查看 / 答复（自动回写知识库）/ 关闭")
    tks = tk.add_subparsers(dest="t_cmd")
    tl = tks.add_parser("list"); tl.add_argument("--all", action="store_true")
    tr = tks.add_parser("reply"); tr.add_argument("id", type=int); tr.add_argument("text")
    tc = tks.add_parser("close"); tc.add_argument("id", type=int)

    ex = sub.add_parser("explain", help="解释专业术语"); ex.add_argument("term")

    xp = sub.add_parser("export", help="导出 Word：客户画像（表格）/ 对话纪要")
    xp.add_argument("what", choices=["profile", "minutes"], help="profile=客户画像，minutes=对话纪要")
    xp.add_argument("customer")
    xp.add_argument("-o", "--output", help="输出文件路径，默认 exports/ 目录")
    xp.add_argument("--conv", type=int, help="（纪要）指定对话编号，见 history 命令")
    xp.add_argument("-n", type=int, default=1, help="（纪要）导出最近 N 次对话，默认 1")
    xp.add_argument("--no-raw", action="store_true", help="（纪要）不附对话原文")

    hd = sub.add_parser("hud", help="眼镜显示：演示 / 读速校准 / 模拟眼镜端")
    hds = hd.add_subparsers(dest="h_cmd", required=True)
    dm = hds.add_parser("demo"); dm.add_argument("text", nargs="*")
    dm.add_argument("--mode", choices=["fixed", "follow"]); dm.add_argument("--cps", type=float)
    hds.add_parser("calibrate")
    sv = hds.add_parser("serve"); sv.add_argument("--host"); sv.add_argument("--port", type=int)

    wb = sub.add_parser("web", help="启动本地 Web 界面")
    wb.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1")
    wb.add_argument("--port", type=int, default=8000, help="端口，默认 8000（冲突时自动换端口）")
    wb.add_argument("--no-browser", action="store_true", help="启动时不自动打开浏览器")

    dk = sub.add_parser("desktop", help="以独立桌面软件窗口启动（关闭窗口自动退出服务）")
    dk.add_argument("--host", default="127.0.0.1")
    dk.add_argument("--port", type=int, default=0, help="默认 0 自动分配空闲端口")
    dk.add_argument("--smoke-test", action="store_true", help="自检后台服务后立即退出（用于打包验证）")
    return p


COMMANDS = {"init": cmd_init, "kb": cmd_kb, "analyze": cmd_analyze, "friend": cmd_friend, "live": cmd_live,
            "profile": cmd_profile, "history": cmd_history, "customers": cmd_customers,
            "tickets": cmd_tickets, "explain": cmd_explain, "hud": cmd_hud, "export": cmd_export,
            "web": cmd_web, "desktop": cmd_desktop}


def main(argv=None):
    args = build_parser().parse_args(argv)
    agent = SalesAgent(load_config(args.config))
    try:
        COMMANDS[args.cmd](agent, args)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"错误：{e}")
        sys.exit(1)
