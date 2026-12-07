"""知识库：用户上传文件建立。

支持类型（kind）：
  products  产品/库存/报价表（csv / xlsx），重复上传同名文件会覆盖 → 用于更新库存和价格
  glossary  术语表（csv / xlsx）
  style     话术风格指南（txt / md / docx / pdf）
  doc       其他资料：规格书、案例、FAQ（txt / md / docx / pdf / csv）
  answer    部门答复自动回写的知识
"""
import csv
import io
import json
import re
from pathlib import Path

from .memory import now

# ---------- 字段别名：兼容不同公司表头 ----------
FIELD_ALIASES = {
    "part": ["型号", "料号", "part", "pn", "物料编码", "规格型号"],
    "category": ["类别", "类型", "category", "type", "品类"],
    "brand": ["品牌", "brand", "厂商"],
    "cap": ["容值", "电容值", "容量", "capacitance", "cap"],
    "volt": ["耐压", "额定电压", "电压", "voltage", "rated voltage"],
    "dielectric": ["介质", "材质", "温度特性", "dielectric"],
    "package": ["封装", "尺寸", "package", "size", "case"],
    "stock": ["库存", "stock", "qty", "数量", "现货"],
    "price": ["单价", "价格", "price", "unit price"],
    "moq": ["moq", "最小起订量", "起订量"],
    "leadtime": ["交期", "货期", "lead time", "leadtime"],
    "application": ["应用", "application", "应用领域"],
    "cert": ["认证", "certification", "车规"],
}
GLOSSARY_ALIASES = {
    "term": ["术语", "term", "名词", "关键词"],
    "aliases": ["别名", "alias", "aliases", "同义词"],
    "explain": ["解释", "释义", "definition", "explain", "说明"],
    "customer_explain": ["通俗", "客户", "plain"],
    "extra": ["补充", "卖点", "extra", "备注"],
}

CAT_KEYWORDS = {
    "MLCC": ["MLCC", "贴片电容", "陶瓷电容", "片容"],
    "钽电容": ["钽电容", "钽"],
    "铝电解": ["铝电解", "电解电容"],
    "薄膜": ["薄膜", "MKP", "安规"],
}
_CAP_UNIT = {"p": 1, "n": 1e3, "u": 1e6, "μ": 1e6, "µ": 1e6, "皮法": 1, "纳法": 1e3, "微法": 1e6}
CAP_RE = re.compile(r"(\d+(?:\.\d+)?)\s?(?:(p|n|u|μ|µ)(?:f|F)?(?![a-zA-Z])|(皮法|纳法|微法))", re.I)
VOLT_RE = re.compile(r"(\d+(?:\.\d+)?)\s?(k?V|伏)(?![a-zA-Z])", re.I)
PKG_RE = re.compile(r"(?<!\d)(01005|0201|0402|0603|0805|1206|1210|1812|2220|3528|6032|7343)(?!\d)")
DIE_RE = re.compile(r"X7R|X5R|X7S|X6S|X8R|C0G|COG|NP0|NPO|Y5V", re.I)
QTY_RE = re.compile(r"(\d+(?:\.\d+)?)\s?(k|K|w|W|万|千)?\s?(pcs|PCS|颗|个|只|片)|(\d+(?:\.\d+)?)\s?(k|K|w|W|万)(?![a-zA-Z])")
PART_RE = re.compile(r"\b[A-Z]{2,}[A-Z0-9\-]{6,}\b")


def parse_cap(s):
    if not s:
        return None
    m = CAP_RE.search(str(s))
    if not m:
        return None
    unit = (m.group(2) or m.group(3) or "").lower()
    return float(m.group(1)) * _CAP_UNIT.get(unit, _CAP_UNIT.get(m.group(3) or "", 1))


def parse_volt(s):
    if not s:
        return None
    m = VOLT_RE.search(str(s))
    if not m:
        return None
    v = float(m.group(1))
    return v * 1000 if m.group(2).lower() == "kv" else v


def norm_die(s):
    s = (s or "").upper().replace("COG", "C0G").replace("NPO", "C0G").replace("NP0", "C0G")
    return s


def parse_qty(s):
    m = QTY_RE.search(s)
    if not m:
        return None
    num = float(m.group(1) or m.group(4))
    unit = (m.group(2) or m.group(5) or "").lower()
    return int(num * {"k": 1e3, "千": 1e3, "w": 1e4, "万": 1e4}.get(unit, 1))


def to_num(s):
    try:
        return float(re.sub(r"[^\d.]", "", str(s)) or "nan")
    except ValueError:
        return None


def fmt_cap(pf):
    if pf >= 1e6:
        return f"{pf / 1e6:g}uF"
    if pf >= 1e3:
        return f"{pf / 1e3:g}nF"
    return f"{pf:g}pF"


def _grams(s):
    s = s.lower()
    words = set(re.findall(r"[a-z0-9.\-]{2,}", s))
    cjk = re.sub(r"[^\u4e00-\u9fff]", "", s)
    return words | {cjk[i:i + 2] for i in range(len(cjk) - 1)}


