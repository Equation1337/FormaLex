"""Local source extraction, document export, and per-user TeX installation."""
from __future__ import annotations

import codecs
import hashlib
import html
from html.parser import HTMLParser
import io
from itertools import groupby
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
import zlib
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile


MAX_FILE = 20 * 1024 * 1024
MAX_TEXT = 2_000_000
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PRINT_FONT = Path(__file__).resolve().parent / "vendor" / "ZCOOLXiaoWei-Regular.ttf"
EMOJI_FONT = PRINT_FONT.with_name("NotoEmoji.ttf")
SYMBOL_FONT = PRINT_FONT.with_name("DejaVuSans.ttf")


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head", "template"}:
            self.ignored += 1
        if tag in {"p", "br", "div", "td", "li", "article", "section", "tr", "h1", "h2", "h3"} and not self.ignored:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head", "template"} and self.ignored:
            self.ignored -= 1

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def _decode(data):
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    raise ValueError("无法识别文本编码，请另存为 UTF-8 后导入。")


def _read_docx(data):
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            doc = archive.getinfo("word/document.xml")
            if doc.file_size > 24 * 1024 * 1024:
                raise ValueError("Word 正文过大，请分章导入。")
            xml = archive.read(doc)
            if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
                raise ValueError("文档 XML 包含不支持的声明。")
            root = ET.fromstring(xml)
    except (BadZipFile, KeyError, ET.ParseError, RuntimeError) as exc:
        raise ValueError("无法读取 DOCX，请检查文件是否完整或已加密。") from exc
    lines = []
    for para in root.iter(f"{{{WORD}}}p"):
        tokens = []
        for item in para.iter():
            tag = item.tag.rsplit("}", 1)[-1]
            if tag == "t" and item.text:
                tokens.append(item.text)
            elif tag in ("br", "tab"):
                tokens.append("\n" if tag == "br" else "\t")
        lines.append("".join(tokens))
    return "\n".join(lines)


def _read_pdf(data):
    try:
        from pypdf import PdfReader
    except ImportError:
        archive = Path(__file__).parent / "vendor" / "pypdf.zip"
        if archive.is_file():
            if str(archive) not in sys.path:
                sys.path.append(str(archive))
            from pypdf import PdfReader
        else:
            exe = shutil.which("pdftotext")
            if not exe:
                raise RuntimeError("PDF 文本提取器未安装。请安装 pypdf 或导入 DOCX、TXT。")
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "source.pdf"
                path.write_bytes(data)
                result = subprocess.run([exe, "-enc", "UTF-8", str(path), "-"], capture_output=True,
                                        timeout=45, creationflags=FLAGS)
                if result.returncode:
                    raise ValueError("无法读取 PDF，请检查文件是否已加密。")
                return result.stdout.decode("utf-8", "replace")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("请先解锁 PDF 后导入。")
        if len(reader.pages) > 600:
            raise ValueError("PDF 超过 600 页，请分册导入。")
        parts, size = [], 0
        for page in reader.pages:
            part = page.extract_text() or ""
            size += len(part)
            if size > MAX_TEXT:
                raise ValueError("资料正文过长，请分章导入。")
            parts.append(part)
        return "\n\n".join(parts)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("PDF 文本层无法读取，请检查加密状态或另存为文本。") from exc


def import_document(filename: str, data: bytes) -> str:
    if len(data) > MAX_FILE:
        raise ValueError("单份资料上限为 20 MiB。")
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        body = _read_pdf(data)
    elif suffix == ".docx":
        body = _read_docx(data)
    elif suffix in {".txt", ".md", ".markdown", ".bib", ".bibtex", ".tex", ".csv", ".ris", ".json", ".html", ".htm"}:
        body = _decode(data)
        if "\x00" in body:
            raise ValueError("该文件含有非文本内容。")
        if suffix in {".html", ".htm"}:
            parser = _HTMLText()
            parser.feed(body)
            parser.close()
            body = "".join(parser.parts)
    else:
        raise ValueError("支持 PDF、DOCX、TXT、Markdown、BibTeX、RIS、LaTeX、HTML、CSV 和 JSON。")
    body = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body:
        raise ValueError("未提取到文字。扫描 PDF 请先识别文字（OCR）后导入。" if suffix == ".pdf" else "资料没有可读取的正文。")
    if len(body) > MAX_TEXT:
        raise ValueError("资料正文过长，请分章导入。")
    return body


MAX_REFERENCES = 200


class _BibliographySyntax(Exception):
    """The whole original file should be kept as one source."""


def _reference_record(filename, number, key, fields, raw):
    values = {label:" ".join(value.split()) for label,value in fields if value and value.strip()}
    name = values.get("题名") or key or f"文献 {number}"
    summary = [f"{label}：{value}" for label,value in values.items()]
    if key:
        summary.append("条目键：" + key)
    summary.extend([f"来源：{Path(filename).name} · 第 {number} 条", "", "原始记录", raw])
    return name[:240], "\n".join(summary)


