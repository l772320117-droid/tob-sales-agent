"""工单：知识库里没有的产品 / 库存不足 / 竞品料号替代 → 同步给公司对应部门或支持小组。"""
import json
import urllib.request

from .memory import now


class TicketCenter:
    def __init__(self, store, cfg):
        self.store = store
        self.cfg = cfg.get("tickets", {})

    def route(self, kind, category=None):
        routes = self.cfg.get("routes", {})
        if kind == "库存不足":
            return routes.get("库存", routes.get("default", "销售支持小组"))
        if kind == "竞品料号替代":
            return routes.get("替代", routes.get("default", "销售支持小组"))
        if category and category in routes:
            return routes[category]
        return routes.get("default", "销售支持小组")

    def create(self, customer_id, kind, content, category=None, conversation_id=None):
        dup = self.store.q("SELECT id, department FROM tickets WHERE customer_id=? AND content=? AND status='open'",
                           (customer_id, content))
        if dup:
            return {"id": dup[0]["id"], "department": dup[0]["department"], "kind": kind, "content": content, "new": False}
        dept = self.route(kind, category)
        tid = self.store.x(
            "INSERT INTO tickets(customer_id, conversation_id, department, kind, content, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
            (customer_id, conversation_id, dept, kind, content, now(), now()))
        pushed = self._push(tid, dept, kind, content)
        return {"id": tid, "department": dept, "kind": kind, "content": content, "new": True, "pushed": pushed}

    def _push(self, tid, dept, kind, content):
        url = self.cfg.get("webhook_url")
        if not url:
            return False
        text = f"【销售工单 #{tid}】→ {dept}\n类型：{kind}\n{content}"
        if self.cfg.get("webhook_type") == "feishu":
            body = {"msg_type": "text", "content": {"text": text}}
        else:  # 企业微信 / 钉钉机器人格式
            body = {"msgtype": "text", "text": {"content": text}}
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=10).read()
            self.store.x("UPDATE tickets SET pushed=1 WHERE id=?", (tid,))
            return True
        except Exception:
            return False

    def list(self, include_closed=False):
        sql = ("SELECT t.*, c.name AS customer FROM tickets t LEFT JOIN customers c ON c.id=t.customer_id"
               + ("" if include_closed else " WHERE t.status='open'") + " ORDER BY t.id DESC")
        return self.store.q(sql)

    def reply(self, tid, text, kb):
        rows = self.store.q("SELECT * FROM tickets WHERE id=?", (tid,))
        if not rows:
            raise ValueError(f"工单 #{tid} 不存在")
        t = rows[0]
        self.store.x("UPDATE tickets SET reply=?, status='answered', updated_at=? WHERE id=?", (text, now(), tid))
        # 部门答复自动回写知识库，下次同类问题可以直接检索到
        kb.add_answer(str(tid), f"问题：{t['content']}\n答复（{t['department']}）：{text}")
        return t

    def close(self, tid):
        self.store.x("UPDATE tickets SET status='closed', updated_at=? WHERE id=?", (now(), tid))
