"""本地存储（SQLite）：客户、对话、分析、知识库、工单、设置。"""
import datetime
import hashlib
import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers(
    id INTEGER PRIMARY KEY, name TEXT UNIQUE, sales_stage TEXT DEFAULT '陌生人',
    sales_step TEXT DEFAULT '', profile_json TEXT DEFAULT '{}', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS friend_state(
    customer_id INTEGER PRIMARY KEY, stage TEXT, data_json TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS conversations(
    id INTEGER PRIMARY KEY, customer_id INTEGER, channel TEXT, module TEXT,
    raw_text TEXT, raw_hash TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS messages(
    id INTEGER PRIMARY KEY, conversation_id INTEGER, speaker TEXT, is_me INTEGER, ts TEXT, content TEXT);
CREATE TABLE IF NOT EXISTS analyses(
    id INTEGER PRIMARY KEY, conversation_id INTEGER, module TEXT, result_json TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS kb_sources(
    id INTEGER PRIMARY KEY, name TEXT, kind TEXT, path TEXT, items INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS kb_chunks(id INTEGER PRIMARY KEY, source_id INTEGER, text TEXT);
CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, source_id INTEGER, data_json TEXT);
CREATE TABLE IF NOT EXISTS glossary(
    id INTEGER PRIMARY KEY, source_id INTEGER, term TEXT, aliases TEXT,
    explain TEXT, customer_explain TEXT, extra TEXT);
CREATE TABLE IF NOT EXISTS tickets(
    id INTEGER PRIMARY KEY, customer_id INTEGER, conversation_id INTEGER, department TEXT,
    kind TEXT, content TEXT, status TEXT DEFAULT 'open', reply TEXT DEFAULT '',
    pushed INTEGER DEFAULT 0, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS pipeline_runs(
    id INTEGER PRIMARY KEY, customer_id INTEGER, stage TEXT,
    input_json TEXT, result_json TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY, customer_id INTEGER, kind TEXT, skill TEXT,
    source TEXT, detail_json TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS chat_messages(
    id INTEGER PRIMARY KEY, customer_id INTEGER, role TEXT, content TEXT,
    skill TEXT, run_id INTEGER, meta_json TEXT, created_at TEXT);
"""

_ALL = object()
VALID_DEAL_STATUS = {"跟进中", "赢单", "丢单"}


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(customers)").fetchall()}
        if "deal_status" not in cols:
            self.db.execute("ALTER TABLE customers ADD COLUMN deal_status TEXT DEFAULT '跟进中'")
        if "won_at" not in cols:
            self.db.execute("ALTER TABLE customers ADD COLUMN won_at TEXT")
        self.db.commit()

    def q(self, sql, args=()):
        return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def x(self, sql, args=()):
        cur = self.db.execute(sql, args)
        self.db.commit()
        return cur.lastrowid

    # ---------- 客户 ----------
    def get_customer(self, name, create=True):
        rows = self.q("SELECT * FROM customers WHERE name=?", (name,))
        if rows:
            c = rows[0]
        elif create:
            self.x("INSERT INTO customers(name, created_at, updated_at) VALUES(?,?,?)", (name, now(), now()))
            c = self.q("SELECT * FROM customers WHERE name=?", (name,))[0]
        else:
            return None
        c["profile"] = json.loads(c.pop("profile_json") or "{}")
        return c

    def update_customer(self, cid, sales_stage=None, sales_step=None, profile=None):
        sets, args = ["updated_at=?"], [now()]
        if sales_stage:
            sets.append("sales_stage=?"); args.append(sales_stage)
        if sales_step:
            sets.append("sales_step=?"); args.append(sales_step)
        if profile is not None:
            sets.append("profile_json=?"); args.append(json.dumps(profile, ensure_ascii=False))
        self.x(f"UPDATE customers SET {', '.join(sets)} WHERE id=?", (*args, cid))

    def list_customers(self):
        return self.q(
            "SELECT id, name, sales_stage, sales_step, COALESCE(deal_status,'跟进中') AS deal_status, won_at, updated_at "
            "FROM customers ORDER BY updated_at DESC"
        )

    # ---------- 对话 ----------
    def save_conversation(self, cid, channel, module, raw, msgs):
        h = hashlib.md5(f"{module}|{raw}".encode("utf-8")).hexdigest()
        dup = self.q("SELECT id FROM conversations WHERE customer_id=? AND raw_hash=?", (cid, h))
        if dup:
            return dup[0]["id"], False
        conv_id = self.x(
            "INSERT INTO conversations(customer_id, channel, module, raw_text, raw_hash, created_at) VALUES(?,?,?,?,?,?)",
            (cid, channel, module, raw, h, now()))
        self.db.executemany(
            "INSERT INTO messages(conversation_id, speaker, is_me, ts, content) VALUES(?,?,?,?,?)",
            [(conv_id, m.speaker, int(m.is_me), m.ts, m.content) for m in msgs])
        self.db.commit()
        return conv_id, True

    def save_analysis(self, conv_id, module, result):
        self.x("INSERT INTO analyses(conversation_id, module, result_json, created_at) VALUES(?,?,?,?)",
               (conv_id, module, json.dumps(result, ensure_ascii=False), now()))

    def history(self, cid, n=10):
        convs = self.q("SELECT * FROM conversations WHERE customer_id=? ORDER BY id DESC LIMIT ?", (cid, n))
        for c in convs:
            c["messages"] = self.q("SELECT speaker, is_me, ts, content FROM messages WHERE conversation_id=? ORDER BY id", (c["id"],))
            a = self.q("SELECT result_json FROM analyses WHERE conversation_id=? ORDER BY id DESC LIMIT 1", (c["id"],))
            c["analysis"] = json.loads(a[0]["result_json"]) if a else None
        return convs

    # ---------- 朋友模块状态 ----------
    def get_friend_state(self, cid):
        r = self.q("SELECT * FROM friend_state WHERE customer_id=?", (cid,))
        if not r:
            return None, {}
        return r[0]["stage"], json.loads(r[0]["data_json"] or "{}")

    def set_friend_state(self, cid, stage, data):
        self.x("INSERT OR REPLACE INTO friend_state(customer_id, stage, data_json, updated_at) VALUES(?,?,?,?)",
               (cid, stage, json.dumps(data, ensure_ascii=False), now()))

    # ---------- 设置 ----------
    def get_setting(self, key, default=None):
        r = self.q("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(r[0]["value"]) if r else default

    def set_setting(self, key, value):
        self.x("INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)", (key, json.dumps(value, ensure_ascii=False)))

    # ---------- 销售工作台运行记录 ----------
    def save_run(self, customer_id, stage, inputs, result):
        t = now()
        rid = self.x(
            "INSERT INTO pipeline_runs(customer_id, stage, input_json, result_json, created_at) VALUES(?,?,?,?,?)",
            (customer_id, stage, json.dumps(inputs, ensure_ascii=False, default=str),
             json.dumps(result, ensure_ascii=False, default=str), t),
        )
        return rid, t

    def get_run(self, rid):
        rows = self.q(
            "SELECT r.*, c.name AS customer FROM pipeline_runs r "
            "LEFT JOIN customers c ON c.id=r.customer_id WHERE r.id=?",
            (rid,),
        )
        if not rows:
            return None
        r = rows[0]
        r["inputs"] = json.loads(r.pop("input_json") or "{}")
        r["result"] = json.loads(r.pop("result_json") or "{}")
        return r

    def list_runs(self, customer_id=None, stage=None, limit=20):
        conds, args = [], []
        if customer_id is not None:
            conds.append("r.customer_id=?"); args.append(customer_id)
        if stage:
            conds.append("r.stage=?"); args.append(stage)
        where = f"WHERE {' AND '.join(conds)}" if conds else ""
        rows = self.q(
            f"SELECT r.id, r.stage, r.created_at, r.result_json, c.name AS customer "
            f"FROM pipeline_runs r LEFT JOIN customers c ON c.id=r.customer_id {where} "
            f"ORDER BY r.id DESC LIMIT ?",
            (*args, limit),
        )
        out = []
        for r in rows:
            res = json.loads(r.pop("result_json") or "{}")
            out.append({
                "id": r["id"], "stage": r["stage"], "created_at": r["created_at"],
                "customer": r["customer"], "title": res.get("title", ""), "summary": res.get("summary", ""),
            })
        return out

    def stage_counts(self, customer_id):
        rows = self.q(
            "SELECT stage, COUNT(*) AS runs, MAX(created_at) AS last_at "
            "FROM pipeline_runs WHERE customer_id=? GROUP BY stage",
            (customer_id,),
        )
        return {r["stage"]: {"runs": r["runs"], "last_at": r["last_at"]} for r in rows}

    # ---------- 成交状态 ----------
    def set_deal_status(self, cid, status):
        if status not in VALID_DEAL_STATUS:
            raise ValueError(f"无效的成交状态：{status}（可选：跟进中/赢单/丢单）")
        won_at = now() if status == "赢单" else None
        self.x("UPDATE customers SET deal_status=?, won_at=?, updated_at=? WHERE id=?", (status, won_at, now(), cid))
        return {"deal_status": status, "won_at": won_at}

    # ---------- 行为事件 ----------
    def log_event(self, kind, customer_id=None, skill=None, source=None, detail=None):
        return self.x(
            "INSERT INTO events(customer_id, kind, skill, source, detail_json, created_at) VALUES(?,?,?,?,?,?)",
            (customer_id, kind, skill, source, json.dumps(detail or {}, ensure_ascii=False, default=str), now()),
        )

    def events(self, customer_id=_ALL, kinds=None, limit=2000):
        conds, args = [], []
        if customer_id is not _ALL:
            if customer_id is None:
                conds.append("e.customer_id IS NULL")
            else:
                conds.append("e.customer_id=?"); args.append(customer_id)
        if kinds:
            marks = ",".join("?" * len(kinds))
            conds.append(f"e.kind IN ({marks})"); args.extend(kinds)
        where = f"WHERE {' AND '.join(conds)}" if conds else ""
        rows = self.q(
            f"SELECT e.*, c.name AS customer FROM events e "
            f"LEFT JOIN customers c ON c.id=e.customer_id {where} "
            f"ORDER BY e.id DESC LIMIT ?",
            (*args, limit),
        )
        rows.reverse()
        for r in rows:
            r["detail"] = json.loads(r.pop("detail_json") or "{}")
        return rows

    # ---------- 工作台对话记录 ----------
    def add_chat(self, customer_id, role, content, skill=None, run_id=None, meta=None):
        t = now()
        mid = self.x(
            "INSERT INTO chat_messages(customer_id, role, content, skill, run_id, meta_json, created_at) VALUES(?,?,?,?,?,?,?)",
            (customer_id, role, content, skill, run_id, json.dumps(meta or {}, ensure_ascii=False, default=str), t),
        )
        return mid, t

    def chat_history(self, customer_id, limit=30):
        if customer_id is None:
            rows = self.q(
                "SELECT m.*, r.result_json FROM chat_messages m "
                "LEFT JOIN pipeline_runs r ON r.id=m.run_id "
                "WHERE m.customer_id IS NULL ORDER BY m.id DESC LIMIT ?",
                (limit,),
            )
        else:
            rows = self.q(
                "SELECT m.*, r.result_json FROM chat_messages m "
                "LEFT JOIN pipeline_runs r ON r.id=m.run_id "
                "WHERE m.customer_id=? ORDER BY m.id DESC LIMIT ?",
                (customer_id, limit),
            )
        rows.reverse()
        for r in rows:
            r["meta"] = json.loads(r.pop("meta_json") or "{}")
            rj = r.pop("result_json", None)
            if rj:
                res = json.loads(rj)
                if r.get("run_id"):
                    res.setdefault("run_id", r["run_id"])
                r["result"] = res
        return rows