class _BibReader:
    def __init__(self, text):
        self.text, self.i = text, 0
        self.macros = {}
        self.macro_length = 0

    def skip(self):
        while self.i < len(self.text):
            if self.text[self.i].isspace():
                self.i += 1
            elif self.text[self.i] == "%":
                end = self.text.find("\n",self.i)
                self.i = end + 1 if end >= 0 else len(self.text)
            else:
                break

    def take(self, char):
        self.skip()
        if self.text.startswith(char,self.i):
            self.i += len(char)
            return True
        return False

    def require(self, char):
        if not self.take(char):
            raise _BibliographySyntax()

    def word(self):
        self.skip()
        start = self.i
        while self.i<len(self.text) and not self.text[self.i].isspace() and self.text[self.i] not in ',(){}@%="#':
            self.i += 1
        if self.i == start:
            raise _BibliographySyntax()
        return self.text[start:self.i]

    def group(self, opener):
        # In quoted values braces protect quotes. In braced values quotes are ordinary text.
        closer = {'{':'}','(':')','"':'"'}[opener]
        start,depth = self.i,0
        while self.i<len(self.text):
            ch = self.text[self.i]
            self.i += 1
            if ch == "\\":
                self.i += 1
            elif ch==closer and depth==0:
                return self.text[start:self.i-1]
            elif ch=="{" or (opener=="(" and ch=="("):
                depth += 1
            elif ch=="}" or (opener=="(" and ch==")"):
                if not depth:
                    raise _BibliographySyntax()
                depth -= 1
        raise _BibliographySyntax()

    def value(self):
        parts, length = [],0
        while True:
            self.skip()
            if self.take("{"):
                part = self.group("{")
            elif self.take('"'):
                part = self.group('"')
            else:
                word = self.word()
                part = self.macros.get(word.lower(),word)
            length += len(part)
            if length>MAX_TEXT:
                raise ValueError("BibTeX 字符串展开后超过正文上限，请简化宏后导入。")
            parts.append(part)
            if not self.take("#"):
                return "".join(parts)

    def records(self):
        self.skip()
        while self.i<len(self.text):
            start = self.i
            self.require("@")
            kind = self.word().lower()
            if self.take("{"):
                opener,closer = "{","}"
            elif self.take("("):
                opener,closer = "(",")"
            else:
                raise _BibliographySyntax()
            if kind in {"comment","preamble"}:
                self.group(opener)
            elif kind=="string":
                key = self.word().lower()
                self.require("=")
                value = self.value()
                self.macro_length += len(value) - len(self.macros.get(key,""))
                self.macros[key] = value
                self.take(",")
                self.require(closer)
                if self.macro_length>MAX_TEXT:
                    raise ValueError("BibTeX 宏定义超过正文上限，请拆分文件。")
            else:
                key = self.word()
                self.require(",")
                fields = {}
                while not self.take(closer):
                    name = self.word().lower()
                    self.require("=")
                    if name in fields:
                        raise _BibliographySyntax()
                    fields[name] = self.value()
                    if not self.take(","):
                        self.require(closer)
                        break
                if not fields:
                    raise _BibliographySyntax()
                yield key,fields,self.text[start:self.i]
            self.skip()


def _ris_records(text):
    raw,fields = [],{}
    last = None
    for line in text.splitlines(keepends=True):
        match = re.fullmatch(r"([A-Z0-9]{2})[ \t]+-[ \t]?(.*)",line.rstrip("\r\n"))
        if not match:
            if line.strip() and (not raw or last is None):
                raise _BibliographySyntax()
            if raw:
                raw.append(line)
                if line.strip():
                    fields[last][-1] += " " + line.strip()
            continue
        key,value = match.groups()
        if key=="TY":
            if raw:
                raise _BibliographySyntax()
            fields = {}
        elif not raw:
            raise _BibliographySyntax()
        raw.append(line)
        if key=="ER":
            if len(fields)<2:
                raise _BibliographySyntax()
            yield fields,"".join(raw)
            raw,fields,last = [],{},None
        else:
            fields.setdefault(key,[]).append(value.strip())
            last = key
    if raw:
        raise _BibliographySyntax()


def import_references(filename: str, data: bytes) -> list[tuple[str,str]]:
    """Return independently citable records, or [] to import the entire file unchanged."""
    ext = Path(filename).suffix.lower()
    if ext not in {".bib",".bibtex",".ris"}:
        return []
    if len(data)>MAX_FILE:
        raise ValueError("单份资料上限为 20 MiB。")
    text = _decode(data)
    if "\x00" in text:
        raise ValueError("参考文献文件含有非文本内容。")
    if len(text)>MAX_TEXT:
        raise ValueError("资料正文过长，请分章导入。")
    records = []
    total_length = 0
    def append(key,metadata,raw):
        nonlocal total_length
        if len(records)==MAX_REFERENCES:
            raise ValueError(f"每次最多可导入 {MAX_REFERENCES} 条参考文献，请拆分文件。")
        record = _reference_record(filename,len(records)+1,key,metadata,raw)
        total_length += len(record[1])
        if total_length>MAX_TEXT*3:
            raise ValueError("文献元数据展开后过长，请拆分文件。")
        records.append(record)
    try:
        if ext==".ris":
            for fields,raw in _ris_records(text):
                def first(*tags):
                    return next((v for tag in tags for v in fields.get(tag,[]) if v), "")
                year = re.search(r"\b\d{4}\b",first("PY","Y1","DA"))
                author = fields.get("AU") or fields.get("A1") or []
                metadata = [("题名",first("TI","T1","CT","BT")),("作者","；".join(author)),
                            ("年份",year[0] if year else ""),("DOI",first("DO"))]
                append(first("ID"),metadata,raw)
        else:
            for key,fields,raw in _BibReader(text).records():
                # Grouping braces protect BibTeX casing. The complete source stays below.
                def display(field):
                    return re.sub(r"(?<!\\)[{}]","",fields.get(field,""))
                year = display("year")
                if not year:
                    date = re.search(r"\b\d{4}\b",display("date"))
                    year = date[0] if date else ""
                metadata = [("题名",display("title")),("作者",display("author")),
                            ("年份",year),("DOI",display("doi"))]
                append(key,metadata,raw)
    except _BibliographySyntax:
        return []
    return records


def _blocks(title, markdown):
    lines = markdown.splitlines()
    blocks, paragraph = [], []

    def finish():
        if paragraph:
            blocks.append(("p", " ".join(paragraph)))
            paragraph.clear()

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line:
            finish()
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", line)
        bullet = re.match(r"^(?:[-*+]\s+|(\d+)[.)]\s+)(.+)$", line)
        if line.startswith("```") or line.startswith("~~~"):
            finish()
            marker, content = line[:3], []
            while i < len(lines) and not lines[i].lstrip().startswith(marker):
                content.append(lines[i])
                i += 1
            i += 1
            blocks.append(("code", "\n".join(content)))
        elif line.startswith("$$") and (line == "$$" or line.endswith("$$")):
            finish()
            if line == "$$":
                content = []
                while i < len(lines) and lines[i].strip() != "$$":
                    content.append(lines[i])
                    i += 1
                i += 1
                line = "\n".join(content)
            else:
                line = line[2:-2]
            blocks.append(("math", line.strip()))
        elif "|" in line and i < len(lines) and re.fullmatch(r"\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?", lines[i].strip()):
            finish()
            rows = [line]
            i += 1
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(lines[i].strip())
                i += 1
            blocks.append(("table", [[v.strip() for v in r.strip("|").split("|")] for r in rows]))
        elif heading:
            finish()
            blocks.append(("h" + str(len(heading[1])), heading[2]))
        elif bullet:
            finish()
            blocks.append(("li", (bullet[1] + ". " if bullet[1] else "• ") + bullet[2]))
        elif line.startswith(">"):
            finish()
            blocks.append(("quote", line.lstrip(">").strip()))
        else:
            paragraph.append(line)
    finish()
    if title and (not blocks or blocks[0][0] != "h1"):
        blocks.insert(0, ("h1", title))
    return blocks