def _map_header(header, aliases):
    mapping = {}
    for idx, h in enumerate(header):
        hl = str(h or "").strip().lower()
        for field, names in aliases.items():
            if field not in mapping and any(n.lower() in hl for n in names):
                mapping[field] = idx
                break
    return mapping


class KnowledgeBase:
    def __init__(self, store):
        self.store = store

    # ================= 文件读取 =================
    @staticmethod
    def _read_text(path):
        p = Path(path)
        ext = p.suffix.lower()
        if ext == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                raise RuntimeError("读取 PDF 需要先安装：pip install pypdf")
            return "\n".join(page.extract_text() or "" for page in PdfReader(str(p)).pages)
        if ext == ".docx":
            try:
                import docx
            except ImportError:
                raise RuntimeError("读取 Word 需要先安装：pip install python-docx")
            return "\n".join(par.text for par in docx.Document(str(p)).paragraphs)
        raw = p.read_bytes()
        for enc in ("utf-8-sig", "gbk"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", "ignore")

    def _read_table(self, path):
        p = Path(path)
        if p.suffix.lower() in (".xlsx", ".xlsm"):
            try:
                import openpyxl
            except ImportError:
                raise RuntimeError("读取 Excel 需要先安装：pip install openpyxl（或另存为 CSV）")
            ws = openpyxl.load_workbook(str(p), read_only=True, data_only=True).active
            rows = [["" if v is None else str(v) for v in r] for r in ws.iter_rows(values_only=True)]
        else:
            rows = list(csv.reader(io.StringIO(self._read_text(p))))
        rows = [r for r in rows if any(c.strip() for c in r)]
        return rows[0], rows[1:]

    def _guess_kind(self, path):
        ext = Path(path).suffix.lower()
        name = Path(path).stem.lower()
        if ext in (".csv", ".xlsx", ".xlsm"):
            header, _ = self._read_table(path)
            if "part" in _map_header(header, FIELD_ALIASES):
                return "products"
            if "term" in _map_header(header, GLOSSARY_ALIASES):
                return "glossary"
        if any(k in name for k in ("style", "playbook", "话术", "风格")):
            return "style"
        return "doc"

    # ================= 上传 / 管理 =================
    def add_file(self, path, kind="auto"):
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"文件不存在：{p}")
        kind = self._guess_kind(p) if kind == "auto" else kind
        self.remove(p.name)  # 同名覆盖：重新上传即更新库存/价格
        sid = self.store.x("INSERT INTO kb_sources(name, kind, path, items, created_at) VALUES(?,?,?,?,?)",
                           (p.name, kind, str(p.resolve()), 0, now()))
        if kind == "products":
            n = self._add_products(sid, p)
        elif kind == "glossary":
            n = self._add_glossary(sid, p)
        else:
            n = self._add_chunks(sid, self._read_text(p))
        self.store.x("UPDATE kb_sources SET items=? WHERE id=?", (n, sid))
        return {"name": p.name, "kind": kind, "items": n}

    def _add_products(self, sid, p):
        header, rows = self._read_table(p)
        header = [h.strip() for h in header]
        data = [(sid, json.dumps(dict(zip(header, [c.strip() for c in r])), ensure_ascii=False)) for r in rows]
        self.store.db.executemany("INSERT INTO products(source_id, data_json) VALUES(?,?)", data)
        self.store.db.commit()
        return len(data)

    def _add_glossary(self, sid, p):
        header, rows = self._read_table(p)
        m = _map_header(header, GLOSSARY_ALIASES)
        get = lambda r, f: (r[m[f]].strip() if f in m and m[f] < len(r) else "")
        data = [(sid, get(r, "term"), get(r, "aliases"), get(r, "explain"), get(r, "customer_explain"), get(r, "extra"))
                for r in rows if get(r, "term")]
        self.store.db.executemany(
            "INSERT INTO glossary(source_id, term, aliases, explain, customer_explain, extra) VALUES(?,?,?,?,?,?)", data)
        self.store.db.commit()
        return len(data)

    def _add_chunks(self, sid, text, size=300):
        paras = [x.strip() for x in re.split(r"\n\s*\n|\n(?=#)", text) if x.strip()]
        chunks, buf = [], ""
        for para in paras:
            if len(buf) + len(para) > size and buf:
                chunks.append(buf)
                buf = ""
            buf = f"{buf}\n{para}" if buf else para
        if buf:
            chunks.append(buf)
        self.store.db.executemany("INSERT INTO kb_chunks(source_id, text) VALUES(?,?)", [(sid, c) for c in chunks])
        self.store.db.commit()
        return len(chunks)

    def add_answer(self, title, text):
        name = f"部门答复#{title}"
        self.remove(name)
        sid = self.store.x("INSERT INTO kb_sources(name, kind, path, items, created_at) VALUES(?,?,?,?,?)",
                           (name, "answer", "", 1, now()))
        self._add_chunks(sid, text, size=2000)

    def remove(self, name):
        for s in self.store.q("SELECT id FROM kb_sources WHERE name=?", (name,)):
            for t in ("kb_chunks", "products", "glossary"):
                self.store.x(f"DELETE FROM {t} WHERE source_id=?", (s["id"],))
            self.store.x("DELETE FROM kb_sources WHERE id=?", (s["id"],))

    def list_sources(self):
        return self.store.q("SELECT name, kind, items, created_at FROM kb_sources ORDER BY id")

    # ================= 检索 =================
    def search_docs(self, query, k=3, kinds=("doc", "style", "answer")):
        qg = _grams(query)
        if not qg:
            return []
        marks = ",".join("?" * len(kinds))
        rows = self.store.q(
            f"SELECT c.text, s.name, s.kind FROM kb_chunks c JOIN kb_sources s ON s.id=c.source_id WHERE s.kind IN ({marks})",
            kinds)
        scored = []
        for r in rows:
            score = len(qg & _grams(r["text"])) / len(qg)
            if score > 0.08:
                scored.append((score, r))
        scored.sort(key=lambda x: -x[0])
        return [dict(r, score=round(s, 2)) for s, r in scored[:k]]

    def style_text(self, limit=1500):
        rows = self.store.q("SELECT c.text FROM kb_chunks c JOIN kb_sources s ON s.id=c.source_id WHERE s.kind='style'")
        return "\n".join(r["text"] for r in rows)[:limit]

    # ---------- 术语 ----------
    def glossary(self):
        return self.store.q("SELECT term, aliases, explain, customer_explain, extra FROM glossary")

    def detect_terms(self, text):
        found, low = [], text.lower()
        for g in self.glossary():
            names = [g["term"]] + [a for a in (g["aliases"] or "").split("|") if a]
            for n in names:
                if len(n) >= 2 and n.lower() in low:
                    found.append(dict(g, matched=n, source="知识库"))
                    break
        # 去掉被更长术语包含的重复项
        return found

    def lookup_term(self, term):
        t = term.strip().lower()
        for g in self.glossary():
            names = [g["term"]] + [a for a in (g["aliases"] or "").split("|") if a]
            if any(t == n.lower() for n in names):
                return dict(g, source="知识库")
        return None

    # ---------- 产品 ----------
    def products(self):
        out = []
        for r in self.store.q("SELECT data_json FROM products"):
            row = json.loads(r["data_json"])
            header = list(row.keys())
            m = _map_header(header, FIELD_ALIASES)
            f = {field: row[header[idx]] for field, idx in m.items()}
            out.append({"raw": row, "f": f})
        return out

    @staticmethod
    def extract_needs(text):
        """从一条客户消息里抽取产品需求（容值/耐压/封装/介质/类别/用量/料号）。"""
        needs = []
        for seg in re.split(r"[。；;！!？?\n]|还有|另外", text):
            caps = CAP_RE.findall(seg)
            parts = PART_RE.findall(seg)
            if not caps and not parts:
                continue
            need = {"raw": seg.strip()}
            cap = parse_cap(seg)
            if cap:
                need["cap_pf"] = cap
                need["cap"] = fmt_cap(cap)
            v = parse_volt(seg)
            if v:
                need["volt"] = v
            m = PKG_RE.search(seg)
            if m:
                need["package"] = m.group(1)
            m = DIE_RE.search(seg)
            if m:
                need["dielectric"] = norm_die(m.group(0))
            for cat, kws in CAT_KEYWORDS.items():
                if any(k.lower() in seg.lower() for k in kws):
                    need["category"] = cat
                    break
            if "车规" in seg or "AEC" in seg.upper():
                need["auto_grade"] = True
            q = parse_qty(seg)
            if q:
                need["qty"] = q
            if parts:
                need["part"] = parts[0]
            needs.append(need)
        # 用量常出现在同一条消息的其它句子里：补到没有用量的需求上
        q_all = parse_qty(text)
        if q_all:
            for n in needs:
                n.setdefault("qty", q_all)
                break
        return needs

    def find_products(self, need):
        res = []
        for p in self.products():
            f = p["f"]
            if need.get("part"):
                if need["part"].upper() in (f.get("part") or "").upper():
                    res.append(p)
                continue
            if need.get("cap_pf"):
                rc = parse_cap(f.get("cap"))
                if not rc or abs(rc - need["cap_pf"]) / need["cap_pf"] > 0.01:
                    continue
            if need.get("volt"):
                rv = parse_volt(f.get("volt"))
                if not rv or rv < need["volt"]:
                    continue
            if need.get("package") and need["package"] not in (f.get("package") or ""):
                continue
            if need.get("dielectric") and norm_die(f.get("dielectric")) != need["dielectric"]:
                continue
            if need.get("category") and need["category"] not in (f.get("category") or ""):
                continue
            if need.get("auto_grade") and "AEC" not in (f.get("cert") or "").upper() and "汽车" not in (f.get("application") or ""):
                continue
            res.append(p)
        res.sort(key=lambda p: (parse_volt(p["f"].get("volt")) or 0))
        return res
