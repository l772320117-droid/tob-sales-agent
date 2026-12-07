"""聊天记录解析：支持微信/飞书复制粘贴的常见格式。

支持的格式：
  1) 姓名 2026-11-20 10:02      （下一行起为内容，微信/飞书复制常见）
     姓名 10:02
  2) 姓名：内容 / 姓名: 内容
  3) [10:02] 姓名：内容
"""
import re
from dataclasses import dataclass, asdict


@dataclass
class Message:
    speaker: str
    content: str
    is_me: bool = False
    ts: str = ""

    def to_dict(self):
        return asdict(self)


_TIME = r"(?:\d{4}[-/年.]\d{1,2}[-/月.]\d{1,2}日?\s*)?(?:昨天|今天|星期.|周.)?\s*(?:上午|下午|晚上|凌晨|中午)?\s*\d{1,2}:\d{2}(?::\d{2})?"
_NAME = r"[^\s:：\[\]]{1,20}"
HEADER_RE = re.compile(rf"^(?P<name>{_NAME})\s+(?P<ts>{_TIME})\s*$")
TS_FIRST_RE = re.compile(rf"^\[?(?P<ts>{_TIME})\]?\s+(?P<name>{_NAME})\s*[:：]\s*(?P<content>.*)$")
INLINE_RE = re.compile(rf"^(?P<name>{_NAME})\s*[:：]\s*(?P<content>.*)$")


def parse_chat(text, me_names=("我",), customer=None):
    lines = [l.strip() for l in text.replace("\r\n", "\n").split("\n")]
    known = set(me_names) | ({customer} if customer else set())

    # 第一遍：统计疑似说话人，避免把「价格：0.1元」这类内容误判为说话人
    inline_cnt, header_cnt = {}, {}
    for l in lines:
        m = HEADER_RE.match(l)
        if m:
            header_cnt[m["name"]] = header_cnt.get(m["name"], 0) + 1
            continue
        m = INLINE_RE.match(l)
        if m:
            inline_cnt[m["name"]] = inline_cnt.get(m["name"], 0) + 1
    header_speakers = {n for n, c in header_cnt.items() if n in known or c >= 2}
    inline_speakers = {n for n, c in inline_cnt.items() if n in known or c >= 2}

    msgs, cur = [], None
    for l in lines:
        if not l:
            continue
        m = HEADER_RE.match(l)
        if m and m["name"] in header_speakers:
            cur = Message(m["name"], "", ts=m["ts"].strip())
            msgs.append(cur)
            continue
        m = TS_FIRST_RE.match(l)
        if m:
            cur = Message(m["name"], m["content"], ts=m["ts"].strip())
            msgs.append(cur)
            continue
        m = INLINE_RE.match(l)
        if m and m["name"] in inline_speakers:
            cur = Message(m["name"], m["content"])
            msgs.append(cur)
            continue
        if cur is None:
            cur = Message(customer or "客户", l)
            msgs.append(cur)
        else:
            cur.content = f"{cur.content}\n{l}" if cur.content else l

    msgs = [m for m in msgs if m.content.strip()]
    for m in msgs:
        m.is_me = m.speaker in me_names
    return msgs


def customer_text(msgs):
    return "\n".join(m.content for m in msgs if not m.is_me)


def me_text(msgs):
    return "\n".join(m.content for m in msgs if m.is_me)


def transcript(msgs, limit=None):
    items = msgs[-limit:] if limit else msgs
    return "\n".join(f"{'【我】' if m.is_me else '【' + m.speaker + '】'}{m.content}" for m in items)