INLINE = re.compile(r"(\*\*[^*\n]+\*\*|__[^_\n]+__|`[^`\n]+`|\$[^$\n]+\$|\*[^*\n]+\*|\[[^\]\n]+\]\(https?://[^()\s]+\))")


def _inline(value):
    for n, part in enumerate(INLINE.split(value)):
        if not part:
            continue
        if n % 2 == 0:
            yield "t", part
        elif part.startswith(("**", "__")):
            yield "b", part[2:-2]
        elif part.startswith("["):
            label, url = part[1:-1].split("](", 1)
            yield "link", (label, url)
        else:
            yield {"*": "i", "`": "code", "$": "math"}[part[0]], part[1:-1]


def _plain_inline(value):
    return "".join(v[0] + " (" + v[1] + ")" if k == "link" else v for k, v in _inline(value))


def _html_inline(value):
    pieces = []
    for k, v in _inline(value):
        if k == "link":
            pieces.append('<a href="' + html.escape(v[1], quote=True) + '">' + html.escape(v[0]) + '</a>')
        elif k == "t":
            pieces.append(html.escape(v))
        else:
            tag = {"b":"strong", "i":"em", "code":"code", "math":"var"}[k]
            pieces.append(f"<{tag}>" + html.escape(v) + f"</{tag}>")
    return "".join(pieces)


def _html_doc(title, blocks, *, literal=False):
    def inline(value):
        return html.escape(value).replace("\n", "<br>") if literal else _html_inline(value)

    parts = []
    for kind, val in blocks:
        if kind == "table":
            rows = []
            for i, row in enumerate(val):
                cell = "th" if i == 0 else "td"
                rows.append("<tr>" + "".join(f"<{cell}>{inline(v)}</{cell}>" for v in row) + "</tr>")
            parts.append("<table>" + "".join(rows) + "</table>")
        elif kind == "code":
            parts.append("<pre><code>" + html.escape(val) + "</code></pre>")
        elif kind == "math":
            parts.append('<p class="formula"><var>' + html.escape(val) + "</var></p>")
        else:
            tag = {"quote":"blockquote", "li":"p"}.get(kind, kind)
            parts.append(f"<{tag}>{inline(val)}</{tag}>")
    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>""" + html.escape(title) + """</title>
