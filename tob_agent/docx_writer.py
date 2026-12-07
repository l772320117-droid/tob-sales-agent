"""极简 Word (.docx) 生成器：只用标准库（zipfile + XML），支持标题、段落、项目符号、表格（含首列合并）。"""
import datetime
import zipfile
from xml.sax.saxutils import escape

W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' \
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
PAGE_W = 9026  # A4 去掉左右 2.54cm 页边距后的宽度（dxa）

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

STYLES = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles {W_NS}>
<w:docDefaults>
 <w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="微软雅黑" w:cs="Calibri"/>
  <w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="en-US" w:eastAsia="zh-CN"/></w:rPr></w:rPrDefault>
 <w:pPrDefault><w:pPr><w:spacing w:after="80" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault>
</w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>
 <w:pPr><w:jc w:val="center"/><w:spacing w:before="120" w:after="120"/></w:pPr>
 <w:rPr><w:b/><w:color w:val="1F3864"/><w:sz w:val="40"/><w:szCs w:val="40"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
 <w:pPr><w:keepNext/><w:pBdr><w:bottom w:val="single" w:sz="8" w:space="2" w:color="2F5496"/></w:pBdr>
 <w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr>
 <w:rPr><w:b/><w:color w:val="2F5496"/><w:sz w:val="30"/><w:szCs w:val="30"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>
 <w:pPr><w:keepNext/><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr>
 <w:rPr><w:b/><w:color w:val="2F5496"/><w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr></w:style>
</w:styles>"""


def _run(text, bold=False, color=None, size=None):
    rpr = ("<w:b/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "") + \
          (f'<w:sz w:val="{size * 2}"/><w:szCs w:val="{size * 2}"/>' if size else "")
    lines = str(text if text is not None else "").split("\n")
    inner = "<w:br/>".join(f'<w:t xml:space="preserve">{escape(l)}</w:t>' for l in lines)
    return f"<w:r>{f'<w:rPr>{rpr}</w:rPr>' if rpr else ''}{inner}</w:r>"


def _p(runs, style=None, align=None, indent=None, after=None):
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + \
          (f'<w:spacing w:after="{after}"/>' if after is not None else "") + \
          (f'<w:ind w:left="{indent}" w:hanging="240"/>' if indent else "") + \
          (f'<w:jc w:val="{align}"/>' if align else "")
    return f"<w:p>{f'<w:pPr>{ppr}</w:pPr>' if ppr else ''}{runs}</w:p>"


class Docx:
    def __init__(self, title=""):
        self.title = title
        self.body = []

    def title_(self, text):
        self.body.append(_p(_run(text), "Title"))

    def heading(self, text, level=1):
        self.body.append(_p(_run(text), f"Heading{level}"))

    def para(self, text, bold=False, color=None, size=None, align=None):
        self.body.append(_p(_run(text, bold, color, size), align=align))

    def kv(self, key, value):
        self.body.append(_p(_run(f"{key}：", bold=True) + _run(value)))

    def bullet(self, text):
        self.body.append(_p(_run(f"•  {text}"), indent=360, after=40))

    def bullets(self, items, empty="（无）"):
        if not items:
            self.para(empty, color="808080")
        for it in items:
            self.bullet(it)

    def table(self, headers, rows, widths=None, merge_first=False, empty="（无）"):
        if not rows:
            self.para(empty, color="808080")
            return
        n = len(headers)
        widths = widths or [1] * n
        cols = [int(PAGE_W * w / sum(widths)) for w in widths]
        border = "".join(f'<w:{b} w:val="single" w:sz="4" w:space="0" w:color="A6A6A6"/>'
                         for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
        xml = [f'<w:tbl><w:tblPr><w:tblW w:w="{PAGE_W}" w:type="dxa"/>'
               f'<w:tblBorders>{border}</w:tblBorders><w:tblLayout w:type="fixed"/>'
               f'<w:tblCellMar><w:top w:w="40" w:type="dxa"/><w:left w:w="90" w:type="dxa"/>'
               f'<w:bottom w:w="40" w:type="dxa"/><w:right w:w="90" w:type="dxa"/></w:tblCellMar></w:tblPr>'
               '<w:tblGrid>' + "".join('<w:gridCol w:w="%d"/>' % c for c in cols) + '</w:tblGrid>']

        def cell(text, w, fill=None, bold=False, vmerge=None):
            tcpr = f'<w:tcW w:w="{w}" w:type="dxa"/>' + \
                   (f'<w:vMerge w:val="{vmerge}"/>' if vmerge == "restart" else ("<w:vMerge/>" if vmerge else "")) + \
                   (f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else "") + '<w:vAlign w:val="center"/>'
            return f"<w:tc><w:tcPr>{tcpr}</w:tcPr>{_p(_run(text, bold), after=0)}</w:tc>"

        xml.append('<w:tr><w:trPr><w:tblHeader/></w:trPr>' +
                   "".join(cell(h, cols[i], "D9E2F3", True) for i, h in enumerate(headers)) + "</w:tr>")
        prev = object()
        for ri, row in enumerate(rows):
            row = list(row) + [""] * (n - len(row))
            cells = []
            for i, v in enumerate(row):
                vm = None
                if i == 0 and merge_first:
                    nxt_same = ri + 1 < len(rows) and rows[ri + 1][0] == v
                    if v == prev:
                        vm = "continue"
                    elif nxt_same:
                        vm = "restart"
                fill = "F2F2F2" if i == 0 and merge_first else None
                cells.append(cell("" if vm == "continue" else v, cols[i], fill, bold=(i == 0 and merge_first), vmerge=vm))
            prev = row[0]
            xml.append("<w:tr>" + "".join(cells) + "</w:tr>")
        xml.append("</w:tbl>")
        self.body.append("".join(xml))
        self.body.append(_p("", after=60))

    def save(self, path):
        doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W_NS}><w:body>'
               + "".join(self.body) +
               '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" '
               'w:left="1440" w:header="851" w:footer="992" w:gutter="0"/></w:sectPr></w:body></w:document>')
        ts = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties '
                'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f'<dc:title>{escape(self.title)}</dc:title><dc:creator>ToB 销售 Agent</dc:creator>'
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{ts}</dcterms:created></cp:coreProperties>')
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", CONTENT_TYPES)
            z.writestr("_rels/.rels", RELS)
            z.writestr("word/_rels/document.xml.rels", DOC_RELS)
            z.writestr("word/styles.xml", STYLES)
            z.writestr("word/document.xml", doc)
            z.writestr("docProps/core.xml", core)
        return path