<style>@page{size:A4;margin:22mm 24mm}*{box-sizing:border-box}body{margin:2em auto;max-width:46em;color:#20282a;font:12pt/1.65 "Noto Serif CJK SC","Songti SC","SimSun",serif;overflow-wrap:anywhere}
h1,h2,h3,h4,h5,h6{line-height:1.35;break-after:avoid;font-family:"Microsoft YaHei","Noto Sans CJK SC",sans-serif}h1{font-size:23pt;margin:0 0 .85em}h2{font-size:16pt;margin:1.3em 0 .45em}
p{margin:.3em 0 .7em;orphans:2;widows:2}blockquote{margin:.8em 1.1em;border-left:2px solid #91aaa9;padding-left:1em}a{color:#265952}table{width:100%;border-collapse:collapse;font-size:10.5pt}th,td{border:1px solid #bdc9c7;padding:.4em;text-align:left}th{background:#eff3f1}
code,pre{font:10pt/1.5 Consolas,monospace}pre{white-space:pre-wrap;padding:1em;background:#f3f5f4}.formula{text-align:center}@media print{body{margin:0;max-width:none}tr{break-inside:avoid}}</style></head><body>""" + "\n".join(parts) + "</body></html>"


def _xml_docx(blocks, *, literal=False):
    ET.register_namespace("w", WORD)
    def add(node, tag, **attrs):
        return ET.SubElement(node, f"{{{WORD}}}{tag}", {f"{{{WORD}}}{k}":str(v) for k,v in attrs.items()})
    root = ET.Element(f"{{{WORD}}}document")
    body = add(root, "body")
    def paragraph(parent, kind, val, header=False):
        p = add(parent, "p")
        pp = add(p, "pPr")
        is_heading = kind.startswith("h")
        if is_heading:
            add(pp, "pStyle", val="Heading"+kind[1])
            add(pp, "keepNext")
            add(pp, "outlineLvl", val=int(kind[1])-1)
        add(pp, "spacing", before=200 if is_heading else 0, after=110, line=320, lineRule="auto")
        for style, text in ([("code", val)] if kind == "code" else
                            [("math", val)] if kind == "math" else
                            [("t", val)] if literal else _inline(val)):
            run = add(p, "r")
            rp = add(run, "rPr")
            face = "Consolas" if style == "code" else "Times New Roman"
            add(rp, "rFonts", ascii=face, hAnsi=face, eastAsia="Microsoft YaHei" if is_heading else "SimSun")
            if is_heading or header or style == "b":
                add(rp, "b")
            if style == "i" or kind == "quote":
                add(rp, "i")
            add(rp, "sz", val=36 if kind=="h1" else (30 if is_heading else 24))
            if style == "link":
                text = text[0] + " (" + text[1] + ")"
            for i, line in enumerate(text.split("\n")):
                if i:
                    add(run, "br")
                t = add(run, "t")
                t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                t.text = line
    for kind, val in blocks:
        if kind == "table":
            table = add(body, "tbl")
            props = add(table, "tblPr")
            add(props, "tblW", w=5000, type="pct")
            borders = add(props, "tblBorders")
            for name in ["top","left","bottom","right","insideH","insideV"]:
                add(borders,name,val="single",sz=4,color="CAD2D0")
            columns = max(map(len,val))
            grid = add(table, "tblGrid")
            for _ in range(columns):
                add(grid,"gridCol",w=9360//columns)
            for i,row in enumerate(val):
                tr = add(table,"tr")
                if i == 0:
                    add(add(tr,"trPr"),"tblHeader")
                for j in range(columns):
                    tc = add(tr,"tc")
                    add(add(tc,"tcPr"),"tcW",w=9360//columns,type="dxa")
                    paragraph(tc,"p",row[j] if j<len(row) else "",i==0)
        else:
            paragraph(body, kind, val)
    section = add(body, "sectPr")
    add(section, "pgSz", w=11906, h=16838)
    add(section, "pgMar", top=1370, bottom=1370, left=1370, right=1370, header=708, footer=708)
    styles = ET.Element(f"{{{WORD}}}styles")
    normal = add(styles,"style",type="paragraph",styleId="Normal",default=1)
    add(normal,"name",val="Normal")
    add(normal,"qFormat")
    for level in range(1,7):
        style = add(styles,"style",type="paragraph",styleId=f"Heading{level}")
        add(style,"name",val=f"heading {level}")
        add(style,"basedOn",val="Normal")
        add(style,"qFormat")
        add(add(style,"pPr"),"outlineLvl",val=level-1)
    buf = io.BytesIO()
    with ZipFile(buf,"w",ZIP_DEFLATED) as out:
        out.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>')
        out.writestr("_rels/.rels", f'<Relationships xmlns="{REL}"><Relationship Id="rId1" Type="{OFFICE}/officeDocument" Target="word/document.xml"/></Relationships>')
        out.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="{REL}"><Relationship Id="rId1" Type="{OFFICE}/styles" Target="styles.xml"/></Relationships>')
        out.writestr("word/document.xml", ET.tostring(root,encoding="utf-8",xml_declaration=True))
        out.writestr("word/styles.xml", ET.tostring(styles,encoding="utf-8",xml_declaration=True))
    return buf.getvalue()


TEX_ESCAPES = dict(zip("\\{}%$#&_~^<>", (
    r"\textbackslash{}", r"\{",r"\}",r"\%",r"\$",r"\#",r"\&",r"\_",
    r"\textasciitilde{}",r"\textasciicircum{}",r"\textless{}",r"\textgreater{}")))
MATH_COMMANDS = set(("frac dfrac tfrac sqrt sum prod int iint iiint oint lim log ln exp sin cos tan arcsin "
                    "arccos arctan max min gcd det mod bmod pmod left right big Big bigg Bigg cdot times "
                    "div pm mp le leq ge geq neq approx sim equiv infty partial nabla to rightarrow "
                    "leftarrow leftrightarrow Rightarrow Leftarrow Leftrightarrow mapsto in notin subset "
                    "subseteq supset supseteq cup cap emptyset forall exists lvert rvert lVert rVert "
                    "langle rangle ldots cdots dots alpha beta gamma delta epsilon varepsilon zeta eta "
                    "theta vartheta iota kappa lambda mu nu xi pi varpi rho sigma tau upsilon phi varphi "
                    "chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega mathrm "
                    "mathit mathbf mathbb mathcal text operatorname overline underline hat bar vec "
                    "widehat widetilde dot ddot quad qquad").split())


def _tex_escape(value):
    return "".join(TEX_ESCAPES.get(c, c) for c in value)


def _tex_math(value):
    remaining = re.sub(r"\\(?:[A-Za-z]+|[,!;:{}| ])", "", value)
    cmds = re.findall(r"\\([A-Za-z]+)", value)
    depth = 0
    for char in re.sub(r"\\[{}]", "", value):
        depth += (char == "{") - (char == "}")
        if depth < 0:
            return None
    if depth or "^^" in value or any(c in remaining for c in "\\%$&#~") or any(k not in MATH_COMMANDS for k in cmds):
        return None
    return value


def _tex_inline(value):
    pieces = []
    for k,v in _inline(value):
        if k == "link":
            pieces.append(_tex_escape(v[0] + " (" + v[1] + ")"))
        elif k == "math" and _tex_math(v) is not None:
            pieces.append("$" + v + "$")
        elif k in ("b","i","code"):
            pieces.append({"b":r"\textbf","i":r"\textit","code":r"\texttt"}[k] + "{" + _tex_escape(v) + "}")
        else:
            pieces.append(_tex_escape(v))
    return "".join(pieces)


def _tex_doc(blocks, *, literal=False):
    def inline(value):
        return _tex_escape(value).replace("\n", r"\newline{}") if literal else _tex_inline(value)

    # Fandol ships in the Tectonic/TeX Live bundle, including on non-Windows systems.
    parts = [r"""% !TeX program = xelatex
% UTF-8. Compile with XeLaTeX or Tectonic.
\documentclass[UTF8,11pt,a4paper,fontset=fandol]{ctexart}
\usepackage[margin=24mm]{geometry}
\usepackage{amsmath,amssymb,tabularx,longtable,array}
\setlength{\parindent}{0pt}
\setlength{\parskip}{0.55em}
\setlength{\emergencystretch}{2em}
\begin{document}"""]
    for kind, val in blocks:
        if kind.startswith("h"):
            command = {"h1":"section","h2":"subsection","h3":"subsubsection"}.get(kind,"paragraph")
            parts.append("\\" + command + "*{" + inline(val) + "}")
        elif kind == "math":
            expr = _tex_math(val)
            parts.append(r"\[" + expr + r"\]" if expr is not None else _tex_escape(val))
        elif kind == "code":
            parts.extend(r"\noindent\texttt{" + _tex_escape(l) + r"}\par" for l in val.splitlines())
        elif kind == "table":
            cols = max(map(len,val))
            parts.append(r"\begin{longtable}{" + (r"p{\dimexpr\linewidth/" + str(cols) + r"-2\tabcolsep\relax}")*cols + "}")
            for i,row in enumerate(val):
                values = [inline(v) for v in row + [""] * (cols-len(row))]
                if i == 0:
                    values = [r"\textbf{" + v + "}" for v in values]
                parts.append(" & ".join(values) + r" \\ " + (r"\hline\endhead" if i == 0 else ""))
            parts.append(r"\end{longtable}")
        elif kind == "quote":
            parts.append(r"\begin{quote}" + inline(val) + r"\end{quote}")
        else:
            parts.append(inline(val))
    return "\n\n".join(parts) + "\n\\end{document}\n"


def _tectonic_home():
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        xdg = Path(os.environ.get("XDG_DATA_HOME") or "")
        base = xdg if xdg.is_absolute() else Path.home() / ".local" / "share"
    return base / "FormaLex" / "tools"


def _find_tex():
    private = _tectonic_home() / ("tectonic.exe" if os.name == "nt" else "tectonic")
    if private.is_file() and os.access(private, os.X_OK):
        return "Tectonic", str(private)
    search_path = os.environ.get("PATH") or os.defpath
    if sys.platform == "darwin":
        # Finder's PATH omits Homebrew and the standard MacTeX binaries.
        search_path += os.pathsep + os.pathsep.join(("/opt/homebrew/bin", "/usr/local/bin", "/Library/TeX/texbin"))
    for exe, name in (("tectonic","Tectonic"),("xelatex","XeLaTeX"),("lualatex","LuaLaTeX")):
        path = shutil.which(exe, path=search_path)
        if path:
            return name, path
    return None, None


def _browser():
    for name in ("msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        path = shutil.which(name)
        if path:
            return path
    if sys.platform == "darwin":
        for base in (Path("/Applications"), Path.home() / "Applications"):
            for app in ("Google Chrome", "Microsoft Edge", "Chromium"):
                path = base / (app + ".app") / "Contents" / "MacOS" / app
                if path.is_file() and os.access(path, os.X_OK):
                    return str(path)
    elif os.name == "nt":
        for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            base = os.environ.get(key)
            if base:
                for rel in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
                    path = Path(base) / rel
                    if path.is_file():
                        return str(path)
    return None


def _print_fonts():
    if os.name == "nt":
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        return [fonts/"msyh.ttc", PRINT_FONT, EMOJI_FONT, SYMBOL_FONT, fonts/"simsun.ttc", fonts/"arial.ttf"]
    if sys.platform == "darwin":
        return [PRINT_FONT, EMOJI_FONT, SYMBOL_FONT, Path("/System/Library/Fonts/Supplemental/Songti.ttc"),
                Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf")]
    return [PRINT_FONT, EMOJI_FONT, SYMBOL_FONT, Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]


def _pdf_typeface(chars, font_path):
    """Read a TrueType face and preserve glyph indices when subsetting its outlines."""
    data = font_path.read_bytes()
    unpack = struct.unpack_from
    off = unpack(">I", data, 12)[0] if data[:4] == b"ttcf" else 0
    tables = {}
    for i in range(unpack(">H",data,off+4)[0]):
        tag,_,start,size = unpack(">4sIII",data,off+12+i*16)
        tables[tag] = data[start:start+size]
    if b"glyf" not in tables or b"OS/2" not in tables or unpack(">H", tables[b"OS/2"], 8)[0] & 0x0202:
        raise RuntimeError("当前字体无法嵌入文档")
    cmap = tables[b"cmap"]
    cmaps = {}
    for i in range(unpack(">H",cmap,2)[0]):
        plat,encoding,pos = unpack(">HHI",cmap,4+i*8)
        if plat==0 or (plat==3 and encoding in (1,10)):
            cmaps[unpack(">H",cmap,pos)[0]] = pos
    ids = {}
    if 12 in cmaps:
        pos = cmaps[12]
        groups = unpack(">I",cmap,pos+12)[0]
        segments = list(struct.iter_unpack(">III",cmap[pos+16:pos+16+12*groups]))
        from bisect import bisect_right
        starts = [s for s,e,g in segments]
        for ch in chars:
            point = ord(ch)
            j = bisect_right(starts,point)-1
            if j >= 0:
                start,end,glyph = segments[j]
                if point<=end:
                    ids[ch] = glyph + point-start
    if 4 in cmaps:
        from bisect import bisect_left
        pos = cmaps[4]
        count = unpack(">H",cmap,pos+6)[0]//2
        ends = unpack(f">{count}H",cmap,pos+14)
        starts = unpack(f">{count}H",cmap,pos+16+2*count)
        deltas = unpack(f">{count}h",cmap,pos+16+4*count)
        ranges_offset = pos+16+6*count
        ranges = unpack(f">{count}H",cmap,ranges_offset)
        for ch in chars - ids.keys():
            cp = ord(ch)
            j = bisect_left(ends,cp)
            if j<count and starts[j]<=cp:
                g = unpack(">H", cmap, ranges_offset+2*j+ranges[j]+2*(cp-starts[j]))[0] if ranges[j] else cp
                ids[ch] = (g+deltas[j]) % 65536 if g else 0
    ids = {ch: glyph for ch, glyph in ids.items() if glyph}
    if not ids:
        return None
    upem = unpack(">H",tables[b"head"],18)[0]
    num_metrics = unpack(">H",tables[b"hhea"],34)[0]
    widths = {ch:round(1000*unpack(">H",tables[b"hmtx"],min(g,num_metrics-1)*4)[0]/upem) for ch,g in ids.items()}
    bbox = [round(v*1000/upem) for v in unpack(">4h",tables[b"head"],36)]
    # Keep complete component glyphs for accented Latin and composite CJK characters.
    if not (unpack(">H",tables[b"OS/2"],8)[0] & 0x0100):
        num = unpack(">H",tables[b"maxp"],4)[0]
        long_fmt = unpack(">h",tables[b"head"],50)[0]
        locations = list(unpack(f">{num+1}{'I' if long_fmt else 'H'}",tables[b"loca"][:(num+1)*(4 if long_fmt else 2)]))
        if not long_fmt:
            locations = [v*2 for v in locations]
        glyf = tables[b"glyf"]
        keep = set(ids.values()) | {0}
        queue = list(keep)
        while queue:
            g = queue.pop()
            loc,end = locations[g:g+2]
            if end-loc<10 or unpack(">h",glyf,loc)[0]>=0:
                continue
            cur = loc+10
            while cur+4<=end:
                flags,child = unpack(">HH",glyf,cur)
                if child not in keep:
                    keep.add(child)
                    queue.append(child)
                cur += 4 + (4 if flags&1 else 2) + (2 if flags&8 else 4 if flags&64 else 8 if flags&128 else 0)
                if not flags&32:
                    break
        new_glyf, new_loca = bytearray(), []
        for g in range(num):
            new_loca.append(len(new_glyf))
            if g in keep:
                new_glyf.extend(glyf[locations[g]:locations[g+1]])
        new_loca.append(len(new_glyf))
        tables[b"glyf"] = bytes(new_glyf)
        tables[b"loca"] = struct.pack(f">{num+1}I",*new_loca)
        head = bytearray(tables[b"head"])
        struct.pack_into(">h",head,50,1)
        tables[b"head"] = bytes(head)
    head = bytearray(tables[b"head"])
    head[8:12] = bytes(4)
    tables[b"head"] = bytes(head)
    tags = sorted(set(tables)&set(b"head hhea maxp hmtx loca glyf cmap name post OS/2 cvt  fpgm prep gasp".split()))
    if b"cvt " in tables:
        tags = sorted(tags+[b"cvt "])
    def checksum(v):
        return sum(x[0] for x in struct.iter_unpack(">I",v)) & 0xffffffff
    n = len(tags)
    power = n.bit_length()-1
    directory = bytearray(struct.pack(">IHHHH",65536,n,16*(1<<power),power,n*16-16*(1<<power)))
    contents = bytearray()
    offsets = {}
    for tag in tags:
        current = tables[tag]
        padded = current + bytes(-len(current)%4)
        offsets[tag] = 12+n*16+len(contents)
        directory.extend(struct.pack(">4sIII",tag,checksum(padded),offsets[tag],len(current)))
        contents.extend(padded)
    face = directory+contents
    struct.pack_into(">I",face,offsets[b"head"]+8,(0xb1b0afba-checksum(face)) & 0xffffffff)
    return bytes(face),ids,widths,bbox


def _offline_pdf(blocks, *, literal=False):
    """Portable text-layer PDF for machines without a usable TeX bundle or browser."""
    paragraphs, chars = [], {" "}
    for kind,val in blocks:
        if kind == "table":
            rows = val if literal else [[_plain_inline(c) for c in row] for row in val]
            paragraphs.append((kind,rows))
            chars.update("".join(cell for row in rows for cell in row))
        else:
            plain = val if literal or kind in {"math","code"} else _plain_inline(val)
            paragraphs.append((kind,plain))
            chars.update(plain)
    chars.difference_update("\n\t")
    objects = [b"",b""]
    def obj(value):
        objects.append(value if isinstance(value,bytes) else value.encode("ascii"))
        return len(objects)
    def stream(raw, extra=""):
        compressed = zlib.compress(raw)
        return obj(f"<< /Length {len(compressed)} /Filter /FlateDecode {extra} >>\nstream\n".encode() + compressed + b"\nendstream")
    remaining = chars.copy()
    resources, face_for, cid, widths = [], {}, {}, {}
    for path in _print_fonts():
        if not path.is_file():
            continue
        try:
            subset = _pdf_typeface(remaining, path)
        except (RuntimeError, OSError, ValueError, struct.error):
            continue
        if subset is None:
            continue
        face, gids, advances, bbox = subset
        selected = sorted(gids)
        if len(selected) >= 65535:
            raise ValueError("文稿中的不同字符过多，请分章导出。")
        index = len(resources)
        resource = f"F{index}"
        font_name = "FMLXA" + chr(65 + index) + "+Document"
        cid.update((ch, i) for i, ch in enumerate(selected, 1))
        face_for.update(dict.fromkeys(selected, resource))
        widths.update(advances)
        font_file = stream(face, f"/Length1 {len(face)}")
        descriptor = obj(f"<< /Type /FontDescriptor /FontName /{font_name} /Flags 4 /FontBBox [{' '.join(map(str,bbox))}] /ItalicAngle 0 /Ascent 1000 /Descent -250 /CapHeight 730 /StemV 80 /FontFile2 {font_file} 0 R >>")
        glyphmap = stream(struct.pack(f">{len(selected)+1}H",0,*(gids[ch] for ch in selected)))
        metrics = " ".join(str(advances[ch]) for ch in selected)
        descendant = obj(f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{font_name} /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /FontDescriptor {descriptor} 0 R /CIDToGIDMap {glyphmap} 0 R /W [1 [{metrics}]] >>")
        mapping = ["/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n/CMapName /FormaLexUnicode def\n/CMapType 2 def\n1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange"]
        for start in range(0,len(selected),100):
            group = selected[start:start+100]
            mapping.append(f"{len(group)} beginbfchar")
            mapping.extend(f"<{cid[ch]:04X}> <{ch.encode('utf-16-be').hex()}>" for ch in group)
            mapping.append("endbfchar")
        mapping.append("endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend")
        unicode_map = stream("\n".join(mapping).encode("ascii"))
        font = obj(f"<< /Type /Font /Subtype /Type0 /BaseFont /{font_name} /Encoding /Identity-H /DescendantFonts [{descendant} 0 R] /ToUnicode {unicode_map} 0 R >>")
        resources.append(f"/{resource} {font} 0 R")
        remaining.difference_update(selected)
        if not remaining:
            break
    if remaining:
        raise RuntimeError("可用字体缺少字形 " + "".join(sorted(remaining)[:12]))
    font_resources = " ".join(resources)
    pages, commands = [], []
    def finish_page():
        if not commands:
            return
        content = stream("\n".join(commands).encode("ascii"))
        pages.append(obj(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] /Resources << /Font << {font_resources} >> >> /Contents {content} 0 R >>"))
        commands.clear()
    def draw_text(value,size,x,y):
        commands.append(f"BT 0.12 0.15 0.15 rg 1 0 0 1 {x:.2f} {y:.2f} Tm")
        for resource, run in groupby(value, key=face_for.__getitem__):
            encoded = "".join(f"{cid[ch]:04x}" for ch in run)
            commands.append(f"/{resource} {size} Tf <{encoded}> Tj")
        commands.append("ET")
    def wrap(value,size,max_width):
        for line in value.expandtabs(4).split("\n"):
            buffer,advance = [],0
            # Keep Latin words together when they fit. Long URLs still wrap.
            for word in re.findall(r"[\x21-\x7e]+|.",line):
                word_width = sum(widths[ch] for ch in word)*size/1000
                if advance and advance+word_width>max_width and word_width<=max_width:
                    yield "".join(buffer)
                    buffer,advance = [],0
                for ch in word:
                    w = widths[ch]*size/1000
                    if advance and advance+w>max_width:
                        yield "".join(buffer)
                        buffer,advance = [],0
                    buffer.append(ch)
                    advance += w
            yield "".join(buffer)
    y = 774
    for kind,val in paragraphs:
        if kind == "table":
            cols = max(map(len,val))
            col_width = 465 / cols
            for row_index,row in enumerate(val):
                cells = [list(wrap(cell,10,max(10,col_width-10))) for cell in row]
                height = max(map(len,cells))
                offset = 0
                while offset < height:
                    available = int((y-62-8)//16)
                    if available<1 or (offset==0 and height<=44 and available<height):
                        finish_page()
                        y,available = 774,44
                    count = min(available,height-offset)
                    row_height = count*16+8
                    for col in range(cols):
                        left = 65 + col*col_width
                        shade = "0.93 0.95 0.94" if row_index==0 else "1 1 1"
                        commands.append(f"q {shade} rg 0.74 0.80 0.78 RG 0.5 w {left:.2f} {y-row_height:.2f} {col_width:.2f} {row_height} re B Q")
                        if col < len(cells):
                            for n,line in enumerate(cells[col][offset:offset+count]):
                                draw_text(line,10,left+5,y-15-16*n)
                    offset += count
                    y -= row_height
            y -= 12
            continue
        heading = kind.startswith("h")
        size = 23 if kind=="h1" else 16 if heading else 11
        leading = size*1.65
        left = 75 if kind=="quote" else 65
        if heading and y < 86+leading:
            finish_page()
            y = 774
        if heading and commands:
            y -= 7
        for ln in wrap(val,size,530-left):
            if y < 62:
                finish_page()
                y = 774
            if ln:
                draw_text(ln,size,left,y)
            y -= leading
        y -= 6
    finish_page()
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = ("<< /Type /Pages /Kids [" + " ".join(f"{v} 0 R" for v in pages) + f"] /Count {len(pages)} >>").encode("ascii")
    out = io.BytesIO()
    out.write(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj_data in enumerate(objects,1):
        offsets.append(out.tell())
        out.write(f"{index} 0 obj\n".encode() + obj_data + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        out.write(f"{offset:010} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def _pdf_document(title, blocks, use_latex, *, literal=False):
    name, exe = _find_tex() if use_latex else (None,None)
    supplementary = set()
    for kind, value in blocks:
        text = "".join(cell for row in value for cell in row) if kind == "table" else value
        supplementary.update(re.findall(r"[\U00010000-\U0010ffff]", text))

    def read_output(path):
        data = path.read_bytes()
        # An engine may successfully print an emoji as a bitmap, or silently omit it.
        if supplementary and supplementary.difference(_read_pdf(data)):
            raise ValueError("排版结果的文字层缺少原文字符")
        return data

    with tempfile.TemporaryDirectory(prefix="formalex-pdf-") as tmp:
        work = Path(tmp)
        pdf = work / "article.pdf"
        errors = []
        if exe:
            (work / "article.tex").write_text(_tex_doc(blocks, literal=literal), encoding="utf-8")
            args = [exe, "--untrusted", "--keep-logs", "article.tex"] if name=="Tectonic" else [
                exe,"-no-shell-escape","-interaction=nonstopmode","-halt-on-error","article.tex"]
            try:
                job = subprocess.run(args,cwd=tmp,capture_output=True,timeout=55,creationflags=FLAGS)
                if job.returncode == 0 and pdf.is_file():
                    log = work / "article.log"
                    if b"Missing character:" in (job.stdout + job.stderr) or (log.is_file() and b"Missing character:" in log.read_bytes()):
                        raise ValueError("排版引擎报告原文缺少字形")
                    return read_output(pdf)
                detail = (job.stderr or job.stdout).decode("utf-8","replace").strip().splitlines()
                errors.append(name + "：" + (detail[-1][:240] if detail else "编译失败"))
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                errors.append(f"{name}：{exc}")
        browser = _browser()
        # Embedded outlines retain searchable supplementary characters, even where
        # the system's browser prints only a color image for the same text.
        if supplementary or not browser:
            try:
                return _offline_pdf(blocks, literal=literal)
            except (RuntimeError, OSError, ValueError, struct.error) as exc:
                errors.append("本地字体排版：" + str(exc))
        if browser:
            page = work / "article.html"
            content = _html_doc(title, blocks, literal=literal)
            if PRINT_FONT.is_file():
                shutil.copyfile(PRINT_FONT, work / "print-font.ttf")
                if EMOJI_FONT.is_file():
                    shutil.copyfile(EMOJI_FONT, work / "print-emoji.ttf")
                if SYMBOL_FONT.is_file():
                    shutil.copyfile(SYMBOL_FONT, work / "print-symbol.ttf")
                font_css = """@font-face{font-family:FormaLexPrint;src:url('print-font.ttf') format('truetype')}
@font-face{font-family:FormaLexEmoji;src:url('print-emoji.ttf') format('truetype');unicode-range:U+1F000-1FAFF}
@font-face{font-family:FormaLexSymbols;src:url('print-symbol.ttf') format('truetype')}
body{font-family:FormaLexEmoji,"Noto Serif CJK SC","Songti SC","SimSun",FormaLexPrint,FormaLexSymbols,serif}
h1,h2,h3,h4,h5,h6{font-family:FormaLexEmoji,"Microsoft YaHei","Noto Sans CJK SC",FormaLexPrint,FormaLexSymbols,sans-serif}
pre,code{font-family:FormaLexEmoji,Consolas,FormaLexSymbols,FormaLexPrint,monospace}"""
                content = content.replace("</style>", font_css + "</style>", 1)
            page.write_text(content, encoding="utf-8")
            dest = work / "print.pdf"
            flags = ["--headless","--disable-gpu","--no-first-run","--disable-extensions",
                     "--disable-background-networking","--no-pdf-header-footer",
                     "--user-data-dir=" + str(work / "profile"), "--print-to-pdf=" + str(dest)]
            try:
                job = subprocess.run([browser, *flags, page.as_uri()],cwd=tmp,stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=45,creationflags=FLAGS)
                if dest.is_file() and dest.stat().st_size:
                    return read_output(dest)
                errors.append("浏览器打印未生成 PDF")
            except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
                errors.append(f"浏览器打印失败：{exc}")
            if not supplementary:
                try:
                    return _offline_pdf(blocks, literal=literal)
                except (RuntimeError, OSError, ValueError, struct.error) as exc:
                    errors.append("本地字体排版：" + str(exc))
        detail = "；".join(errors)
        raise RuntimeError("无法生成 PDF，请检查 LaTeX 引擎或安装 Edge、Chrome。" + detail)


_INSTALL_LOCK = threading.Lock()
_INSTALL = {"installing":False,"message":"","log":[]}
_VERSION = "0.17.0"
_TECTONIC_RELEASES = {
    ("Windows", "x86_64"): ("x86_64-pc-windows-msvc.zip", "f61ce51f0b0ade1015b7de7ef368541c5424e9756ecbd0d7af97d6d48030845f"),
    ("Linux", "x86_64"): ("x86_64-unknown-linux-musl.tar.gz", "8533d07f9ccbd7a65824b9e0459041bca34af1eb33daba48f59215593753a3b7"),
    ("Linux", "aarch64"): ("aarch64-unknown-linux-musl.tar.gz", "b10954a95404f3ab2328d2fa59a5ebab8e657f893fab096f98be8db7c0c979b8"),
    ("Darwin", "x86_64"): ("x86_64-apple-darwin.tar.gz", "7c90ef5b6ddb1eb1937e4337add5237b79338e4b9676459fa91187d24d6cdf80"),
    ("Darwin", "aarch64"): ("aarch64-apple-darwin.tar.gz", "a3f1cac7c5678f01661a92212f58480ae3b0634115d880dbc59e2953ded45667"),
}


def _tectonic_release():
    machine = platform.machine().lower()
    canonical = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    return _TECTONIC_RELEASES.get((platform.system(), canonical))


def latex_status():
    name, path = _find_tex()
    with _INSTALL_LOCK:
        return {"available":bool(path),"engine":name,"installSupported":bool(_tectonic_release()),
                "installing":_INSTALL["installing"],"log":list(_INSTALL["log"]),
                "message":_INSTALL["message"] or (f"已检测到 {name}" if name else "尚未安装 LaTeX 引擎")}


def _progress(message):
    with _INSTALL_LOCK:
        _INSTALL["message"] = message
        _INSTALL["log"].append(message)
        _INSTALL["log"] = _INSTALL["log"][-25:]


def _install_worker(release):
    try:
        target, checksum = release
        url = f"https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%40{_VERSION}/tectonic-{_VERSION}-{target}"
        folder = _tectonic_home()
        folder.mkdir(mode=0o700 if os.name != "nt" else 0o777, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder,prefix="download-") as tmp:
            archive = Path(tmp) / "release"
            digest = hashlib.sha256()
            total, checkpoint = 0, 0
            with urlopen(Request(url,headers={"User-Agent":"FormaLex"}),timeout=30) as response, archive.open("wb") as out:
                while chunk := response.read(256*1024):
                    total += len(chunk)
                    if total > 64*1024*1024:
                        raise ValueError("发布包超出预期大小")
                    digest.update(chunk)
                    out.write(chunk)
                    if total - checkpoint >= 2*1024*1024:
                        checkpoint = total
                        _progress(f"正在下载官方发行包，已接收 {total//1024//1024} MiB")
            if digest.hexdigest() != checksum:
                raise ValueError("发行包 SHA-256 校验失败")
            _progress("校验通过，正在安装到当前用户目录")
            if target.endswith(".zip"):
                candidate = Path(tmp) / "tectonic.exe"
                with ZipFile(archive) as z, z.open(candidate.name) as src, candidate.open("wb") as out:
                    shutil.copyfileobj(src, out)
            else:
                candidate = Path(tmp) / "tectonic"
                with tarfile.open(archive, "r:gz") as tar:
                    entry = tar.getmember(candidate.name)
                    if not entry.isfile():
                        raise ValueError("引擎程序文件无效")
                    with tar.extractfile(entry) as src, candidate.open("wb") as out:
                        shutil.copyfileobj(src, out)
                candidate.chmod(0o755)
            subprocess.run([str(candidate),"--version"],check=True,capture_output=True,timeout=10,creationflags=FLAGS)
            os.replace(candidate, folder / candidate.name)
        _progress(f"Tectonic {_VERSION} 已安装。首次排版会按需下载宏包和字体。")
    except Exception as exc:
        _progress("安装失败：" + str(exc))
    finally:
        with _INSTALL_LOCK:
            _INSTALL["installing"] = False


def install_latex():
    if _find_tex()[1]:
        return latex_status()
    release = _tectonic_release()
    if not release:
        raise RuntimeError("当前架构需要通过系统包管理器安装 Tectonic 或 XeLaTeX，再重新检测。")
    with _INSTALL_LOCK:
        if not _INSTALL["installing"]:
            _INSTALL.update(installing=True, message="正在连接 Tectonic 官方发行仓库", log=["正在连接 Tectonic 官方发行仓库"])
            threading.Thread(target=_install_worker,args=(release,),name="formalex-tex-install",daemon=True).start()
    return latex_status()


def export_document(title: str, markdown: str, fmt: str, *, use_latex: bool = True) -> tuple[bytes, str, str]:
    if not markdown.strip():
        raise ValueError("当前文稿为空。")
    if len(markdown)>MAX_TEXT:
        raise ValueError("正文过长，请分章导出。")
    title = re.sub(r"[\x00-\x1f]", " ", title).strip() or "文稿"
    markdown = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", markdown)
    filename = re.sub(r'[<>:"/\\|?*]', "_", title).strip(" .")[:90] or "文稿"
    if re.fullmatch(r"(?:CON|AUX|PRN|NUL|COM\d|LPT\d)(?:\..*)?",filename,re.I):
        filename = "_" + filename
    fmt = fmt.strip().lower().lstrip(".")
    types = {"pdf":"application/pdf","docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             "html":"text/html; charset=utf-8","tex":"application/x-tex","md":"text/markdown; charset=utf-8",
             "txt":"text/plain; charset=utf-8"}
    if fmt not in types:
        raise ValueError("不支持该导出格式。")
    blocks = _blocks(title, markdown)
    if fmt == "pdf":
        data = _pdf_document(title, blocks, use_latex)
    elif fmt == "docx":
        data = _xml_docx(blocks)
    elif fmt == "tex":
        data = _tex_doc(blocks).encode("utf-8")
    elif fmt == "html":
        data = _html_doc(title,blocks).encode("utf-8")
    elif fmt == "md":
        data = markdown.encode("utf-8")
    else:
        lines = ["\n".join("\t".join(_plain_inline(cell) for cell in row) for row in val) if kind=="table"
                 else val if kind in {"code","math"} else _plain_inline(val) for kind,val in blocks]
        data = "\n\n".join(lines).encode("utf-8")
    return data, types[fmt], filename + "." + fmt
